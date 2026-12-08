"""Remove unused definitions, materials, and thumbnails from SketchUp 2021+ files (``openskp purge``).

A ``.skp`` file keeps every component and group definition until someone runs
*Purge Unused* in SketchUp, even after all of its placements were deleted. A
file that has had models imported and deleted many times can accumulate far
more unused data than active model geometry, sometimes pushing ``model.dat``
past 4 GiB so SketchUp cannot open or save it.

:func:`purge` writes a new copy of a SketchUp 2021+ (VFF) ``.skp`` file without:

- component and group definitions not reachable from the root model (including
  definitions placed only inside other unused definitions);
- unused paint materials and their embedded archive files (keeping any folder
  still referenced by a kept material, such as a shared PBR or colourized
  texture, and keeping the material currently selected in SketchUp via tag
  ``30D6`` — or omitting ``30D6`` if its material is not kept);
- definition thumbnails referenced only by removed definitions.

Every kept record and archive entry is copied byte for byte without rebuilding
the model. ``model.dat`` is streamed sequentially one definition at a time, so
files larger than 4 GiB (or larger than available RAM) can be purged in bounded
memory. The input file is never modified.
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

__all__ = ["PurgeResult", "purge"]

_F401 = 0x01F4          # model.dat's single top-level record
_F701 = 0x01F7          # materials section
_F901 = 0x01F9          # definitions section
_7017 = 0x1770          # definitions wrapper
_7117 = 0x1771          # list of definitions
_7C15 = 0x157C          # one component, group, or image definition
_SIZE_HIGH = 0x0063     # upper 32 bits of the enclosing container's size
_D430, _D530, _D630, _C832 = 0x30D4, 0x30D5, 0x30D6, 0x32C8
_CA32, _CC32 = 0x32CA, 0x32CC

_WRAP = 1 << 32
_CHUNK = 1 << 24  # 16 MiB streaming read buffer

# Conservative reference patterns: tag + 1..8 byte little-endian entity id.
# 6719 = placed definition ref (instance/group/image);
# D107 = front/entity material ref; AF0D = face back-material ref.
# Byte-scanning can only over-approximate references (never miss a real one),
# which obeys the "when unsure, keep" rule.
_DEF_REF = re.compile(rb"\x67\x19([\x01-\x08])\x00\x00\x00", re.DOTALL)
_MAT_REF = re.compile(rb"(?:\xd1\x07|\xaf\x0d)([\x01-\x08])\x00\x00\x00", re.DOTALL)
_PATH_REF = re.compile(rb"\x2a\x23(....)", re.DOTALL)
_CC32_REF = re.compile(rb"\xcc\x32(....)", re.DOTALL)
_XML_MATERIAL_PATH = re.compile(rb"materials/([^/\"<>]+)/")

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
            f"Other files:  {self.archive_entries_removed:,} removed",
        ]
        if self.written:
            lines.append(f"Output:       {self.output_path} ({fmt(self.output_bytes)})")
        else:
            lines.append("Output:       not written (dry run)")
        lines.extend(f"Note:         {n}" for n in self.notes)
        return "\n".join(lines)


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
    """Collect UTF-8 folder names from ``CC32`` records outside ``F701``
    (for example, tag-colour materials inside ``F801``) so they are never
    dropped."""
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
    return struct.pack("<HI", tag, len(payload)) + payload


def _size_fields(size: int) -> Tuple[int, bytes]:
    """Split a 64-bit container payload size into ``(low_u32, 0063_record)``."""
    return size & 0xFFFFFFFF, struct.pack("<HII", _SIZE_HIGH, 4, size >> 32)


class _Stream:
    """Sequential reader over decompressed ``model.dat`` bytes."""

    def __init__(self, fp, total: int) -> None:
        self._fp = fp
        self.total = total
        self.pos = 0

    def read(self, n: int) -> bytes:
        if n > self.total - self.pos:
            raise _bad(f"a record at offset {self.pos} declares more bytes than the file holds")
        parts: List[bytes] = []
        left = n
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
        while left:
            block = self._fp.read(min(left, _CHUNK))
            if not block:
                raise _bad(f"model data ends early at offset {self.pos}")
            left -= len(block)
            self.pos += len(block)

    def header(self) -> Tuple[int, int]:
        return struct.unpack("<HI", self.read(6))

    def container(self, expected: int) -> int:
        """Read a container header and its ``0063`` high-word record; return its end offset."""
        start = self.pos
        tag, low = self.header()
        if tag != expected:
            raise _bad(f"expected record {expected:04x} at offset {start}, found {tag:04x}")
        tag, size = self.header()
        if tag != _SIZE_HIGH or size != 4:
            raise _bad(f"record {expected:04x} at offset {start} has no size word")
        (high,) = struct.unpack("<I", self.read(4))
        return start + 6 + ((high << 32) | low)


@dataclass
class _Definition:
    size: int
    children: Tuple[int, ...]
    materials: FrozenSet[int]
    thumbnails: Tuple[str, ...]


@dataclass
class _Survey:
    total: int
    before: List[Tuple[int, bytes]]
    after: List[Tuple[int, bytes]]
    has_definitions: bool
    definitions_start: int
    definitions_end: int
    order: List[Optional[int]]
    definitions: Dict[int, _Definition]
    root_definitions: Set[int]
    root_materials: Set[int]
    root_thumbnails: Set[str]
    external_material_folders: Set[str]


def _survey(zf: zipfile.ZipFile) -> _Survey:
    info = zf.getinfo("model.dat")
    with zf.open("model.dat") as fp:
        stream = _Stream(fp, info.file_size)
        end = stream.container(_F401)
        if end != info.file_size:
            raise _bad(
                f"the model data is {info.file_size} bytes but its top record says {end}; "
                "the file is damaged"
            )
        survey = _Survey(
            total=info.file_size,
            before=[],
            after=[],
            has_definitions=False,
            definitions_start=0,
            definitions_end=0,
            order=[],
            definitions={},
            root_definitions=set(),
            root_materials=set(),
            root_thumbnails=set(),
            external_material_folders=set(),
        )
        target = survey.before
        while stream.pos < end:
            start = stream.pos
            tag, low = stream.header()
            if tag != _F901:
                payload = stream.read(low)
                target.append((tag, payload))
                if tag != _F701:
                    survey.root_definitions |= _refs(_DEF_REF, payload)
                    survey.root_materials |= _refs(_MAT_REF, payload)
                    survey.root_thumbnails |= _thumbnail_refs(payload)
                    survey.external_material_folders |= _cc32_strings(payload)
                continue
            if survey.has_definitions:
                raise _bad("the file has two definition sections")
            survey.has_definitions = True
            htag, hsize = stream.header()
            if htag != _SIZE_HIGH or hsize != 4:
                raise _bad("the definitions section has no size word")
            (high,) = struct.unpack("<I", stream.read(4))
            section_end = start + 6 + ((high << 32) | low)
            wrapper_end = stream.container(_7017)
            list_end = stream.container(_7117)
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
                    survey.root_materials |= _refs(_MAT_REF, record)
                    survey.root_thumbnails |= _thumbnail_refs(record)
                    survey.external_material_folders |= _cc32_strings(record)
                    continue
                survey.definitions[ident] = _Definition(
                    size=len(record),
                    children=tuple(_refs(_DEF_REF, record) - {ident}),
                    materials=frozenset(_refs(_MAT_REF, record)),
                    thumbnails=tuple(_thumbnail_refs(record)),
                )
            target = survey.after
        return survey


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


def _raw_entry_and_name(fp, info: zipfile.ZipInfo, zip_at: int) -> Tuple[bytes, bytes]:
    """Return ``(raw_name_bytes, compressed_bytes)`` directly from the entry's local header."""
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
    fp.seek(pos + 30 + name_len + extra_len)
    data = fp.read(info.compress_size)
    if len(data) != info.compress_size:
        raise _bad(f"archive entry {info.filename!r} is cut short")
    return name_bytes, data


class _ArchiveWriter:
    """Writes a VFF ZIP archive in SketchUp's layout, streaming one entry at a time."""

    def __init__(self, fp) -> None:
        self._fp = fp
        self._base = fp.tell()
        self._central = bytearray()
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
        self._fp.write(
            _LOCAL.pack(
                int.from_bytes(ZIP_LOCAL, "little"),
                _VERSION_NEEDED,
                flag,
                method,
                0,
                _DOS_DATE,
                crc,
                csize,
                usize,
                len(name),
                len(_ZIP64_EXTRA),
            )
        )
        self._fp.write(name)
        self._fp.write(_ZIP64_EXTRA)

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
        if max(csize, usize, offset) >= 0xFFFFFFFF:
            raise _bad("the result is still larger than 4 GiB, which this version cannot write")
        self._central += _CENTRAL.pack(
            int.from_bytes(ZIP_CENTRAL, "little"),
            0,
            _CENTRAL_VERSION_NEEDED,
            flag,
            method,
            0,
            _DOS_DATE,
            crc,
            csize,
            usize,
            len(name),
            0,
            0,
            0,
            internal,
            0,
            offset,
        )
        self._central += name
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
        self._fp.seek(self._base + offset + 14)
        self._fp.write(struct.pack("<III", crc, csize, size))
        self._fp.seek(end)
        return size

    def finish(self) -> None:
        offset = self._fp.tell() - self._base
        self._fp.write(self._central)
        count = len(self.crcs)
        self._fp.write(
            _END.pack(
                int.from_bytes(ZIP_END, "little"),
                0,
                0,
                count,
                count,
                len(self._central),
                offset,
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


def purge(
    src: "str | os.PathLike[str]",
    dst: "Optional[str | os.PathLike[str]]" = None,
    *,
    dry_run: bool = False,
) -> PurgeResult:
    """Write a copy of *src* to *dst* without unused definitions, materials, or thumbnails.

    With ``dry_run=True`` (or ``dst=None``), nothing is written and the returned
    :class:`PurgeResult` reports what would be removed. *src* is never modified,
    and *dst* must not refer to the same file as *src*.

    Only SketchUp 2021+ (VFF) files are supported.

    Raises:
        ValueError: *dst* resolves to *src*, or *src* is not a SketchUp 2021+ file.
        SkpParseError: the file is damaged, has an unsupported layout, or its
            purged ``model.dat`` is still 4 GiB or larger; nothing is written.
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

    with open(src_path, "rb") as fp:
        head = fp.read(4096)
    zip_at = head.find(ZIP_LOCAL)
    if zip_at < 0 or head.find(b"VFF\x08\x00\x01\x00") < 0:
        raise ValueError(
            f"{src_path} is not a SketchUp 2021+ file; purge does not support older files yet"
        )
    header = bytearray(head[:zip_at])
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
        used = _reachable_definition_ids(
            survey.root_definitions,
            {ident: defn.children for ident, defn in survey.definitions.items()},
        )
        unused = set(survey.definitions) - used
        removed_bytes = sum(survey.definitions[i].size for i in unused)

        used_materials = set(survey.root_materials)
        used_thumbnails = set(survey.root_thumbnails)
        dropped_thumbnails: Set[str] = set()
        for ident, definition in survey.definitions.items():
            if ident in used:
                used_materials |= definition.materials
                used_thumbnails.update(definition.thumbnails)
            else:
                dropped_thumbnails.update(definition.thumbnails)
        dropped_thumbnails -= used_thumbnails

        materials_before = 0
        removed_materials: List[str] = []
        kept_materials: List[str] = []
        before = list(survey.before)
        for index, (tag, payload) in enumerate(before):
            if tag != _F701:
                continue
            filtered = _filter_materials(payload, used_materials)
            if filtered is None:
                notes.append("materials were left as they are: their record has an unknown layout")
                continue
            new_payload, materials_before, removed_materials, kept_materials = filtered
            before[index] = (tag, new_payload)

        # Match removed C832 records directly by their CC32 folder name, never
        # dropping folders owned by kept materials, layer/image materials
        # outside F701, or folders referenced by any kept material.xml (such as
        # colourized copies or PBR materials sharing another material's image).
        protected_folders: Set[str] = set(kept_materials) | set(survey.external_material_folders)
        xml_text: Dict[str, bytes] = {}
        xml_name_to_folders: Dict[str, Set[str]] = {}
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

        drop_folders: Set[str] = set()
        for cand in {f for f in removed_materials if f} - protected_folders:
            if cand in xml_text:
                drop_folders.add(cand)
            else:
                matches = xml_name_to_folders.get(cand)
                if matches and len(matches) == 1:
                    only_folder = next(iter(matches))
                    if only_folder not in protected_folders:
                        drop_folders.add(only_folder)

        kept_xml_folders: Set[str] = set()
        for folder, text in xml_text.items():
            if folder not in drop_folders:
                kept_xml_folders.add(folder)
                for match in _XML_MATERIAL_PATH.finditer(text):
                    ref_folder = match.group(1).decode("utf-8", errors="replace")
                    kept_xml_folders.add(ref_folder)
                    kept_xml_folders.add(unquote(ref_folder))
        drop_folders -= kept_xml_folders
        drop_folders -= protected_folders

        def dropped(u8_name: str) -> bool:
            if u8_name in dropped_thumbnails:
                return True
            parts = u8_name.split("/")
            return len(parts) >= 3 and parts[0] == "materials" and parts[1] in drop_folders

        kept_pairs = [
            (info, u8_name) for info, u8_name in zip(infos, u8_names) if not dropped(u8_name)
        ]
        entries_removed = len(infos) - len(kept_pairs)

        kept_definition_bytes = sum(survey.definitions[i].size for i in used)
        listed = survey.definitions_end - survey.definitions_start
        anonymous_bytes = listed - sum(d.size for d in survey.definitions.values())
        list_payload = 10 + kept_definition_bytes + anonymous_bytes
        wrapper_payload = 10 + 6 + list_payload
        section_payload = 10 + 6 + wrapper_payload
        before_bytes = b"".join(_pack(t, p) for t, p in before)
        after_bytes = b"".join(_pack(t, p) for t, p in survey.after)
        if survey.has_definitions:
            root_payload = 10 + len(before_bytes) + 6 + section_payload + len(after_bytes)
        else:
            root_payload = 10 + len(before_bytes) + len(after_bytes)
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
            archive_entries_removed=entries_removed,
            notes=notes,
        )
        if not write:
            return result
        if new_total >= _WRAP:
            raise _bad("the result is still larger than 4 GiB, which this version cannot write")

        def model_data() -> Iterable[bytes]:
            low, word = _size_fields(root_payload)
            yield struct.pack("<HI", _F401, low) + word + before_bytes
            if survey.has_definitions:
                low, word = _size_fields(section_payload)
                yield struct.pack("<HI", _F901, low) + word
                low, word = _size_fields(wrapper_payload)
                yield struct.pack("<HI", _7017, low) + word
                low, word = _size_fields(list_payload)
                yield struct.pack("<HI", _7117, low) + word
                with zf.open("model.dat") as def_fp:
                    source = _Stream(def_fp, survey.total)
                    source.skip(survey.definitions_start)
                    for ident in survey.order:
                        head6 = source.read(6)
                        (dsize,) = struct.unpack_from("<I", head6, 2)
                        if ident is None or ident in used:
                            yield head6
                            yield source.read(dsize)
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
                        name_bytes, raw = _raw_entry_and_name(raw_fp, info, zip_at)
                        writer.copy(info, name_bytes, raw)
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
