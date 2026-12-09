"""Model health report for SketchUp ``.skp`` files (#731, #826).

Inspects a ``.skp`` file (2021+ VFF or classic SketchUp 3-2020 MFC) or an
already-parsed :class:`~openskp.model.SkpModel` using OpenSKP's reader and
container scanner, and reports plain structural facts - never guesses - each
paired with where in the file it was found:

- **Per-definition and root geometry:** solid status (every edge used by
  exactly two face loops, plus manifold status with no nested placements),
  open edges (1 face use), stray edges (0 face uses), non-manifold edges
  (3+ face uses), zero-length edges, instance counts, and reachability from
  ``ROOT``;
- **Unused / unreachable / empty definitions, duplicate / unused / missing-
  texture materials, and unused tags;**
- **Where the size goes:** byte footprint of the file, ``model.dat``, heaviest
  definitions, unused/unreachable definitions, textures, attribute
  dictionaries, styles, thumbnails, and estimated bytes saved by purging;
- **File and container damage:** ``model.dat`` over 4 GiB (and 32-bit wrapped
  TLV container lengths), wrong TLV / ZIP size words, wrong VFF header
  integrity word, ZIP entries with a bad CRC-32 or corrupt DEFLATE stream,
  classic partial root reads, and fatal parse errors;
- **Broken references:** definitions, materials, and styles the file refers to
  but does not contain;
- **Plain verdict:** ``fine``, ``purge would save <size>``, or
  ``needs repair (...)``.
"""

from __future__ import annotations

import collections
import hashlib
import os
import pathlib
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from . import _core
from ._vff_writer import archive as _vff_archive
from .errors import SkpParseError
from .legacy import is_legacy as _is_legacy
from .model import Definition, Material, SkpFile, SkpModel

__all__ = [
    "HealthSource",
    "DefinitionHealth",
    "DuplicateMaterialGroup",
    "MaterialHealthItem",
    "TagHealthItem",
    "DefinitionSizeItem",
    "TextureSizeItem",
    "AttributeDictionarySizeItem",
    "SizeBreakdown",
    "BadCrcEntry",
    "WrongSizeWord",
    "DamageReport",
    "BrokenReference",
    "ModelHealthReport",
    "health_report",
]

_TLV_WRAP = 1 << 32
_MAX_TLV_DEPTH = 64
_MAX_WRONG_SIZE_WORDS = 64
_CHUNK_BYTES = 1 << 20  # 1 MiB streaming CRC buffer

# 8D3C holds a UTF-8 tag name string, not nested TLV records.
_STRICT_TLV_CONTAINERS = frozenset(_core.CONTAINER_TAGS - {"8D3C"})
_STRICT_TLV_CONTAINER_IDS = frozenset(
    int.from_bytes(bytes.fromhex(t), "little") for t in _STRICT_TLV_CONTAINERS
)
_B436_BYTES = b"\xb4\x36"

_ZIP_LOCAL_STRUCT = struct.Struct("<IHHHHHIIIHH")
_ZIP_LOCAL_SIG = 0x04034B50
_ATTR_DICT_XML_RE = re.compile(
    rb"<(?:[A-Za-z_][\w.-]*:)?AttributeDictionary\b([^>]*)>([\s\S]*?)</(?:[A-Za-z_][\w.-]*:)?AttributeDictionary>",
    re.IGNORECASE,
)
_ATTR_ENTRY_XML_RE = re.compile(
    rb"<(?:[A-Za-z_][\w.-]*:)?Attribute\b",
    re.IGNORECASE,
)
_XML_NAME_ATTR_RE = re.compile(
    rb'(?:^|\s)name\s*=\s*(?:"([^"]*)"|\'([^\']*)\')',
    re.IGNORECASE,
)


def _reachable_definition_ids(
    root_ids: Iterable[int],
    children_by_id: Mapping[int, Iterable[int]],
) -> Set[int]:
    """Return every definition ID reachable from *root_ids* in ``O(|D| + |I|)``.

    Cycle-safe BFS shared by :func:`health_report` and :func:`openskp.purge`.
    Only IDs present in *children_by_id* are visited and returned.
    """
    reachable: Set[int] = set()
    queue: collections.deque[int] = collections.deque()
    for rid in root_ids:
        if rid in children_by_id and rid not in reachable:
            reachable.add(rid)
            queue.append(rid)
    while queue:
        cur_id = queue.popleft()
        for child_id in children_by_id.get(cur_id, ()):
            if child_id in children_by_id and child_id not in reachable:
                reachable.add(child_id)
                queue.append(child_id)
    return reachable


def _format_bytes(n: int) -> str:
    """Format a byte count in plain ASCII (B, KB, MB, or GB)."""
    if n < 0:
        return "0 B"
    if n >= 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024 * 1024):.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def _vff_integrity_word_from_crcs(crcs: Sequence[int]) -> int:
    """Compute SketchUp's VFF header integrity word from ZIP entry CRC-32s.

    Applies reflected CRC-32 without pre-inversion and with post-inversion to
    each even-indexed entry's CRC-32 word, then standard CRC-32 to each
    odd-indexed entry's ``(crc - 42) & 0xFFFFFFFF`` word. Matches genuine
    SketchUp 2021-2026 desktop and C SDK saves regardless of entry count or
    ``meta/meta.dat`` position.
    """
    c = 0
    for i in range(0, len(crcs), 2):
        c = _vff_archive._crc_register(struct.pack("<I", crcs[i] & 0xFFFFFFFF), c) ^ 0xFFFFFFFF
    for i in range(1, len(crcs), 2):
        w = (crcs[i] - 42) & 0xFFFFFFFF
        c = zlib.crc32(struct.pack("<I", w), c) & 0xFFFFFFFF
    return c


def _extract_header_version(header: bytes) -> str:
    second_marker = header.find(b"\xff\xfe\xff", 4)
    if second_marker > 0:
        ver_text = header[second_marker + 4 :].decode("utf-16-le", errors="ignore")
        brace_start = ver_text.find("{")
        brace_end = ver_text.find("}")
        if brace_start >= 0 and brace_end > brace_start:
            return ver_text[brace_start + 1 : brace_end]
    return "unknown"


def _parse_major_version(version_clean: str) -> Optional[int]:
    head = (version_clean or "").split(".", 1)[0].strip()
    if head.isdigit():
        return int(head)
    return None


@dataclass(frozen=True)
class HealthSource:
    """Where in the ``.skp`` file (or :class:`SkpModel`) a reported fact lives.

    Attributes:
        record: Binary record, TLV tag path, ZIP entry, or model slot where the
            entity is stored (for example
            ``"model.dat > F901 > 7017 > 7117 > 7C15 (id=45)"``,
            ``"materials/Brick/material.xml"``, or ``"CComponentDefinition#26"``).
        entity_type: ``"model"``, ``"definition"``, ``"group_definition"``,
            ``"image_definition"``, ``"material"``, ``"layer"``, ``"style"``,
            ``"page"``, ``"zip_entry"``, ``"tlv_record"``, or ``"file"``.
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
class DefinitionSizeItem:
    """Byte footprint of one component, group, or image definition."""

    definition_id: int
    name: str
    kind: str
    source: HealthSource
    raw_bytes: int
    estimated_disk_bytes: int
    face_count: int
    edge_count: int
    instance_count: int
    reachable_from_root: bool
    unused: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "definition_id": self.definition_id,
            "name": self.name,
            "kind": self.kind,
            "source": self.source.to_dict(),
            "raw_bytes": self.raw_bytes,
            "estimated_disk_bytes": self.estimated_disk_bytes,
            "face_count": self.face_count,
            "edge_count": self.edge_count,
            "instance_count": self.instance_count,
            "reachable_from_root": self.reachable_from_root,
            "unused": self.unused,
        }


@dataclass(frozen=True)
class TextureSizeItem:
    """Byte footprint of one embedded texture."""

    material_name: str
    filename: str
    source: HealthSource
    raw_bytes: int
    compressed_bytes: int
    used_by_reachable: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "material_name": self.material_name,
            "filename": self.filename,
            "source": self.source.to_dict(),
            "raw_bytes": self.raw_bytes,
            "compressed_bytes": self.compressed_bytes,
            "used_by_reachable": self.used_by_reachable,
        }


@dataclass(frozen=True)
class AttributeDictionarySizeItem:
    """Aggregate byte footprint of one attribute dictionary name across the model."""

    name: str
    entry_count: int
    key_count: int
    raw_bytes: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "entry_count": self.entry_count,
            "key_count": self.key_count,
            "raw_bytes": self.raw_bytes,
        }


@dataclass(frozen=True)
class SizeBreakdown:
    """Where the file size goes and how much purging unused items would save."""

    file_bytes: int
    header_bytes: int
    model_data_raw_bytes: int
    model_data_compressed_bytes: int
    root_raw_bytes: int
    definitions_raw_bytes: int
    unused_definitions_raw_bytes: int
    unused_definitions_disk_bytes: int
    textures_raw_bytes: int
    textures_compressed_bytes: int
    unused_textures_raw_bytes: int
    unused_textures_disk_bytes: int
    attribute_dictionaries_raw_bytes: int
    attribute_dictionaries_disk_bytes: int
    styles_compressed_bytes: int
    thumbnails_compressed_bytes: int
    other_compressed_bytes: int
    purge_savings_bytes: int
    heaviest_definitions: Tuple[DefinitionSizeItem, ...] = ()
    unused_definition_sizes: Tuple[DefinitionSizeItem, ...] = ()
    heaviest_textures: Tuple[TextureSizeItem, ...] = ()
    attribute_dictionaries: Tuple[AttributeDictionarySizeItem, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_bytes": self.file_bytes,
            "header_bytes": self.header_bytes,
            "model_data_raw_bytes": self.model_data_raw_bytes,
            "model_data_compressed_bytes": self.model_data_compressed_bytes,
            "root_raw_bytes": self.root_raw_bytes,
            "definitions_raw_bytes": self.definitions_raw_bytes,
            "unused_definitions_raw_bytes": self.unused_definitions_raw_bytes,
            "unused_definitions_disk_bytes": self.unused_definitions_disk_bytes,
            "textures_raw_bytes": self.textures_raw_bytes,
            "textures_compressed_bytes": self.textures_compressed_bytes,
            "unused_textures_raw_bytes": self.unused_textures_raw_bytes,
            "unused_textures_disk_bytes": self.unused_textures_disk_bytes,
            "attribute_dictionaries_raw_bytes": self.attribute_dictionaries_raw_bytes,
            "attribute_dictionaries_disk_bytes": self.attribute_dictionaries_disk_bytes,
            "styles_compressed_bytes": self.styles_compressed_bytes,
            "thumbnails_compressed_bytes": self.thumbnails_compressed_bytes,
            "other_compressed_bytes": self.other_compressed_bytes,
            "purge_savings_bytes": self.purge_savings_bytes,
            "heaviest_definitions": [d.to_dict() for d in self.heaviest_definitions],
            "unused_definition_sizes": [d.to_dict() for d in self.unused_definition_sizes],
            "heaviest_textures": [t.to_dict() for t in self.heaviest_textures],
            "attribute_dictionaries": [a.to_dict() for a in self.attribute_dictionaries],
        }


@dataclass(frozen=True)
class BadCrcEntry:
    """A VFF ZIP archive entry whose checksum failed or whose stream is corrupt."""

    entry_name: str
    stored_crc: int
    actual_crc: Optional[int]
    error: str
    source: HealthSource

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entry_name": self.entry_name,
            "stored_crc": f"0x{self.stored_crc:08x}",
            "actual_crc": f"0x{self.actual_crc:08x}" if self.actual_crc is not None else None,
            "error": self.error,
            "source": self.source.to_dict(),
        }


@dataclass(frozen=True)
class WrongSizeWord:
    """A TLV or container size word that disagrees with its buffer or header."""

    tag: str
    offset: int
    declared_size: int
    available_bytes: int
    kind: str
    detail: str
    source: HealthSource

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tag": self.tag,
            "offset": self.offset,
            "declared_size": self.declared_size,
            "available_bytes": self.available_bytes,
            "kind": self.kind,
            "detail": self.detail,
            "source": self.source.to_dict(),
        }


@dataclass(frozen=True)
class DamageReport:
    """Container, TLV framing, checksum, and integrity-word damage facts."""

    model_data_over_4gib: bool = False
    model_data_size_bytes: int = 0
    wrapped_size_words: Tuple[WrongSizeWord, ...] = ()
    wrong_size_words: Tuple[WrongSizeWord, ...] = ()
    integrity_word_checked: bool = False
    integrity_word_valid: Optional[bool] = None
    stored_integrity_word: Optional[int] = None
    expected_integrity_word: Optional[int] = None
    integrity_word_source: Optional[HealthSource] = None
    bad_crc_entries: Tuple[BadCrcEntry, ...] = ()
    parse_error: Optional[str] = None
    parse_error_source: Optional[HealthSource] = None

    @property
    def has_damage(self) -> bool:
        return bool(
            self.model_data_over_4gib
            or self.wrapped_size_words
            or self.wrong_size_words
            or self.integrity_word_valid is False
            or self.bad_crc_entries
            or self.parse_error is not None
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "has_damage": self.has_damage,
            "model_data_over_4gib": self.model_data_over_4gib,
            "model_data_size_bytes": self.model_data_size_bytes,
            "wrapped_size_words": [w.to_dict() for w in self.wrapped_size_words],
            "wrong_size_words": [w.to_dict() for w in self.wrong_size_words],
            "integrity_word_checked": self.integrity_word_checked,
            "integrity_word_valid": self.integrity_word_valid,
            "stored_integrity_word": (
                f"0x{self.stored_integrity_word:08x}"
                if self.stored_integrity_word is not None
                else None
            ),
            "expected_integrity_word": (
                f"0x{self.expected_integrity_word:08x}"
                if self.expected_integrity_word is not None
                else None
            ),
            "integrity_word_source": (
                self.integrity_word_source.to_dict()
                if self.integrity_word_source is not None
                else None
            ),
            "bad_crc_entries": [b.to_dict() for b in self.bad_crc_entries],
            "parse_error": self.parse_error,
            "parse_error_source": (
                self.parse_error_source.to_dict()
                if self.parse_error_source is not None
                else None
            ),
        }


@dataclass(frozen=True)
class BrokenReference:
    """A definition, material, or style referred to by the file that is missing."""

    kind: str
    target: str
    source: HealthSource
    reference_count: int = 1
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "kind": self.kind,
            "target": self.target,
            "source": self.source.to_dict(),
            "reference_count": self.reference_count,
        }
        if self.detail:
            out["detail"] = self.detail
        return out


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
    size_breakdown: SizeBreakdown
    damage: DamageReport
    broken_references: Tuple[BrokenReference, ...]
    broken_reference_count: int
    verdict: str
    verdict_text: str

    def to_dict(self, *, include_edge_ids: bool = False) -> Dict[str, Any]:
        return {
            "format": self.format,
            "sketchup_version": self.sketchup_version,
            "verdict": self.verdict,
            "verdict_text": self.verdict_text,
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
                "broken_reference_count": self.broken_reference_count,
                "has_damage": self.damage.has_damage,
                "purge_savings_bytes": self.size_breakdown.purge_savings_bytes,
            },
            "size_breakdown": self.size_breakdown.to_dict(),
            "damage": self.damage.to_dict(),
            "broken_references": [r.to_dict() for r in self.broken_references],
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
        sb = self.size_breakdown
        dmg = self.damage
        lines: List[str] = [
            f"Verdict:                {self.verdict_text}",
            f"Format:                 {self.format}",
            f"SketchUp version:       {self.sketchup_version}",
        ]
        if sb.file_bytes > 0:
            lines.append(f"File size:              {_format_bytes(sb.file_bytes)} ({sb.file_bytes} B)")
        lines.extend(
            [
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
                f"Broken references:      {self.broken_reference_count}",
                f"Damage:                 {'yes' if dmg.has_damage else 'none'}",
            ]
        )
        if self.partial_read and self.unread_root_source is not None:
            lines.append(
                f"Partial root read:      {self.unread_root_entities} unread root entities "
                f"[{self.unread_root_source.record}]"
            )

        if dmg.has_damage:
            lines.append("")
            lines.append("Damage details:")
            if dmg.model_data_over_4gib:
                lines.append(
                    f"  - model.dat exceeds 4 GiB: {_format_bytes(dmg.model_data_size_bytes)} "
                    f"({dmg.model_data_size_bytes} B)"
                )
            for w in dmg.wrapped_size_words:
                lines.append(
                    f"  - wrapped 32-bit size word [{w.source.record}]: {w.detail}"
                )
            for w in dmg.wrong_size_words:
                lines.append(
                    f"  - wrong size word ({w.kind}) [{w.source.record}]: {w.detail}"
                )
            if dmg.integrity_word_valid is False:
                src_rec = (
                    dmg.integrity_word_source.record
                    if dmg.integrity_word_source is not None
                    else "file header"
                )
                stored_hex = (
                    f"0x{dmg.stored_integrity_word:08x}"
                    if dmg.stored_integrity_word is not None
                    else "unknown"
                )
                exp_hex = (
                    f"0x{dmg.expected_integrity_word:08x}"
                    if dmg.expected_integrity_word is not None
                    else "unknown"
                )
                lines.append(
                    f"  - wrong integrity word [{src_rec}]: "
                    f"stored {stored_hex}, expected {exp_hex}"
                )
            for b in dmg.bad_crc_entries:
                actual_str = (
                    f"0x{b.actual_crc:08x}" if b.actual_crc is not None else "unreadable"
                )
                lines.append(
                    f"  - bad ZIP entry [{b.source.record}]: {b.error} "
                    f"(stored 0x{b.stored_crc:08x}, actual {actual_str})"
                )
            if dmg.parse_error is not None:
                psrc = (
                    dmg.parse_error_source.record
                    if dmg.parse_error_source is not None
                    else "file"
                )
                lines.append(f"  - parse error [{psrc}]: {dmg.parse_error}")

        if self.broken_references:
            lines.append("")
            lines.append("Broken references:")
            for ref in self.broken_references:
                cnt_note = f" ({ref.reference_count} ref(s))" if ref.reference_count > 1 else ""
                det_note = f" - {ref.detail}" if ref.detail else ""
                lines.append(
                    f"  - missing {ref.kind} {ref.target!r}{cnt_note} "
                    f"<- {ref.source.record}{det_note}"
                )

        if (
            sb.file_bytes > 0
            or sb.textures_raw_bytes > 0
            or sb.attribute_dictionaries_raw_bytes > 0
            or sb.heaviest_definitions
        ):
            lines.append("")
            lines.append("Size breakdown:")
            if self.format == "vff":
                lines.append(
                    f"  - model.dat: {_format_bytes(sb.model_data_compressed_bytes)} on disk "
                    f"({_format_bytes(sb.model_data_raw_bytes)} uncompressed)"
                )
            lines.append(
                f"  - unused/unreachable definitions: "
                f"{_format_bytes(sb.unused_definitions_disk_bytes)} on disk "
                f"({_format_bytes(sb.unused_definitions_raw_bytes)} raw)"
            )
            lines.append(
                f"  - textures: {_format_bytes(sb.textures_compressed_bytes)} on disk "
                f"({_format_bytes(sb.textures_raw_bytes)} raw; "
                f"unused: {_format_bytes(sb.unused_textures_disk_bytes)})"
            )
            lines.append(
                f"  - attribute dictionaries: "
                f"{_format_bytes(sb.attribute_dictionaries_disk_bytes)} on disk "
                f"({_format_bytes(sb.attribute_dictionaries_raw_bytes)} raw)"
            )
            if sb.styles_compressed_bytes > 0:
                lines.append(f"  - styles: {_format_bytes(sb.styles_compressed_bytes)}")
            if sb.thumbnails_compressed_bytes > 0:
                lines.append(f"  - thumbnails: {_format_bytes(sb.thumbnails_compressed_bytes)}")
            lines.append(
                f"  - estimated purge savings: {_format_bytes(sb.purge_savings_bytes)}"
            )
            if sb.heaviest_definitions:
                lines.append("  Heaviest definitions:")
                for d in sb.heaviest_definitions[:10]:
                    flag = "unused" if d.unused else ("unreachable" if not d.reachable_from_root else "used")
                    lines.append(
                        f"    - {d.name!r} ({d.kind}, {flag}): "
                        f"{_format_bytes(d.estimated_disk_bytes)} on disk "
                        f"({_format_bytes(d.raw_bytes)} raw, {d.face_count} faces) "
                        f"<- {d.source.record}"
                    )
            if sb.heaviest_textures:
                lines.append("  Heaviest textures:")
                for t in sb.heaviest_textures[:10]:
                    used_tag = "used" if t.used_by_reachable else "unused"
                    lines.append(
                        f"    - {t.material_name!r} ({t.filename}, {used_tag}): "
                        f"{_format_bytes(t.compressed_bytes)} on disk "
                        f"({_format_bytes(t.raw_bytes)} raw) <- {t.source.record}"
                    )
            if sb.attribute_dictionaries:
                lines.append("  Attribute dictionaries:")
                for a in sb.attribute_dictionaries[:10]:
                    lines.append(
                        f"    - {a.name!r}: {_format_bytes(a.raw_bytes)} raw "
                        f"({a.entry_count} dict(s), {a.key_count} key(s))"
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
                f"{', '.join(status_parts)} - "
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


# ── Container & TLV inspection helpers (#826) ────────────────────────────


def _scan_vff_attr_dicts_in_buf(
    data: bytes,
    start: int,
    end: int,
    stats: Dict[str, List[int]],
    depth: int = 0,
) -> None:
    """Header-only scan of VFF property containers (DD05/B036..B336) for B436+B536 dicts."""
    if depth > 16 or end - start < 6:
        return
    headers: List[Tuple[int, int, int]] = []
    pos = start
    while pos <= end - 6:
        tag_val, size = struct.unpack_from("<HI", data, pos)
        if pos + 6 + size > end:
            break
        headers.append((tag_val, pos, size))
        pos += 6 + size

    for idx, (tag_val, off, size) in enumerate(headers):
        if tag_val == 0x36B4:  # B436: dictionary name
            name = data[off + 6 : off + 6 + size].decode("utf-8", errors="replace")
            dict_bytes = 6 + size
            key_count = 0
            if idx + 1 < len(headers) and headers[idx + 1][0] == 0x36B5:  # B536: entries
                _, b5_off, b5_sz = headers[idx + 1]
                dict_bytes += 6 + b5_sz
                ep = b5_off + 6
                e_end = b5_off + 6 + b5_sz
                while ep <= e_end - 6:
                    et, es = struct.unpack_from("<HI", data, ep)
                    if ep + 6 + es > e_end:
                        break
                    if et == 0x36B6:  # B636: key name
                        key_count += 1
                    ep += 6 + es
            rec = stats.get(name)
            if rec is None:
                stats[name] = [1, key_count, dict_bytes]
            else:
                rec[0] += 1
                rec[1] += key_count
                rec[2] += dict_bytes
        elif tag_val in (0x05DD, 0x36B0, 0x36B1, 0x36B2, 0x36B3) and size > 0:
            _scan_vff_attr_dicts_in_buf(data, off + 6, off + 6 + size, stats, depth + 1)


def _scan_xml_attr_dicts(xml_bytes: bytes, stats: Dict[str, List[int]]) -> None:
    """Measure <n0:AttributeDictionary> byte sizes inside a VFF material.xml."""
    if b"AttributeDictionar" not in xml_bytes:
        return
    for match in _ATTR_DICT_XML_RE.finditer(xml_bytes):
        nm_match = _XML_NAME_ATTR_RE.search(match.group(1))
        if nm_match is None:
            name = ""
        else:
            raw_nm = nm_match.group(1) if nm_match.group(1) is not None else nm_match.group(2)
            name = raw_nm.decode("utf-8", errors="replace")
        key_count = len(_ATTR_ENTRY_XML_RE.findall(match.group(2)))
        byte_len = match.end() - match.start()
        rec = stats.get(name)
        if rec is None:
            stats[name] = [1, key_count, byte_len]
        else:
            rec[0] += 1
            rec[1] += key_count
            rec[2] += byte_len


def _detect_wrapped_tlv_containers(
    end: int,
    tag_fn: Callable[[int], int],
    length_fn: Callable[[int], int],
) -> List[WrongSizeWord]:
    """Identify 32-bit wrapped container length words in a >= 4 GiB model.dat."""
    if end < 6 or end - 6 < _TLV_WRAP:
        return []
    wrapped: List[WrongSizeWord] = []
    # Check outer F401 + F901 > 7017 > 7117 chain via openskp's own disambiguator.
    recs = _core.wrapped_model_records(end, tag_fn, length_fn)
    if recs is not None and tag_fn(0) == 0x01F4:
        stored_root = length_fn(0)
        actual_root = end - 6
        if actual_root != stored_root:
            wrapped.append(
                WrongSizeWord(
                    tag="F401",
                    offset=0,
                    declared_size=stored_root,
                    available_bytes=actual_root,
                    kind="wrapped_4gib",
                    detail=(
                        f"32-bit length wrapped: stored {stored_root} B, "
                        f"actual {actual_root} B"
                    ),
                    source=HealthSource(
                        record="model.dat @0x0 (F401)",
                        entity_type="tlv_record",
                        entity_name="F401",
                    ),
                )
            )
        # Walk direct children of F401 until F901 > 7017 > 7117 to flag each wrapped wrapper
        pos = 6
        while pos <= end - 6:
            tv = tag_fn(pos)
            sz = length_fn(pos)
            if tv == 0x01F9:
                # Find entities boundary (first F601 record in recs)
                entities_off = next((r_off for r_off, _ in recs if tag_fn(r_off) == 0x01F6), None)
                if entities_off is not None:
                    cur = pos
                    for exp_tag, exp_name in ((0x01F9, "F901"), (0x1770, "7017"), (0x1771, "7117")):
                        if cur <= end - 6 and tag_fn(cur) == exp_tag:
                            wsz = length_fn(cur)
                            actual_w = entities_off - cur - 6
                            if actual_w >= _TLV_WRAP and wsz == (actual_w & 0xFFFFFFFF):
                                wrapped.append(
                                    WrongSizeWord(
                                        tag=exp_name,
                                        offset=cur,
                                        declared_size=wsz,
                                        available_bytes=actual_w,
                                        kind="wrapped_4gib",
                                        detail=(
                                            f"32-bit length wrapped: stored {wsz} B, "
                                            f"actual {actual_w} B"
                                        ),
                                        source=HealthSource(
                                            record=f"model.dat @0x{cur:X} ({exp_name})",
                                            entity_type="tlv_record",
                                            entity_name=exp_name,
                                        ),
                                    )
                                )
                            cur += 6
                            if cur <= end - 6 and tag_fn(cur) == 0x0063:
                                cur += 6 + length_fn(cur)
                break
            if sz > end - pos - 6:
                break
            pos += 6 + sz
    return wrapped


def _scan_vff_tlv_buffer(
    data: bytes,
    *,
    entry_name: str,
    check_nested: bool,
    collect_attrs: bool,
    attr_dict_stats: Dict[str, List[int]],
) -> Tuple[List[WrongSizeWord], List[WrongSizeWord]]:
    """Header-only TLV validation of ``model.dat`` or ``meta/meta.dat``.

    Returns ``(wrapped_size_words, wrong_size_words)``.
    """
    n = len(data)
    wrapped: List[WrongSizeWord] = []
    wrong: List[WrongSizeWord] = []
    if n == 0:
        return wrapped, wrong

    tag_strings = _core._TAG_STRINGS or _core._tag_strings()
    unpack_hdr = _core._unpack_header

    if n >= _TLV_WRAP and entry_name == "model.dat":
        wrapped = _detect_wrapped_tlv_containers(
            n,
            lambda p: unpack_hdr(data, p)[0],
            lambda p: unpack_hdr(data, p)[1],
        )
        return wrapped, wrong

    strict_ids = _STRICT_TLV_CONTAINER_IDS
    find_bytes = data.find
    b436 = _B436_BYTES

    # Iterative stack of (start, end, parent_tag_val, depth); parent_tag_val == -1 for TOP.
    stack: List[Tuple[int, int, int, int]] = [(0, n, -1, 0)]
    push = stack.append

    while stack and len(wrong) < _MAX_WRONG_SIZE_WORDS:
        start, end, parent_tv, depth = stack.pop()
        if depth > _MAX_TLV_DEPTH:
            continue
        pos = start
        last_tv = parent_tv
        last_size = 0
        limit = end - 6
        overflowed = False
        while pos <= limit:
            tag_val, size = unpack_hdr(data, pos)
            avail = end - pos - 6
            declared = size
            high_word = 0
            if (
                entry_name == "model.dat"
                and tag_val in (0x01F4, 0x01F9, 0x1770, 0x1771)
                and pos + 16 <= end
            ):
                next_tag, next_sz = unpack_hdr(data, pos + 6)
                if next_tag == 0x0063 and next_sz == 4:
                    high_word = struct.unpack_from("<I", data, pos + 12)[0]
                    if high_word:
                        declared = (high_word << 32) | size
            if declared > avail:
                tag_hex = tag_strings[tag_val]
                parent_tag = "TOP" if parent_tv < 0 else tag_strings[parent_tv]
                high_note = f" (0063={high_word})" if high_word else ""
                wrong.append(
                    WrongSizeWord(
                        tag=tag_hex,
                        offset=pos,
                        declared_size=declared,
                        available_bytes=avail,
                        kind="overflow",
                        detail=(
                            f"record {tag_hex} inside {parent_tag} declares {declared} B{high_note} "
                            f"but only {avail} B remain"
                        ),
                        source=HealthSource(
                            record=f"{entry_name} @0x{pos:X} ({tag_hex})",
                            entity_type="tlv_record",
                            entity_name=tag_hex,
                        ),
                    )
                )
                overflowed = True
                break
            last_tv = tag_val
            last_size = size
            payload_start = pos + 6
            payload_end = payload_start + size
            if collect_attrs and (
                (tag_val == 0x05DC and size > 14) or tag_val == 0x0209
            ):
                if find_bytes(b436, payload_start, payload_end) >= 0:
                    _scan_vff_attr_dicts_in_buf(
                        data, payload_start, payload_end, attr_dict_stats
                    )
            elif check_nested and size >= 6 and tag_val in strict_ids:
                push((payload_start, payload_end, tag_val, depth + 1))
            pos = payload_end

        if (
            not overflowed
            and pos != end
            and depth == 0
            and len(wrong) < _MAX_WRONG_SIZE_WORDS
        ):
            trailing = end - pos
            last_tag = "TOP" if last_tv < 0 else tag_strings[last_tv]
            wrong.append(
                WrongSizeWord(
                    tag=last_tag,
                    offset=pos,
                    declared_size=last_size,
                    available_bytes=trailing,
                    kind="trailing_bytes",
                    detail=(
                        f"{trailing} trailing byte(s) remain after top-level TLV records "
                        f"at offset 0x{pos:X}"
                    ),
                    source=HealthSource(
                        record=f"{entry_name} @0x{pos:X}",
                        entity_type="tlv_record",
                        entity_name=last_tag,
                    ),
                )
            )

    return wrapped, wrong


def _inspect_vff_container(skp_path: pathlib.Path) -> Dict[str, Any]:
    """Stream-verify a 2021+ VFF ZIP container for sizes, CRCs, integrity, and TLV framing."""
    file_bytes = os.path.getsize(skp_path)
    with open(skp_path, "rb") as fh:
        hdr_probe = fh.read(4096)

    pk_pos = hdr_probe.find(b"PK\x03\x04")
    header_bytes = pk_pos if pk_pos >= 0 else 0

    stored_integrity: Optional[int] = None
    integrity_src: Optional[HealthSource] = None
    try:
        word_off = _vff_archive._header_word_offset(hdr_probe)
        if word_off + 4 <= len(hdr_probe):
            stored_integrity = struct.unpack_from("<I", hdr_probe, word_off)[0]
            integrity_src = HealthSource(
                record=f"file header @0x{word_off:04X}",
                entity_type="file",
                entity_name="",
            )
    except ValueError:
        pass

    bad_crc_entries: List[BadCrcEntry] = []
    wrong_size_words: List[WrongSizeWord] = []
    wrapped_size_words: List[WrongSizeWord] = []
    attr_dict_stats: Dict[str, List[int]] = {}
    entry_sizes: Dict[str, Tuple[int, int]] = {}  # raw zip filename -> (compress_size, file_size)
    entry_sizes_u8: Dict[str, Tuple[int, int]] = {}  # utf8 filename -> (compress_size, file_size)
    bad_crc_names: set[str] = set()
    valid_material_xml_folders: set[str] = set()
    invalid_material_xml_folders: set[str] = set()
    valid_style_folders: set[str] = set()
    invalid_style_folders: set[str] = set()
    fallback_style_catalog: Optional[Dict[str, Any]] = None
    fallback_material_catalog: Dict[int, str] = {}

    model_data_raw = 0
    model_data_compressed = 0
    model_data_over_4gib = False
    styles_compressed = 0
    thumbnails_compressed = 0
    textures_raw_zip = 0
    textures_compressed_zip = 0
    other_compressed = 0
    zip_total_compressed = 0

    integrity_checked = False
    integrity_valid: Optional[bool] = None
    expected_integrity: Optional[int] = None

    if pk_pos < 0:
        wrong_size_words.append(
            WrongSizeWord(
                tag="ZIP",
                offset=0,
                declared_size=0,
                available_bytes=file_bytes,
                kind="truncated",
                detail="no embedded ZIP container signature (PK\\x03\\x04) found",
                source=HealthSource(record="ZIP container", entity_type="file"),
            )
        )
        return {
            "file_bytes": file_bytes,
            "header_bytes": header_bytes,
            "model_data_raw": 0,
            "model_data_compressed": 0,
            "model_data_over_4gib": False,
            "styles_compressed": 0,
            "thumbnails_compressed": 0,
            "textures_raw_zip": 0,
            "textures_compressed_zip": 0,
            "other_compressed": 0,
            "entry_sizes": entry_sizes,
            "entry_sizes_u8": entry_sizes_u8,
            "attr_dict_stats": attr_dict_stats,
            "bad_crc_entries": bad_crc_entries,
            "bad_crc_names": bad_crc_names,
            "wrong_size_words": wrong_size_words,
            "wrapped_size_words": wrapped_size_words,
            "integrity_checked": False,
            "integrity_valid": None,
            "stored_integrity": stored_integrity,
            "expected_integrity": None,
            "integrity_src": integrity_src,
            "valid_material_xml_folders": valid_material_xml_folders,
            "invalid_material_xml_folders": invalid_material_xml_folders,
            "valid_style_folders": valid_style_folders,
            "invalid_style_folders": invalid_style_folders,
            "fallback_style_catalog": None,
            "fallback_material_catalog": fallback_material_catalog,
        }

    try:
        zf = zipfile.ZipFile(skp_path, "r")
    except zipfile.BadZipFile as exc:
        wrong_size_words.append(
            WrongSizeWord(
                tag="ZIP",
                offset=pk_pos,
                declared_size=0,
                available_bytes=max(0, file_bytes - pk_pos),
                kind="truncated",
                detail=f"invalid or truncated ZIP directory: {exc}",
                source=HealthSource(record="ZIP container", entity_type="file"),
            )
        )
        return {
            "file_bytes": file_bytes,
            "header_bytes": header_bytes,
            "model_data_raw": 0,
            "model_data_compressed": 0,
            "model_data_over_4gib": False,
            "styles_compressed": 0,
            "thumbnails_compressed": 0,
            "textures_raw_zip": 0,
            "textures_compressed_zip": 0,
            "other_compressed": 0,
            "entry_sizes": entry_sizes,
            "entry_sizes_u8": entry_sizes_u8,
            "attr_dict_stats": attr_dict_stats,
            "bad_crc_entries": bad_crc_entries,
            "bad_crc_names": bad_crc_names,
            "wrong_size_words": wrong_size_words,
            "wrapped_size_words": wrapped_size_words,
            "integrity_checked": False,
            "integrity_valid": None,
            "stored_integrity": stored_integrity,
            "expected_integrity": None,
            "integrity_src": integrity_src,
            "valid_material_xml_folders": valid_material_xml_folders,
            "invalid_material_xml_folders": invalid_material_xml_folders,
            "valid_style_folders": valid_style_folders,
            "invalid_style_folders": invalid_style_folders,
            "fallback_style_catalog": None,
            "fallback_material_catalog": fallback_material_catalog,
        }

    with zf, open(skp_path, "rb") as raw_fh:
        infos = zf.infolist()
        header_crcs: List[int] = [info.CRC & 0xFFFFFFFF for info in infos]
        if stored_integrity is not None and infos:
            integrity_checked = True
            expected_integrity = _vff_integrity_word_from_crcs(header_crcs)
            integrity_valid = stored_integrity == expected_integrity

        for info in infos:
            raw_name = info.filename
            u8_name = _core._zip_entry_utf8(zf, raw_name)
            csz = int(info.compress_size)
            usz = int(info.file_size)
            entry_sizes[raw_name] = (csz, usz)
            entry_sizes_u8[u8_name] = (csz, usz)
            zip_total_compressed += csz

            if raw_name == "model.dat":
                model_data_compressed = csz
                model_data_raw = usz
                if usz >= _TLV_WRAP:
                    model_data_over_4gib = True
            elif u8_name.startswith("styles/"):
                styles_compressed += csz
            elif u8_name.startswith("thumbnails/") or u8_name in (
                "meta/model_thumbnail.png",
                "meta/preview_thumbnail.png",
            ):
                thumbnails_compressed += csz
            elif u8_name.startswith("materials/") and not u8_name.endswith("/"):
                base_low = u8_name.rsplit("/", 1)[-1].lower()
                if base_low.endswith(".xml"):
                    other_compressed += csz
                elif base_low == "thumbnail" or base_low.startswith("thumbnail."):
                    thumbnails_compressed += csz
                else:
                    textures_raw_zip += usz
                    textures_compressed_zip += csz
            else:
                other_compressed += csz

            if info.is_dir():
                continue

            entry_src = HealthSource(
                record=u8_name,
                entity_type="zip_entry",
                entity_name=u8_name,
            )

            # Locate and validate local header against central directory
            local_pos = int(info.header_offset)
            raw_fh.seek(local_pos)
            lh = raw_fh.read(_ZIP_LOCAL_STRUCT.size)
            if len(lh) < _ZIP_LOCAL_STRUCT.size or struct.unpack_from("<I", lh, 0)[0] != _ZIP_LOCAL_SIG:
                alt_pos = pk_pos + local_pos
                raw_fh.seek(alt_pos)
                lh_alt = raw_fh.read(_ZIP_LOCAL_STRUCT.size)
                if len(lh_alt) == _ZIP_LOCAL_STRUCT.size and struct.unpack_from("<I", lh_alt, 0)[0] == _ZIP_LOCAL_SIG:
                    local_pos = alt_pos
                    lh = lh_alt

            if len(lh) < _ZIP_LOCAL_STRUCT.size or struct.unpack_from("<I", lh, 0)[0] != _ZIP_LOCAL_SIG:
                bad_crc_entries.append(
                    BadCrcEntry(
                        entry_name=u8_name,
                        stored_crc=info.CRC & 0xFFFFFFFF,
                        actual_crc=None,
                        error="missing or corrupt ZIP local header",
                        source=entry_src,
                    )
                )
                bad_crc_names.add(u8_name)
                bad_crc_names.add(raw_name)
                continue

            (
                _sig,
                _ver,
                l_flag,
                l_method,
                _mtime,
                _mdate,
                l_crc,
                l_csz,
                l_usz,
                l_nlen,
                l_elen,
            ) = _ZIP_LOCAL_STRUCT.unpack(lh)

            if (l_flag & 0x08) == 0:
                if l_crc != (info.CRC & 0xFFFFFFFF):
                    bad_crc_entries.append(
                        BadCrcEntry(
                            entry_name=u8_name,
                            stored_crc=info.CRC & 0xFFFFFFFF,
                            actual_crc=l_crc,
                            error="local/central header CRC mismatch",
                            source=entry_src,
                        )
                    )
                    bad_crc_names.add(u8_name)
                    bad_crc_names.add(raw_name)
                if l_csz != 0xFFFFFFFF and l_csz != csz:
                    wrong_size_words.append(
                        WrongSizeWord(
                            tag="ZIP",
                            offset=local_pos,
                            declared_size=l_csz,
                            available_bytes=csz,
                            kind="zip_size_mismatch",
                            detail=(
                                f"entry {u8_name!r} local compressed size ({l_csz} B) "
                                f"differs from central directory ({csz} B)"
                            ),
                            source=entry_src,
                        )
                    )
                if l_usz != 0xFFFFFFFF and l_usz != usz:
                    wrong_size_words.append(
                        WrongSizeWord(
                            tag="ZIP",
                            offset=local_pos,
                            declared_size=l_usz,
                            available_bytes=usz,
                            kind="zip_size_mismatch",
                            detail=(
                                f"entry {u8_name!r} local uncompressed size ({l_usz} B) "
                                f"differs from central directory ({usz} B)"
                            ),
                            source=entry_src,
                        )
                    )

            # Guard against zip bombs before decompressing
            if usz > _core._MAX_UNCOMPRESSED_ENTRY_BYTES or (
                usz >= _core._RATIO_CHECK_THRESHOLD_BYTES
                and csz > 0
                and usz > csz * _core._MAX_COMPRESSION_RATIO
            ):
                wrong_size_words.append(
                    WrongSizeWord(
                        tag="ZIP",
                        offset=local_pos,
                        declared_size=usz,
                        available_bytes=csz,
                        kind="zip_size_mismatch",
                        detail=(
                            f"entry {u8_name!r} declares implausible uncompressed size "
                            f"{usz} B from {csz} B compressed"
                        ),
                        source=entry_src,
                    )
                )
                continue

            body_start = local_pos + _ZIP_LOCAL_STRUCT.size + l_nlen + l_elen
            need_buf = (
                (raw_name == "model.dat" and usz < _TLV_WRAP)
                or raw_name == "meta/meta.dat"
                or (u8_name.startswith("materials/") and u8_name.endswith("material.xml"))
                or (u8_name.startswith("styles/") and u8_name.endswith("style.xml"))
            )
            collected = bytearray() if need_buf else None
            first6 = bytearray() if (raw_name == "model.dat" and not need_buf) else None

            actual_crc = 0
            actual_len = 0
            stream_err: Optional[str] = None

            if l_method in (0, 8):
                raw_fh.seek(body_start)
                remaining = csz
                decomp = zlib.decompressobj(-15) if l_method == 8 else None
                try:
                    while remaining > 0:
                        chunk = raw_fh.read(min(_CHUNK_BYTES, remaining))
                        if not chunk:
                            stream_err = "truncated entry"
                            break
                        remaining -= len(chunk)
                        if decomp is not None:
                            out = decomp.decompress(chunk)
                        else:
                            out = chunk
                        if out:
                            actual_crc = zlib.crc32(out, actual_crc)
                            actual_len += len(out)
                            if collected is not None:
                                collected.extend(out)
                            elif first6 is not None and len(first6) < 6:
                                first6.extend(out[: 6 - len(first6)])
                    if stream_err is None and decomp is not None:
                        tail = decomp.flush()
                        if tail:
                            actual_crc = zlib.crc32(tail, actual_crc)
                            actual_len += len(tail)
                            if collected is not None:
                                collected.extend(tail)
                            elif first6 is not None and len(first6) < 6:
                                first6.extend(tail[: 6 - len(first6)])
                        if not decomp.eof:
                            stream_err = "truncated deflate stream"
                except zlib.error:
                    stream_err = "corrupt deflate stream"
            else:
                try:
                    with zf.open(info, "r") as zmember:
                        while True:
                            out = zmember.read(_CHUNK_BYTES)
                            if not out:
                                break
                            actual_crc = zlib.crc32(out, actual_crc)
                            actual_len += len(out)
                            if collected is not None:
                                collected.extend(out)
                            elif first6 is not None and len(first6) < 6:
                                first6.extend(out[: 6 - len(first6)])
                except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError):
                    stream_err = "CRC-32 mismatch or corrupt stream"

            actual_crc &= 0xFFFFFFFF
            if stream_err is not None:
                bad_crc_entries.append(
                    BadCrcEntry(
                        entry_name=u8_name,
                        stored_crc=info.CRC & 0xFFFFFFFF,
                        actual_crc=None,
                        error=stream_err,
                        source=entry_src,
                    )
                )
                bad_crc_names.add(u8_name)
                bad_crc_names.add(raw_name)
                continue

            if actual_crc != (info.CRC & 0xFFFFFFFF):
                bad_crc_entries.append(
                    BadCrcEntry(
                        entry_name=u8_name,
                        stored_crc=info.CRC & 0xFFFFFFFF,
                        actual_crc=actual_crc,
                        error="CRC-32 mismatch",
                        source=entry_src,
                    )
                )
                bad_crc_names.add(u8_name)
                bad_crc_names.add(raw_name)
                continue

            if actual_len != usz:
                wrong_size_words.append(
                    WrongSizeWord(
                        tag="ZIP",
                        offset=local_pos,
                        declared_size=usz,
                        available_bytes=actual_len,
                        kind="zip_size_mismatch",
                        detail=(
                            f"entry {u8_name!r} declared {usz} B uncompressed "
                            f"but decompressed to {actual_len} B"
                        ),
                        source=entry_src,
                    )
                )

            if collected is None:
                if (
                    first6 is not None
                    and len(first6) == 6
                    and actual_len >= _TLV_WRAP + 6
                ):
                    root_tag, stored_root = struct.unpack_from("<HI", first6, 0)
                    actual_root = actual_len - 6
                    if root_tag == 0x01F4 and stored_root != actual_root:
                        wrapped_size_words.append(
                            WrongSizeWord(
                                tag="F401",
                                offset=0,
                                declared_size=stored_root,
                                available_bytes=actual_root,
                                kind="wrapped_4gib",
                                detail=(
                                    f"32-bit length wrapped: stored {stored_root} B, "
                                    f"actual {actual_root} B"
                                ),
                                source=HealthSource(
                                    record="model.dat @0x0 (F401)",
                                    entity_type="tlv_record",
                                    entity_name="F401",
                                ),
                            )
                        )
                continue

            buf_bytes = bytes(collected)
            del collected

            if u8_name.startswith("materials/") and u8_name.endswith("material.xml"):
                parts = u8_name.split("/")
                folder = parts[1] if len(parts) > 2 else ""
                try:
                    ET.fromstring(buf_bytes)
                    if folder:
                        valid_material_xml_folders.add(folder)
                    _scan_xml_attr_dicts(buf_bytes, attr_dict_stats)
                except Exception:
                    if folder:
                        invalid_material_xml_folders.add(folder)
            elif u8_name.startswith("styles/") and u8_name.endswith("style.xml"):
                folder = u8_name[7:-10] if len(u8_name) > 17 else ""
                try:
                    parsed_st = _core._parse_style_xml_bytes(buf_bytes, folder)
                    if parsed_st is not None and folder:
                        valid_style_folders.add(folder)
                    elif folder:
                        invalid_style_folders.add(folder)
                except Exception:
                    if folder:
                        invalid_style_folders.add(folder)
            elif raw_name == "meta/meta.dat":
                _w_wrap, m_wrong = _scan_vff_tlv_buffer(
                    buf_bytes,
                    entry_name="meta/meta.dat",
                    check_nested=False,
                    collect_attrs=False,
                    attr_dict_stats=attr_dict_stats,
                )
                wrong_size_words.extend(m_wrong)
            elif raw_name == "model.dat":
                w_wrap, w_wrong = _scan_vff_tlv_buffer(
                    buf_bytes,
                    entry_name="model.dat",
                    check_nested=True,
                    collect_attrs=True,
                    attr_dict_stats=attr_dict_stats,
                )
                wrapped_size_words.extend(w_wrap)
                wrong_size_words.extend(w_wrong)
                # Extract fallback style catalog & C832 catalog from readable prefix of model.dat
                try:
                    top = _core._flat_headers(buf_bytes, 0, len(buf_bytes))
                    if len(top) == 1 and top[0][0] == "F401":
                        _, f4_off, f4_sz = top[0]
                        top = _core._flat_headers(buf_bytes, f4_off + 6, f4_off + 6 + f4_sz)
                    for t_hex, t_off, t_sz in top:
                        if t_hex == "0602":
                            for ftag, fbody in _core._tlv_flat(buf_bytes[t_off + 6 : t_off + 6 + t_sz]):
                                if ftag == "7869":
                                    listed = []
                                    cur_id = None
                                    wc = ""
                                    for ctag, cval in _core._tlv_flat(fbody):
                                        if ctag == "7969":
                                            for etag, entry in _core._tlv_flat(cval):
                                                if etag != "6C6B":
                                                    continue
                                                nm = None
                                                eid = None
                                                for st_t, st_v in _core._tlv_flat(entry):
                                                    if st_t == "6F6B":
                                                        nm = st_v.decode("utf-8", errors="replace")
                                                    elif st_t == "DC05":
                                                        for dt, dv in _core._tlv_flat(st_v):
                                                            if dt == "DE05":
                                                                eid = dv
                                                if nm is not None and eid is not None:
                                                    listed.append((eid, nm))
                                        elif ctag == "7A69":
                                            cur_id = cval
                                        elif ctag == "7B69":
                                            for etag, entry in _core._tlv_flat(cval):
                                                if etag == "6C6B":
                                                    for st_t, st_v in _core._tlv_flat(entry):
                                                        if st_t == "6F6B":
                                                            wc = st_v.decode("utf-8", errors="replace")
                                    fallback_style_catalog = {
                                        "listed": listed,
                                        "current_id": cur_id,
                                        "working_copy": wc,
                                        "page_style_ids": [],
                                    }
                except Exception:
                    pass
            del buf_bytes

    zip_framing_overhead = max(0, file_bytes - header_bytes - zip_total_compressed)
    other_compressed += zip_framing_overhead

    return {
        "file_bytes": file_bytes,
        "header_bytes": header_bytes,
        "model_data_raw": model_data_raw,
        "model_data_compressed": model_data_compressed,
        "model_data_over_4gib": model_data_over_4gib,
        "styles_compressed": styles_compressed,
        "thumbnails_compressed": thumbnails_compressed,
        "textures_raw_zip": textures_raw_zip,
        "textures_compressed_zip": textures_compressed_zip,
        "other_compressed": other_compressed,
        "entry_sizes": entry_sizes,
        "entry_sizes_u8": entry_sizes_u8,
        "attr_dict_stats": attr_dict_stats,
        "bad_crc_entries": bad_crc_entries,
        "bad_crc_names": bad_crc_names,
        "wrong_size_words": wrong_size_words,
        "wrapped_size_words": wrapped_size_words,
        "integrity_checked": integrity_checked,
        "integrity_valid": integrity_valid,
        "stored_integrity": stored_integrity,
        "expected_integrity": expected_integrity,
        "integrity_src": integrity_src,
        "valid_material_xml_folders": valid_material_xml_folders,
        "invalid_material_xml_folders": invalid_material_xml_folders,
        "valid_style_folders": valid_style_folders,
        "invalid_style_folders": invalid_style_folders,
        "fallback_style_catalog": fallback_style_catalog,
        "fallback_material_catalog": fallback_material_catalog,
    }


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


def _compute_verdict(
    *,
    damage: DamageReport,
    partial_read: bool,
    unread_root_entities: int,
    broken_references: Sequence[BrokenReference],
    purge_savings_bytes: int,
) -> Tuple[str, str]:
    reasons: List[str] = []
    if damage.model_data_over_4gib:
        reasons.append("model data over 4 GiB")
    if damage.wrapped_size_words:
        n = len(damage.wrapped_size_words)
        reasons.append(f"{n} wrapped size word" + ("s" if n != 1 else ""))
    if damage.wrong_size_words:
        n = len(damage.wrong_size_words)
        reasons.append(f"{n} wrong size word" + ("s" if n != 1 else ""))
    if damage.integrity_word_valid is False:
        reasons.append("wrong integrity word")
    if damage.bad_crc_entries:
        n = len(damage.bad_crc_entries)
        reasons.append(f"{n} bad ZIP CRC" + ("s" if n != 1 else ""))
    if damage.parse_error is not None:
        reasons.append("parse error")
    if partial_read and unread_root_entities > 0:
        reasons.append(f"{unread_root_entities} unread root entities")
    if broken_references:
        by_kind = collections.Counter(r.kind for r in broken_references)
        for kind in ("style", "definition", "material"):
            cnt = by_kind.get(kind, 0)
            if cnt:
                reasons.append(f"{cnt} broken {kind} reference" + ("s" if cnt != 1 else ""))

    if reasons:
        return "needs_repair", f"needs repair ({', '.join(reasons)})"
    if purge_savings_bytes > 0:
        return "purge", f"purge would save {_format_bytes(purge_savings_bytes)}"
    return "fine", "fine"


def _collect_vff_style_broken_refs(
    style_catalog: Optional[Dict[str, Any]],
    vff_info: Optional[Dict[str, Any]],
) -> Tuple[List[BrokenReference], set[str]]:
    """Validate VFF 0602 style catalog & scene style refs; return (broken_refs, used_folders)."""
    broken: List[BrokenReference] = []
    used_folders: set[str] = set()
    if vff_info is None:
        return broken, used_folders

    valid_styles: set[str] = vff_info["valid_style_folders"]
    invalid_styles: set[str] = vff_info["invalid_style_folders"]
    bad_crc_names: set[str] = vff_info["bad_crc_names"]
    entry_sizes_u8: Dict[str, Tuple[int, int]] = vff_info["entry_sizes_u8"]

    # If the ZIP directory itself could not be read, we cannot tell whether
    # styles were missing or simply unreadable behind the corrupt ZIP header.
    if not entry_sizes_u8 and any(
        w.tag == "ZIP" and w.kind == "truncated" for w in vff_info["wrong_size_words"]
    ):
        return broken, used_folders

    cat = style_catalog or vff_info.get("fallback_style_catalog")
    if cat:
        listed: List[Tuple[bytes, str]] = cat.get("listed") or []
        current_id: Optional[bytes] = cat.get("current_id")
        working_copy: str = cat.get("working_copy") or ""
        page_style_ids: List[Tuple[str, bytes]] = cat.get("page_style_ids") or []
        id_to_folder: Dict[bytes, str] = {eid: folder for eid, folder in listed}

        if current_id is not None:
            if current_id in id_to_folder:
                used_folders.add(id_to_folder[current_id])
            else:
                broken.append(
                    BrokenReference(
                        kind="style",
                        target=f"style id=0x{current_id.hex()}",
                        source=HealthSource(
                            record="model.dat > 0602 > 7869 > 7A69",
                            entity_type="style",
                        ),
                        detail="active style id not listed in style catalog",
                    )
                )

        if working_copy:
            used_folders.add(working_copy)

        for _pname, sid in page_style_ids:
            if sid in id_to_folder:
                used_folders.add(id_to_folder[sid])
            elif listed:
                broken.append(
                    BrokenReference(
                        kind="style",
                        target=f"style id=0x{sid.hex()}",
                        source=HealthSource(
                            record=f"model.dat > 0702 > 7148 ({_pname!r})",
                            entity_type="page",
                            entity_name=_pname,
                        ),
                        detail="scene references a style id absent from style catalog",
                    )
                )

        checked_folders: set[str] = set()
        for _eid, folder in listed:
            if not folder or folder in checked_folders:
                continue
            checked_folders.add(folder)
            xml_path = f"styles/{folder}/style.xml"
            if folder in valid_styles or xml_path in bad_crc_names:
                continue
            if folder in invalid_styles or xml_path in entry_sizes_u8:
                det = "style.xml is malformed XML"
            else:
                det = "style.xml listed in style catalog is missing from ZIP"
            broken.append(
                BrokenReference(
                    kind="style",
                    target=xml_path,
                    source=HealthSource(
                        record="model.dat > 0602 > 7869 > 7969",
                        entity_type="style",
                        entity_name=folder,
                    ),
                    detail=det,
                )
            )

        if working_copy and working_copy not in checked_folders:
            xml_path = f"styles/{working_copy}/style.xml"
            if working_copy not in valid_styles and xml_path not in bad_crc_names:
                det = (
                    "working-copy style.xml is malformed XML"
                    if (working_copy in invalid_styles or xml_path in entry_sizes_u8)
                    else "working-copy style.xml is missing from ZIP"
                )
                broken.append(
                    BrokenReference(
                        kind="style",
                        target=xml_path,
                        source=HealthSource(
                            record="model.dat > 0602 > 7869 > 7B69",
                            entity_type="style",
                            entity_name=working_copy,
                        ),
                        detail=det,
                    )
                )

    has_bad_style_crc = any(
        n.startswith("styles/") and n.endswith("style.xml") for n in bad_crc_names
    )
    if not valid_styles and not has_bad_style_crc and not broken:
        broken.append(
            BrokenReference(
                kind="style",
                target="styles/*/style.xml",
                source=HealthSource(record="styles/", entity_type="style"),
                detail="file contains no style definitions",
            )
        )

    return broken, used_folders


def _estimate_in_memory_attr_dicts(
    model: SkpModel,
) -> Dict[str, List[int]]:
    """Fallback attribute-dictionary size stats when given an in-memory SkpModel."""
    stats: Dict[str, List[int]] = {}

    def _add(dicts: Optional[Dict[str, Dict[str, Any]]]) -> None:
        if not dicts:
            return
        for dname, entries in dicts.items():
            raw_len = len(dname.encode("utf-8"))
            for k, v in entries.items():
                raw_len += len(str(k).encode("utf-8")) + len(str(v).encode("utf-8")) + 8
            rec = stats.get(dname)
            if rec is None:
                stats[dname] = [1, len(entries), raw_len]
            else:
                rec[0] += 1
                rec[1] += len(entries)
                rec[2] += raw_len

    _add(model.attribute_dictionaries)
    for owner in (model.root, *model.definitions.values()):
        if owner is not model.root:
            _add(owner.attribute_dictionaries)
        for face in owner.faces.values():
            _add(face.attribute_dictionaries)
        for inst in owner.instances:
            _add(inst.attribute_dictionaries)
    for mat in model.materials:
        _add(mat.attribute_dictionaries)
    for layer in model.layers:
        _add(layer.attribute_dictionaries)
    return stats


def _ascii_error_text(msg: str) -> str:
    """Normalize punctuation in parser exception strings to plain ASCII."""
    return (
        msg.replace("\u2026", "...")
        .replace("\u2014", "-")
        .replace("\u2013", "-")
    )


def _build_unparsed_damage_report(
    *,
    fmt: str,
    version_clean: str,
    file_bytes: int,
    vff_info: Optional[Dict[str, Any]],
    parse_exc: SkpParseError,
) -> ModelHealthReport:
    """Return a ModelHealthReport for a damaged SKP file whose parse failed."""
    empty_root = DefinitionHealth(
        definition_id=None,
        name="ROOT",
        guid="",
        kind="root",
        source=HealthSource(
            record="model.dat > F601" if fmt == "vff" else "classic root entity list",
            entity_type="model",
            entity_name="ROOT",
        ),
        vertex_count=0,
        edge_count=0,
        face_count=0,
        child_instance_count=0,
        instance_count=0,
        reachable_from_root=True,
        unused=False,
        is_empty=True,
        manifold_edge_count=0,
        open_edge_count=0,
        stray_edge_count=0,
        non_manifold_edge_count=0,
        zero_length_edge_count=0,
        is_solid=False,
        is_manifold=False,
    )

    stage = getattr(parse_exc, "stage", None) or fmt
    parse_src = HealthSource(record=str(stage), entity_type="file")
    clean_exc_msg = _ascii_error_text(str(parse_exc))

    if vff_info is not None:
        broken_style_refs, _ = _collect_vff_style_broken_refs(None, vff_info)
        broken_refs = tuple(broken_style_refs)
        attr_items = tuple(
            AttributeDictionarySizeItem(name=k, entry_count=v[0], key_count=v[1], raw_bytes=v[2])
            for k, v in sorted(
                vff_info["attr_dict_stats"].items(),
                key=lambda kv: (-kv[1][2], kv[0]),
            )
        )
        attr_raw = sum(a.raw_bytes for a in attr_items)
        md_raw = vff_info["model_data_raw"]
        md_comp = vff_info["model_data_compressed"]
        md_ratio = min(1.0, md_comp / md_raw) if md_raw > 0 else 1.0
        size_breakdown = SizeBreakdown(
            file_bytes=vff_info["file_bytes"],
            header_bytes=vff_info["header_bytes"],
            model_data_raw_bytes=md_raw,
            model_data_compressed_bytes=md_comp,
            root_raw_bytes=0,
            definitions_raw_bytes=0,
            unused_definitions_raw_bytes=0,
            unused_definitions_disk_bytes=0,
            textures_raw_bytes=vff_info["textures_raw_zip"],
            textures_compressed_bytes=vff_info["textures_compressed_zip"],
            unused_textures_raw_bytes=0,
            unused_textures_disk_bytes=0,
            attribute_dictionaries_raw_bytes=attr_raw,
            attribute_dictionaries_disk_bytes=round(attr_raw * md_ratio),
            styles_compressed_bytes=vff_info["styles_compressed"],
            thumbnails_compressed_bytes=vff_info["thumbnails_compressed"],
            other_compressed_bytes=vff_info["other_compressed"],
            purge_savings_bytes=0,
            attribute_dictionaries=attr_items,
        )
        damage = DamageReport(
            model_data_over_4gib=vff_info["model_data_over_4gib"],
            model_data_size_bytes=md_raw,
            wrapped_size_words=tuple(vff_info["wrapped_size_words"]),
            wrong_size_words=tuple(vff_info["wrong_size_words"]),
            integrity_word_checked=vff_info["integrity_checked"],
            integrity_word_valid=vff_info["integrity_valid"],
            stored_integrity_word=vff_info["stored_integrity"],
            expected_integrity_word=vff_info["expected_integrity"],
            integrity_word_source=vff_info["integrity_src"],
            bad_crc_entries=tuple(vff_info["bad_crc_entries"]),
            parse_error=clean_exc_msg,
            parse_error_source=parse_src,
        )
    else:
        broken_refs = ()
        wrong_classic: List[WrongSizeWord] = []
        msg = clean_exc_msg
        if any(k in msg.lower() for k in ("eof", "end of data", "truncat", "implausible", "length", "count")):
            wrong_classic.append(
                WrongSizeWord(
                    tag="MFC",
                    offset=int(getattr(parse_exc, "offset", 0) or 0),
                    declared_size=0,
                    available_bytes=file_bytes,
                    kind="truncated",
                    detail=msg,
                    source=HealthSource(record="classic MFC stream", entity_type="file"),
                )
            )
        size_breakdown = SizeBreakdown(
            file_bytes=file_bytes,
            header_bytes=0,
            model_data_raw_bytes=file_bytes,
            model_data_compressed_bytes=file_bytes,
            root_raw_bytes=0,
            definitions_raw_bytes=0,
            unused_definitions_raw_bytes=0,
            unused_definitions_disk_bytes=0,
            textures_raw_bytes=0,
            textures_compressed_bytes=0,
            unused_textures_raw_bytes=0,
            unused_textures_disk_bytes=0,
            attribute_dictionaries_raw_bytes=0,
            attribute_dictionaries_disk_bytes=0,
            styles_compressed_bytes=0,
            thumbnails_compressed_bytes=0,
            other_compressed_bytes=file_bytes,
            purge_savings_bytes=0,
        )
        damage = DamageReport(
            model_data_over_4gib=False,
            model_data_size_bytes=file_bytes,
            wrong_size_words=tuple(wrong_classic),
            parse_error=msg,
            parse_error_source=parse_src,
        )

    verdict, verdict_text = _compute_verdict(
        damage=damage,
        partial_read=True,
        unread_root_entities=0,
        broken_references=broken_refs,
        purge_savings_bytes=0,
    )

    return ModelHealthReport(
        format=fmt,
        sketchup_version=version_clean,
        partial_read=True,
        unread_root_entities=0,
        unread_root_source=None,
        root=empty_root,
        definitions=(),
        total_definitions=0,
        component_definition_count=0,
        group_definition_count=0,
        image_definition_count=0,
        total_vertices=0,
        total_edges=0,
        total_faces=0,
        root_is_solid=False,
        solid_definition_count=0,
        solid_count=0,
        manifold_definition_count=0,
        manifold_edge_count=0,
        open_edge_count=0,
        stray_edge_count=0,
        non_manifold_edge_count=0,
        zero_length_edge_count=0,
        unused_definition_count=0,
        unreachable_definition_count=0,
        empty_definition_count=0,
        material_count=0,
        image_material_count=0,
        duplicate_material_group_count=0,
        duplicate_material_count=0,
        unused_material_count=0,
        missing_texture_material_count=0,
        tag_count=0,
        unused_tag_count=0,
        solid_definitions=(),
        unused_definitions=(),
        unreachable_definitions=(),
        empty_definitions=(),
        duplicate_materials=(),
        unused_materials=(),
        missing_texture_materials=(),
        unused_tags=(),
        size_breakdown=size_breakdown,
        damage=damage,
        broken_references=broken_refs,
        broken_reference_count=len(broken_refs),
        verdict=verdict,
        verdict_text=verdict_text,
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
        per-definition health facts, size breakdown, container damage checks,
        broken references, and a plain verdict, each paired with its
        :class:`HealthSource`.
    """
    source_path: Optional[pathlib.Path] = None
    model: Optional[SkpModel] = None
    vff_info: Optional[Dict[str, Any]] = None

    if isinstance(source, (str, pathlib.Path)):
        source_path = pathlib.Path(source)
        skp_handle = SkpFile.open(source_path)
    elif isinstance(source, SkpFile):
        source_path = pathlib.Path(source.path)
        skp_handle = source
    elif isinstance(source, SkpModel):
        model = source
        skp_handle = None
        ctx_existing = getattr(model, "_parse_context", None) or {}
        fp = ctx_existing.get("file_path")
        if fp:
            cand = pathlib.Path(fp)
            if cand.is_file():
                source_path = cand
    else:
        raise TypeError(
            f"Expected a .skp path, SkpFile, or SkpModel, got {type(source).__name__}"
        )

    # Pre-check header magic and inspect VFF container before parse() when reading from disk.
    header_fmt: Optional[str] = None
    header_version = "unknown"
    file_bytes_on_disk = 0
    if source_path is not None:
        with open(source_path, "rb") as fh:
            hdr512 = fh.read(512)
        if not hdr512.startswith(b"\xff\xfe\xff\x0e"):
            raise SkpParseError(
                "Not a valid SketchUp file (bad header magic)", stage="header"
            )
        file_bytes_on_disk = os.path.getsize(source_path)
        header_version = _extract_header_version(hdr512)
        header_fmt = "classic" if _is_legacy(hdr512) else "vff"
        if header_fmt == "vff":
            vff_info = _inspect_vff_container(source_path)

    if model is None:
        assert skp_handle is not None
        try:
            model = skp_handle.parse()
        except SkpParseError as exc:
            return _build_unparsed_damage_report(
                fmt=header_fmt or "unknown",
                version_clean=header_version,
                file_bytes=file_bytes_on_disk,
                vff_info=vff_info,
                parse_exc=exc,
            )

    ctx: Dict[str, Any] = getattr(model, "_parse_context", None) or {}
    fmt: str = ctx.get("format", header_fmt or "model")
    layer_id_to_name: Dict[int, str] = ctx.get("layer_id_to_name") or {}
    material_id_to_name: Dict[int, str] = ctx.get("material_id_to_name") or {}
    mat_sources: Dict[int, Any] = ctx.get("material_sources") or {}
    mat_texture_entries: Dict[int, str] = ctx.get("material_texture_entries") or {}
    extra_used_mat_ids: set[int] = set(ctx.get("extra_used_material_ids") or ())
    extra_used_mat_ids_by_owner: Dict[Any, set[int]] = (
        ctx.get("extra_used_material_ids_by_owner") or {}
    )
    extra_used_layer_ids: set[int] = set(ctx.get("extra_used_layer_ids") or ())
    image_owned_mat_ids: set[int] = set(ctx.get("image_owned_material_ids") or ())
    style_catalog: Optional[Dict[str, Any]] = ctx.get("style_catalog")
    vff_def_sizes: Dict[int, Tuple[int, Optional[str]]] = ctx.get("vff_def_sizes") or {}
    vff_root_bytes: int = int(ctx.get("vff_root_bytes") or 0)
    classic_size_stats: Optional[Dict[str, Any]] = ctx.get("classic_size_stats")

    # Invert layer_id_to_name (keeping the lowest numeric ID if aliased).
    name_to_layer_id: Dict[str, int] = {}
    for lid, lname in sorted(layer_id_to_name.items(), key=lambda kv: kv[0]):
        name_to_layer_id.setdefault(lname, lid)

    # 1. Count direct Instance references per definition, track broken def refs,
    #    and compute O(|D| + |I|) BFS reachability from ROOT.
    instance_counts: collections.Counter[int] = collections.Counter()
    broken_def_counts: Dict[Tuple[Any, Optional[int]], Tuple[HealthSource, int]] = {}
    for owner in (model.root, *model.definitions.values()):
        is_root_owner = owner is model.root
        owner_key = "ROOT" if is_root_owner else owner.id
        owner_src = _definition_source(owner, is_root=is_root_owner, fmt=fmt)
        for inst in owner.instances:
            if inst.ref_idx is not None and inst.ref_idx in model.definitions:
                instance_counts[inst.ref_idx] += 1
            else:
                bkey = (owner_key, inst.ref_idx)
                prev = broken_def_counts.get(bkey)
                if prev is None:
                    broken_def_counts[bkey] = (owner_src, 1)
                else:
                    broken_def_counts[bkey] = (prev[0], prev[1] + 1)

    reachable_ids = _reachable_definition_ids(
        (inst.ref_idx for inst in model.root.instances if inst.ref_idx is not None),
        {
            did: [inst.ref_idx for inst in defn.instances if inst.ref_idx is not None]
            for did, defn in model.definitions.items()
        },
    )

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

    # 3. Materials, tags, reachability-aware material usage, and broken material refs.
    image_face_mat_ids: set[int] = set()
    non_image_used_mat_ids: set[int] = set(extra_used_mat_ids)
    used_mat_ids: set[int] = set(extra_used_mat_ids)
    reachable_mat_ids: set[int] = set(extra_used_mat_ids_by_owner.get("ROOT", ()))
    for rid in reachable_ids:
        reachable_mat_ids.update(extra_used_mat_ids_by_owner.get(rid, ()))
    used_tag_names: set[str] = {"Layer0"}

    # Track entity references to material IDs (for broken-ref reporting)
    mat_ref_counts: collections.Counter[int] = collections.Counter()
    mat_ref_first_src: Dict[int, HealthSource] = {}

    def _note_mat_ref(mid: int, owner_src: HealthSource, is_reachable_owner: bool) -> None:
        used_mat_ids.add(mid)
        if is_reachable_owner:
            reachable_mat_ids.add(mid)
        mat_ref_counts[mid] += 1
        mat_ref_first_src.setdefault(mid, owner_src)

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
        is_root_owner = owner is model.root
        owner_is_image = bool(not is_root_owner and owner.is_image)
        owner_reachable = is_root_owner or (owner.id in reachable_ids)
        owner_src = _definition_source(owner, is_root=is_root_owner, fmt=fmt)
        owner_key = "ROOT" if is_root_owner else owner.id
        for extra_mid in extra_used_mat_ids_by_owner.get(owner_key, ()):
            _note_mat_ref(extra_mid, owner_src, owner_reachable)

        for face in owner.faces.values():
            if face.material_id is not None:
                _note_mat_ref(face.material_id, owner_src, owner_reachable)
                if owner_is_image:
                    image_face_mat_ids.add(face.material_id)
                else:
                    non_image_used_mat_ids.add(face.material_id)
            if face.back_material_id is not None:
                _note_mat_ref(face.back_material_id, owner_src, owner_reachable)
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
                _note_mat_ref(inst.material_id, owner_src, owner_reachable)
                non_image_used_mat_ids.add(inst.material_id)
            _mark_layer(inst.layer)
        for txt in owner.texts:
            if txt.material_id is not None:
                _note_mat_ref(txt.material_id, owner_src, owner_reachable)
                non_image_used_mat_ids.add(txt.material_id)
            _mark_layer(txt.layer)
        for dim in owner.dimensions:
            if dim.material_id is not None:
                _note_mat_ref(dim.material_id, owner_src, owner_reachable)
                non_image_used_mat_ids.add(dim.material_id)
            _mark_layer(dim.layer)
        for sp in owner.section_planes:
            _mark_layer(sp.layer)
        for cl in owner.construction_lines:
            _mark_layer(cl.layer)
        for cp in owner.construction_points:
            _mark_layer(cp.layer)

    root_src = root_health.source
    for dim in model.dimensions:
        if dim.material_id is not None:
            _note_mat_ref(dim.material_id, root_src, True)
            non_image_used_mat_ids.add(dim.material_id)
        _mark_layer(dim.layer)

    used_mat_obj_ids: set[int] = {
        id(model.materials_by_id[mid])
        for mid in used_mat_ids
        if mid in model.materials_by_id
    }
    reachable_mat_obj_ids: set[int] = {
        id(model.materials_by_id[mid])
        for mid in reachable_mat_ids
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
        if mat.id is not None and mat.id in reachable_mat_ids:
            reachable_mat_obj_ids.add(id(mat))

    user_materials: List[Tuple[Material, HealthSource]] = []
    all_materials_with_src: List[Tuple[Material, HealthSource, bool]] = []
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
        all_materials_with_src.append((mat, msrc, is_image_owned))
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

    # 4. Unused tags.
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

    # 5. Broken references (definitions, materials, styles).
    broken_refs: List[BrokenReference] = []

    # 5a. Broken definition references
    for (_owner_key, missing_did), (owner_src, cnt) in sorted(
        broken_def_counts.items(),
        key=lambda kv: (kv[1][0].record, -1 if kv[0][1] is None else kv[0][1]),
    ):
        broken_refs.append(
            BrokenReference(
                kind="definition",
                target=f"definition id={missing_did}",
                source=owner_src,
                reference_count=cnt,
                detail="instance references a definition not present in the file",
            )
        )

    # 5b. Broken material references
    handled_missing_mids: set[int] = set()
    if fmt == "vff" and vff_info is not None:
        valid_mat_folders: set[str] = vff_info["valid_material_xml_folders"]
        invalid_mat_folders: set[str] = vff_info["invalid_material_xml_folders"]
        bad_crc_names: set[str] = vff_info["bad_crc_names"]
        for m_id, m_folder in sorted(material_id_to_name.items()):
            if m_id in model.materials_by_id:
                continue
            handled_missing_mids.add(m_id)
            folder_prefix = f"materials/{m_folder}/"
            has_folder_bad_crc = any(n.startswith(folder_prefix) for n in bad_crc_names)
            if m_folder in valid_mat_folders and has_folder_bad_crc:
                # material.xml itself is intact; the failure came from a bad CRC on its texture
                continue
            det = (
                "material.xml is malformed XML"
                if m_folder in invalid_mat_folders
                else "material.xml referenced by model.dat C832 is missing from ZIP"
            )
            broken_refs.append(
                BrokenReference(
                    kind="material",
                    target=f"materials/{m_folder}/material.xml",
                    source=HealthSource(
                        record=f"model.dat > F701 > C832 (id={m_id})",
                        entity_type="material",
                        entity_name=m_folder,
                        entity_id=m_id,
                    ),
                    reference_count=1 + int(mat_ref_counts.get(m_id, 0)),
                    detail=det,
                )
            )

    for mid in sorted(mat_ref_counts):
        if mid in model.materials_by_id or mid in handled_missing_mids:
            continue
        broken_refs.append(
            BrokenReference(
                kind="material",
                target=f"material id={mid}",
                source=mat_ref_first_src[mid],
                reference_count=int(mat_ref_counts[mid]),
                detail="entity references a material id not present in the file",
            )
        )

    # 5c. Broken style references
    version_clean = (model.version or header_version or "unknown").strip("{}")
    used_vff_style_folders: set[str] = set()
    if fmt == "vff":
        style_broken, used_vff_style_folders = _collect_vff_style_broken_refs(
            style_catalog, vff_info
        )
        broken_refs.extend(style_broken)
    elif fmt == "classic":
        major_ver = _parse_major_version(version_clean)
        if major_ver is not None and major_ver >= 6 and len(model.styles) == 0:
            broken_refs.append(
                BrokenReference(
                    kind="style",
                    target="CSkpStyle",
                    source=HealthSource(record="classic style table", entity_type="style"),
                    detail="no style definitions found in SketchUp 6+ classic file",
                )
            )

    # 6. Size breakdown and purge savings estimate.
    def_size_items: List[DefinitionSizeItem] = []
    tex_size_items: List[TextureSizeItem] = []

    if fmt == "vff" and vff_info is not None:
        file_bytes = vff_info["file_bytes"]
        header_bytes = vff_info["header_bytes"]
        md_raw = vff_info["model_data_raw"]
        md_comp = vff_info["model_data_compressed"]
        md_ratio = min(1.0, md_comp / md_raw) if md_raw > 0 else 1.0
        entry_sizes = vff_info["entry_sizes"]
        entry_sizes_u8 = vff_info["entry_sizes_u8"]

        def _zip_entry_pair(name: str) -> Tuple[int, int]:
            if name in entry_sizes:
                return entry_sizes[name]
            if name in entry_sizes_u8:
                return entry_sizes_u8[name]
            return (0, 0)

        reachable_def_thumbs: set[str] = set()
        unreachable_def_thumbs: set[str] = set()
        for dh in def_health_list:
            did = dh.definition_id
            assert did is not None
            tlv_bytes, thumb_path = vff_def_sizes.get(did, (0, None))
            t_comp, t_raw = _zip_entry_pair(thumb_path) if thumb_path else (0, 0)
            if thumb_path and t_comp > 0:
                if dh.reachable_from_root:
                    reachable_def_thumbs.add(thumb_path)
                else:
                    unreachable_def_thumbs.add(thumb_path)
            raw_b = tlv_bytes + t_raw
            disk_b = round(tlv_bytes * md_ratio) + t_comp
            def_size_items.append(
                DefinitionSizeItem(
                    definition_id=did,
                    name=dh.name,
                    kind=dh.kind,
                    source=dh.source,
                    raw_bytes=raw_b,
                    estimated_disk_bytes=disk_b,
                    face_count=dh.face_count,
                    edge_count=dh.edge_count,
                    instance_count=dh.instance_count,
                    reachable_from_root=dh.reachable_from_root,
                    unused=dh.unused,
                )
            )

        # Textures and purgeable material entries (deduplicated by ZIP entry name)
        reachable_tex_entries: set[str] = set()
        for mat, _msrc, is_img in all_materials_with_src:
            is_reach = (id(mat) in reachable_mat_obj_ids) or is_img
            z_entry = mat_texture_entries.get(id(mat))
            if is_reach and z_entry:
                reachable_tex_entries.add(z_entry)
            folder = mat_sources.get(id(mat))
            if is_reach and isinstance(folder, str) and folder:
                fprefix = f"materials/{folder}/"
                for ename in entry_sizes_u8:
                    if ename.startswith(fprefix) and not ename.endswith("material.xml"):
                        reachable_tex_entries.add(ename)

        purgeable_mat_entries: set[str] = set()
        purgeable_tex_entries: set[str] = set()
        for mat, msrc, is_img in all_materials_with_src:
            is_reach = (id(mat) in reachable_mat_obj_ids) or is_img
            z_entry = mat_texture_entries.get(id(mat))
            if mat.texture is not None and mat.texture.data:
                if z_entry:
                    c_b, r_b = _zip_entry_pair(z_entry)
                else:
                    r_b = len(mat.texture.data)
                    c_b = r_b
                tex_size_items.append(
                    TextureSizeItem(
                        material_name=mat.name,
                        filename=mat.texture.filename or (z_entry.rsplit("/", 1)[-1] if z_entry else ""),
                        source=HealthSource(
                            record=z_entry or msrc.record,
                            entity_type="material",
                            entity_name=mat.name,
                            entity_id=mat.id,
                        ),
                        raw_bytes=r_b,
                        compressed_bytes=c_b,
                        used_by_reachable=is_reach,
                    )
                )
            if not is_img and id(mat) not in reachable_mat_obj_ids:
                folder = mat_sources.get(id(mat))
                if isinstance(folder, str) and folder:
                    fprefix = f"materials/{folder}/"
                    for ename in entry_sizes_u8:
                        if ename.startswith(fprefix):
                            if ename.endswith("material.xml"):
                                purgeable_mat_entries.add(ename)
                            elif ename not in reachable_tex_entries:
                                purgeable_tex_entries.add(ename)
                if z_entry and z_entry not in reachable_tex_entries:
                    purgeable_tex_entries.add(z_entry)

        unused_tex_raw = sum(_zip_entry_pair(e)[1] for e in purgeable_tex_entries)
        unused_tex_disk = sum(_zip_entry_pair(e)[0] for e in purgeable_tex_entries)
        purgeable_mat_xml_disk = sum(_zip_entry_pair(e)[0] for e in purgeable_mat_entries)

        # Unused styles in VFF
        unused_styles_disk = 0
        if style_catalog and style_catalog.get("listed"):
            for _eid, sfolder in style_catalog["listed"]:
                if sfolder and sfolder not in used_vff_style_folders:
                    sprefix = f"styles/{sfolder}/"
                    for ename, (ecs, _eus) in entry_sizes_u8.items():
                        if ename.startswith(sprefix):
                            unused_styles_disk += ecs

        # Recompute unused definitions disk bytes avoiding double-counting shared thumbnails
        unreach_tlv_raw = sum(
            vff_def_sizes.get(d.definition_id, (0, None))[0]
            for d in def_size_items
            if not d.reachable_from_root
        )
        exclusive_unreach_thumbs = unreachable_def_thumbs - reachable_def_thumbs
        unreach_thumbs_raw = sum(_zip_entry_pair(t)[1] for t in exclusive_unreach_thumbs)
        unreach_thumbs_disk = sum(_zip_entry_pair(t)[0] for t in exclusive_unreach_thumbs)
        unused_defs_raw = unreach_tlv_raw + unreach_thumbs_raw
        unused_defs_disk = round(unreach_tlv_raw * md_ratio) + unreach_thumbs_disk

        attr_items = tuple(
            AttributeDictionarySizeItem(name=k, entry_count=v[0], key_count=v[1], raw_bytes=v[2])
            for k, v in sorted(
                vff_info["attr_dict_stats"].items(),
                key=lambda kv: (-kv[1][2], kv[0]),
            )
        )
        attr_raw = sum(a.raw_bytes for a in attr_items)
        attr_disk = round(attr_raw * md_ratio)

        purge_savings = (
            unused_defs_disk
            + unused_tex_disk
            + purgeable_mat_xml_disk
            + unused_styles_disk
        )
        # Never report purge savings larger than the file itself
        if file_bytes > 0:
            purge_savings = min(purge_savings, file_bytes)

        size_breakdown = SizeBreakdown(
            file_bytes=file_bytes,
            header_bytes=header_bytes,
            model_data_raw_bytes=md_raw,
            model_data_compressed_bytes=md_comp,
            root_raw_bytes=vff_root_bytes,
            definitions_raw_bytes=sum(d.raw_bytes for d in def_size_items),
            unused_definitions_raw_bytes=unused_defs_raw,
            unused_definitions_disk_bytes=unused_defs_disk,
            textures_raw_bytes=vff_info["textures_raw_zip"],
            textures_compressed_bytes=vff_info["textures_compressed_zip"],
            unused_textures_raw_bytes=unused_tex_raw,
            unused_textures_disk_bytes=unused_tex_disk,
            attribute_dictionaries_raw_bytes=attr_raw,
            attribute_dictionaries_disk_bytes=attr_disk,
            styles_compressed_bytes=vff_info["styles_compressed"],
            thumbnails_compressed_bytes=vff_info["thumbnails_compressed"],
            other_compressed_bytes=vff_info["other_compressed"],
            purge_savings_bytes=purge_savings,
            heaviest_definitions=tuple(
                sorted(
                    def_size_items,
                    key=lambda d: (-d.estimated_disk_bytes, -d.raw_bytes, d.name, d.definition_id),
                )
            ),
            unused_definition_sizes=tuple(
                sorted(
                    (d for d in def_size_items if not d.reachable_from_root),
                    key=lambda d: (-d.estimated_disk_bytes, -d.raw_bytes, d.name, d.definition_id),
                )
            ),
            heaviest_textures=tuple(
                sorted(
                    tex_size_items,
                    key=lambda t: (-t.compressed_bytes, -t.raw_bytes, t.material_name, t.filename),
                )
            ),
            attribute_dictionaries=attr_items,
        )
    elif fmt == "classic" and classic_size_stats is not None:
        file_bytes = int(classic_size_stats.get("file_bytes", file_bytes_on_disk))
        c_def_sizes: Dict[int, int] = classic_size_stats.get("def_byte_sizes") or {}
        c_mat_sizes: Dict[int, int] = classic_size_stats.get("mat_byte_sizes") or {}
        c_attr_stats: Dict[str, Tuple[int, int, int]] = (
            classic_size_stats.get("attr_dict_stats") or {}
        )
        c_styles_bytes = int(classic_size_stats.get("styles_bytes", 0))
        c_total_dib = int(classic_size_stats.get("total_dib_bytes", 0))
        c_root_bytes = int(classic_size_stats.get("root_bytes", 0))

        for dh in def_health_list:
            did = dh.definition_id
            assert did is not None
            bsize = int(c_def_sizes.get(did, 0))
            def_size_items.append(
                DefinitionSizeItem(
                    definition_id=did,
                    name=dh.name,
                    kind=dh.kind,
                    source=dh.source,
                    raw_bytes=bsize,
                    estimated_disk_bytes=bsize,
                    face_count=dh.face_count,
                    edge_count=dh.edge_count,
                    instance_count=dh.instance_count,
                    reachable_from_root=dh.reachable_from_root,
                    unused=dh.unused,
                )
            )

        textures_raw = 0
        unused_tex_raw = 0
        purgeable_mats_bytes = 0
        for mat, msrc, is_img in all_materials_with_src:
            is_reach = (id(mat) in reachable_mat_obj_ids) or is_img
            tex_len = len(mat.texture.data) if (mat.texture is not None and mat.texture.data) else 0
            if tex_len > 0:
                textures_raw += tex_len
                if not is_reach:
                    unused_tex_raw += tex_len
                tex_size_items.append(
                    TextureSizeItem(
                        material_name=mat.name,
                        filename=mat.texture.filename if mat.texture is not None else "",
                        source=msrc,
                        raw_bytes=tex_len,
                        compressed_bytes=tex_len,
                        used_by_reachable=is_reach,
                    )
                )
            if not is_img and id(mat) not in reachable_mat_obj_ids:
                slot = mat_sources.get(id(mat))
                if isinstance(slot, int) and slot in c_mat_sizes:
                    purgeable_mats_bytes += c_mat_sizes[slot]
                else:
                    purgeable_mats_bytes += tex_len

        unused_defs_bytes = sum(
            d.raw_bytes for d in def_size_items if not d.reachable_from_root
        )
        attr_items = tuple(
            AttributeDictionarySizeItem(name=k, entry_count=v[0], key_count=v[1], raw_bytes=v[2])
            for k, v in sorted(c_attr_stats.items(), key=lambda kv: (-kv[1][2], kv[0]))
        )
        attr_raw = sum(a.raw_bytes for a in attr_items)
        thumbs_bytes = max(0, c_total_dib - textures_raw)
        defs_total_raw = sum(d.raw_bytes for d in def_size_items)
        other_bytes = max(0, file_bytes - defs_total_raw - c_root_bytes - textures_raw - c_styles_bytes - thumbs_bytes)
        purge_savings = min(file_bytes, unused_defs_bytes + purgeable_mats_bytes)

        size_breakdown = SizeBreakdown(
            file_bytes=file_bytes,
            header_bytes=0,
            model_data_raw_bytes=file_bytes,
            model_data_compressed_bytes=file_bytes,
            root_raw_bytes=c_root_bytes,
            definitions_raw_bytes=defs_total_raw,
            unused_definitions_raw_bytes=unused_defs_bytes,
            unused_definitions_disk_bytes=unused_defs_bytes,
            textures_raw_bytes=textures_raw,
            textures_compressed_bytes=textures_raw,
            unused_textures_raw_bytes=unused_tex_raw,
            unused_textures_disk_bytes=unused_tex_raw,
            attribute_dictionaries_raw_bytes=attr_raw,
            attribute_dictionaries_disk_bytes=attr_raw,
            styles_compressed_bytes=c_styles_bytes,
            thumbnails_compressed_bytes=thumbs_bytes,
            other_compressed_bytes=other_bytes,
            purge_savings_bytes=purge_savings,
            heaviest_definitions=tuple(
                sorted(
                    def_size_items,
                    key=lambda d: (-d.estimated_disk_bytes, -d.raw_bytes, d.name, d.definition_id),
                )
            ),
            unused_definition_sizes=tuple(
                sorted(
                    (d for d in def_size_items if not d.reachable_from_root),
                    key=lambda d: (-d.estimated_disk_bytes, -d.raw_bytes, d.name, d.definition_id),
                )
            ),
            heaviest_textures=tuple(
                sorted(
                    tex_size_items,
                    key=lambda t: (-t.compressed_bytes, -t.raw_bytes, t.material_name, t.filename),
                )
            ),
            attribute_dictionaries=attr_items,
        )
    else:
        # In-memory SkpModel (no backing file on disk)
        textures_raw = 0
        unused_tex_raw = 0
        for mat, msrc, is_img in all_materials_with_src:
            is_reach = (id(mat) in reachable_mat_obj_ids) or is_img
            tex_len = len(mat.texture.data) if (mat.texture is not None and mat.texture.data) else 0
            if tex_len > 0:
                textures_raw += tex_len
                if not is_reach:
                    unused_tex_raw += tex_len
                tex_size_items.append(
                    TextureSizeItem(
                        material_name=mat.name,
                        filename=mat.texture.filename if mat.texture is not None else "",
                        source=msrc,
                        raw_bytes=tex_len,
                        compressed_bytes=tex_len,
                        used_by_reachable=is_reach,
                    )
                )
        mem_attr_stats = _estimate_in_memory_attr_dicts(model)
        attr_items = tuple(
            AttributeDictionarySizeItem(name=k, entry_count=v[0], key_count=v[1], raw_bytes=v[2])
            for k, v in sorted(mem_attr_stats.items(), key=lambda kv: (-kv[1][2], kv[0]))
        )
        attr_raw = sum(a.raw_bytes for a in attr_items)
        size_breakdown = SizeBreakdown(
            file_bytes=0,
            header_bytes=0,
            model_data_raw_bytes=0,
            model_data_compressed_bytes=0,
            root_raw_bytes=0,
            definitions_raw_bytes=0,
            unused_definitions_raw_bytes=0,
            unused_definitions_disk_bytes=0,
            textures_raw_bytes=textures_raw,
            textures_compressed_bytes=textures_raw,
            unused_textures_raw_bytes=unused_tex_raw,
            unused_textures_disk_bytes=unused_tex_raw,
            attribute_dictionaries_raw_bytes=attr_raw,
            attribute_dictionaries_disk_bytes=attr_raw,
            styles_compressed_bytes=0,
            thumbnails_compressed_bytes=0,
            other_compressed_bytes=0,
            purge_savings_bytes=unused_tex_raw,
            heaviest_textures=tuple(
                sorted(
                    tex_size_items,
                    key=lambda t: (-t.compressed_bytes, -t.raw_bytes, t.material_name, t.filename),
                )
            ),
            attribute_dictionaries=attr_items,
        )

    # 7. Assemble DamageReport.
    if vff_info is not None:
        damage = DamageReport(
            model_data_over_4gib=vff_info["model_data_over_4gib"],
            model_data_size_bytes=vff_info["model_data_raw"],
            wrapped_size_words=tuple(vff_info["wrapped_size_words"]),
            wrong_size_words=tuple(vff_info["wrong_size_words"]),
            integrity_word_checked=vff_info["integrity_checked"],
            integrity_word_valid=vff_info["integrity_valid"],
            stored_integrity_word=vff_info["stored_integrity"],
            expected_integrity_word=vff_info["expected_integrity"],
            integrity_word_source=vff_info["integrity_src"],
            bad_crc_entries=tuple(vff_info["bad_crc_entries"]),
        )
    else:
        damage = DamageReport(
            model_data_over_4gib=False,
            model_data_size_bytes=size_breakdown.file_bytes,
        )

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

    broken_refs_tuple = tuple(broken_refs)
    verdict, verdict_text = _compute_verdict(
        damage=damage,
        partial_read=unread_root > 0,
        unread_root_entities=unread_root,
        broken_references=broken_refs_tuple,
        purge_savings_bytes=size_breakdown.purge_savings_bytes,
    )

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
        size_breakdown=size_breakdown,
        damage=damage,
        broken_references=broken_refs_tuple,
        broken_reference_count=len(broken_refs_tuple),
        verdict=verdict,
        verdict_text=verdict_text,
    )
