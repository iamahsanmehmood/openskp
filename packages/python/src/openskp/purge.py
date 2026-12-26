"""Remove unused definitions, materials, tags, tag folders, styles, and thumbnails from SketchUp 2021+ files (``openskp purge``).

A ``.skp`` file keeps every component and group definition, paint material,
tag, tag folder, and style until someone runs *Purge Unused* in SketchUp, even
after all placements or references were deleted. A file that has had models
imported and deleted many times can accumulate far more unused data than active
model geometry, sometimes pushing ``model.dat`` past 4 GiB so SketchUp cannot
open or save it.

:func:`purge` writes a new copy of a SketchUp 2021+ (VFF) ``.skp`` file without:

- component and group definitions not reachable from the root model (including
  definitions placed only inside other unused definitions);
- unused paint materials and their embedded archive files (keeping any folder
  still referenced by a kept material, such as a shared PBR or colourized
  texture, and keeping the material currently selected in SketchUp via tag
  ``30D6`` — or omitting ``30D6`` if its material is not kept);
- unused tags (including tags used only inside removed definitions, tags that
  are only hidden in a scene, and an unused active tag — resetting the active
  tag to ``Layer0`` and stripping removed tag IDs from scene hidden-tag lists)
  along with their ``materials/Layer_*`` archive files, while never removing
  ``Layer0``;
- empty tag folders (including folders that become empty once their unused
  tags or empty subfolders are removed, stripping removed folder IDs from scene
  hidden-folder lists);
- unused styles and their ``styles/<folder>/...`` archive files (keeping the
  active style, its working copy, and every style referenced by a scene);
- definition thumbnails referenced only by removed definitions.

Every kept record and archive entry is copied byte for byte without rebuilding
the model. ``model.dat`` is streamed sequentially one definition at a time, so
files larger than 4 GiB (or larger than available RAM) can be purged in bounded
memory. The input file is never modified.

:func:`purge_check` is a quicker first look: it only finds the unused
definitions, to decide whether purging a file is worth it.
"""

from __future__ import annotations

import os
import pathlib
import re
import struct
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import unquote

from ._core import (
    _entity_id_from_tlv_span,
    _extract_raw_material_xml_name,
    _zip_entry_utf8,
)
from ._vff_writer.archive import (
    ZIP_CENTRAL,
    ZIP_END,
    ZIP_LOCAL,
    _CENTRAL,
    _CENTRAL_VERSION_NEEDED,
    _DOS_DATE,
    _END,
    _LOCAL,
    _VERSION_NEEDED,
    _ZIP64_EXTRA,
    _header_word_offset,
)
from .errors import SkpParseError
from .health import (
    _format_bytes,
    _reachable_definition_ids,
    _vff_integrity_word_from_crcs,
)

__all__ = ["PurgeCheck", "PurgeResult", "purge", "purge_check"]

_F401 = 0x01F4          # model.dat's single top-level record
_F701 = 0x01F7          # materials section
_F801 = 0x01F8          # layers (tags & tag folders) section
_F901 = 0x01F9          # definitions section
_0602 = 0x0206          # styles section
_0702 = 0x0207          # scenes (pages) section
_7017 = 0x1770          # definitions wrapper
_7117 = 0x1771          # list of definitions
_7C15 = 0x157C          # one component, group, or image definition
_SIZE_HIGH = 0x0063     # upper 32 bits of the enclosing container's size
_05DC, _05DE = 0x05DC, 0x05DE
_D430, _D530, _D630, _C832 = 0x30D4, 0x30D5, 0x30D6, 0x32C8
_CA32, _CC32 = 0x32CA, 0x32CC
_3A98, _3A99, _3A9A, _3A9B = 0x3A98, 0x3A99, 0x3A9A, 0x3A9B
_3C8C, _3C8D, _3C8F = 0x3C8C, 0x3C8D, 0x3C8F
_3E80, _3E81, _3E82, _3E83, _3E84, _3E85 = 0x3E80, 0x3E81, 0x3E82, 0x3E83, 0x3E84, 0x3E85
_KNOWN_FOLDER_TAGS = frozenset((_05DC, _3E81, _3E82, _3E83, _3E84, _3E85))
_6978, _6979, _697A, _697B = 0x6978, 0x6979, 0x697A, 0x697B
_6B6C, _6B6F = 0x6B6C, 0x6B6F
_6D60, _6D61, _7148 = 0x6D60, 0x6D61, 0x7148
_714B, _714C, _7150, _7159 = 0x714B, 0x714C, 0x7150, 0x7159

_WRAP = 1 << 32
_CHUNK = 1 << 24  # 16 MiB streaming read buffer
_EMPTY_FROZENSET: FrozenSet[int] = frozenset()
_ZIP64_SENTINEL = 0xFFFFFFFF
_ZIP64_COUNT_SENTINEL = 0xFFFF
_ZIP64_LIMIT = _ZIP64_SENTINEL
_ZIP64_COUNT_LIMIT = _ZIP64_COUNT_SENTINEL
_ZIP64_EXTRA_TAG = 0x0001
_ZIP64_EOCD = b"PK\x06\x06"
_ZIP64_LOCATOR = b"PK\x06\x07"
_ZIP64_EOCD_STRUCT = struct.Struct("<IQHHIIQQQQ")
_ZIP64_LOCATOR_STRUCT = struct.Struct("<IIQI")

# Conservative reference patterns: tag + 1..8 byte little-endian entity id.
# 6719 = placed definition ref (instance/group/image);
# D107 = front/entity material ref; AF0D = face back-material ref;
# D207 = entity/container layer (tag) ref.
# Byte-scanning can only over-approximate references (never miss a real one),
# which obeys the "when unsure, keep" rule.
_DEF_REF = re.compile(rb"\x67\x19([\x01-\x08])\x00\x00\x00", re.DOTALL)
_MAT_REF = re.compile(rb"(?:\xd1\x07|\xaf\x0d)([\x01-\x08])\x00\x00\x00", re.DOTALL)
_LAYER_REF = re.compile(rb"\xd2\x07([\x01-\x08])\x00\x00\x00", re.DOTALL)
_ENTITY_ID_REF = re.compile(rb"\xde\x05([\x01-\x08])\x00\x00\x00", re.DOTALL)
_PATH_REF = re.compile(rb"\x2a\x23(....)", re.DOTALL)
_CC32_REF = re.compile(rb"\xcc\x32(....)", re.DOTALL)
_XML_MATERIAL_PATH = re.compile(rb"materials/([^/\"<>]+)/")
_XML_STYLE_PATH = re.compile(rb"styles/([^/\"<>]+)/")

# zlib's default compression level (6): SketchUp writes with level 1 (fast),
# which expands rewritten model.dat; level 6 produces smaller files in a few
# extra seconds without level 9's CPU cost.
_COMPRESSION_LEVEL = 6


@dataclass
class PurgeResult:
    """Summary of what :func:`purge` found and removed."""

    input_path: str
    output_path: Optional[str]
    #: False for a dry run, or when no output path was given.
    written: bool
    input_bytes: int
    output_bytes: Optional[int]
    model_data_bytes_before: int
    model_data_bytes_after: int
    definitions_before: int
    definitions_removed: int
    definition_bytes_removed: int
    materials_before: int
    materials_removed: int
    archive_entries_removed: int
    notes: List[str] = field(default_factory=list)
    tags_before: int = 0
    tags_removed: int = 0
    tag_folders_before: int = 0
    tag_folders_removed: int = 0
    styles_before: int = 0
    styles_removed: int = 0

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def format_text(self) -> str:
        def fmt(n: Optional[int]) -> str:
            return "-" if n is None else _format_bytes(n)

        lines = [
            f"Input:        {self.input_path} ({fmt(self.input_bytes)})",
            f"Model data:   {fmt(self.model_data_bytes_before)} -> {fmt(self.model_data_bytes_after)}",
            f"Definitions:  {self.definitions_before:,} -> "
            f"{self.definitions_before - self.definitions_removed:,} "
            f"({self.definitions_removed:,} unused, {fmt(self.definition_bytes_removed)})",
            f"Materials:    {self.materials_before:,} -> "
            f"{self.materials_before - self.materials_removed:,} ({self.materials_removed:,} unused)",
            f"Tags:         {self.tags_before:,} -> "
            f"{self.tags_before - self.tags_removed:,} ({self.tags_removed:,} unused)",
            f"Tag folders:  {self.tag_folders_before:,} -> "
            f"{self.tag_folders_before - self.tag_folders_removed:,} "
            f"({self.tag_folders_removed:,} empty)",
            f"Styles:       {self.styles_before:,} -> "
            f"{self.styles_before - self.styles_removed:,} ({self.styles_removed:,} unused)",
            f"Other files:  {self.archive_entries_removed:,} removed",
        ]
        if self.written:
            lines.append(f"Output:       {self.output_path} ({fmt(self.output_bytes)})")
        else:
            lines.append("Output:       not written (dry run)")
        lines.extend(f"Note:         {n}" for n in self.notes)
        return "\n".join(lines)


@dataclass
class PurgeCheck:
    """What :func:`purge_check` found: how much of the model data is unused definitions."""

    input_path: str
    model_data_bytes: int
    definitions: int
    unused_definitions: int
    unused_definition_bytes: int

    @property
    def unused_share(self) -> float:
        """Share of ``model.dat`` taken by unused definitions, from 0.0 to 1.0."""
        return self.unused_definition_bytes / self.model_data_bytes

    def worth_purging(self, min_share: float) -> bool:
        """Return ``True`` when :attr:`unused_share` is above *min_share* (0.3 means 30%)."""
        return self.unused_share > min_share

    def to_dict(self) -> Dict[str, object]:
        return {**asdict(self), "unused_share": self.unused_share}


def _bad(message: str) -> SkpParseError:
    return SkpParseError(f"cannot purge: {message}", stage="purge")


def _refs(pattern: "re.Pattern[bytes]", buf: bytes) -> Set[int]:
    found: Set[int] = set()
    buf_len = len(buf)
    for match in pattern.finditer(buf):
        n = match.group(1)[0]
        end = match.end()
        if end + n <= buf_len:
            found.add(int.from_bytes(buf[end : end + n], "little"))
    return found


def _thumbnail_refs(buf: bytes) -> Set[str]:
    found: Set[str] = set()
    buf_len = len(buf)
    for match in _PATH_REF.finditer(buf):
        (n,) = struct.unpack("<I", match.group(1))
        end = match.end()
        if 0 < n <= 1024 and end + n <= buf_len:
            raw = buf[end : end + n]
            if raw.startswith(b"./thumbnails/"):
                raw = raw[2:]
            if raw.startswith(b"thumbnails/"):
                found.add(raw.decode("utf-8", errors="replace"))
    return found


def _cc32_strings(buf: bytes) -> Set[str]:
    """Collect UTF-8 folder names from ``CC32`` records."""
    found: Set[str] = set()
    buf_len = len(buf)
    for match in _CC32_REF.finditer(buf):
        (n,) = struct.unpack("<I", match.group(1))
        end = match.end()
        if 0 < n <= 512 and end + n <= buf_len:
            found.add(buf[end : end + n].decode("utf-8", errors="replace"))
    return found


def _children(buf: bytes) -> Optional[List[Tuple[int, bytes]]]:
    """Return the TLV child records in *buf*, or ``None`` if framing does not fill *buf* exactly."""
    out: List[Tuple[int, bytes]] = []
    pos = 0
    buf_len = len(buf)
    while pos < buf_len:
        if pos + 6 > buf_len:
            return None
        tag, size = struct.unpack_from("<HI", buf, pos)
        if pos + 6 + size > buf_len:
            return None
        out.append((tag, buf[pos + 6 : pos + 6 + size]))
        pos += 6 + size
    return out


def _pack(tag: int, payload: bytes) -> bytes:
    if len(payload) >= _WRAP:
        raise _bad(f"record {tag:04x} exceeds the 32-bit TLV size limit")
    return struct.pack("<HI", tag, len(payload)) + payload


def _size_fields(size: int) -> Tuple[int, bytes]:
    """Split a 64-bit container payload size into ``(low_u32, 0063_record)``."""
    return size & 0xFFFFFFFF, struct.pack("<HII", _SIZE_HIGH, 4, size >> 32)


def _pack_container_head(tag: int, size: int, with_size_word: bool) -> bytes:
    """Pack a container header, with an optional 10-byte ``0063`` high-size record."""
    if not with_size_word:
        return struct.pack("<HI", tag, size)
    low, word = _size_fields(size)
    return struct.pack("<HI", tag, low) + word


def _entity_id_and_raw(fields: Sequence[Tuple[int, bytes]]) -> Tuple[Optional[int], Optional[bytes]]:
    """Extract ``(int_id, raw_05DE_bytes)`` from direct ``05DC > 05DE`` fields."""
    for tag, body in fields:
        if tag == _05DC:
            sub = _children(body)
            if sub is not None:
                for stag, sbody in sub:
                    if stag == _05DE and 0 < len(sbody) <= 8:
                        return int.from_bytes(sbody, "little"), sbody
            elif 0 < len(body) <= 8:
                return int.from_bytes(body, "little"), body
        elif tag == _05DE and 0 < len(body) <= 8:
            return int.from_bytes(body, "little"), body
    return None, None


def _filter_id_runs(
    raw: bytes,
    *,
    keep_ids: Optional[Set[int]] = None,
    drop_ids: Optional[Set[int]] = None,
) -> Optional[Tuple[bytes, int]]:
    """Filter ``(u8 len, len-byte LE var-int)`` ID runs (used by ``3E84``, ``7150``, ``7159``).

    Returns ``(filtered_bytes, kept_count)``, or ``None`` if *raw* is malformed.
    """
    out = bytearray()
    kept = 0
    pos = 0
    n_raw = len(raw)
    while pos < n_raw:
        ln = raw[pos]
        if ln == 0 or ln > 8 or pos + 1 + ln > n_raw:
            return None
        val = int.from_bytes(raw[pos + 1 : pos + 1 + ln], "little")
        keep = (val in keep_ids) if keep_ids is not None else (drop_ids is None or val not in drop_ids)
        if keep:
            out += raw[pos : pos + 1 + ln]
            kept += 1
        pos += 1 + ln
    return bytes(out), kept


class _Stream:
    """Sequential reader over decompressed ``model.dat`` bytes."""

    def __init__(self, fp, total: int) -> None:
        self._fp = fp
        self.total = total
        self.pos = 0
        self._buf = b""

    def _unread(self, data: bytes) -> None:
        self._buf = data + self._buf
        self.pos -= len(data)

    def read(self, n: int) -> bytes:
        if n > self.total - self.pos:
            raise _bad(f"a record at offset {self.pos} declares more bytes than the file holds")
        parts: List[bytes] = []
        left = n
        if self._buf:
            take = min(left, len(self._buf))
            parts.append(self._buf[:take])
            self._buf = self._buf[take:]
            left -= take
        while left:
            block = self._fp.read(min(left, _CHUNK))
            if not block:
                raise _bad(f"model data ends early at offset {self.pos + n - left}")
            parts.append(block)
            left -= len(block)
        self.pos += n
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def skip(self, n: int) -> None:
        if n > self.total - self.pos:
            raise _bad(f"a record at offset {self.pos} declares more bytes than the file holds")
        left = n
        if self._buf:
            take = min(left, len(self._buf))
            self._buf = self._buf[take:]
            left -= take
            self.pos += take
        while left:
            block = self._fp.read(min(left, _CHUNK))
            if not block:
                raise _bad(f"model data ends early at offset {self.pos}")
            left -= len(block)
            self.pos += len(block)

    def iter_read(self, n: int) -> Iterable[bytes]:
        if n > self.total - self.pos:
            raise _bad(f"a record at offset {self.pos} declares more bytes than the file holds")
        left = n
        if self._buf:
            take = min(left, len(self._buf))
            piece = self._buf[:take]
            self._buf = self._buf[take:]
            left -= take
            self.pos += take
            yield piece
        while left:
            block = self._fp.read(min(left, _CHUNK))
            if not block:
                raise _bad(f"model data ends early at offset {self.pos + n - left}")
            self.pos += len(block)
            left -= len(block)
            yield block

    def header(self) -> Tuple[int, int]:
        return struct.unpack("<HI", self.read(6))

    def _optional_size_high(self, start: int, low: int) -> Tuple[int, bool]:
        """Consume an optional ``0063`` high-word record; return ``(end, has_size_word)``."""
        if self.total - self.pos >= 10:
            peek = self.read(6)
            htag, hsize = struct.unpack("<HI", peek)
            if htag == _SIZE_HIGH and hsize == 4:
                (high,) = struct.unpack("<I", self.read(4))
                return start + 6 + ((high << 32) | low), True
            self._unread(peek)
        return start + 6 + low, False

    def container(self, expected: int) -> Tuple[int, bool]:
        """Read a container header and optional ``0063`` record; return ``(end, has_size_word)``."""
        start = self.pos
        tag, low = self.header()
        if tag != expected:
            raise _bad(f"expected record {expected:04x} at offset {start}, found {tag:04x}")
        return self._optional_size_high(start, low)


@dataclass(slots=True)
class _Definition:
    size: int
    children: Tuple[int, ...]
    materials: FrozenSet[int]
    layers: FrozenSet[int]
    thumbnails: Tuple[str, ...]


@dataclass
class _Survey:
    total: int
    f4_has_size_word: bool
    f9_has_size_word: bool
    w70_has_size_word: bool
    l71_has_size_word: bool
    before: List[Tuple[int, bytes]]
    after: List[Tuple[int, bytes]]
    has_definitions: bool
    definitions_start: int
    definitions_end: int
    order: List[Optional[int]]
    definitions: Dict[int, _Definition]
    root_definitions: Set[int]
    root_materials: Set[int]
    root_layers: Set[int]
    root_thumbnails: Set[str]
    external_material_folders: Set[str]


def _survey(zf: zipfile.ZipFile, *, definitions_only: bool = False) -> _Survey:
    """Read ``model.dat`` once and collect its definitions and what refers to what.

    With *definitions_only*, only the references between definitions are
    collected: the material, tag and thumbnail fields and the ``before`` and
    ``after`` records stay empty.
    """
    info = zf.getinfo("model.dat")
    with zf.open("model.dat") as fp:
        stream = _Stream(fp, info.file_size)
        end, f4_has_63 = stream.container(_F401)
        if end != info.file_size:
            raise _bad(
                f"the model data is {info.file_size} bytes but its top record says {end}; "
                "the file is damaged"
            )
        survey = _Survey(
            total=info.file_size,
            f4_has_size_word=f4_has_63,
            f9_has_size_word=False,
            w70_has_size_word=False,
            l71_has_size_word=False,
            before=[],
            after=[],
            has_definitions=False,
            definitions_start=0,
            definitions_end=0,
            order=[],
            definitions={},
            root_definitions=set(),
            root_materials=set(),
            root_layers=set(),
            root_thumbnails=set(),
            external_material_folders=set(),
        )
        target = survey.before
        while stream.pos < end:
            start = stream.pos
            tag, low = stream.header()
            if tag != _F901:
                payload = stream.read(low)
                if not definitions_only:
                    target.append((tag, payload))
                if tag not in (_F701, _F801, _0602):
                    survey.root_definitions |= _refs(_DEF_REF, payload)
                    if definitions_only:
                        continue
                    survey.root_materials |= _refs(_MAT_REF, payload)
                    survey.root_thumbnails |= _thumbnail_refs(payload)
                    survey.external_material_folders |= _cc32_strings(payload)
                    if tag != _0702:
                        survey.root_layers |= _refs(_LAYER_REF, payload)
                continue
            if survey.has_definitions:
                raise _bad("the file has two definition sections")
            survey.has_definitions = True
            section_end, survey.f9_has_size_word = stream._optional_size_high(start, low)
            wrapper_end, survey.w70_has_size_word = stream.container(_7017)
            list_end, survey.l71_has_size_word = stream.container(_7117)
            if not (list_end == wrapper_end == section_end):
                raise _bad("the definitions section holds more than the list of definitions")
            survey.definitions_start = stream.pos
            survey.definitions_end = list_end
            while stream.pos < list_end:
                head = stream.read(6)
                dtag, dsize = struct.unpack("<HI", head)
                if dtag != _7C15:
                    raise _bad(f"unexpected record {dtag:04x} in the list of definitions")
                record = head + stream.read(dsize)
                ident = _entity_id_from_tlv_span(record, 0, len(record))
                if ident is not None and ident in survey.definitions:
                    raise _bad(f"two definitions share the id {ident}")
                survey.order.append(ident)
                if ident is None:
                    # Cannot be referenced, but is never removed either: its own
                    # references count as part of the root model.
                    survey.root_definitions |= _refs(_DEF_REF, record)
                    if definitions_only:
                        continue
                    survey.root_materials |= _refs(_MAT_REF, record)
                    survey.root_layers |= _refs(_LAYER_REF, record)
                    survey.root_thumbnails |= _thumbnail_refs(record)
                    survey.external_material_folders |= _cc32_strings(record)
                    continue
                children = tuple(_refs(_DEF_REF, record) - {ident})
                if definitions_only:
                    survey.definitions[ident] = _Definition(
                        size=len(record),
                        children=children,
                        materials=_EMPTY_FROZENSET,
                        layers=_EMPTY_FROZENSET,
                        thumbnails=(),
                    )
                    continue
                d_mats = _refs(_MAT_REF, record)
                d_layers = _refs(_LAYER_REF, record)
                survey.definitions[ident] = _Definition(
                    size=len(record),
                    children=children,
                    materials=frozenset(d_mats) if d_mats else _EMPTY_FROZENSET,
                    layers=frozenset(d_layers) if d_layers else _EMPTY_FROZENSET,
                    thumbnails=tuple(_thumbnail_refs(record)),
                )
            target = survey.after
        return survey


def _unused_definitions(survey: _Survey) -> Set[int]:
    """Return the ids of the definitions not reachable from the root model."""
    return set(survey.definitions) - _reachable_definition_ids(
        survey.root_definitions,
        {ident: defn.children for ident, defn in survey.definitions.items()},
    )


def _material_id(record: bytes) -> Optional[int]:
    return _entity_id_from_tlv_span(_pack(_C832, record), 0, len(record) + 6)


def _filter_materials(
    payload: bytes,
    used: Set[int],
    *,
    keep_selected: bool = True,
) -> Optional[Tuple[bytes, int, List[str], List[str]]]:
    """Drop unused paint materials from the ``F701`` materials record.

    Keeps any material referenced by *used*, any non-paint material (``CA32 != 0``,
    such as tag colours or image-owned materials), and by default the currently
    selected material referenced by tag ``30D6``. Whenever a ``30D6`` tag
    references a material ID that is not among the kept materials, the ``30D6``
    tag is omitted because SketchUp's C API refuses files with a dangling
    selected-material reference.

    Returns ``(new_payload, total_materials, removed_folders, kept_folders)``,
    or ``None`` when the record layout is unrecognized (leaving it untouched).
    """
    top = _children(payload)
    if top is None or len(top) != 1 or top[0][0] != _D430:
        return None
    manager = _children(top[0][1])
    if manager is None:
        return None

    selected_ids: Set[int] = set()
    for tag, body in manager:
        if tag == _D630 and 0 < len(body) <= 8:
            selected_ids.add(int.from_bytes(body, "little"))

    total = 0
    removed: List[str] = []
    kept: List[str] = []
    kept_ids: Set[int] = set()
    filtered_lists: Dict[int, bytes] = {}

    for idx, (tag, body) in enumerate(manager):
        if tag != _D530:
            continue
        materials = _children(body)
        if materials is None:
            return None
        out = bytearray()
        for mtag, record in materials:
            if mtag != _C832:
                out += _pack(mtag, record)
                continue
            total += 1
            fields = _children(record)
            ident = _material_id(record)
            if fields is None or ident is None:
                out += _pack(mtag, record)
                if ident is not None:
                    kept_ids.add(ident)
                continue
            folder = next(
                (b.decode("utf-8", errors="replace") for t, b in fields if t == _CC32),
                "",
            )
            owner = next((b for t, b in fields if t == _CA32), b"\x01")
            # An owner byte other than 0 marks a non-paint material (tag colour
            # or image backing material): keep unconditionally.
            keep_this = (
                ident in used
                or (keep_selected and ident in selected_ids)
                or owner != b"\x00"
            )
            if keep_this:
                out += _pack(mtag, record)
                kept_ids.add(ident)
                if folder:
                    kept.append(folder)
            else:
                removed.append(folder)
        filtered_lists[idx] = bytes(out)

    rebuilt = bytearray()
    for idx, (tag, body) in enumerate(manager):
        if tag == _D530:
            rebuilt += _pack(_D530, filtered_lists[idx])
        elif tag == _D630 and 0 < len(body) <= 8:
            sel_id = int.from_bytes(body, "little")
            if sel_id in kept_ids:
                rebuilt += _pack(_D630, body)
        else:
            rebuilt += _pack(tag, body)
    return _pack(_D430, bytes(rebuilt)), total, removed, kept


def _filter_folder_node(
    body: bytes,
    kept_layer_ids: Set[int],
    *,
    is_root: bool,
    counts: List[int],
    removed_folder_ids: Set[int],
) -> Optional[Tuple[Optional[bytes], bool]]:
    """Recursively filter a ``3E80`` layer-folder record.

    Strips removed layer IDs from ``3E84`` and prunes empty non-root ``3E80``
    folders (matching SketchUp's ``Purge Unused`` / ``purge_unused_folders``).
    Returns ``(rebuilt_body_or_None_if_pruned, has_content)``, or ``None`` if
    framing is unrecognized.
    """
    fields = _children(body)
    if fields is None:
        return None
    if not is_root:
        counts[0] += 1  # folders_before

    folder_id, _ = _entity_id_and_raw(fields)
    has_unknown_content = False
    kept_child_folders = 0
    kept_direct_layers = 0
    rebuilt = bytearray()

    for tag, val in fields:
        if tag == _3E83:
            sub_folders = _children(val)
            if sub_folders is None:
                return None
            out_sub = bytearray()
            for stag, sbody in sub_folders:
                if stag != _3E80:
                    out_sub += _pack(stag, sbody)
                    has_unknown_content = True
                    continue
                child_res = _filter_folder_node(
                    sbody,
                    kept_layer_ids,
                    is_root=False,
                    counts=counts,
                    removed_folder_ids=removed_folder_ids,
                )
                if child_res is None:
                    return None
                new_child, _ = child_res
                if new_child is not None:
                    out_sub += _pack(_3E80, new_child)
                    kept_child_folders += 1
            rebuilt += _pack(_3E83, bytes(out_sub))
        elif tag == _3E84:
            filtered_runs = _filter_id_runs(val, keep_ids=kept_layer_ids)
            if filtered_runs is None:
                return None
            new_runs, n_layers = filtered_runs
            kept_direct_layers += n_layers
            rebuilt += _pack(_3E84, new_runs)
        else:
            if tag not in _KNOWN_FOLDER_TAGS and val:
                has_unknown_content = True
            rebuilt += _pack(tag, val)

    has_content = kept_child_folders > 0 or kept_direct_layers > 0 or has_unknown_content
    if not is_root and not has_content:
        counts[1] += 1  # folders_removed
        if folder_id is not None:
            removed_folder_ids.add(folder_id)
        return None, False
    return bytes(rebuilt), has_content


def _filter_layers(
    payload: bytes,
    used_layers: Set[int],
) -> Optional[Tuple[bytes, int, int, int, int, Set[int], Set[int], List[str], List[str]]]:
    """Drop unused tags and empty tag folders from the ``F801`` layer manager.

    Always keeps ``Layer0`` (Untagged), resets active tag ``3A9A`` to
    ``Layer0`` when the active tag is removed, strips removed tag IDs from
    folder ``3E84`` lists, and recursively drops empty non-root ``3E80``
    folders.

    Returns ``(new_payload, tags_before, tags_removed, folders_before,
    folders_removed, removed_layer_ids, removed_folder_ids,
    removed_layer_mat_folders, kept_layer_mat_folders)``, or ``None`` if the
    layout is unrecognized.
    """
    top = _children(payload)
    if top is None or len(top) != 1 or top[0][0] != _3A98:
        return None
    manager = _children(top[0][1])
    if manager is None:
        return None

    tags_before = 0
    tags_removed = 0
    kept_layer_ids: Set[int] = set()
    removed_layer_ids: Set[int] = set()
    kept_mat_folders: List[str] = []
    removed_mat_folders: List[str] = []
    layer0_id: Optional[int] = None
    layer0_raw: Optional[bytes] = None
    first_id: Optional[int] = None
    first_raw: Optional[bytes] = None

    # Pass 1: locate Layer0 before filtering 3A99.
    parsed_lists: Dict[int, List[Tuple[int, bytes]]] = {}
    for idx, (tag, body) in enumerate(manager):
        if tag != _3A99:
            continue
        layers = _children(body)
        if layers is None:
            return None
        parsed_lists[idx] = layers
        for ltag, rec in layers:
            if ltag != _3C8C:
                continue
            fields = _children(rec)
            if fields is None:
                continue
            ident, raw_id = _entity_id_and_raw(fields)
            name = next(
                (b.decode("utf-8", errors="replace") for t, b in fields if t == _3C8D),
                "",
            )
            if first_id is None and ident is not None and raw_id is not None:
                first_id, first_raw = ident, raw_id
            if name == "Layer0" and ident is not None and raw_id is not None:
                layer0_id, layer0_raw = ident, raw_id

    if layer0_id is None:
        layer0_id, layer0_raw = first_id, first_raw
    if layer0_id is None or layer0_raw is None:
        return None

    # Pass 2: filter 3C8C records in 3A99.
    filtered_lists: Dict[int, bytes] = {}
    for idx, layers in parsed_lists.items():
        out = bytearray()
        for ltag, rec in layers:
            if ltag != _3C8C:
                out += _pack(ltag, rec)
                continue
            tags_before += 1
            fields = _children(rec)
            if fields is None:
                out += _pack(ltag, rec)
                kept_mat_folders.extend(_cc32_strings(rec))
                continue
            ident, _ = _entity_id_and_raw(fields)
            name = next(
                (b.decode("utf-8", errors="replace") for t, b in fields if t == _3C8D),
                "",
            )
            mat_folders = sorted(
                f for t, b in fields if t == _3C8F for f in _cc32_strings(b)
            )
            keep_this = (
                ident is None
                or name == "Layer0"
                or ident == layer0_id
                or ident in used_layers
            )
            if keep_this:
                out += _pack(ltag, rec)
                if ident is not None:
                    kept_layer_ids.add(ident)
                kept_mat_folders.extend(mat_folders)
            else:
                tags_removed += 1
                removed_layer_ids.add(ident)
                removed_mat_folders.extend(mat_folders)
        filtered_lists[idx] = bytes(out)

    if not kept_layer_ids:
        return None

    # Pass 3: rebuild 3A98 (resetting 3A9A to Layer0 if removed, pruning 3A9B folders).
    folder_counts = [0, 0]  # [before, removed]
    removed_folder_ids: Set[int] = set()
    rebuilt = bytearray()
    for idx, (tag, body) in enumerate(manager):
        if tag == _3A99:
            rebuilt += _pack(_3A99, filtered_lists[idx])
        elif tag == _3A9A:
            if 0 < len(body) <= 8:
                active_id = int.from_bytes(body, "little")
                if active_id not in kept_layer_ids:
                    rebuilt += _pack(_3A9A, layer0_raw)
                else:
                    rebuilt += _pack(_3A9A, body)
            else:
                rebuilt += _pack(_3A9A, body)
        elif tag == _3A9B:
            roots = _children(body)
            if roots is None:
                return None
            out_roots = bytearray()
            for rtag, rbody in roots:
                if rtag != _3E80:
                    out_roots += _pack(rtag, rbody)
                    continue
                res_root = _filter_folder_node(
                    rbody,
                    kept_layer_ids,
                    is_root=True,
                    counts=folder_counts,
                    removed_folder_ids=removed_folder_ids,
                )
                if res_root is None:
                    return None
                new_root, _ = res_root
                assert new_root is not None
                out_roots += _pack(_3E80, new_root)
            rebuilt += _pack(_3A9B, bytes(out_roots))
        else:
            rebuilt += _pack(tag, body)

    return (
        _pack(_3A98, bytes(rebuilt)),
        tags_before,
        tags_removed,
        folder_counts[0],
        folder_counts[1],
        removed_layer_ids,
        removed_folder_ids,
        removed_mat_folders,
        kept_mat_folders,
    )


def _collect_scene_style_ids(records: Sequence[Tuple[int, bytes]]) -> Set[int]:
    """Collect every style ID referenced by ``714C`` inside ``0702`` scenes."""
    used: Set[int] = set()
    for tag, payload in records:
        if tag != _0702:
            continue
        for t60, p60 in _children(payload) or ():
            if t60 != _6D60:
                continue
            for t61, p61 in _children(p60) or ():
                if t61 != _6D61:
                    continue
                for t48, p48 in _children(p61) or ():
                    if t48 != _7148:
                        continue
                    for k, v in _children(p48) or ():
                        if k == _714C and 0 < len(v) <= 8:
                            used.add(int.from_bytes(v, "little"))
    return used


def _collect_scene_hidden_entity_ids(records: Sequence[Tuple[int, bytes]]) -> Set[int]:
    """Collect every entity ID referenced by ``714B`` (hidden entities) inside ``0702`` scenes."""
    ids: Set[int] = set()
    for tag, payload in records:
        if tag != _0702:
            continue
        for t60, p60 in _children(payload) or ():
            if t60 != _6D60:
                continue
            for t61, p61 in _children(p60) or ():
                if t61 != _6D61:
                    continue
                for t48, p48 in _children(p61) or ():
                    if t48 != _7148:
                        continue
                    for k, v in _children(p48) or ():
                        if k != _714B or not v:
                            continue
                        pos = 0
                        n_v = len(v)
                        while pos < n_v:
                            ln = v[pos]
                            if ln == 0 or ln > 8 or pos + 1 + ln > n_v:
                                break
                            ids.add(int.from_bytes(v[pos + 1 : pos + 1 + ln], "little"))
                            pos += 1 + ln
    return ids


def _removed_definition_entity_ids(
    zf: zipfile.ZipFile,
    survey: _Survey,
    used: Set[int],
    candidates: Set[int],
) -> Set[int]:
    """Return the subset of *candidates* that appear as ``05DE`` entity IDs inside removed ``7C15`` definitions."""
    if not candidates or not survey.has_definitions:
        return set()
    found: Set[int] = set()
    with zf.open("model.dat") as fp:
        stream = _Stream(fp, survey.total)
        stream.skip(survey.definitions_start)
        for ident in survey.order:
            head6 = stream.read(6)
            (dsize,) = struct.unpack_from("<I", head6, 2)
            if ident is None or ident in used:
                stream.skip(dsize)
                continue
            rec = head6 + stream.read(dsize)
            for eid in _refs(_ENTITY_ID_REF, rec):
                if eid in candidates:
                    found.add(eid)
            if len(found) == len(candidates):
                break
    return found


def _filter_pages(
    payload: bytes,
    removed_layer_ids: Set[int],
    removed_folder_ids: Set[int],
    removed_entity_ids: Optional[Set[int]] = None,
) -> Optional[bytes]:
    """Strip removed entity/tag/folder IDs from ``714B``/``7150``/``7159`` in ``0702`` scenes."""
    ent_ids = removed_entity_ids or set()
    if not removed_layer_ids and not removed_folder_ids and not ent_ids:
        return payload
    top = _children(payload)
    if top is None:
        return None
    out_top = bytearray()
    for t60, p60 in top:
        if t60 != _6D60:
            out_top += _pack(t60, p60)
            continue
        kids60 = _children(p60)
        if kids60 is None:
            return None
        out60 = bytearray()
        for t61, p61 in kids60:
            if t61 != _6D61:
                out60 += _pack(t61, p61)
                continue
            kids61 = _children(p61)
            if kids61 is None:
                return None
            out61 = bytearray()
            for t48, p48 in kids61:
                if t48 != _7148:
                    out61 += _pack(t48, p48)
                    continue
                kids48 = _children(p48)
                if kids48 is None:
                    return None
                out48 = bytearray()
                for k, v in kids48:
                    if k == _714B and ent_ids and v:
                        res = _filter_id_runs(v, drop_ids=ent_ids)
                        out48 += _pack(k, res[0] if res is not None else v)
                    elif k == _7150 and removed_layer_ids and v:
                        res = _filter_id_runs(v, drop_ids=removed_layer_ids)
                        out48 += _pack(k, res[0] if res is not None else v)
                    elif k == _7159 and removed_folder_ids and v:
                        res = _filter_id_runs(v, drop_ids=removed_folder_ids)
                        out48 += _pack(k, res[0] if res is not None else v)
                    else:
                        out48 += _pack(k, v)
                out61 += _pack(_7148, bytes(out48))
            out60 += _pack(_6D61, bytes(out61))
        out_top += _pack(_6D60, bytes(out60))
    return bytes(out_top)


def _filter_styles(
    payload: bytes,
    scene_style_ids: Set[int],
) -> Optional[Tuple[bytes, int, int, List[str], List[str]]]:
    """Drop unused styles from ``0602 > 6978 > 6979``, keeping the active style
    (``697A``), its working copy (``697B``), and every style referenced by a scene.

    Returns ``(new_payload, styles_before, styles_removed, removed_folders,
    kept_folders)``, or ``None`` if the record layout is unrecognized or no
    style would remain.
    """
    top = _children(payload)
    if top is None or len(top) != 1 or top[0][0] != _6978:
        return None
    manager = _children(top[0][1])
    if manager is None:
        return None

    used_style_ids: Set[int] = set(scene_style_ids)
    working_folders: List[str] = []
    for tag, body in manager:
        if tag == _697A and 0 < len(body) <= 8:
            used_style_ids.add(int.from_bytes(body, "little"))
        elif tag == _697B:
            for wtag, wbody in _children(body) or ():
                if wtag == _6B6C:
                    for ft, fb in _children(wbody) or ():
                        if ft == _6B6F and fb:
                            working_folders.append(fb.decode("utf-8", errors="replace"))

    if not used_style_ids:
        return None

    styles_before = 0
    styles_removed = 0
    kept_count = 0
    removed_folders: List[str] = []
    kept_folders: List[str] = list(working_folders)
    rebuilt = bytearray()

    for tag, body in manager:
        if tag != _6979:
            rebuilt += _pack(tag, body)
            continue
        catalog = _children(body)
        if catalog is None:
            return None
        out = bytearray()
        for stag, rec in catalog:
            if stag != _6B6C:
                out += _pack(stag, rec)
                continue
            styles_before += 1
            fields = _children(rec)
            if fields is None:
                out += _pack(stag, rec)
                kept_count += 1
                continue
            ident, _ = _entity_id_and_raw(fields)
            folder = next(
                (b.decode("utf-8", errors="replace") for t, b in fields if t == _6B6F),
                "",
            )
            if ident is None or ident in used_style_ids:
                out += _pack(stag, rec)
                kept_count += 1
                if folder:
                    kept_folders.append(folder)
            else:
                styles_removed += 1
                if folder:
                    removed_folders.append(folder)
        rebuilt += _pack(_6979, bytes(out))

    # Never write a model with zero styles (SketchUp refuses it).
    if styles_before > 0 and kept_count == 0:
        return None
    return _pack(_6978, bytes(rebuilt)), styles_before, styles_removed, removed_folders, kept_folders


def _locate_local_payload(fp, info: zipfile.ZipInfo, zip_at: int) -> Tuple[bytes, int]:
    """Return ``(raw_name_bytes, payload_file_offset)`` from an entry's local header."""
    pos = int(info.header_offset)
    fp.seek(pos)
    head = fp.read(30)
    if len(head) != 30 or head[:4] != ZIP_LOCAL:
        pos = zip_at + int(info.header_offset)
        fp.seek(pos)
        head = fp.read(30)
    if len(head) != 30 or head[:4] != ZIP_LOCAL:
        raise _bad(f"archive entry {info.filename!r} has no local header")
    name_len, extra_len = struct.unpack_from("<HH", head, 26)
    name_bytes = fp.read(name_len)
    if len(name_bytes) != name_len:
        raise _bad(f"archive entry {info.filename!r} has a truncated local filename")
    return name_bytes, pos + 30 + name_len + extra_len


class _ArchiveWriter:
    """Writes a VFF ZIP archive in SketchUp's layout, streaming one entry at a time.

    Automatically writes ZIP64 local extra fields, Central Directory ZIP64 extra
    fields, and ZIP64 End of Central Directory / Locator records (with offsets
    relative to the start of the ZIP archive, matching SketchUp and Python's
    :mod:`zipfile`) whenever any size, offset, or entry count reaches the
    32-bit / 16-bit ZIP limits.
    """

    def __init__(
        self,
        fp,
        *,
        zip64_limit: Optional[int] = None,
        zip64_count_limit: Optional[int] = None,
    ) -> None:
        self._fp = fp
        self._base = fp.tell()
        self._central = bytearray()
        self._zip64_limit = _ZIP64_LIMIT if zip64_limit is None else zip64_limit
        self._zip64_count_limit = (
            _ZIP64_COUNT_LIMIT if zip64_count_limit is None else zip64_count_limit
        )
        self.crcs: List[int] = []

    def _local(
        self,
        name: bytes,
        flag: int,
        method: int,
        crc: int,
        csize: int,
        usize: int,
    ) -> None:
        if csize >= self._zip64_limit or usize >= self._zip64_limit:
            hdr_csize = _ZIP64_SENTINEL
            hdr_usize = _ZIP64_SENTINEL
            extra = struct.pack("<HHQQ", _ZIP64_EXTRA_TAG, 16, usize, csize)
        else:
            hdr_csize = csize
            hdr_usize = usize
            extra = _ZIP64_EXTRA
        self._fp.write(
            _LOCAL.pack(
                int.from_bytes(ZIP_LOCAL, "little"),
                _VERSION_NEEDED,
                flag,
                method,
                0,
                _DOS_DATE,
                crc,
                hdr_csize,
                hdr_usize,
                len(name),
                len(extra),
            )
        )
        self._fp.write(name)
        self._fp.write(extra)

    def _record(
        self,
        name: bytes,
        flag: int,
        method: int,
        crc: int,
        csize: int,
        usize: int,
        internal: int,
        offset: int,
    ) -> None:
        # PKWARE APPNOTE 4.5.3 order in Central Directory ZIP64 extra:
        # uncompressed size, compressed size, relative header offset —
        # including only fields whose 32-bit header slot is set to 0xFFFFFFFF.
        extra_vals: List[int] = []
        if usize >= self._zip64_limit:
            cd_usize = _ZIP64_SENTINEL
            extra_vals.append(usize)
        else:
            cd_usize = usize
        if csize >= self._zip64_limit:
            cd_csize = _ZIP64_SENTINEL
            extra_vals.append(csize)
        else:
            cd_csize = csize
        if offset >= self._zip64_limit:
            cd_offset = _ZIP64_SENTINEL
            extra_vals.append(offset)
        else:
            cd_offset = offset

        if extra_vals:
            extra = struct.pack(
                f"<HH{'Q' * len(extra_vals)}",
                _ZIP64_EXTRA_TAG,
                8 * len(extra_vals),
                *extra_vals,
            )
            ver_made = _VERSION_NEEDED
            ver_need = _VERSION_NEEDED
        else:
            extra = b""
            ver_made = 0
            ver_need = _CENTRAL_VERSION_NEEDED

        self._central += _CENTRAL.pack(
            int.from_bytes(ZIP_CENTRAL, "little"),
            ver_made,
            ver_need,
            flag,
            method,
            0,
            _DOS_DATE,
            crc,
            cd_csize,
            cd_usize,
            len(name),
            len(extra),
            0,
            0,
            internal,
            0,
            cd_offset,
        )
        self._central += name
        self._central += extra
        self.crcs.append(crc & 0xFFFFFFFF)

    def copy(self, info: zipfile.ZipInfo, name_bytes: bytes, raw: bytes) -> None:
        offset = self._fp.tell() - self._base
        # Sizes and CRC are written directly in the local header, so clear the
        # data-descriptor bit (0x0008) if the input had one.
        flag = info.flag_bits & ~0x0008
        self._local(name_bytes, flag, info.compress_type, info.CRC, len(raw), info.file_size)
        self._fp.write(raw)
        self._record(
            name_bytes,
            flag,
            info.compress_type,
            info.CRC,
            len(raw),
            info.file_size,
            info.internal_attr,
            offset,
        )

    def copy_from(self, src_fp, info: zipfile.ZipInfo, zip_at: int) -> None:
        """Stream an entry's raw compressed bytes directly from *src_fp*."""
        name_bytes, payload_off = _locate_local_payload(src_fp, info, zip_at)
        offset = self._fp.tell() - self._base
        flag = info.flag_bits & ~0x0008
        csize = int(info.compress_size)
        usize = int(info.file_size)
        self._local(name_bytes, flag, info.compress_type, info.CRC, csize, usize)
        src_fp.seek(payload_off)
        left = csize
        while left:
            chunk = src_fp.read(min(left, _CHUNK))
            if not chunk:
                raise _bad(f"archive entry {info.filename!r} is cut short")
            self._fp.write(chunk)
            left -= len(chunk)
        self._record(
            name_bytes,
            flag,
            info.compress_type,
            info.CRC,
            csize,
            usize,
            info.internal_attr,
            offset,
        )

    def stream(self, info: zipfile.ZipInfo, name_bytes: bytes, pieces: Iterable[bytes]) -> int:
        """Compress *pieces* (an iterable of bytes) into the archive; return uncompressed size."""
        offset = self._fp.tell() - self._base
        flag = 0  # standard DEFLATE (level 6)
        self._local(name_bytes, flag, zipfile.ZIP_DEFLATED, 0, 0, 0)
        start = self._fp.tell()
        compressor = zlib.compressobj(_COMPRESSION_LEVEL, zlib.DEFLATED, -15)
        crc = 0
        size = 0
        for piece in pieces:
            crc = zlib.crc32(piece, crc)
            size += len(piece)
            chunk = compressor.compress(piece)
            if chunk:
                self._fp.write(chunk)
        tail = compressor.flush()
        if tail:
            self._fp.write(tail)
        end = self._fp.tell()
        csize = end - start
        crc &= 0xFFFFFFFF
        self._record(name_bytes, flag, zipfile.ZIP_DEFLATED, crc, csize, size, info.internal_attr, offset)
        if size >= self._zip64_limit or csize >= self._zip64_limit:
            self._fp.seek(self._base + offset + 14)
            self._fp.write(struct.pack("<III", crc, _ZIP64_SENTINEL, _ZIP64_SENTINEL))
            self._fp.seek(self._base + offset + 30 + len(name_bytes))
            self._fp.write(struct.pack("<HHQQ", _ZIP64_EXTRA_TAG, 16, size, csize))
        else:
            self._fp.seek(self._base + offset + 14)
            self._fp.write(struct.pack("<III", crc, csize, size))
        self._fp.seek(end)
        return size

    def finish(self) -> None:
        cd_offset = self._fp.tell() - self._base
        cd_size = len(self._central)
        self._fp.write(self._central)
        count = len(self.crcs)
        need_zip64 = (
            count >= self._zip64_count_limit
            or cd_size >= self._zip64_limit
            or cd_offset >= self._zip64_limit
        )
        if need_zip64:
            eocd64_offset = self._fp.tell() - self._base
            self._fp.write(
                _ZIP64_EOCD_STRUCT.pack(
                    int.from_bytes(_ZIP64_EOCD, "little"),
                    44,
                    _VERSION_NEEDED,
                    _VERSION_NEEDED,
                    0,
                    0,
                    count,
                    count,
                    cd_size,
                    cd_offset,
                )
            )
            self._fp.write(
                _ZIP64_LOCATOR_STRUCT.pack(
                    int.from_bytes(_ZIP64_LOCATOR, "little"),
                    0,
                    eocd64_offset,
                    1,
                )
            )
            eocd_count = _ZIP64_COUNT_SENTINEL if count >= self._zip64_count_limit else count
            eocd_cd_size = _ZIP64_SENTINEL if cd_size >= self._zip64_limit else cd_size
            eocd_cd_offset = _ZIP64_SENTINEL if cd_offset >= self._zip64_limit else cd_offset
        else:
            eocd_count = count
            eocd_cd_size = cd_size
            eocd_cd_offset = cd_offset
        self._fp.write(
            _END.pack(
                int.from_bytes(ZIP_END, "little"),
                0,
                0,
                eocd_count,
                eocd_count,
                eocd_cd_size,
                eocd_cd_offset,
                0,
            )
        )


def _integrity_word(
    header: bytes,
    orig_crcs: Sequence[int],
    new_crcs: Sequence[int],
    notes: List[str],
) -> Optional[int]:
    """Compute the VFF header integrity word for the purged archive.

    Reuses :func:`openskp.health._vff_integrity_word_from_crcs`, which matches
    genuine SketchUp 2021-2026 desktop and C SDK saves regardless of entry
    count or ``meta/meta.dat`` position. Adds a note if the input file's stored
    word did not follow that rule, and still writes a valid word to the output.
    """
    try:
        word_off = _header_word_offset(header)
        (stored,) = struct.unpack_from("<I", header, word_off)
    except (ValueError, struct.error):
        notes.append("the file header has no integrity word; none was written")
        return None
    if _vff_integrity_word_from_crcs(orig_crcs) != stored:
        notes.append(
            "the input's integrity word does not follow the known rule; "
            "the output's was written by that rule"
        )
    return _vff_integrity_word_from_crcs(new_crcs)


def _read_header(src_path: pathlib.Path) -> bytearray:
    """Return the bytes before the archive, or raise ``ValueError`` for a pre-2021 file."""
    with open(src_path, "rb") as fp:
        head = fp.read(4096)
    zip_at = head.find(ZIP_LOCAL)
    if zip_at < 0 or head.find(b"VFF\x08\x00\x01\x00") < 0:
        raise ValueError(
            f"{src_path} is not a SketchUp 2021+ file; purge does not support older files yet"
        )
    return bytearray(head[:zip_at])


def purge_check(src: "str | os.PathLike[str]") -> PurgeCheck:
    """Tell quickly how much of *src* is unused definitions, to decide whether to :func:`purge` it.

    Finds the same unused definitions as ``purge(src, dry_run=True)``, but does
    not look at materials, tags, styles, or thumbnails. Nothing is written.

    Only SketchUp 2021+ (VFF) files are supported.

    Raises:
        ValueError: *src* is not a SketchUp 2021+ file.
        SkpParseError: the file is damaged or has an unsupported layout.
    """
    src_path = pathlib.Path(src)
    _read_header(src_path)
    try:
        with zipfile.ZipFile(src_path) as zf:
            names = zf.namelist()
            if "model.dat" not in names or "meta/meta.dat" not in names:
                raise _bad("the file has no model.dat or no meta/meta.dat")
            survey = _survey(zf, definitions_only=True)
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise _bad(f"the archive inside the file is damaged ({exc})") from exc
    unused = _unused_definitions(survey)
    return PurgeCheck(
        input_path=str(src_path),
        model_data_bytes=survey.total,
        definitions=len(survey.order),
        unused_definitions=len(unused),
        unused_definition_bytes=sum(survey.definitions[i].size for i in unused),
    )


def purge(
    src: "str | os.PathLike[str]",
    dst: "Optional[str | os.PathLike[str]]" = None,
    *,
    dry_run: bool = False,
) -> PurgeResult:
    """Write a copy of *src* to *dst* without unused definitions, materials, tags, tag folders, styles, or thumbnails.

    With ``dry_run=True`` (or ``dst=None``), nothing is written and the returned
    :class:`PurgeResult` reports what would be removed. *src* is never modified,
    and *dst* must not refer to the same file as *src*.

    Only SketchUp 2021+ (VFF) files are supported.

    Raises:
        ValueError: *dst* resolves to *src*, or *src* is not a SketchUp 2021+ file.
        SkpParseError: the file is damaged or has an unsupported layout;
            nothing is written.
    """
    try:
        return _purge(src, dst, dry_run=dry_run)
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise _bad(f"the archive inside the file is damaged ({exc})") from exc


def _purge(
    src: "str | os.PathLike[str]",
    dst: "Optional[str | os.PathLike[str]]",
    *,
    dry_run: bool,
) -> PurgeResult:
    src_path = pathlib.Path(src)
    dst_path = pathlib.Path(dst) if dst is not None else None
    write = dst_path is not None and not dry_run
    if dst_path is not None and (
        src_path.resolve() == dst_path.resolve()
        or (dst_path.exists() and os.path.samefile(src_path, dst_path))
    ):
        raise ValueError(f"Refusing to overwrite input file: {dst_path} is the input {src_path}")

    header = _read_header(src_path)
    zip_at = len(header)
    notes: List[str] = []

    try:
        zf = zipfile.ZipFile(src_path)
    except zipfile.BadZipFile as exc:
        raise _bad(f"the archive inside the file is damaged ({exc})") from exc

    with zf:
        infos = zf.infolist()
        u8_names = [_zip_entry_utf8(zf, i.filename) for i in infos]
        if "model.dat" not in u8_names or "meta/meta.dat" not in u8_names:
            raise _bad("the file has no model.dat or no meta/meta.dat")

        survey = _survey(zf)
        unused = _unused_definitions(survey)
        used = set(survey.definitions) - unused
        removed_bytes = sum(survey.definitions[i].size for i in unused)

        used_materials = set(survey.root_materials)
        used_layers = set(survey.root_layers)
        used_thumbnails = set(survey.root_thumbnails)
        dropped_thumbnails: Set[str] = set()
        for ident, definition in survey.definitions.items():
            if ident in used:
                used_materials |= definition.materials
                used_layers |= definition.layers
                used_thumbnails.update(definition.thumbnails)
            else:
                dropped_thumbnails.update(definition.thumbnails)
        dropped_thumbnails -= used_thumbnails

        before = list(survey.before)
        after = list(survey.after)

        # 1. Filter paint materials (F701)
        materials_before = 0
        removed_materials: List[str] = []
        kept_materials: List[str] = []
        for section in (before, after):
            for index, (tag, payload) in enumerate(section):
                if tag != _F701:
                    continue
                filtered = _filter_materials(payload, used_materials)
                if filtered is None:
                    notes.append("materials were left as they are: their record has an unknown layout")
                    continue
                new_payload, materials_before, removed_materials, kept_materials = filtered
                section[index] = (tag, new_payload)

        # 2. Filter tags and empty tag folders (F801)
        tags_before = 0
        tags_removed = 0
        tag_folders_before = 0
        tag_folders_removed = 0
        removed_layer_ids: Set[int] = set()
        removed_folder_ids: Set[int] = set()
        removed_layer_mat_folders: List[str] = []
        kept_layer_mat_folders: List[str] = []
        for section in (before, after):
            for index, (tag, payload) in enumerate(section):
                if tag != _F801:
                    continue
                filtered_layers = _filter_layers(payload, used_layers)
                if filtered_layers is None:
                    notes.append("tags were left as they are: their record has an unknown layout")
                    kept_layer_mat_folders.extend(_cc32_strings(payload))
                    continue
                (
                    new_payload,
                    tags_before,
                    tags_removed,
                    tag_folders_before,
                    tag_folders_removed,
                    removed_layer_ids,
                    removed_folder_ids,
                    removed_layer_mat_folders,
                    kept_layer_mat_folders,
                ) = filtered_layers
                section[index] = (tag, new_payload)

        # 3. Strip removed entity/tag/folder IDs from scenes (0702) and gather scene-used style IDs
        scene_style_ids = _collect_scene_style_ids(before) | _collect_scene_style_ids(after)
        removed_scene_entity_ids: Set[int] = set()
        if unused:
            scene_hidden_entities = (
                _collect_scene_hidden_entity_ids(before)
                | _collect_scene_hidden_entity_ids(after)
            )
            if scene_hidden_entities:
                removed_scene_entity_ids = _removed_definition_entity_ids(
                    zf, survey, used, scene_hidden_entities
                )
        if removed_layer_ids or removed_folder_ids or removed_scene_entity_ids:
            for section in (before, after):
                for index, (tag, payload) in enumerate(section):
                    if tag != _0702:
                        continue
                    new_pages = _filter_pages(
                        payload,
                        removed_layer_ids,
                        removed_folder_ids,
                        removed_scene_entity_ids,
                    )
                    if new_pages is not None:
                        section[index] = (tag, new_pages)

        # 4. Filter unused styles (0602)
        styles_before = 0
        styles_removed = 0
        removed_style_folders: List[str] = []
        kept_style_folders: List[str] = []
        for section in (before, after):
            for index, (tag, payload) in enumerate(section):
                if tag != _0602:
                    continue
                filtered_styles = _filter_styles(payload, scene_style_ids)
                if filtered_styles is None:
                    notes.append("styles were left as they are: their record has an unknown layout")
                    continue
                (
                    new_payload,
                    styles_before,
                    styles_removed,
                    removed_style_folders,
                    kept_style_folders,
                ) = filtered_styles
                section[index] = (tag, new_payload)

        # Match removed C832 records (paint materials + removed tags' Layer_*
        # materials) directly by their CC32 folder name, never dropping folders
        # owned by kept materials, kept tags, external records, or referenced
        # by any kept material.xml (colourized / PBR shared textures).
        protected_folders: Set[str] = (
            set(kept_materials)
            | set(kept_layer_mat_folders)
            | set(survey.external_material_folders)
        )
        xml_text: Dict[str, bytes] = {}
        xml_name_to_folders: Dict[str, Set[str]] = {}
        style_xml_text: Dict[str, bytes] = {}
        for info, u8_name in zip(infos, u8_names):
            if u8_name.startswith("materials/") and u8_name.endswith("/material.xml"):
                parts = u8_name.split("/")
                if len(parts) == 3:
                    folder = parts[1]
                    text = zf.read(info)
                    xml_text[folder] = text
                    raw_name = _extract_raw_material_xml_name(text)
                    if raw_name is not None:
                        xml_name_to_folders.setdefault(raw_name, set()).add(folder)
            elif u8_name.startswith("styles/") and u8_name.endswith("/style.xml"):
                parts = u8_name.split("/")
                if len(parts) == 3:
                    style_xml_text[parts[1]] = zf.read(info)

        drop_mat_folders: Set[str] = set()
        candidate_mat_folders = (
            {f for f in removed_materials if f} | {f for f in removed_layer_mat_folders if f}
        ) - protected_folders
        for cand in candidate_mat_folders:
            if cand in xml_text:
                drop_mat_folders.add(cand)
            else:
                matches = xml_name_to_folders.get(cand)
                if matches and len(matches) == 1:
                    only_folder = next(iter(matches))
                    if only_folder not in protected_folders:
                        drop_mat_folders.add(only_folder)

        kept_xml_folders: Set[str] = set()
        for folder, text in xml_text.items():
            if folder not in drop_mat_folders:
                kept_xml_folders.add(folder)
                for match in _XML_MATERIAL_PATH.finditer(text):
                    ref_folder = match.group(1).decode("utf-8", errors="replace")
                    kept_xml_folders.add(ref_folder)
                    kept_xml_folders.add(unquote(ref_folder))
        drop_mat_folders -= kept_xml_folders
        drop_mat_folders -= protected_folders

        protected_style_folders: Set[str] = set(kept_style_folders)
        drop_style_folders: Set[str] = {f for f in removed_style_folders if f} - protected_style_folders
        for folder, text in style_xml_text.items():
            if folder not in drop_style_folders:
                protected_style_folders.add(folder)
                for match in _XML_STYLE_PATH.finditer(text):
                    ref_folder = match.group(1).decode("utf-8", errors="replace")
                    protected_style_folders.add(ref_folder)
                    protected_style_folders.add(unquote(ref_folder))
        drop_style_folders -= protected_style_folders

        def dropped(u8_name: str) -> bool:
            if u8_name in dropped_thumbnails:
                return True
            parts = u8_name.split("/")
            if len(parts) >= 3:
                if parts[0] == "materials" and parts[1] in drop_mat_folders:
                    return True
                if parts[0] == "styles" and parts[1] in drop_style_folders:
                    return True
            return False

        kept_pairs = [
            (info, u8_name) for info, u8_name in zip(infos, u8_names) if not dropped(u8_name)
        ]
        entries_removed = len(infos) - len(kept_pairs)

        kept_definition_bytes = sum(survey.definitions[i].size for i in used)
        listed = survey.definitions_end - survey.definitions_start
        anonymous_bytes = listed - sum(d.size for d in survey.definitions.values())
        l71_need_63 = survey.l71_has_size_word or (
            kept_definition_bytes + anonymous_bytes >= (1 << 32)
        )
        list_payload = (10 if l71_need_63 else 0) + kept_definition_bytes + anonymous_bytes
        w70_need_63 = survey.w70_has_size_word or (6 + list_payload >= (1 << 32))
        wrapper_payload = (10 if w70_need_63 else 0) + 6 + list_payload
        f9_need_63 = survey.f9_has_size_word or (6 + wrapper_payload >= (1 << 32))
        section_payload = (10 if f9_need_63 else 0) + 6 + wrapper_payload
        before_bytes = b"".join(_pack(t, p) for t, p in before)
        after_bytes = b"".join(_pack(t, p) for t, p in after)
        if survey.has_definitions:
            base_root = len(before_bytes) + 6 + section_payload + len(after_bytes)
        else:
            base_root = len(before_bytes) + len(after_bytes)
        f4_need_63 = survey.f4_has_size_word or (base_root >= (1 << 32))
        root_payload = (10 if f4_need_63 else 0) + base_root
        new_total = 6 + root_payload

        result = PurgeResult(
            input_path=str(src_path),
            output_path=str(dst_path) if dst_path is not None else None,
            written=False,
            input_bytes=src_path.stat().st_size,
            output_bytes=None,
            model_data_bytes_before=survey.total,
            model_data_bytes_after=new_total,
            definitions_before=len(survey.order),
            definitions_removed=len(unused),
            definition_bytes_removed=removed_bytes,
            materials_before=materials_before,
            materials_removed=len(removed_materials),
            tags_before=tags_before,
            tags_removed=tags_removed,
            tag_folders_before=tag_folders_before,
            tag_folders_removed=tag_folders_removed,
            styles_before=styles_before,
            styles_removed=styles_removed,
            archive_entries_removed=entries_removed,
            notes=notes,
        )
        if not write:
            return result

        def model_data() -> Iterable[bytes]:
            yield _pack_container_head(_F401, root_payload, f4_need_63) + before_bytes
            if survey.has_definitions:
                yield _pack_container_head(_F901, section_payload, f9_need_63)
                yield _pack_container_head(_7017, wrapper_payload, w70_need_63)
                yield _pack_container_head(_7117, list_payload, l71_need_63)
                with zf.open("model.dat") as def_fp:
                    source = _Stream(def_fp, survey.total)
                    source.skip(survey.definitions_start)
                    for ident in survey.order:
                        head6 = source.read(6)
                        (dsize,) = struct.unpack_from("<I", head6, 2)
                        if ident is None or ident in used:
                            yield head6
                            yield from source.iter_read(dsize)
                        else:
                            source.skip(dsize)
            yield after_bytes

        assert dst_path is not None
        orig_crcs = [i.CRC & 0xFFFFFFFF for i in infos]
        tmp_path = dst_path.with_name(dst_path.name + ".purge-tmp")
        try:
            with open(src_path, "rb") as raw_fp, open(tmp_path, "wb") as out:
                out.write(header)
                writer = _ArchiveWriter(out)
                for info, u8_name in kept_pairs:
                    if u8_name == "model.dat":
                        written = writer.stream(info, b"model.dat", model_data())
                        if written != new_total:
                            raise _bad("internal error: the written model data has the wrong size")
                    else:
                        writer.copy_from(raw_fp, info, zip_at)
                writer.finish()
                word = _integrity_word(bytes(header), orig_crcs, writer.crcs, notes)
                if word is not None:
                    out.seek(_header_word_offset(bytes(header)))
                    out.write(struct.pack("<I", word))
            os.replace(tmp_path, dst_path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    result.written = True
    result.output_bytes = dst_path.stat().st_size
    return result
