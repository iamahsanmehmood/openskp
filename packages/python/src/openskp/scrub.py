"""Surgical provenance clean-up (``openskp.scrub``) for SketchUp ``.skp`` files (#731).

Writes a copy of a ``.skp`` file (modern 2021+ VFF or classic SketchUp 3–2020
MFC) with selected provenance traces removed **in place** — without rebuilding
the model through ``create()``, ``create_vff()``, or ``open_existing()``.

- In **2021+ VFF** files, only the modified records inside ``meta/meta.dat``,
  ``model.dat``, and affected ``materials/*/material.xml`` entries are
  re-encoded; every untouched TLV record and every untouched ZIP entry (raw
  compressed stream, compression method, flags, and extra fields) is preserved
  verbatim, and the 4-byte VFF header integrity word is recomputed.
- In **classic (SketchUp 3–2020) MFC** files, strings, timestamps, GUIDs, and
  shadow location fields are patched at their exact byte spans, and removed
  ``CAttributeNamed`` dictionaries are replaced inside their owning
  ``CAttributeContainer`` with an equal-slot empty preamble chain so zero MFC
  store-map indices shift anywhere in the archive.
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
    _STYLE_VALUE_SIZES,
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
    _provenance_classic,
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
                lines.append(
                    f"  - [{it.kind}] {it.value!r}  [{it.source.format_short()}]"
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


def _scrub_basename(raw_path: str) -> str:
    """Reduce *raw_path* to its bare filename, matching ``SUTextureGetFileName``."""
    if not raw_path:
        return ""
    p = raw_path
    low = p.strip().lower()
    if low.startswith("file:///"):
        p = unquote(p.strip()[8:])
    elif low.startswith("file://"):
        p = unquote(p.strip()[7:])
        # file://server/share/dir/file.png -> strip server/share
        segs = [s for s in re.split(r"[\\/]+", p) if s]
        return segs[-1] if len(segs) >= 3 else ""

    # UNC share: \\server\share\... or //server/share/...
    m_unc = re.match(r"^(?:\\\\|//)[^\\/\s]+[\\/][^\\/\s]+(?:[\\/](.*))?$", p)
    if m_unc:
        tail = m_unc.group(1) or ""
        segs = [s for s in re.split(r"[\\/]+", tail) if s]
        return segs[-1] if segs else ""

    # Strip leading Windows drive letter (e.g. C:\... or C:file.png)
    if len(p) >= 2 and p[0].isalpha() and p[1] == ":":
        p = p[2:]

    if "/" not in p and "\\" not in p:
        return p if p == raw_path else p

    segs = [s for s in re.split(r"[\\/]+", p) if s]
    return segs[-1] if segs else ""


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

        elif (
            "paths" in active
            and m.name.startswith("materials/")
            and m.name.endswith("/material.xml")
        ):
            mat_ns = {"mat": "http://sketchup.google.com/schemas/sketchup/1.0/material"}
            try:
                root = ET.fromstring(orig_data)
                tex_el = root.find(".//mat:texture", mat_ns)
            except (ET.ParseError, DefusedXmlException):
                tex_el = None
            if tex_el is not None:
                cur_fn = tex_el.get("textureFilename") or ""
                base_fn = _scrub_basename(cur_fn)
                if cur_fn and base_fn != cur_fn:
                    patched_xml, err = _patch_material_xml_bytes(orig_data, base_fn)
                    if patched_xml is not None:
                        new_data = patched_xml
                    elif err:
                        not_removed_reasons[(f"{m.name} (mat:texture/@textureFilename)", cur_fn)] = err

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
                    def xform_9065(st: int, sb: bytes, a0: int, a1: int) -> Optional[bytes]:
                        if st in (0x6593, 0x6594) and a1 > a0:
                            return b""
                        if st in (0x6595, 0x6596, 0x6597) and (a1 - a0) == 8:
                            if struct.unpack_from("<d", sb, a0)[0] != 0.0:
                                return struct.pack("<d", 0.0)
                        if st == 0x6598 and (a1 - a0) == 24:
                            zero_n = struct.pack("<3d", 0.0, 0.0, 1.0)
                            if sb[a0:a1] != zero_n:
                                return zero_n
                        return None

                    res = _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t90, b90, p0, p1: (
                            _splice_tlv(b90, p0, p1, xform_9065) if t90 == 0x6590 else None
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
                    if b.find(b"\xb3\x36", s0, s1) < 0:
                        return None

                    def xform_4871(pt: int, pb: bytes, p0: int, p1: int) -> Optional[bytes]:
                        if pt == 0x6F54:  # 546F page base wrapping DC05
                            return _splice_d007_dicts(pb, p0, p1, active)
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
            dib = _READERS["CDib"](ar_inst, r_inst)
        else:
            r_inst.pos -= 1
            _preamble(ar_inst, r_inst)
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
        return {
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
                        _lon, _lat, _tz, _na, _dx, _dy = rt.f64s(6)
                        c_end = rt.pos
                        new_sh = (
                            _encode_utf16_mfc("")
                            + _encode_utf16_mfc("")
                            + struct.pack("<6d", 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
                        )
                        if data[c_start:c_end] != new_sh:
                            edits.append((c_start, c_end, new_sh))
                        sh_patched = True
        except (LegacyParseError, struct.error, IndexError):
            pass
    if "location" in active and not sh_patched:
        not_removed_reasons[("CShadowInfo", "ShadowInfo")] = (
            "classic CShadowInfo offset could not be verified safely in document tail"
        )

    if "paths" in active:
        # Patch both saved CSkpStyle (0xFFFF) and working CSkpStyle (0x8000 | style_cls) in the tail
        style_decl = re.compile(rb"\xff\xff([\x01-\x04])\x00\x09\x00CSkpStyle")
        for m_st in style_decl.finditer(data, ar.r.pos):
            schema = m_st.group(1)[0]
            try:
                rs = _R(data, m_st.end())
                if rs.u16() != 0:
                    continue
                if schema >= 2 and ar.ver >= 17:
                    _skip_pid(rs)
                rs.raw(16)
                sp0 = rs.pos
                st_path = rs.utf16()
                sp1 = rs.pos
                fmt_ver = rs.u32()
                if fmt_ver not in (1, 2, 3, 4):
                    continue
                rs.utf16()
                rs.utf16()
                prop_cnt = rs.u32()
                if prop_cnt > 500:
                    continue
                for _ in range(prop_cnt):
                    rs.u32()
                    vcnt = rs.u32()
                    if vcnt > 32:
                        raise LegacyParseError("bad style prop")
                    for _ in range(vcnt):
                        sz = _STYLE_VALUE_SIZES.get(rs.u32())
                        if sz is None:
                            raise LegacyParseError("bad style prop type")
                        rs.raw(sz)
                if st_path:
                    bp = _scrub_basename(st_path)
                    if bp != st_path:
                        edits.append((sp0, sp1, _encode_utf16_mfc(bp)))
                # Check working CSkpStyle immediately after selected-style backref (2 or 6 bytes)
                for ref_len in (2, 6):
                    wpos = rs.pos + ref_len
                    if wpos + 24 <= len(data):
                        rw = _R(data, wpos)
                        wtag = rw.u16()
                        if wtag == 0x7FFF:
                            wbig = rw.u32()
                            if not (wbig & 0x80000000):
                                continue
                        elif not (wtag & 0x8000) or wtag == 0xFFFF:
                            continue
                        if rw.u16() != 0:
                            continue
                        if schema >= 2 and ar.ver >= 17:
                            _skip_pid(rw)
                        rw.raw(16)
                        wp0 = rw.pos
                        w_path = rw.utf16()
                        wp1 = rw.pos
                        wfmt = rw.u32()
                        if wfmt in (1, 2, 3, 4) and w_path:
                            wbp = _scrub_basename(w_path)
                            if wbp != w_path:
                                edits.append((wp0, wp1, _encode_utf16_mfc(wbp)))
                        break
            except (LegacyParseError, struct.error, IndexError):
                continue

    # 4. Slot-preserving CAttributeNamed removal across all recorded CAttributeContainers
    # Check whether any kept CAttributeNamed exists later in the file (for 0xFFFF class-decl safety)
    kept_named_after: List[bool] = [False] * len(containers)
    seen_later_kept = False
    for idx in range(len(containers) - 1, -1, -1):
        kept_named_after[idx] = seen_later_kept
        for _c0, _c1, _su, dname, _decl in containers[idx].children:
            if not _should_remove_dict(dname, active):
                seen_later_kept = True

    has_pid = ver >= 17
    for idx, crec in enumerate(containers):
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

        if removed_slots > 50:
            for _c0, _c1, _su, dname, _decl in to_remove:
                not_removed_reasons[("classic_dict", dname)] = (
                    "entity has more than 50 dictionaries to remove in a single classic CAttributeContainer"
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
                bp = _scrub_basename(it.value)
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
                    reason = not_removed_reasons.get(("classic_dict", "GSU_ContributorsInfo"))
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
                        else not_removed_reasons.get(("classic_dict", "GeoReference"))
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
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "warehouse_dictionary":
            if "warehouse" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    dname = it.value.get("name", "3DWarehouse") if isinstance(it.value, dict) else "3DWarehouse"
                    reason = not_removed_reasons.get(("classic_dict", dname))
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
                kept.append(ScrubActionItem(k, it.value, it.source))
        elif k == "plugin_dictionary":
            if "plugin-dictionaries" in active:
                if (k, repr(it.value), nsrc) in after_items_exact:
                    dname = it.value.get("name", "") if isinstance(it.value, dict) else ""
                    reason = not_removed_reasons.get(("classic_dict", dname))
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
                kept.append(ScrubActionItem(k, it.value, it.source))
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
    """Write a copy of *src* to *dst* with selected provenance traces removed in place.

    By default removes:
    - ``"contributor"``: ``GSU_ContributorsInfo`` contributor records;
    - ``"paths"``: directory prefixes on texture, definition, imported-image, and
      style paths (keeping only the filename, as ``SUTextureGetFileName`` does),
      plus emptying the saved model file path;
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
