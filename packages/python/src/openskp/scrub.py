"""Surgical provenance clean-up (``openskp.scrub``) for SketchUp ``.skp`` files (#731).

Writes a copy of a ``.skp`` file (modern 2021+ VFF or classic SketchUp 3–2020
MFC) without selected provenance traces — patching only the targeted records
without rebuilding the model through ``create()``, ``create_vff()``, or
``open_existing()``. The input file is never modified.

- In **2021+ VFF** files, only the modified records inside ``meta/meta.dat``,
  ``model.dat``, and affected ``materials/*/material.xml`` and
  ``styles/*/style.xml`` entries are re-encoded; every untouched TLV record and
  every untouched ZIP entry (raw compressed stream, compression method, flags,
  and extra fields) is preserved verbatim, and the 4-byte VFF header integrity
  word is recomputed.
- In **classic (SketchUp 3–2020) MFC** files, strings, timestamps, GUIDs,
  shadow location fields, and ``CSchemaZipFile`` source paths are patched at
  their exact byte spans, and removed ``CAttributeNamed`` dictionaries are
  replaced inside their owning ``CAttributeContainer`` with an equal-slot empty
  preamble chain so zero MFC store-map indices shift anywhere in the archive.
"""

from __future__ import annotations

import os
import pathlib
import re
import struct
import tempfile
import uuid
import zlib
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import unquote
from xml.sax.saxutils import escape as _xml_escape

import defusedxml.ElementTree as ET
from defusedxml.common import DefusedXmlException

from ._core import read_u32
from ._vff_writer.archive import (
    ZIP_CENTRAL,
    ZIP_END,
    ZIP_LOCAL,
    _CENTRAL,
    _END,
    _LOCAL,
    _crc_register,
    _header_word_offset,
    _history_constant,
    _rewind_register_byte,
    decompress_entry,
)
from .errors import SkpParseError
from .legacy import (
    LegacyParseError,
    _Archive,
    _FIRST_DIB_OBJECT,
    _FIRST_V4,
    _R,
    _READERS,
    _STR_MARKER,
    _bootstrap_two_materials,
    _drawbase,
    _early_preamble,
    _is_class_ref,
    _preamble,
    _probe_layer_anchor_bases,
    _read_entity_list,
    _reanchor_on_string_marker,
    _retry_count_after_v20_filler,
    _skip_pid,
    _walk_model,
    is_legacy,
)
from .provenance import (
    ProvenanceReport,
    ProvenanceSource,
    _PATH_KINDS,
    _SKETCHUP_BUILTIN_DICTS,
    _json_safe,
    _parse_xml_attribute_dictionaries,
    _provenance_classic,
    _read_classic_scene_shadow_infos,
    _scan_classic_styles_and_watermarks,
    provenance_report,
)

__all__ = [
    "DEFAULT_SCRUB_CATEGORIES",
    "OPTIONAL_SCRUB_CATEGORIES",
    "ALL_SCRUB_CATEGORIES",
    "ScrubActionItem",
    "ArchiveEntryDiff",
    "ScrubResult",
    "scrub",
]

DEFAULT_SCRUB_CATEGORIES: Tuple[str, ...] = (
    "contributor",
    "paths",
    "definition-load-times",
)
OPTIONAL_SCRUB_CATEGORIES: Tuple[str, ...] = (
    "location",
    "history",
    "guids",
    "plugin-dictionaries",
    "warehouse",
)
ALL_SCRUB_CATEGORIES: Tuple[str, ...] = (
    *DEFAULT_SCRUB_CATEGORIES,
    *OPTIONAL_SCRUB_CATEGORIES,
)

_CATEGORY_ALIASES: Dict[str, str] = {
    "contributor": "contributor",
    "contributors": "contributor",
    "contributor-record": "contributor",
    "contributor_record": "contributor",
    "paths": "paths",
    "path": "paths",
    "definition-load-times": "definition-load-times",
    "definition_load_times": "definition-load-times",
    "definition-load-time": "definition-load-times",
    "load-times": "definition-load-times",
    "location": "location",
    "geolocation": "location",
    "geo-location": "location",
    "history": "history",
    "save-history": "history",
    "save_history": "history",
    "guids": "guids",
    "guid": "guids",
    "plugin-dictionaries": "plugin-dictionaries",
    "plugin_dictionaries": "plugin-dictionaries",
    "plugin-dictionary": "plugin-dictionaries",
    "plugins": "plugin-dictionaries",
    "warehouse": "warehouse",
    "3dwarehouse": "warehouse",
    "warehouse-dictionaries": "warehouse",
    "all": "all",
}


# ── Result data structures ───────────────────────────────────────────────


@dataclass(frozen=True)
class ScrubActionItem:
    """One provenance item removed, kept, or left unremoved during ``scrub``."""

    kind: str
    value: Any
    source: ProvenanceSource
    after: Any = None
    reason: str = ""
    hint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "kind": self.kind,
            "value": _json_safe(self.value),
            "source": self.source.to_dict(),
        }
        if self.after is not None:
            out["after"] = _json_safe(self.after)
        if self.reason:
            out["reason"] = self.reason
        if self.hint:
            out["hint"] = self.hint
        return out


@dataclass(frozen=True)
class ArchiveEntryDiff:
    """Byte-size change for one modified ZIP entry in a 2021+ VFF archive."""

    name: str
    before_bytes: int
    after_bytes: int
    delta_bytes: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "before_bytes": self.before_bytes,
            "after_bytes": self.after_bytes,
            "delta_bytes": self.delta_bytes,
        }


@dataclass(frozen=True)
class ScrubResult:
    """Summary of everything removed, kept, or left untouched by :func:`scrub`."""

    source_file: str
    output_file: str
    format: str
    dry_run: bool
    categories: Tuple[str, ...]
    removed: Tuple[ScrubActionItem, ...]
    kept: Tuple[ScrubActionItem, ...]
    not_removed: Tuple[ScrubActionItem, ...]
    changed_archive_entries: Tuple[ArchiveEntryDiff, ...] = ()
    changed_byte_ranges: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_file": self.source_file,
            "output_file": self.output_file,
            "format": self.format,
            "dry_run": self.dry_run,
            "categories": list(self.categories),
            "removed_count": len(self.removed),
            "kept_count": len(self.kept),
            "not_removed_count": len(self.not_removed),
            "removed": [it.to_dict() for it in self.removed],
            "kept": [it.to_dict() for it in self.kept],
            "not_removed": [it.to_dict() for it in self.not_removed],
            "changed_archive_entries": [
                e.to_dict() for e in self.changed_archive_entries
            ],
            "changed_byte_ranges": self.changed_byte_ranges,
        }

    def format_text(self) -> str:
        lines: List[str] = [
            f"Source:           {self.source_file}",
            f"Output:           {self.output_file}"
            + (" (dry run - not written)" if self.dry_run else ""),
            f"Format:           {self.format}",
            f"Active categories:{' ' + ', '.join(self.categories) if self.categories else ' (none)'}",
        ]
        if self.format == "vff":
            if self.changed_archive_entries:
                lines.append(
                    f"Archive changes:  {len(self.changed_archive_entries)} entry(s) modified"
                )
                for ch in self.changed_archive_entries:
                    lines.append(
                        f"  - {ch.name}: {ch.before_bytes} -> {ch.after_bytes} bytes ({ch.delta_bytes:+d})"
                    )
            else:
                lines.append("Archive changes:  0 entries modified")
        else:
            lines.append(f"Byte changes:     {self.changed_byte_ranges} byte range(s) modified")

        lines.append("")
        lines.append(f"Removed ({len(self.removed)}):")
        if self.removed:
            for it in self.removed:
                arrow = f" -> {it.after!r}" if it.after is not None else ""
                lines.append(
                    f"  - [{it.kind}] {it.value!r}{arrow}  [{it.source.format_short()}]"
                )
        else:
            lines.append("  (none)")

        if self.not_removed:
            lines.append("")
            lines.append(f"Not removed ({len(self.not_removed)}):")
            for it in self.not_removed:
                lines.append(
                    f"  - [{it.kind}] {it.value!r} ({it.reason})  [{it.source.format_short()}]"
                )

        lines.append("")
        lines.append(f"Kept ({len(self.kept)}):")
        if self.kept:
            for it in self.kept:
                hint_note = f" ({it.hint})" if it.hint else ""
                lines.append(
                    f"  - [{it.kind}] {it.value!r}{hint_note}  [{it.source.format_short()}]"
                )
        else:
            lines.append("  (none)")
        return "\n".join(lines)


# ── Category & basename helpers ──────────────────────────────────────────


def _parse_category_tokens(
    raw: Optional[Iterable[str] | str], flag_name: str
) -> Tuple[Set[str], Set[str]]:
    """Return ``(resolved_categories, explicit_non_all_categories)``."""
    if raw is None:
        return set(), set()
    if isinstance(raw, str):
        tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    else:
        tokens = []
        for elem in raw:
            if not isinstance(elem, str):
                raise ValueError(f"{flag_name} items must be strings, got {type(elem).__name__}")
            for part in elem.split(","):
                part = part.strip()
                if part:
                    tokens.append(part)
    resolved: Set[str] = set()
    explicit: Set[str] = set()
    for tok in tokens:
        canon = _CATEGORY_ALIASES.get(tok.lower())
        if canon is None:
            valid = ", ".join((*ALL_SCRUB_CATEGORIES, "all"))
            raise ValueError(f"Unknown {flag_name} category {tok!r}; valid categories: {valid}")
        if canon == "all":
            resolved.update(ALL_SCRUB_CATEGORIES)
        else:
            resolved.add(canon)
            explicit.add(canon)
    return resolved, explicit


def _resolve_active_categories(
    remove: Optional[Iterable[str] | str],
    keep: Optional[Iterable[str] | str],
) -> Tuple[str, ...]:
    rem_set, rem_explicit = _parse_category_tokens(remove, "remove")
    keep_set, keep_explicit = _parse_category_tokens(keep, "keep")
    overlap = rem_explicit & keep_explicit
    if overlap:
        both = ", ".join(sorted(overlap))
        raise ValueError(f"Categories specified in both remove and keep: {both}")
    active = (set(DEFAULT_SCRUB_CATEGORIES) | rem_set) - keep_set
    return tuple(cat for cat in ALL_SCRUB_CATEGORIES if cat in active)


_CLASSIFICATION_FILE_EXTS = frozenset({".skc", ".xsd", ".xml", ".zip"})


def _scrub_basename(raw_path: str) -> str:
    """Reduce *raw_path* to its bare filename, matching ``SUTextureGetFileName``.

    Returns ``""`` when *raw_path* ends with a directory separator and has no
    trailing filename component.
    """
    if not raw_path:
        return ""
    p = raw_path
    if p.rstrip().endswith(("/", "\\")):
        return ""
    low = p.strip().lower()
    if low.startswith("file:///"):
        p = unquote(p.strip()[8:])
        if p.endswith(("/", "\\")):
            return ""
    elif low.startswith("file://"):
        p = unquote(p.strip()[7:])
        if p.endswith(("/", "\\")):
            return ""
        # file://server/share/dir/file.png -> strip server/share
        segs = [s for s in re.split(r"[\\/]+", p) if s]
        return segs[-1] if len(segs) >= 3 else ""

    # UNC share: \\server\share\... or //server/share/...
    m_unc = re.match(r"^(?:\\\\|//)[^\\/\s]+[\\/][^\\/\s]+(?:[\\/](.*))?$", p)
    if m_unc:
        tail = m_unc.group(1) or ""
        if tail.endswith(("/", "\\")):
            return ""
        segs = [s for s in re.split(r"[\\/]+", tail) if s]
        return segs[-1] if segs else ""

    # Strip leading Windows drive letter (e.g. C:\... or C:file.png)
    if len(p) >= 2 and p[0].isalpha() and p[1] == ":":
        p = p[2:]

    if "/" not in p and "\\" not in p:
        return p if p == raw_path else p

    segs = [s for s in re.split(r"[\\/]+", p) if s]
    return segs[-1] if segs else ""


def _scrub_classification_path(raw_path: str) -> str:
    """Reduce a loaded classification schema path to its schema filename (e.g.
    ``'IFC 2x3.skc'``) when one is present, or ``''`` when the record stores a
    directory path without a filename (SketchUp writes the parent folder in
    ``0502 > 8467 > 8567`` and ``CSchemaZipFile.path``).
    """
    bp = _scrub_basename(raw_path)
    if not bp:
        return ""
    if pathlib.PurePosixPath(bp).suffix.lower() in _CLASSIFICATION_FILE_EXTS:
        return bp
    return ""


def _should_remove_dict(dict_name: str, active: Set[str]) -> bool:
    if dict_name == "ModelProperties":
        return False
    if dict_name == "GSU_ContributorsInfo":
        return "contributor" in active
    if dict_name in ("GeoReference", "TempShadowInfo"):
        return "location" in active
    if dict_name.lower() == "3dwarehouse":
        return "warehouse" in active
    if dict_name not in _SKETCHUP_BUILTIN_DICTS:
        return "plugin-dictionaries" in active
    return False


# ── VFF (2021+) raw ZIP & surgical TLV editing ──────────────────────────


@dataclass
class _RawZipMember:
    name: str
    version_made_by: int
    central_version_needed: int
    local_version_needed: int
    flag: int
    method: int
    mod_time: int
    mod_date: int
    crc: int
    uncompressed_size: int
    raw_compressed: bytes
    uncompressed: bytes
    local_extra: bytes
    central_extra: bytes
    comment: bytes
    disk_num_start: int
    internal_attr: int
    external_attr: int


def _needs_vff_decompress(name: str) -> bool:
    return (
        name == "meta/meta.dat"
        or name == "model.dat"
        or (name.startswith("materials/") and name.endswith("/material.xml"))
        or (name.startswith("styles/") and name.endswith("/style.xml"))
    )


def _find_eocd(data: bytes) -> int:
    max_back = min(len(data), 22 + 65535)
    pos = data.rfind(ZIP_END, len(data) - max_back, len(data))
    if pos < 0 or pos + _END.size > len(data):
        raise SkpParseError("Invalid ZIP container: missing end-of-central-directory", stage="zip_extract")
    return pos


def _read_raw_vff_zip(
    data: bytes, zip_offset: int, *, decompress_all: bool = True
) -> Tuple[List[_RawZipMember], bytes]:
    """Read the embedded ZIP preserving every entry's raw compressed stream and metadata."""
    eocd_pos = _find_eocd(data)
    (
        _sig,
        _disk,
        _cd_disk,
        _disk_entries,
        total_entries,
        cd_size,
        cd_rel_offset,
        comment_len,
    ) = _END.unpack_from(data, eocd_pos)
    archive_comment = data[eocd_pos + _END.size : eocd_pos + _END.size + comment_len]
    # Central directory offset may be relative to zip_offset (standard SketchUp VFF) or file start
    cd_start = zip_offset + cd_rel_offset
    if data[cd_start : cd_start + 4] != ZIP_CENTRAL and data[cd_rel_offset : cd_rel_offset + 4] == ZIP_CENTRAL:
        cd_start = cd_rel_offset
        offset_base = 0
    else:
        offset_base = zip_offset

    members: List[_RawZipMember] = []
    pos = cd_start
    cd_end = cd_start + cd_size
    for _ in range(total_entries):
        if pos + _CENTRAL.size > cd_end or data[pos : pos + 4] != ZIP_CENTRAL:
            raise SkpParseError("Malformed ZIP central directory", stage="zip_extract")
        (
            _csig,
            ver_made,
            c_ver_needed,
            c_flag,
            c_method,
            c_mtime,
            c_mdate,
            c_crc,
            c_comp_size,
            c_uncomp_size,
            c_name_len,
            c_extra_len,
            c_comment_len,
            disk_start,
            int_attr,
            ext_attr,
            rel_lh_off,
        ) = _CENTRAL.unpack_from(data, pos)
        name_bytes = data[pos + _CENTRAL.size : pos + _CENTRAL.size + c_name_len]
        c_extra = data[
            pos + _CENTRAL.size + c_name_len : pos + _CENTRAL.size + c_name_len + c_extra_len
        ]
        c_comment = data[
            pos
            + _CENTRAL.size
            + c_name_len
            + c_extra_len : pos
            + _CENTRAL.size
            + c_name_len
            + c_extra_len
            + c_comment_len
        ]
        pos += _CENTRAL.size + c_name_len + c_extra_len + c_comment_len

        lh_pos = offset_base + rel_lh_off
        if lh_pos + _LOCAL.size > len(data) or data[lh_pos : lh_pos + 4] != ZIP_LOCAL:
            raise SkpParseError("Malformed ZIP local file header", stage="zip_extract")
        (
            _lsig,
            l_ver_needed,
            _l_flag,
            _l_method,
            _l_mtime,
            _l_mdate,
            _l_crc,
            _l_comp_size,
            _l_uncomp_size,
            l_name_len,
            l_extra_len,
        ) = _LOCAL.unpack_from(data, lh_pos)
        l_extra_start = lh_pos + _LOCAL.size + l_name_len
        l_extra = data[l_extra_start : l_extra_start + l_extra_len]
        body_start = l_extra_start + l_extra_len
        body_end = body_start + c_comp_size
        if body_end > len(data):
            raise SkpParseError("Truncated ZIP entry payload", stage="zip_extract")
        raw_comp = data[body_start:body_end]
        entry_name = name_bytes.decode("utf-8")
        if decompress_all or _needs_vff_decompress(entry_name):
            try:
                uncomp = decompress_entry(raw_comp, c_method)
            except Exception as exc:
                raise SkpParseError(f"Invalid ZIP entry stream: {exc}", stage="zip_extract") from exc
            if (zlib.crc32(uncomp) & 0xFFFFFFFF) != c_crc or len(uncomp) != c_uncomp_size:
                raise SkpParseError("ZIP entry CRC or size mismatch", stage="zip_extract")
        else:
            uncomp = b""

        members.append(
            _RawZipMember(
                name=entry_name,
                version_made_by=ver_made,
                central_version_needed=c_ver_needed,
                local_version_needed=l_ver_needed,
                flag=c_flag,
                method=c_method,
                mod_time=c_mtime,
                mod_date=c_mdate,
                crc=c_crc,
                uncompressed_size=c_uncomp_size,
                raw_compressed=raw_comp,
                uncompressed=uncomp,
                local_extra=l_extra,
                central_extra=c_extra,
                comment=c_comment,
                disk_num_start=disk_start,
                internal_attr=int_attr,
                external_attr=ext_attr,
            )
        )
    return members, archive_comment


def _compress_like_member(data: bytes, member: _RawZipMember) -> Tuple[bytes, int, int]:
    """Compress *data* matching *member*'s original ZIP method and flag word."""
    clean_flag = member.flag & ~0x0008
    if member.method == 0:
        return data, 0, clean_flag
    level = 9 if clean_flag == 0x0002 else 1
    comp = zlib.compressobj(level, zlib.DEFLATED, -15)
    return comp.compress(data) + comp.flush(), 8, clean_flag


def _write_raw_vff_zip(members: Sequence[_RawZipMember], archive_comment: bytes) -> bytes:
    out = bytearray()
    central = bytearray()
    for m in members:
        name_b = m.name.encode("utf-8")
        rel_offset = len(out)
        out += _LOCAL.pack(
            int.from_bytes(ZIP_LOCAL, "little"),
            m.local_version_needed,
            m.flag,
            m.method,
            m.mod_time,
            m.mod_date,
            m.crc,
            len(m.raw_compressed),
            m.uncompressed_size,
            len(name_b),
            len(m.local_extra),
        )
        out += name_b
        out += m.local_extra
        out += m.raw_compressed

        central += _CENTRAL.pack(
            int.from_bytes(ZIP_CENTRAL, "little"),
            m.version_made_by,
            m.central_version_needed,
            m.flag,
            m.method,
            m.mod_time,
            m.mod_date,
            m.crc,
            len(m.raw_compressed),
            m.uncompressed_size,
            len(name_b),
            len(m.central_extra),
            len(m.comment),
            m.disk_num_start,
            m.internal_attr,
            m.external_attr,
            rel_offset,
        )
        central += name_b
        central += m.central_extra
        central += m.comment

    cd_offset = len(out)
    out += central
    out += _END.pack(
        int.from_bytes(ZIP_END, "little"),
        0,
        0,
        len(members),
        len(members),
        len(central),
        cd_offset,
        len(archive_comment),
    )
    out += archive_comment
    return bytes(out)


def _compute_vff_header_word(
    members: Sequence[_RawZipMember],
    orig_header_word: Optional[int] = None,
    orig_crcs: Optional[Sequence[int]] = None,
    meta_unchanged: bool = False,
) -> Optional[int]:
    """Compute SketchUp's VFF header integrity word across Desktop (mi=2), SDK (mi=0),
    and single-thumbnail (mi=1) archive layouts."""
    mi = next((i for i, m in enumerate(members) if m.name == "meta/meta.dat"), None)
    if mi is None:
        return None
    meta = members[mi].uncompressed
    if len(meta) < 4:
        return None
    n = len(members)
    k = (n + 1) // 2
    words = [
        m.crc if idx % 2 == 0 else (m.crc - 42) & 0xFFFFFFFF
        for idx, m in enumerate(members)
    ]
    evens = words[0::2]
    odds = words[1::2]
    if mi not in (0, 2) and meta_unchanged and orig_header_word is not None and orig_crcs is not None:
        orig_words = [
            c if idx % 2 == 0 else (c - 42) & 0xFFFFFFFF
            for idx, c in enumerate(orig_crcs)
        ]
        o_evens = orig_words[0::2]
        o_odds = orig_words[1::2]
        tpos = (mi // 2) if (mi % 2 == 0) else (len(o_evens) + mi // 2)
        flat_orig = o_evens + o_odds
        prefix = meta + b"".join(struct.pack("<I", w) for w in flat_orig[:tpos])
        suffix = b"".join(struct.pack("<I", w) for w in flat_orig[tpos + 1 :])
        reg_before = _crc_register(prefix, 0xFFFFFFFF)
        reg_after = orig_header_word ^ 0xFFFFFFFF
        for b in reversed(suffix):
            reg_after = _rewind_register_byte(reg_after, b)
        cur = reg_after
        for _ in range(4):
            cur = _rewind_register_byte(cur, 0)
        w_meta = (cur ^ reg_before) & 0xFFFFFFFF
        flat_new = evens + odds
        flat_new[tpos] = w_meta
        tbl = b"".join(struct.pack("<I", w) for w in flat_new)
        return zlib.crc32(meta + tbl) & 0xFFFFFFFF
    if mi == 0:
        evens[0] = (~_history_constant(k + 1)) & 0xFFFFFFFF
        tbl = b"".join(struct.pack("<I", w) for w in evens + odds)
        return zlib.crc32(meta + tbl) & 0xFFFFFFFF
    if mi == 2:
        evens[1] = (_history_constant(k) ^ _crc_register(meta[-4:])) & 0xFFFFFFFF
        tbl = b"".join(struct.pack("<I", w) for w in evens + odds)
        return zlib.crc32(meta[:-4] + tbl) & 0xFFFFFFFF
    # General fallback for unusual meta_index layouts when meta/meta.dat changed
    if mi % 2 == 0:
        evens[mi // 2] = (_history_constant(k) ^ _crc_register(meta[-4:])) & 0xFFFFFFFF
    else:
        odds[mi // 2] = (_history_constant(k) ^ _crc_register(meta[-4:])) & 0xFFFFFFFF
    tbl = b"".join(struct.pack("<I", w) for w in evens + odds)
    return zlib.crc32(meta[:-4] + tbl) & 0xFFFFFFFF


def _splice_tlv(
    buf: bytes,
    start: int,
    end: int,
    transform: Callable[[int, bytes, int, int], Optional[bytes]],
) -> bytes:
    """Walk flat TLV records in ``buf[start:end]`` and splice only modified records.

    ``transform(tag_u16, buf, body_start, body_end)`` returns:
    - ``None``: copy ``buf[rec_start:rec_end]`` verbatim;
    - ``b"__DELETE__"`` sentinel (``_DELETE_RECORD``): omit this record completely;
    - ``bytes``: emit ``tag_u16 + len(new_payload) + new_payload``.
    """
    out: Optional[bytearray] = None
    pos = start
    last_copied = start
    while pos + 6 <= end:
        tag_u16 = struct.unpack_from("<H", buf, pos)[0]
        sz = read_u32(buf, pos + 2)
        body_start = pos + 6
        rec_end = body_start + sz
        if rec_end > end:
            break
        replacement = transform(tag_u16, buf, body_start, rec_end)
        if replacement is not None:
            if out is None:
                out = bytearray(buf[start:pos])
            else:
                out += buf[last_copied:pos]
            if replacement is not _DELETE_RECORD:
                out += struct.pack("<HI", tag_u16, len(replacement))
                out += replacement
            last_copied = rec_end
        pos = rec_end
    if out is None:
        return buf[start:end]
    out += buf[last_copied:end]
    return bytes(out)


_DELETE_RECORD = b"__OPENSKP_DELETE_TLV_RECORD__"


def _clear_9065_place(tag: int, buf: bytes, b0: int, b1: int) -> Optional[bytes]:
    """Clear the place in a ``9065`` ShadowInfo record, of the model or of a scene."""

    def xform(st: int, sb: bytes, a0: int, a1: int) -> Optional[bytes]:
        if st in (0x6593, 0x6594) and a1 > a0:
            return b""
        if st in (0x6595, 0x6596, 0x6597) and (a1 - a0) == 8:
            if struct.unpack_from("<d", sb, a0)[0] != 0.0:
                return struct.pack("<d", 0.0)
        if st == 0x6598 and (a1 - a0) == 24:
            north_y = struct.pack("<3d", 0.0, 1.0, 0.0)  # +Y, north angle 0
            if sb[a0:a1] != north_y:
                return north_y
        return None

    return _splice_tlv(buf, b0, b1, xform) if tag == 0x6590 else None


def _b336_name(buf: bytes, b0: int, b1: int) -> Optional[str]:
    pos = b0
    while pos + 6 <= b1:
        t = struct.unpack_from("<H", buf, pos)[0]
        sz = read_u32(buf, pos + 2)
        nxt = pos + 6 + sz
        if nxt > b1:
            break
        if t == 0x36B4:  # B436
            return buf[pos + 6 : nxt].decode("utf-8", errors="replace")
        pos = nxt
    return None


def _splice_dc05_dicts(buf: bytes, b0: int, b1: int, active: Set[str]) -> Optional[bytes]:
    """Remove targeted ``B336`` dictionaries inside a ``DC05`` payload while keeping
    ``DE05`` and any sibling attribute records (such as ``1027`` face UV matrices).
    """
    slice_bytes = buf[b0:b1]
    if b"\xb3\x36" not in slice_bytes or b"\xb4\x36" not in slice_bytes:
        return None

    pos = b0
    if b1 - b0 >= 6 and buf[b0 : b0 + 2] == b"\xde\x05":
        id_len = read_u32(buf, b0 + 2)
        if b0 + 6 + id_len <= b1:
            pos = b0 + 6 + id_len

    changed = False

    def xform_b236_child(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        nonlocal changed
        if tag_u16 == 0x36B3:  # B336
            dname = _b336_name(b, s0, s1)
            if dname is not None and _should_remove_dict(dname, active):
                changed = True
                return _DELETE_RECORD
        return None

    def xform_b136_child(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        if tag_u16 == 0x36B2:  # B236
            res = _splice_tlv(b, s0, s1, xform_b236_child)
            if res != b[s0:s1]:
                return _DELETE_RECORD if len(res) == 0 else res
        return None

    def xform_dd05_child(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        if tag_u16 == 0x36B1:  # B136
            res = _splice_tlv(b, s0, s1, xform_b136_child)
            if res != b[s0:s1]:
                return _DELETE_RECORD if len(res) == 0 else res
        return None

    def xform_dc05_tail(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        if tag_u16 == 0x05DD:  # DD05
            res = _splice_tlv(b, s0, s1, xform_dd05_child)
            if res != b[s0:s1]:
                return _DELETE_RECORD if len(res) == 0 else res
        return None

    new_tail = _splice_tlv(buf, pos, b1, xform_dc05_tail)
    if not changed:
        return None
    return buf[b0:pos] + new_tail


def _splice_d007_dicts(buf: bytes, b0: int, b1: int, active: Set[str]) -> Optional[bytes]:
    if b"\xb3\x36" not in buf[b0:b1]:
        return None

    def xform(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        if tag_u16 == 0x05DC:  # DC05
            return _splice_dc05_dicts(b, s0, s1, active)
        return None

    res = _splice_tlv(buf, b0, b1, xform)
    return None if res == buf[b0:b1] else res


def _splice_entity_with_d007(buf: bytes, b0: int, b1: int, active: Set[str]) -> Optional[bytes]:
    if b"\xb3\x36" not in buf[b0:b1]:
        return None

    def xform(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        if tag_u16 == 0x07D0:  # D007
            return _splice_d007_dicts(b, s0, s1, active)
        if tag_u16 == 0x59D8:  # D859 (dimension head wrapping D007)
            return _splice_entity_with_d007(b, s0, s1, active)
        if tag_u16 in (0x1D4C, 0x1F40, 0x1964):  # 4C1D group, 401F image, 6419 instance
            return _splice_entity_with_d007(b, s0, s1, active)
        return None

    res = _splice_tlv(buf, b0, b1, xform)
    return None if res == buf[b0:b1] else res


def _splice_8813_container(buf: bytes, b0: int, b1: int, active: Set[str]) -> Optional[bytes]:
    any_dict_cat = bool(
        active & {"contributor", "location", "warehouse", "plugin-dictionaries"}
    )
    if not any_dict_cat or b"\xb3\x36" not in buf[b0:b1]:
        return None

    pool_item_tags = {
        0x138B: 0x0DAC,  # 8B13 -> AC0D face
        0x138A: 0x0BB8,  # 8A13 -> B80B edge
        0x138C: 0x1964,  # 8C13 -> 6419 instance
        0x138D: 0x1D4C,  # 8D13 -> 4C1D group
        0x1390: 0x1F40,  # 9013 -> 401F image
        0x1398: 0x55F0,  # 9813 -> F055 text
        0x1399: 0x5BCC,  # 9913 -> CC5B dimension
        0x1393: 0x445C,  # 9313 -> 5C44 section plane
    }

    def xform(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
        if tag_u16 == 0x07D0:  # Container's own D007
            return _splice_d007_dicts(b, s0, s1, active)
        item_tag = pool_item_tags.get(tag_u16)
        if item_tag is not None and b.find(b"\xb3\x36", s0, s1) >= 0:
            res = _splice_tlv(
                b,
                s0,
                s1,
                lambda itag, ib, i0, i1, expected=item_tag: (
                    _splice_entity_with_d007(ib, i0, i1, active)
                    if itag == expected
                    else None
                ),
            )
            return None if res == b[s0:s1] else res
        return None

    res = _splice_tlv(buf, b0, b1, xform)
    return None if res == buf[b0:b1] else res


def _patch_material_xml_bytes(
    xml_bytes: bytes, new_basename: str
) -> Tuple[Optional[bytes], Optional[str]]:
    """Replace only ``textureFilename="..."`` inside ``material.xml``."""
    escaped = _xml_escape(new_basename, {'"': "&quot;", "'": "&apos;"})
    pattern = re.compile(rb'(<(?:[A-Za-z0-9_]+:)?texture\b[^>]*?\btextureFilename\s*=\s*)(["\'])(.*?)\2', re.DOTALL)
    m = pattern.search(xml_bytes)
    if m is None:
        return None, "could not locate textureFilename attribute in material.xml"
    quote = m.group(2)
    patched = xml_bytes[: m.start(3)] + escaped.encode("utf-8") + xml_bytes[m.end(3) :]
    try:
        root = ET.fromstring(patched)
        mat_ns = {"mat": "http://sketchup.google.com/schemas/sketchup/1.0/material"}
        tex_el = root.find(".//mat:texture", mat_ns)
        if tex_el is None or (tex_el.get("textureFilename") or "") != new_basename:
            return None, "patched material.xml did not round-trip textureFilename cleanly"
    except (ET.ParseError, DefusedXmlException) as exc:
        return None, f"patched material.xml failed XML validation: {exc}"
    return (patched if quote in (b'"', b"'") else None), None


_XML_TOKEN_RE = re.compile(
    rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<(/?)([A-Za-z_][A-Za-z0-9_:.-]*)((?:[^<>\"'/]|\"[^\"]*\"|'[^']*'|/(?!>))*)(/?)>",
    re.DOTALL,
)
_XML_NAME_ATTR_RE = re.compile(rb'(?<=\s)name\s*=\s*(["\'])(.*?)\1', re.DOTALL)
_XML_COUNT_ATTR_RE = re.compile(rb'((?<=\s)count\s*=\s*)(["\'])\d+\2')


def _decode_raw_xml_attr_bytes(quote: bytes, raw_val: bytes) -> str:
    el = ET.fromstring(b"<x v=" + quote + raw_val + quote + b"/>")
    return el.get("v") or ""


def _expand_xml_line_bounds(buf: bytes, start: int, end: int) -> Tuple[int, int]:
    s = start
    while s > 0 and buf[s - 1] in (0x20, 0x09):
        s -= 1
    e = end
    n = len(buf)
    while e < n and buf[e] in (0x20, 0x09):
        e += 1
    if e < n and buf[e] == 0x0D:
        e += 1
    if e < n and buf[e] == 0x0A:
        e += 1
    return s, e


def _scan_top_xml_attr_dicts_blocks(
    xml_bytes: bytes,
) -> Optional[List[Tuple[int, int, int, int, List[Tuple[int, int, str]]]]]:
    """Locate outer ``<AttributeDictionaries>`` blocks and their direct ``<AttributeDictionary>`` children."""
    blocks: List[Tuple[int, int, int, int, List[Tuple[int, int, str]]]] = []
    dicts_depth = 0
    dict_depth = 0
    outer_open: Optional[Tuple[int, int]] = None
    cur_child_start = 0
    cur_child_name: Optional[str] = None
    children: List[Tuple[int, int, str]] = []

    for m in _XML_TOKEN_RE.finditer(xml_bytes):
        qname = m.group(2)
        if qname is None:
            continue
        is_close = m.group(1) == b"/"
        is_self = m.group(4) == b"/"
        attrs_b = m.group(3) or b""
        local = qname.split(b":", 1)[-1]

        if local == b"AttributeDictionaries":
            if not is_close and not is_self:
                if dicts_depth == 0:
                    outer_open = (m.start(), m.end())
                    children = []
                    dict_depth = 0
                dicts_depth += 1
            elif is_close:
                if dicts_depth <= 0:
                    return None
                dicts_depth -= 1
                if dicts_depth == 0 and outer_open is not None:
                    blocks.append(
                        (outer_open[0], outer_open[1], m.start(), m.end(), children)
                    )
                    outer_open = None
                    children = []
        elif local == b"AttributeDictionary" and dicts_depth >= 1:
            if not is_close and not is_self:
                if dicts_depth == 1 and dict_depth == 0:
                    cur_child_start = m.start()
                    cur_child_name = None
                    nm = _XML_NAME_ATTR_RE.search(b" " + attrs_b)
                    if nm is not None:
                        try:
                            cur_child_name = _decode_raw_xml_attr_bytes(
                                nm.group(1), nm.group(2)
                            )
                        except (ET.ParseError, DefusedXmlException):
                            cur_child_name = None
                dict_depth += 1
            elif not is_close and is_self:
                if dicts_depth == 1 and dict_depth == 0:
                    nm = _XML_NAME_ATTR_RE.search(b" " + attrs_b)
                    cname = None
                    if nm is not None:
                        try:
                            cname = _decode_raw_xml_attr_bytes(nm.group(1), nm.group(2))
                        except (ET.ParseError, DefusedXmlException):
                            cname = None
                    if cname is None:
                        return None
                    children.append((m.start(), m.end(), cname))
            elif is_close:
                if dict_depth <= 0:
                    return None
                dict_depth -= 1
                if dicts_depth == 1 and dict_depth == 0:
                    if cur_child_name is None:
                        return None
                    children.append((cur_child_start, m.end(), cur_child_name))

    if dicts_depth != 0 or dict_depth != 0:
        return None
    return blocks


def _patch_material_xml_dicts(
    xml_bytes: bytes, active: Set[str]
) -> Tuple[Optional[bytes], List[Tuple[str, str]]]:
    """Remove targeted ``<AttributeDictionary>`` blocks inside ``material.xml``."""
    mat_ns = {"mat": "http://sketchup.google.com/schemas/sketchup/1.0/material"}
    try:
        root = ET.fromstring(xml_bytes)
    except (ET.ParseError, DefusedXmlException) as exc:
        return None, [("*", f"material.xml failed XML parse: {exc}")]
    mat_el = root.find(".//mat:material", mat_ns)
    if mat_el is None:
        return None, []
    tex_el = mat_el.find("mat:texture", mat_ns)
    orig_mat_dicts = _parse_xml_attribute_dictionaries(mat_el)
    orig_tex_dicts = _parse_xml_attribute_dictionaries(tex_el) if tex_el is not None else {}
    remove_names = [
        dname
        for dname in list(orig_mat_dicts) + [k for k in orig_tex_dicts if k not in orig_mat_dicts]
        if _should_remove_dict(dname, active)
    ]
    if not remove_names:
        return None, []
    kept_mat_dicts = {
        k: v for k, v in orig_mat_dicts.items() if not _should_remove_dict(k, active)
    }
    kept_tex_dicts = {
        k: v for k, v in orig_tex_dicts.items() if not _should_remove_dict(k, active)
    }

    blocks = _scan_top_xml_attr_dicts_blocks(xml_bytes)
    if not blocks:
        return None, [
            (dname, "could not locate AttributeDictionaries block in material.xml")
            for dname in remove_names
        ]

    splices: List[Tuple[int, int, bytes]] = []
    for o_s0, o_s1, _c_s0, c_s1, children in blocks:
        rem_children = [ch for ch in children if _should_remove_dict(ch[2], active)]
        if not rem_children:
            continue
        kept_children = [ch for ch in children if not _should_remove_dict(ch[2], active)]
        if not kept_children:
            bs, be = _expand_xml_line_bounds(xml_bytes, o_s0, c_s1)
            splices.append((bs, be, b""))
        else:
            open_tag = _XML_COUNT_ATTR_RE.sub(
                lambda mc, kc=len(kept_children): (
                    mc.group(1) + mc.group(2) + str(kc).encode("ascii") + mc.group(2)
                ),
                xml_bytes[o_s0:o_s1],
                count=1,
            )
            if open_tag != xml_bytes[o_s0:o_s1]:
                splices.append((o_s0, o_s1, open_tag))
            prev_rem_end = -1
            for cs, ce, _cn in rem_children:
                rs, re_ = _expand_xml_line_bounds(xml_bytes, cs, ce)
                if rs < prev_rem_end:
                    rs = prev_rem_end
                prev_rem_end = re_
                splices.append((rs, re_, b""))

    if not splices:
        return None, [
            (dname, "could not match targeted AttributeDictionary block in material.xml")
            for dname in remove_names
        ]

    splices.sort(key=lambda x: (x[0], x[1]))
    out = bytearray()
    cur = 0
    for s0, s1, rep in splices:
        if s0 < cur:
            return None, [
                (dname, "overlapping XML splice ranges in material.xml")
                for dname in remove_names
            ]
        out += xml_bytes[cur:s0]
        out += rep
        cur = s1
    out += xml_bytes[cur:]
    patched = bytes(out)

    try:
        new_root = ET.fromstring(patched)
        new_mat_el = new_root.find(".//mat:material", mat_ns)
        new_tex_el = new_mat_el.find("mat:texture", mat_ns) if new_mat_el is not None else None
        after_mat = _parse_xml_attribute_dictionaries(new_mat_el) if new_mat_el is not None else None
        after_tex = _parse_xml_attribute_dictionaries(new_tex_el) if new_tex_el is not None else {}
        if new_mat_el is None or after_mat != kept_mat_dicts or after_tex != kept_tex_dicts:
            return None, [
                (dname, "patched material.xml did not round-trip kept AttributeDictionaries cleanly")
                for dname in remove_names
            ]
    except (ET.ParseError, DefusedXmlException) as exc:
        return None, [
            (dname, f"patched material.xml failed XML validation: {exc}")
            for dname in remove_names
        ]
    return patched, []


_XML_CHUNK_RE = re.compile(
    rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<[A-Za-z_][A-Za-z0-9_:.-]*(?:\s+(?:[^<>\"']|\"[^\"]*\"|'[^']*')*)?\s*/?>",
    re.DOTALL,
)
_STYLE_XML_FILENAME_ATTR_RE = re.compile(
    rb'((?<=\s)(?:[A-Za-z0-9_]+:)?(?:info_filename|filename)\s*=\s*)(["\'])(.*?)\2',
    re.DOTALL,
)


def _patch_style_xml_bytes(
    xml_bytes: bytes,
) -> Tuple[Optional[bytes], List[Tuple[str, str]]]:
    """Shorten ``@info_filename`` and ``@filename`` attributes inside ``style.xml``."""
    try:
        sroot = ET.fromstring(xml_bytes)
    except (ET.ParseError, DefusedXmlException):
        return None, []

    targets: List[Tuple[str, str, str]] = []
    for el in sroot.iter():
        elem_local = el.tag.split("}", 1)[-1]
        for ak, av in el.attrib.items():
            attr_local = ak.split("}", 1)[-1]
            if attr_local in ("info_filename", "filename") and av:
                if _scrub_basename(av) != av:
                    targets.append((elem_local, attr_local, av))
    if not targets:
        return None, []

    changed = False

    def _repl_attr(ma: re.Match[bytes]) -> bytes:
        nonlocal changed
        quote = ma.group(2)
        raw_val = ma.group(3)
        try:
            decoded = _decode_raw_xml_attr_bytes(quote, raw_val)
        except (ET.ParseError, DefusedXmlException):
            return ma.group(0)
        bp = _scrub_basename(decoded)
        if bp == decoded:
            return ma.group(0)
        changed = True
        escaped = _xml_escape(bp, {'"': "&quot;", "'": "&apos;"}).encode("utf-8")
        return ma.group(1) + quote + escaped + quote

    def _repl_chunk(mc: re.Match[bytes]) -> bytes:
        chunk = mc.group(0)
        if chunk.startswith((b"<!--", b"<![", b"<?", b"</")):
            return chunk
        return _STYLE_XML_FILENAME_ATTR_RE.sub(_repl_attr, chunk)

    patched = _XML_CHUNK_RE.sub(_repl_chunk, xml_bytes)
    if not changed:
        return None, [
            (f"{el_loc}/@{at_loc}", f"could not locate {at_loc} attribute in style.xml")
            for el_loc, at_loc, _av in targets
        ]

    try:
        new_sroot = ET.fromstring(patched)
        for el in new_sroot.iter():
            for ak, av in el.attrib.items():
                attr_local = ak.split("}", 1)[-1]
                if attr_local in ("info_filename", "filename") and av:
                    if _scrub_basename(av) != av:
                        return None, [
                            (f"{el_loc}/@{at_loc}", "patched style.xml retained unshortened filename attribute")
                            for el_loc, at_loc, _av in targets
                        ]
    except (ET.ParseError, DefusedXmlException) as exc:
        return None, [
            (f"{el_loc}/@{at_loc}", f"patched style.xml failed XML validation: {exc}")
            for el_loc, at_loc, _av in targets
        ]
    return patched, []


def _scrub_vff(
    raw: bytes,
    active: Set[str],
) -> Tuple[bytes, Dict[Tuple[str, str], str], List[ArchiveEntryDiff]]:
    """Surgically scrub a 2021+ VFF byte buffer.

    Returns ``(new_bytes, not_removed_reasons, entry_diffs)``.
    """
    zip_offset = raw.find(ZIP_LOCAL)
    if zip_offset < 0:
        raise SkpParseError("No ZIP container found", stage="zip_extract")

    header = raw[:zip_offset]
    members, archive_comment = _read_raw_vff_zip(raw, zip_offset, decompress_all=False)
    orig_crcs = [m.crc for m in members]
    not_removed_reasons: Dict[Tuple[str, str], str] = {}
    entry_diffs: List[ArchiveEntryDiff] = []
    any_dict_cat = bool(
        active & {"contributor", "location", "warehouse", "plugin-dictionaries"}
    )

    for m in members:
        orig_data = m.uncompressed
        new_data = orig_data

        if m.name == "meta/meta.dat":
            def xform_meta_child(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
                if tag_u16 == 0x0066 and "guids" in active and (s1 - s0) == 16:
                    return uuid.uuid4().bytes_le
                if tag_u16 == 0x006F and "paths" in active and s1 > s0:
                    return b""
                if tag_u16 == 0x0071 and "location" in active and b[s0:s1] != b"\x00":
                    return b"\x00"
                if tag_u16 == 0x0078 and "history" in active:
                    def xform_c8(t1: int, b1_: bytes, a0: int, a1: int) -> Optional[bytes]:
                        if t1 != 0x00C8:
                            return None
                        res_c8 = _splice_tlv(
                            b1_,
                            a0,
                            a1,
                            lambda t2, b2, c0, c1: (b"" if (t2 == 0x00C9 and c1 > c0) else None),
                        )
                        return None if res_c8 == b1_[a0:a1] else res_c8

                    res_78 = _splice_tlv(b, s0, s1, xform_c8)
                    return None if res_78 == b[s0:s1] else res_78
                return None

            new_data = _splice_tlv(
                orig_data,
                0,
                len(orig_data),
                lambda t, b, s0, s1: (
                    _splice_tlv(b, s0, s1, xform_meta_child) if t == 0x0064 else None
                ),
            )

        elif m.name.startswith("materials/") and m.name.endswith("/material.xml"):
            cur_xml = orig_data
            if "paths" in active:
                mat_ns = {"mat": "http://sketchup.google.com/schemas/sketchup/1.0/material"}
                try:
                    root = ET.fromstring(cur_xml)
                    tex_el = root.find(".//mat:texture", mat_ns)
                except (ET.ParseError, DefusedXmlException):
                    tex_el = None
                if tex_el is not None:
                    cur_fn = tex_el.get("textureFilename") or ""
                    base_fn = _scrub_basename(cur_fn)
                    if cur_fn and base_fn != cur_fn:
                        patched_xml, err = _patch_material_xml_bytes(cur_xml, base_fn)
                        if patched_xml is not None:
                            cur_xml = patched_xml
                        elif err:
                            not_removed_reasons[
                                (f"{m.name} (mat:texture/@textureFilename)", cur_fn)
                            ] = err
            if any_dict_cat and b"AttributeDictionaries" in cur_xml:
                patched_xml, dict_errs = _patch_material_xml_dicts(cur_xml, active)
                if patched_xml is not None:
                    cur_xml = patched_xml
                for dname, err in dict_errs:
                    not_removed_reasons[
                        (f"{m.name} (AttributeDictionary {dname!r})", dname)
                    ] = err
            new_data = cur_xml

        elif (
            "paths" in active
            and m.name.startswith("styles/")
            and m.name.endswith("/style.xml")
        ):
            patched_style, style_errs = _patch_style_xml_bytes(orig_data)
            if patched_style is not None:
                new_data = patched_style
            for attr_ref, err in style_errs:
                try:
                    sroot = ET.fromstring(orig_data)
                    for el in sroot.iter():
                        el_loc = el.tag.split("}", 1)[-1]
                        for ak, av in el.attrib.items():
                            at_loc = ak.split("}", 1)[-1]
                            if f"{el_loc}/@{at_loc}" == attr_ref and av:
                                not_removed_reasons[(f"{m.name} ({attr_ref})", av)] = err
                except (ET.ParseError, DefusedXmlException):
                    pass

        elif m.name == "model.dat":
            def xform_7c15(b_def: bytes, d0: int, d1: int) -> Optional[bytes]:
                if "guids" not in active:
                    has_cand = (
                        ("paths" in active and b_def.find(b"\x80\x15", d0, d1) >= 0)
                        or ("definition-load-times" in active and b_def.find(b"\x81\x15", d0, d1) >= 0)
                        or (any_dict_cat and b_def.find(b"\xb3\x36", d0, d1) >= 0)
                    )
                    if not has_cand:
                        return None

                def xform_def_child(ct: int, bd: bytes, c0: int, c1: int) -> Optional[bytes]:
                    if ct == 0x157D and "guids" in active and (c1 - c0) == 16:
                        return uuid.uuid4().bytes_le
                    if ct == 0x1580 and "paths" in active and c1 > c0:
                        cur_p = bd[c0:c1].decode("utf-8", errors="replace")
                        bp = _scrub_basename(cur_p)
                        if bp != cur_p:
                            return bp.encode("utf-8")
                    if ct == 0x1581 and "definition-load-times" in active and (c1 - c0) == 4:
                        if read_u32(bd, c0) != 0:
                            return struct.pack("<I", 0)
                    if ct == 0x1388:  # 8813
                        return _splice_8813_container(bd, c0, c1, active)
                    return None

                res = _splice_tlv(b_def, d0, d1, xform_def_child)
                return None if res == b_def[d0:d1] else res

            def xform_top(tag_u16: int, b: bytes, s0: int, s1: int) -> Optional[bytes]:
                if tag_u16 == 0x01F4:  # F401 outer model.dat wrapper
                    res = _splice_tlv(b, s0, s1, xform_top)
                    return None if res == b[s0:s1] else res
                if tag_u16 == 0x0204 and "location" in active:  # 0402 -> 9065 ShadowInfo
                    res = _splice_tlv(b, s0, s1, _clear_9065_place)
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x0205 and "paths" in active:  # 0502 classifications -> 8467 -> 8567 path
                    def xform_8467(ct: int, cb: bytes, a0: int, a1: int) -> Optional[bytes]:
                        if ct == 0x6785 and a1 > a0:  # 8567
                            cp = cb[a0:a1].decode("utf-8", errors="replace")
                            bp = _scrub_classification_path(cp)
                            if bp != cp:
                                return bp.encode("utf-8")
                        return None

                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t84, b84, p0, p1: (
                            _splice_tlv(b84, p0, p1, xform_8467)
                            if t84 == 0x6784
                            else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x0206 and "paths" in active:  # 0602 styles -> 6E6B path
                    def xform_6c6b(st: int, sb: bytes, a0: int, a1: int) -> Optional[bytes]:
                        if st == 0x6B6E and a1 > a0:  # 6E6B
                            cp = sb[a0:a1].decode("utf-8", errors="replace")
                            bp = _scrub_basename(cp)
                            if bp != cp:
                                return bp.encode("utf-8")
                        return None

                    def xform_pool(pt: int, pb: bytes, p0: int, p1: int) -> Optional[bytes]:
                        if pt not in (0x6979, 0x697B):
                            return None
                        r_pool = _splice_tlv(
                            pb,
                            p0,
                            p1,
                            lambda t6c, b6c, q0, q1: (
                                _splice_tlv(b6c, q0, q1, xform_6c6b) if t6c == 0x6B6C else None
                            ),
                        )
                        return None if r_pool == pb[p0:p1] else r_pool

                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t78, b78, p0, p1: (
                            _splice_tlv(b78, p0, p1, xform_pool) if t78 == 0x6978 else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x0207 and (active & {"warehouse", "plugin-dictionaries", "contributor", "location"}):
                    if "location" not in active and b.find(b"\xb3\x36", s0, s1) < 0:
                        return None

                    def xform_4871(pt: int, pb: bytes, p0: int, p1: int) -> Optional[bytes]:
                        if pt == 0x6F54:  # 546F page base wrapping DC05
                            return _splice_d007_dicts(pb, p0, p1, active)
                        if pt == 0x714E and "location" in active:  # 4E71 -> 9065 ShadowInfo
                            return _splice_tlv(pb, p0, p1, _clear_9065_place)
                        return None

                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t60, b60, p0, p1: (
                            _splice_tlv(
                                b60,
                                p0,
                                p1,
                                lambda t61, b61, q0, q1: (
                                    _splice_tlv(
                                        b61,
                                        q0,
                                        q1,
                                        lambda t48, b48, r0, r1: (
                                            _splice_tlv(b48, r0, r1, xform_4871)
                                            if t48 == 0x7148
                                            else None
                                        ),
                                    )
                                    if t61 == 0x6D61
                                    else None
                                ),
                            )
                            if t60 == 0x6D60
                            else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x01F7 and (active & {"warehouse", "plugin-dictionaries", "contributor"}):
                    if b.find(b"\xb3\x36", s0, s1) < 0:
                        return None
                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda td4, bd4, p0, p1: (
                            _splice_tlv(
                                bd4,
                                p0,
                                p1,
                                lambda td5, bd5, q0, q1: (
                                    _splice_tlv(
                                        bd5,
                                        q0,
                                        q1,
                                        lambda tc8, bc8, r0, r1: (
                                            _splice_d007_dicts(bc8, r0, r1, active)
                                            if tc8 == 0x32C8
                                            else None
                                        ),
                                    )
                                    if td5 == 0x30D5
                                    else None
                                ),
                            )
                            if td4 == 0x30D4
                            else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x01F8 and (active & {"warehouse", "plugin-dictionaries", "contributor"}):
                    if b.find(b"\xb3\x36", s0, s1) < 0:
                        return None
                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t98, b98, p0, p1: (
                            _splice_tlv(
                                b98,
                                p0,
                                p1,
                                lambda t99, b99, q0, q1: (
                                    _splice_tlv(
                                        b99,
                                        q0,
                                        q1,
                                        lambda t8c, b8c, r0, r1: (
                                            _splice_d007_dicts(b8c, r0, r1, active)
                                            if t8c == 0x3C8C
                                            else None
                                        ),
                                    )
                                    if t99 == 0x3A99
                                    else None
                                ),
                            )
                            if t98 == 0x3A98
                            else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x157C:  # top-level 7C15
                    return xform_7c15(b, s0, s1)

                if tag_u16 == 0x01F9:  # F901 -> 7017 -> 7117 -> 7C15
                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t70, b70, p0, p1: (
                            _splice_tlv(
                                b70,
                                p0,
                                p1,
                                lambda t71, b71, q0, q1: (
                                    _splice_tlv(
                                        b71,
                                        q0,
                                        q1,
                                        lambda t7c, b7c, r0, r1: (
                                            xform_7c15(b7c, r0, r1) if t7c == 0x157C else None
                                        ),
                                    )
                                    if t71 == 0x1771
                                    else None
                                ),
                            )
                            if t70 == 0x1770
                            else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                if tag_u16 == 0x01F6:  # F601 -> 8813
                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t88, b88, p0, p1: (
                            _splice_8813_container(b88, p0, p1, active)
                            if t88 == 0x1388
                            else None
                        ),
                    )
                    return None if res == b[s0:s1] else res

                return None

            new_data = _splice_tlv(orig_data, 0, len(orig_data), xform_top)

        if new_data != orig_data:
            entry_diffs.append(
                ArchiveEntryDiff(
                    name=m.name,
                    before_bytes=len(orig_data),
                    after_bytes=len(new_data),
                    delta_bytes=len(new_data) - len(orig_data),
                )
            )
            raw_comp, new_method, new_flag = _compress_like_member(new_data, m)
            m.uncompressed = new_data
            m.uncompressed_size = len(new_data)
            m.raw_compressed = raw_comp
            m.method = new_method
            m.flag = new_flag
            m.crc = zlib.crc32(new_data) & 0xFFFFFFFF

    if not entry_diffs:
        return raw, not_removed_reasons, []

    patched_header = bytearray(header)
    try:
        word_off = _header_word_offset(header)
        orig_word = struct.unpack_from("<I", header, word_off)[0]
        meta_unchanged = all(d.name != "meta/meta.dat" for d in entry_diffs)
        word = _compute_vff_header_word(
            members,
            orig_header_word=orig_word,
            orig_crcs=orig_crcs,
            meta_unchanged=meta_unchanged,
        )
        if word is not None:
            struct.pack_into("<I", patched_header, word_off, word)
    except ValueError:
        pass

    out_bytes = bytes(patched_header) + _write_raw_vff_zip(members, archive_comment)
    return out_bytes, not_removed_reasons, entry_diffs


# ── Classic MFC (SketchUp 3–2020) surgical in-place editing ─────────────


def _encode_utf16_mfc(s: str) -> bytes:
    raw = s.encode("utf-16-le")
    units = len(raw) // 2
    if units < 0xFF:
        return _STR_MARKER + struct.pack("<B", units) + raw
    if units < 0xFFFF:
        return _STR_MARKER + b"\xff" + struct.pack("<H", units) + raw
    return _STR_MARKER + b"\xff\xff\xff" + struct.pack("<I", units) + raw


def _encode_mfc_class_ref(file_class_slot: int) -> bytes:
    if file_class_slot < 0x7FFF:
        return struct.pack("<H", 0x8000 | file_class_slot)
    return struct.pack("<HI", 0x7FFF, 0x80000000 | file_class_slot)


def _make_empty_attr_container_chain(
    slots_needed: int,
    file_ac_class_slot: int,
    has_pid: bool,
    inner_preamble_bytes: bytes = b"\x00\x00",
) -> bytes:
    """Build ``slots_needed`` nested empty ``CAttributeContainer`` records so that
    removing ``CAttributeNamed`` children leaves every subsequent MFC store-map
    slot in the archive unchanged.
    """
    pid_b = b"\x00" if has_pid else b""
    cls_tag = _encode_mfc_class_ref(file_ac_class_slot)
    cur = cls_tag + inner_preamble_bytes + pid_b + b"\x00\x00"
    for _ in range(slots_needed - 1):
        cur = cls_tag + cur + pid_b + b"\x00\x00"
    return cur


@dataclass
class _ClassicContainerRecord:
    pre_ref_start: int
    pre_ref_end: int
    children_start: int
    children_end: int
    children: List[Tuple[int, int, int, str, bool]]  # (c0, c1, slots_used, dict_name, is_ffff_decl)
    attrs_dict: Dict[str, Any]


def _scrub_classic(
    src_path: pathlib.Path,
    dst_path: pathlib.Path,
    data: bytes,
    active: Set[str],
) -> Tuple[bytes, Dict[Tuple[str, str], str], int, ProvenanceReport, ProvenanceReport]:
    """Surgically scrub a classic MFC ``.skp`` byte buffer in place in a single walk."""
    if not data.startswith(b"\xff\xfe\xff\x0e"):
        raise SkpParseError("Not a valid SketchUp file (bad header magic)", stage="header")
    edits: List[Tuple[int, int, bytes]] = []
    not_removed_reasons: Dict[Tuple[str, str], str] = {}
    dict_mutations: List[Callable[[], None]] = []

    r_hdr = _R(data, 0)
    try:
        magic = r_hdr.utf16()
        if magic != "SketchUp Model":
            raise SkpParseError("Not a valid SketchUp file (bad header magic)", stage="header")
        ver_raw = r_hdr.utf16()
        ver_m = re.search(r"(\d+)", ver_raw)
        ver = int(ver_m.group(1)) if ver_m else 0
        guid_pos = r_hdr.pos
        r_hdr.raw(16)
        path_pos = r_hdr.pos
        hdr_path = r_hdr.utf16()
        path_end = r_hdr.pos
        ts_pos = r_hdr.pos
        hdr_ts = r_hdr.u32()
    except SkpParseError:
        raise
    except Exception as exc:
        raise SkpParseError(f"Malformed classic .skp header: {exc}", stage="header") from exc

    if "guids" in active:
        edits.append((guid_pos, guid_pos + 16, uuid.uuid4().bytes_le))

    if "paths" in active and hdr_path:
        edits.append((path_pos, path_end, _encode_utf16_mfc("")))

    if "history" in active and hdr_ts != 0:
        edits.append((ts_pos, ts_pos + 4, struct.pack("<I", 0)))

    # 1. Pre-model CAttributeContainer scan (before CMaterial / CLayer / CComponentDefinition)
    pre_end = len(data)
    for cname in (b"CMaterial", b"CLayer", b"CComponentDefinition"):
        needle = struct.pack("<H", len(cname)) + cname
        pc = 0
        while True:
            ic = data.find(needle, pc, pre_end)
            if ic < 0:
                break
            if ic >= 4 and data[ic - 4 : ic - 2] == b"\xff\xff":
                pre_end = ic - 4
                break
            pc = ic + 1

    containers: List[_ClassicContainerRecord] = []
    file_ac_class_slot: Optional[int] = None
    attr_named_schema: int = 1

    def make_recording_attr_container_reader(base_reader):
        def _wrapped(ar_inst: _Archive, r_inst: _R):
            nonlocal file_ac_class_slot, attr_named_schema
            if file_ac_class_slot is None and "CAttributeContainer" in ar_inst.class_slot:
                wslot = ar_inst.class_slot["CAttributeContainer"]
                file_ac_class_slot = (
                    wslot + ar_inst.cum_delta
                    if "CAttributeContainer" in ar_inst.first_class_slot
                    else wslot
                )
            p_pre0 = r_inst.pos
            if ar_inst.ver < _FIRST_V4:
                p_pre1 = r_inst.pos
            else:
                ar_inst.read_object(r_inst, expect="CAttributeContainer")
                p_pre1 = r_inst.pos
                if ar_inst.has_pid:
                    _skip_pid(r_inst)
            ch_start = r_inst.pos
            ch_list: List[Tuple[int, int, int, str, bool]] = []
            children_vals = []
            while True:
                if r_inst.peek_u16() == 0:
                    ch_end = r_inst.pos
                    r_inst.pos += 2
                    break
                c0 = r_inst.pos
                is_decl = r_inst.peek_u16() == 0xFFFF
                if is_decl and c0 + 4 <= len(r_inst.data):
                    attr_named_schema = struct.unpack_from("<H", r_inst.data, c0 + 2)[0]
                s_before = ar_inst.next_slot
                _, n, v = ar_inst.read_object(r_inst, expect="CAttributeNamed")
                s_used = ar_inst.next_slot - s_before
                c1 = r_inst.pos
                dname = v.get("name", "") if isinstance(v, dict) else ""
                ch_list.append((c0, c1, s_used, dname, is_decl))
                children_vals.append((n, v))
            res_attrs = {"k": "attrs", "children": children_vals}
            containers.append(
                _ClassicContainerRecord(
                    pre_ref_start=p_pre0,
                    pre_ref_end=p_pre1,
                    children_start=ch_start,
                    children_end=ch_end,
                    children=ch_list,
                    attrs_dict=res_attrs,
                )
            )
            return res_attrs

        return _wrapped

    # Walk pre-model CAttributeContainers when present
    cls_ac = data.find(b"\xff\xff", 0, pre_end)
    while cls_ac >= 0 and data[cls_ac + 4 : cls_ac + 25] != b"\x13\x00CAttributeContainer":
        cls_ac = data.find(b"\xff\xff", cls_ac + 1, pre_end)
    if cls_ac >= 0 and ver >= 4:
        pid_pat = rb"\x00" if ver >= 17 else b""
        named_refs: Dict[int, int] = {}
        for m in re.finditer(
            rb"(?=([\x01-\xff][\x80-\xff])\x00\x00" + pid_pat + rb"....\xff\xfe\xff)",
            data[cls_ac:pre_end],
            re.DOTALL,
        ):
            t_slot = int.from_bytes(m.group(1), "little") & 0x7FFF
            named_refs[t_slot] = named_refs.get(t_slot, 0) + 1
        named_slot = max(named_refs, key=named_refs.get) if named_refs else 5
        ac_base = max(named_slot - 2, 1)
        ar_pre = _Archive(data, ver)
        ar_pre.readers.update(_READERS)
        ar_pre.readers["CAttributeContainer"] = make_recording_attr_container_reader(
            _READERS["CAttributeContainer"]
        )
        ar_pre.next_slot = ac_base
        ar_pre.walk_base = ac_base
        r_pre = ar_pre.r
        r_pre.pos = cls_ac
        try:
            ar_pre.read_object(r_pre)
        except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError, ValueError):
            pass
        cslot = ar_pre.class_slot.get("CAttributeContainer")
        if cslot is not None:
            file_ac_class_slot = cslot
            tag_bytes = struct.pack("<H", 0x8000 | cslot)
            pos_p = r_pre.pos
            while True:
                pos_p = data.find(tag_bytes, pos_p, pre_end)
                if pos_p < 0:
                    break
                saved_s = ar_pre.next_slot
                saved_c = len(containers)
                try:
                    r_pre.pos = pos_p
                    ar_pre.read_object(r_pre)
                except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError, ValueError):
                    ar_pre.next_slot = saved_s
                    del containers[saved_c:]
                    pos_p += 1
                    continue
                pos_p = max(r_pre.pos, pos_p + 1)

    # 2. Walk the model stream with byte-offset recording wrappers for paths, GUIDs, load_times, and attrs
    def _rec_tex_block(ar_inst: _Archive, r_inst: _R) -> Dict[str, Any]:
        if ar_inst.ver < _FIRST_DIB_OBJECT:
            s = None
            tex_attrs = None
            dib = _READERS["CDib"](ar_inst, r_inst)
        else:
            r_inst.pos -= 1
            tpre = _preamble(ar_inst, r_inst)
            tex_attrs = tpre.get("attrs")
            s, _n, dib = ar_inst.read_object(r_inst, expect="CDib")
            if not (isinstance(dib, dict) and dib.get("k") == "dib"):
                raise LegacyParseError(f"texture object is not a dib {r_inst.ctx()}")
        marker = r_inst.data.find(_STR_MARKER, r_inst.pos, r_inst.pos + 28)
        if marker - r_inst.pos == 20:
            r_inst.u32()
        elif marker - r_inst.pos != 16:
            raise LegacyParseError(f"texture size block misaligned {r_inst.ctx()}")
        w = r_inst.f64()
        h = r_inst.f64()
        fn_start = r_inst.pos
        fname = r_inst.utf16()
        fn_end = r_inst.pos
        scrubbed_fn: Optional[str] = None
        if "paths" in active and fname:
            bf = _scrub_basename(fname)
            if bf != fname:
                edits.append((fn_start, fn_end, _encode_utf16_mfc(bf)))
                scrubbed_fn = bf
        avg = r_inst.raw(9)
        r_inst.utf16()
        blob = r_inst.raw(8)
        opacity = r_inst.f64()
        use_op = r_inst.u8()
        res_tb = {
            "rgba": (avg[5], avg[6], avg[7], 255),
            "opacity": opacity,
            "use_opacity": use_op,
            "tex_dib": s,
            "tex_data": dib["data"] if s is None else None,
            "tex_w": w,
            "tex_h": h,
            "tex_file": fname,
            "_scrubbed_fn": scrubbed_fn,
            "colorized": blob[0] == 2,
            "colorize_type": 1 if blob[4] == 1 else 0,
        }
        if tex_attrs is not None:
            res_tb["tex_attrs"] = tex_attrs
        return res_tb

    def _rec_material(ar_inst: _Archive, r_inst: _R):
        pre = _early_preamble(ar_inst, r_inst)
        name = r_inst.utf16()
        texflag = r_inst.u16()
        out: Dict[str, Any] = {"k": "material", "name": name, "attrs": pre.get("attrs")}
        if texflag == 0:
            rgba = r_inst.raw(4)
            r_inst.utf16()
            r_inst.raw(8)
            opacity = r_inst.f64()
            use_op = r_inst.u8()
            out.update(rgba=tuple(rgba), opacity=opacity, use_opacity=use_op)
        else:
            tb = _rec_tex_block(ar_inst, r_inst)
            sfn = tb.pop("_scrubbed_fn", None)
            out.update(tb)
            if sfn is not None:
                dict_mutations.append(lambda d=out, v=sfn: d.__setitem__("tex_file", v))
        return out

    def _rec_layer(ar_inst: _Archive, r_inst: _R):
        pre = _early_preamble(ar_inst, r_inst)
        name = r_inst.utf16()
        mid = bytearray()
        while len(mid) < 8 and r_inst.peek(3) != _STR_MARKER:
            mid.append(r_inst.u8())
        r_inst.utf16()
        flags = r_inst.u16()
        if flags & 0x00FF:
            tex = _rec_tex_block(ar_inst, r_inst)
            sfn = tex.pop("_scrubbed_fn", None)
            r_inst.raw(4)
            line_style = ar_inst._read_clayer_line_style(r_inst)
            ar_inst._skip_clayer_parent_ref(r_inst, ar_inst.current_obj_slot)
            out_l = {
                "k": "layer",
                "name": name,
                "hidden": mid[0] if mid else 0,
                "rgba": tex["rgba"],
                "line_style": line_style,
                "tex_file": tex.get("tex_file", ""),
                "attrs": pre.get("attrs"),
            }
            if tex.get("tex_attrs") is not None:
                out_l["tex_attrs"] = tex["tex_attrs"]
            if sfn is not None:
                dict_mutations.append(lambda d=out_l, v=sfn: d.__setitem__("tex_file", v))
            return out_l
        rgba = r_inst.raw(4)
        r_inst.utf16()
        r_inst.raw(17 if ar_inst.ver < _FIRST_V4 else 21)
        line_style = ar_inst._read_clayer_line_style(r_inst)
        ar_inst._skip_clayer_colour_ext(r_inst)
        ar_inst._skip_clayer_parent_ref(r_inst, ar_inst.current_obj_slot)
        return {
            "k": "layer",
            "name": name,
            "hidden": mid[0] if mid else 0,
            "rgba": tuple(rgba),
            "line_style": line_style,
            "attrs": pre.get("attrs"),
        }

    def _rec_image(ar_inst: _Archive, r_inst: _R):
        _preamble(ar_inst, r_inst)
        db = _drawbase(ar_inst, r_inst)
        ds, _dn, _ = ar_inst.read_object(r_inst)
        xform = r_inst.f64s(12)
        r_inst.f64()
        p0 = r_inst.pos
        src_p = r_inst.utf16()
        p1 = r_inst.pos
        guid = r_inst.raw(16)
        out_im = {"k": "image", "db": db, "def": ds, "xform": xform, "path": src_p, "guid": guid.hex()}
        if "paths" in active and src_p:
            bp = _scrub_basename(src_p)
            if bp != src_p:
                edits.append((p0, p1, _encode_utf16_mfc(bp)))
                dict_mutations.append(lambda d=out_im, v=bp: d.__setitem__("path", v))
        return out_im

    def _rec_definition(ar_inst: _Archive, r_inst: _R):
        pre = _preamble(ar_inst, r_inst)
        r_inst.raw(
            22
            if ar_inst.ver >= 17
            else (20 if ar_inst.ver >= 5 else (19 if ar_inst.ver >= _FIRST_V4 else 13))
        )
        nlayers = r_inst.u32()
        if nlayers > 10000:
            raise LegacyParseError(f"implausible def layer count {r_inst.ctx()}")
        got = 0
        while got < nlayers:
            if r_inst.peek_u16() == 0:
                r_inst.pos += 2
                continue
            ar_inst.read_object(r_inst, expect="CLayer")
            got += 1
        if ar_inst.ver == 19 and nlayers and r_inst.peek_u16() == 0:
            r_inst.pos += 2
        decl = r_inst.u16()
        if decl == 0x7FFF:
            decl = r_inst.u32()
        count = None
        if ar_inst.ver >= 20:
            count = _retry_count_after_v20_filler(r_inst, r_inst.pos, 5_000_000, ar_inst)
        if count is None:
            r_inst.u32()
            count = r_inst.u32()
        if count > 5_000_000 or count == 0:
            retry = _retry_count_after_v20_filler(r_inst, r_inst.pos - 4, 5_000_000, ar_inst)
            if retry is not None:
                count = retry
        if count > 5_000_000:
            raise LegacyParseError(f"implausible def entity count {r_inst.ctx()}")
        ents = _read_entity_list(ar_inst, r_inst, count, "def")
        nrel = r_inst.u32()
        if nrel > 100000:
            retry = _retry_count_after_v20_filler(r_inst, r_inst.pos - 4, 100_000, ar_inst)
            if retry is not None:
                nrel = retry
        if nrel > 100000:
            raise LegacyParseError(f"definition list misaligned {r_inst.ctx()}")
        for _ in range(nrel):
            ar_inst.read_object(r_inst, expect="CRelationship")
        r_inst.u16()
        r_inst.pos = _reanchor_on_string_marker(r_inst.data, r_inst.pos)
        g_pos = r_inst.pos
        guid = r_inst.raw(16)
        name = r_inst.utf16()
        desc = r_inst.utf16()
        p_pos0 = r_inst.pos
        src_path = r_inst.utf16()
        p_pos1 = r_inst.pos
        lt_pos = r_inst.pos
        load_time = r_inst.u32()

        new_def_guid_bytes: Optional[bytes] = None
        new_def_path: Optional[str] = None
        zero_def_lt = False
        if "guids" in active:
            new_def_guid_bytes = uuid.uuid4().bytes_le
            edits.append((g_pos, g_pos + 16, new_def_guid_bytes))
        if "paths" in active and src_path:
            bp = _scrub_basename(src_path)
            if bp != src_path:
                edits.append((p_pos0, p_pos1, _encode_utf16_mfc(bp)))
                new_def_path = bp
        if "definition-load-times" in active and load_time != 0:
            edits.append((lt_pos, lt_pos + 4, struct.pack("<I", 0)))
            zero_def_lt = True

        tpos = None
        thumb_slot = ar_inst.class_slot.get("CThumbnail")
        for off in range(0, 96):
            p = r_inst.pos + off
            if (
                r_inst.data[p : p + 2] == b"\xff\xff"
                and r_inst.data[p + 4 : p + 6] == b"\x0a\x00"
                and r_inst.data[p + 6 : p + 16] == b"CThumbnail"
            ):
                tpos = p
                break
            if thumb_slot is not None and _is_class_ref(r_inst.data, p, thumb_slot):
                tpos = p
                break
        if tpos is None:
            raise LegacyParseError(f"definition tail: thumbnail not found {r_inst.ctx()}")
        gap = r_inst.raw(tpos - r_inst.pos)
        behavior = gap[-9] if len(gap) >= 9 else 0
        is_group = len(gap) >= 4 and int.from_bytes(gap[-4:], "little") == 1
        ar_inst.read_object(r_inst, expect="CThumbnail")
        res_def = {
            "k": "definition",
            "name": name,
            "description": desc,
            "path": src_path,
            "load_time": load_time,
            "guid": guid.hex(),
            "ents": ents,
            "faces_camera": bool(behavior & 1),
            "shadows_face_sun": bool(behavior & 2),
            "is_group": is_group,
            "attrs": pre["attrs"],
        }
        if new_def_guid_bytes is not None:
            dict_mutations.append(
                lambda d=res_def, v=new_def_guid_bytes.hex(): d.__setitem__("guid", v)
            )
        if new_def_path is not None:
            dict_mutations.append(
                lambda d=res_def, v=new_def_path: d.__setitem__("path", v)
            )
        if zero_def_lt:
            dict_mutations.append(lambda d=res_def: d.__setitem__("load_time", 0))
        return res_def

    # Bootstrap slot-base candidates from the materials/layers prefix, then run ONE recording walk
    try:
        m_mat = re.search(
            re.escape(b"\xff\xff") + b".." + re.escape(struct.pack("<H", 9) + b"CMaterial"),
            data,
            re.DOTALL,
        )
        if m_mat:
            walk_start = m_mat.start()
            mat_count = struct.unpack_from("<I", data, walk_start - 4)[0]
            if mat_count > 100000:
                raise LegacyParseError("implausible material count")
        else:
            lm = re.search(
                re.escape(b"\xff\xff") + b".." + re.escape(struct.pack("<H", 6) + b"CLayer"),
                data,
                re.DOTALL,
            )
            if not lm:
                raise LegacyParseError("no CMaterial or CLayer class record found")
            mat_count = 0
            walk_start = lm.start() - (9 if ver >= 17 else (4 if ver < _FIRST_V4 else 8))

        if mat_count >= 2:
            bases = [_bootstrap_two_materials(data, ver, walk_start)]
        else:
            bases = _probe_layer_anchor_bases(data, ver, walk_start, mat_count)
    except (SkpParseError, RecursionError, MemoryError):
        raise
    except Exception as exc:
        raise SkpParseError(f"legacy .skp parse failed: {exc}", stage="legacy_walk") from exc

    pre_edits_len = len(edits)
    pre_containers_len = len(containers)
    pre_file_ac_slot = file_ac_class_slot

    saved_readers = dict(_READERS)
    ar = None
    root_ents: list = []
    layers: list = []
    materials: list = []
    try:
        _READERS["CAttributeContainer"] = make_recording_attr_container_reader(
            saved_readers["CAttributeContainer"]
        )
        _READERS["CMaterial"] = _rec_material
        _READERS["CLayer"] = _rec_layer
        _READERS["CImage"] = _rec_image
        _READERS["CComponentDefinition"] = _rec_definition

        best_exc: Optional[Exception] = None
        best_at = -1
        for base in bases:
            del edits[pre_edits_len:]
            del containers[pre_containers_len:]
            dict_mutations.clear()
            file_ac_class_slot = pre_file_ac_slot
            try:
                ar, root_ents, layers, materials = _walk_model(
                    data, ver, walk_start, mat_count, base
                )
                break
            except (LegacyParseError, struct.error, IndexError, UnicodeDecodeError) as exc:
                em = re.search(r"@0x([0-9a-f]+)", str(exc))
                at = int(em.group(1), 16) if em else -1
                if best_exc is None or at > best_at:
                    best_exc, best_at = exc, at
        if ar is None:
            if best_exc is not None:
                raise SkpParseError(
                    f"legacy .skp parse failed: {best_exc}", stage="legacy_walk"
                ) from best_exc
            raise SkpParseError(
                "legacy .skp parse failed: no viable slot base candidate",
                stage="legacy_walk",
            )
    finally:
        _READERS.clear()
        _READERS.update(saved_readers)

    before_report = _provenance_classic(
        src_path,
        data_override=data,
        walked=(ar, root_ents, layers, materials),
    )

    if file_ac_class_slot is None and "CAttributeContainer" in ar.class_slot:
        wslot = ar.class_slot["CAttributeContainer"]
        file_ac_class_slot = (
            wslot + ar.cum_delta
            if "CAttributeContainer" in ar.first_class_slot
            else wslot
        )

    # 3. Post-model tail: root CAttributeContainer, CShadowInfo, and CSkpStyle paths
    sh_patched = False
    no_place = (
        _encode_utf16_mfc("")
        + _encode_utf16_mfc("")
        + struct.pack("<6d", 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)  # north +Y
    )
    if not ar.root_stopped_early:
        try:
            rt = _R(data, ar.r.pos)
            nrel = rt.u32()
            if nrel <= 100000:
                for _ in range(nrel):
                    ar.read_object(rt, expect="CRelationship")
                rt.u16()
                if ar.ver >= _FIRST_V4:
                    ar.read_object(rt, expect="CAttributeContainer")
                    if ar.has_pid:
                        _skip_pid(rt)
                if "location" in active:
                    rt.u32()
                    dst_b = rt.u8()
                    if dst_b in (0, 1):
                        c_start = rt.pos
                        _city = rt.utf16()
                        _country = rt.utf16()
                        _lon, _lat, _tz, _nx, _ny, _nz = rt.f64s(6)
                        c_end = rt.pos
                        if data[c_start:c_end] != no_place:
                            edits.append((c_start, c_end, no_place))
                        sh_patched = True
        except (LegacyParseError, struct.error, IndexError):
            pass
    if "location" in active and not sh_patched:
        not_removed_reasons[("CShadowInfo", "ShadowInfo")] = (
            "classic CShadowInfo offset could not be verified safely in document tail"
        )
    if "location" in active:
        for _scene_name, info in _read_classic_scene_shadow_infos(data, ar):
            edits.append((info["offset"] + 5, info["end"], no_place))  # after time and DST

    if "paths" in active:
        # Patch all saved/working CSkpStyle paths and CWatermark.info_filename entries in the tail
        tail_styles, tail_watermarks = _scan_classic_styles_and_watermarks(
            data, ar.r.pos, ar.ver
        )
        for _st_off, sp0, sp1, _st_name, _st_desc, st_path in tail_styles:
            if st_path:
                bp = _scrub_basename(st_path)
                if bp != st_path:
                    edits.append((sp0, sp1, _encode_utf16_mfc(bp)))
        for _wm_off, fp0, fp1, _wm_name, wm_fn in tail_watermarks:
            if wm_fn:
                bp = _scrub_basename(wm_fn)
                if bp != wm_fn:
                    edits.append((fp0, fp1, _encode_utf16_mfc(bp)))

        # Patch CSchemaZipFile / CSchemaFile classification paths in the classic tail
        schema_decl = re.compile(
            rb"\xff\xff[\x00-\x05]\x00(?:\x0e\x00CSchemaZipFile|\x0b\x00CSchemaFile)"
        )
        for m_sc in schema_decl.finditer(data, ar.r.pos):
            if m_sc.start() < ar.r.pos + 4:
                continue
            is_zip = data[m_sc.start() + 6 : m_sc.end()] == b"CSchemaZipFile"
            sc_count = struct.unpack_from("<I", data, m_sc.start() - 4)[0]
            if not (1 <= sc_count <= 1000):
                continue
            try:
                rsc = _R(data, m_sc.end())
                cp0 = rsc.pos
                c_path = rsc.utf16()
                cp1 = rsc.pos
                _c_name = rsc.utf16()
                blob_len = rsc.u32()
                if rsc.pos + blob_len > len(data):
                    continue
                if is_zip and blob_len >= 4 and data[rsc.pos : rsc.pos + 4] != b"PK\x03\x04":
                    continue
                rsc.pos += blob_len
                cand_edits: List[Tuple[int, int, bytes]] = []
                if c_path:
                    bp = _scrub_classification_path(c_path)
                    if bp != c_path:
                        cand_edits.append((cp0, cp1, _encode_utf16_mfc(bp)))
                for _ in range(sc_count - 1):
                    tag = rsc.u16()
                    if tag == 0x7FFF:
                        big = rsc.u32()
                        if not (big & 0x80000000):
                            break
                    elif not (tag & 0x8000) or tag == 0xFFFF:
                        break
                    sp0 = rsc.pos
                    sp = rsc.utf16()
                    sp1 = rsc.pos
                    _sn = rsc.utf16()
                    blen = rsc.u32()
                    if rsc.pos + blen > len(data):
                        break
                    if is_zip and blen >= 4 and data[rsc.pos : rsc.pos + 4] != b"PK\x03\x04":
                        break
                    rsc.pos += blen
                    if sp:
                        sbp = _scrub_classification_path(sp)
                        if sbp != sp:
                            cand_edits.append((sp0, sp1, _encode_utf16_mfc(sbp)))
                edits.extend(cand_edits)
            except (LegacyParseError, struct.error, IndexError):
                continue

    # 4. Slot-preserving CAttributeNamed removal across top-level entity CAttributeContainers.
    # Nested CAttributeContainers inside a CAttributeNamed child (e.g. V-Ray sub-dictionaries)
    # are already covered by their enclosing CAttributeNamed child's byte span and slot count.
    top_containers: List[_ClassicContainerRecord] = []
    enclosing_child_spans: List[Tuple[int, int]] = []
    for crec in sorted(containers, key=lambda r: (r.pre_ref_start, -r.children_end)):
        if any(
            cs <= crec.pre_ref_start and crec.children_end <= ce
            for cs, ce in enclosing_child_spans
        ):
            continue
        top_containers.append(crec)
        for c0, c1, _su, _dn, _decl in crec.children:
            enclosing_child_spans.append((c0, c1))

    # Check whether any kept CAttributeNamed exists later in the file (for 0xFFFF class-decl safety)
    kept_named_after: List[bool] = [False] * len(top_containers)
    seen_later_kept = False
    for idx in range(len(top_containers) - 1, -1, -1):
        kept_named_after[idx] = seen_later_kept
        for _c0, _c1, _su, dname, _decl in top_containers[idx].children:
            if not _should_remove_dict(dname, active):
                seen_later_kept = True

    has_pid = ver >= 17
    for idx, crec in enumerate(top_containers):
        to_remove = [
            ch for ch in crec.children if _should_remove_dict(ch[3], active)
        ]
        if not to_remove:
            continue
        if file_ac_class_slot is None or ver < _FIRST_V4:
            for _c0, _c1, _su, dname, _decl in to_remove:
                not_removed_reasons[("classic_dict", dname)] = (
                    "classic CAttributeContainer class slot unavailable for slot-preserving removal"
                )
            continue

        kept_children = [
            ch for ch in crec.children if not _should_remove_dict(ch[3], active)
        ]
        removed_has_decl = any(ch[4] for ch in to_remove)
        if removed_has_decl and not kept_children and kept_named_after[idx]:
            for _c0, _c1, _su, dname, _decl in to_remove:
                not_removed_reasons[("classic_dict", dname)] = (
                    "removing first CAttributeNamed class declaration with no sibling to promote would invalidate later dictionary class-refs"
                )
            continue

        removed_slots = sum(ch[2] for ch in to_remove)
        new_children_bytes = bytearray()
        promoted_decl = False
        for c0, c1, _su, _dname, _decl in kept_children:
            if removed_has_decl and not promoted_decl:
                # Promote this kept sibling's 2-byte/6-byte class-ref to the 0xFFFF CAttributeNamed declaration
                rc = _R(data, c0)
                t0 = rc.u16()
                if t0 == 0x7FFF:
                    rc.u32()
                decl_hdr = (
                    struct.pack("<HHH", 0xFFFF, attr_named_schema, 15)
                    + b"CAttributeNamed"
                )
                new_children_bytes += decl_hdr + data[rc.pos : c1]
                removed_slots -= 1  # the promoted declaration now accounts for the class slot
                promoted_decl = True
            else:
                new_children_bytes += data[c0:c1]

        if removed_slots > 500:
            for _c0, _c1, _su, dname, _decl in to_remove:
                not_removed_reasons[("classic_dict", dname)] = (
                    "entity has more than 500 dictionary slots to remove in a single classic CAttributeContainer"
                )
            continue

        if removed_slots > 0:
            orig_pre = data[crec.pre_ref_start : crec.pre_ref_end]
            new_pre = _make_empty_attr_container_chain(
                removed_slots, file_ac_class_slot, has_pid=has_pid, inner_preamble_bytes=orig_pre
            )
            edits.append((crec.pre_ref_start, crec.pre_ref_end, new_pre))
        edits.append((crec.children_start, crec.children_end, bytes(new_children_bytes)))
        dict_mutations.append(
            lambda ad=crec.attrs_dict: ad.__setitem__(
                "children",
                [
                    (cn, cv)
                    for (cn, cv) in ad.get("children", ())
                    if not _should_remove_dict(
                        cv.get("name", "") if isinstance(cv, dict) else "", active
                    )
                ],
            )
        )

    # Filter out no-op edits, sort, verify strict non-overlap, and splice
    real_edits = [
        (s, e, rep) for (s, e, rep) in edits if data[s:e] != rep
    ]
    real_edits.sort(key=lambda x: (x[0], x[1]))
    dedup_edits: List[Tuple[int, int, bytes]] = []
    for s, e, rep in real_edits:
        if dedup_edits and dedup_edits[-1][:2] == (s, e) and dedup_edits[-1][2] == rep:
            continue
        if dedup_edits and s < dedup_edits[-1][1]:
            raise SkpParseError("Overlapping classic scrub byte spans", stage="legacy_walk")
        dedup_edits.append((s, e, rep))

    if not dedup_edits:
        after_noop = ProvenanceReport(
            file=str(dst_path),
            format=before_report.format,
            sketchup_version=before_report.sketchup_version,
            file_guid=before_report.file_guid,
            model_name=before_report.model_name,
            model_description=before_report.model_description,
            items=before_report.items,
            derived=before_report.derived,
            unread_root_entities=before_report.unread_root_entities,
        )
        return data, not_removed_reasons, 0, before_report, after_noop

    # Count contiguous modified byte ranges
    orig_tail_pos = ar.r.pos
    tail_delta = 0
    range_count = 0
    prev_end = -1
    out = bytearray()
    cursor = 0
    for s, e, rep in dedup_edits:
        if s != prev_end:
            range_count += 1
        prev_end = e
        if e <= orig_tail_pos:
            tail_delta += len(rep) - (e - s)
        out += data[cursor:s]
        out += rep
        cursor = e
    out += data[cursor:]
    out_bytes = bytes(out)

    for mut_fn in dict_mutations:
        mut_fn()
    ar.data = out_bytes
    ar.r = _R(out_bytes, orig_tail_pos + tail_delta)
    after_report = _provenance_classic(
        dst_path,
        data_override=out_bytes,
        walked=(ar, root_ents, layers, materials),
    )
    return out_bytes, not_removed_reasons, range_count, before_report, after_report


# ── Classification of before vs after provenance items ───────────────────


_CLASSIC_OFFSET_RE = re.compile(r" @0x[0-9a-fA-F]+")


def _norm_source(src: ProvenanceSource) -> Tuple[str, str, str]:
    return (_CLASSIC_OFFSET_RE.sub("", src.record), src.entity_type, src.entity_name)


def _classify_items(
    before: ProvenanceReport,
    after: ProvenanceReport,
    active: Set[str],
    not_removed_reasons: Dict[Tuple[str, str], str],
) -> Tuple[List[ScrubActionItem], List[ScrubActionItem], List[ScrubActionItem]]:
    removed: List[ScrubActionItem] = []
    kept: List[ScrubActionItem] = []
    not_removed: List[ScrubActionItem] = []

    after_contacts = {
        (it.kind, it.value, _norm_source(it.source))
        for it in after.items
        if it.kind in ("email_address", "web_address")
    }
    after_items_exact = {
        (it.kind, repr(it.value), _norm_source(it.source)) for it in after.items
    }
    after_def_guids = [it.value for it in after.items if it.kind == "definition_guid"]
    def_guid_idx = 0

    for it in before.items:
        k = it.kind
        nsrc = _norm_source(it.source)
        if k in ("format", "sketchup_version", "model_name", "model_description"):
            kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "file_guid":
            if "guids" in active and after.file_guid and after.file_guid != it.value:
                removed.append(
                    ScrubActionItem(k, it.value, it.source, after=after.file_guid)
                )
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "definition_guid":
            new_g = (
                after_def_guids[def_guid_idx]
                if def_guid_idx < len(after_def_guids)
                else None
            )
            def_guid_idx += 1
            if "guids" in active and new_g is not None and new_g != it.value:
                removed.append(ScrubActionItem(k, it.value, it.source, after=new_g))
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k in ("save_client", "save_time"):
            if "history" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    not_removed.append(
                        ScrubActionItem(k, it.value, it.source, reason="history record remained in output")
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source))
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "definition_load_time":
            if "definition-load-times" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    not_removed.append(
                        ScrubActionItem(k, it.value, it.source, reason="definition load time remained in output")
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source, after=0))
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "model_path":
            if "paths" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    not_removed.append(
                        ScrubActionItem(k, it.value, it.source, reason="model path remained in output")
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source, after=""))
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k in _PATH_KINDS:
            if "paths" in active:
                bp = (
                    _scrub_classification_path(it.value)
                    if k == "classification_path"
                    else _scrub_basename(it.value)
                )
                err_reason = not_removed_reasons.get((it.source.record, it.value))
                if bp == it.value:
                    kept.append(ScrubActionItem(k, it.value, it.source))
                elif (k, repr(it.value), nsrc) in after_items_exact:
                    not_removed.append(
                        ScrubActionItem(
                            k,
                            it.value,
                            it.source,
                            reason=err_reason or "stored path could not be shortened safely",
                        )
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source, after=bp))
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "contributor_record":
            if "contributor" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    reason = (
                        not_removed_reasons.get((it.source.record, "GSU_ContributorsInfo"))
                        or not_removed_reasons.get(("classic_dict", "GSU_ContributorsInfo"))
                    )
                    not_removed.append(
                        ScrubActionItem(
                            k,
                            it.value,
                            it.source,
                            reason=reason or "contributor dictionary could not be removed safely",
                        )
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source))
            else:
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "geolocation":
            if "location" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    d_kind = it.value.get("kind") if isinstance(it.value, dict) else ""
                    reason = (
                        not_removed_reasons.get(("CShadowInfo", "ShadowInfo"))
                        if d_kind == "ShadowInfo"
                        else (
                            not_removed_reasons.get((it.source.record, "GeoReference"))
                            or not_removed_reasons.get(("classic_dict", "GeoReference"))
                        )
                    )
                    not_removed.append(
                        ScrubActionItem(
                            k,
                            it.value,
                            it.source,
                            reason=reason or "location record could not be cleared safely",
                        )
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source))
            else:
                fpc = it.value.get("folder_path_count", 0) if isinstance(it.value, dict) else 0
                hint = (
                    f"holds {fpc} folder path(s); use --remove location"
                    if fpc > 0
                    else ""
                )
                kept.append(ScrubActionItem(k, it.value, it.source, hint=hint))
        elif k == "warehouse_dictionary":
            if "warehouse" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    dname = it.value.get("name", "3DWarehouse") if isinstance(it.value, dict) else "3DWarehouse"
                    reason = (
                        not_removed_reasons.get((it.source.record, dname))
                        or not_removed_reasons.get(("classic_dict", dname))
                    )
                    not_removed.append(
                        ScrubActionItem(
                            k,
                            it.value,
                            it.source,
                            reason=reason or "3DWarehouse dictionary could not be removed safely",
                        )
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source))
            else:
                fpc = it.value.get("folder_path_count", 0) if isinstance(it.value, dict) else 0
                hint = (
                    f"holds {fpc} folder path(s); use --remove warehouse"
                    if fpc > 0
                    else ""
                )
                kept.append(ScrubActionItem(k, it.value, it.source, hint=hint))
        elif k == "plugin_dictionary":
            if "plugin-dictionaries" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    dname = it.value.get("name", "") if isinstance(it.value, dict) else ""
                    reason = (
                        not_removed_reasons.get((it.source.record, dname))
                        or not_removed_reasons.get(("classic_dict", dname))
                    )
                    not_removed.append(
                        ScrubActionItem(
                            k,
                            it.value,
                            it.source,
                            reason=reason or "plugin dictionary could not be removed safely",
                        )
                    )
                else:
                    removed.append(ScrubActionItem(k, it.value, it.source))
            else:
                fpc = it.value.get("folder_path_count", 0) if isinstance(it.value, dict) else 0
                hint = (
                    f"holds {fpc} folder path(s); use --remove plugin-dictionaries"
                    if fpc > 0
                    else ""
                )
                kept.append(ScrubActionItem(k, it.value, it.source, hint=hint))
        elif k in ("email_address", "web_address"):
            if (k, it.value, nsrc) in after_contacts:
                kept.append(ScrubActionItem(k, it.value, it.source))
            else:
                removed.append(ScrubActionItem(k, it.value, it.source))
        else:
            kept.append(ScrubActionItem(k, it.value, it.source))

    return removed, kept, not_removed


# ── Public entry point ───────────────────────────────────────────────────


def scrub(
    src: str | os.PathLike[str],
    dst: str | os.PathLike[str],
    *,
    remove: Optional[Iterable[str] | str] = None,
    keep: Optional[Iterable[str] | str] = None,
    dry_run: bool = False,
) -> ScrubResult:
    """Write a copy of *src* to *dst* without selected provenance traces.

    The input file *src* is never modified. By default removes:
    - ``"contributor"``: ``GSU_ContributorsInfo`` contributor records;
    - ``"paths"``: directory prefixes on texture, definition, imported-image,
      style, and loaded classification-schema paths (keeping only the filename
      when one is present, or emptying directory-only records), plus emptying
      the saved model file path;
    - ``"definition-load-times"``: component/group/image definition load timestamps.

    Optional categories enabled via ``remove=[...]``:
    ``"location"``, ``"history"``, ``"guids"``, ``"plugin-dictionaries"``, ``"warehouse"``
    (or ``"all"``). Any category can be retained with ``keep=[...]``.
    User-authored names, descriptions, text/dimension labels, and kept attribute
    values are never modified even when they contain email or web addresses.
    """
    src_path = pathlib.Path(src)
    dst_path = pathlib.Path(dst)

    if src_path.resolve() == dst_path.resolve():
        raise ValueError(
            f"Refusing to overwrite input file: output path {dst_path} resolves to input path {src_path}"
        )
    if src_path.exists() and dst_path.exists() and os.path.samefile(src_path, dst_path):
        raise ValueError(
            f"Refusing to overwrite input file: {dst_path} refers to the same file as {src_path}"
        )

    categories = _resolve_active_categories(remove, keep)
    active = set(categories)

    raw = src_path.read_bytes()
    if not raw.startswith(b"\xff\xfe\xff\x0e"):
        raise SkpParseError("Not a valid SketchUp file (bad header magic)", stage="header")

    if is_legacy(raw[:512]):
        out_bytes, nr_reasons, byte_ranges, before, after = _scrub_classic(
            src_path, dst_path, raw, active
        )
        entry_diffs: List[ArchiveEntryDiff] = []
        if not dry_run:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            dst_path.write_bytes(out_bytes)
    else:
        before = provenance_report(src_path)
        out_bytes, nr_reasons, entry_diffs = _scrub_vff(raw, active)
        byte_ranges = 0
        if not entry_diffs:
            if not dry_run:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                dst_path.write_bytes(out_bytes)
            after = ProvenanceReport(
                file=str(dst_path),
                format=before.format,
                sketchup_version=before.sketchup_version,
                file_guid=before.file_guid,
                model_name=before.model_name,
                model_description=before.model_description,
                items=before.items,
                derived=before.derived,
                unread_root_entities=before.unread_root_entities,
            )
        elif dry_run:
            with tempfile.NamedTemporaryFile(suffix=".skp", delete=False) as tf:
                tmp_name = pathlib.Path(tf.name)
                tf.write(out_bytes)
            try:
                after = provenance_report(tmp_name)
            finally:
                tmp_name.unlink(missing_ok=True)
        else:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            dst_path.write_bytes(out_bytes)
            after = provenance_report(dst_path)

    removed, kept, not_removed = _classify_items(
        before, after, active, nr_reasons
    )

    return ScrubResult(
        source_file=str(src_path),
        output_file=str(dst_path),
        format=before.format,
        dry_run=bool(dry_run),
        categories=categories,
        removed=tuple(removed),
        kept=tuple(kept),
        not_removed=tuple(not_removed),
        changed_archive_entries=tuple(entry_diffs),
        changed_byte_ranges=byte_ranges,
    )
