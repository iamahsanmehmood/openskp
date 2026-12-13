"""Repair damaged SketchUp 2021+ (VFF) ``.skp`` files (``openskp repair``).

:func:`repair` writes a repaired copy of a SketchUp 2021+ (VFF) ``.skp`` file
without modifying the input file, and reports both what was fixed and any
damage that could not be repaired safely (never guessing over corrupted record
interiors).

Supported repairs in this first release:

- **Missing, cut, or damaged ZIP archive directory**: walks intact local
  ``PK\\x03\\x04`` entries from the start of the embedded VFF ZIP archive,
  verifies every entry's DEFLATE stream, CRC-32, and uncompressed length
  (supporting both 32-bit and ZIP64 local headers), and rebuilds a clean
  Central Directory and End of Central Directory record.
- **Wrong outer container sizes in ``model.dat``**: walks the actual TLV
  records of ``F401`` and ``F901 > 7017 > 7117 > 7C15`` to verify exact
  record boundaries and recomputes wrong 32-bit length words and ``0063``
  upper-32-bit size words on ``F401``, ``F901``, ``7017``, and ``7117``.
- **Wrong VFF header integrity word**: recomputes the 4-byte SketchUp
  2021-2026 header integrity word from the archive's entry CRCs.
"""

from __future__ import annotations

import os
import pathlib
import struct
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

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
from .health import _format_bytes, _vff_integrity_word_from_crcs
from .purge import (
    _C832,
    _CC32,
    _D430,
    _D530,
    _DEF_REF,
    _F701,
    _MAT_REF,
    _children,
    _entity_id_from_tlv_span,
    _material_id,
    _refs,
)

__all__ = ["RepairResult", "repair"]

_F401 = 0x01F4
_F901 = 0x01F9
_7017 = 0x1770
_7117 = 0x1771
_7C15 = 0x157C
_SIZE_HIGH = 0x0063
_CHUNK = 1 << 24  # 16 MiB
_COMPRESSION_LEVEL = 6
_ZIP64_SENTINEL = 0xFFFFFFFF
_ZIP64_COUNT_SENTINEL = 0xFFFF
_ZIP64_EXTRA_TAG = 0x0001
_ZIP64_EOCD = b"PK\x06\x06"
_ZIP64_LOCATOR = b"PK\x06\x07"
_ZIP64_EOCD_STRUCT = struct.Struct("<IQHHIIQQQQ")
_ZIP64_LOCATOR_STRUCT = struct.Struct("<IIQI")


@dataclass
class RepairResult:
    """Summary of what :func:`repair` checked, repaired, and could not repair."""

    input_path: str
    output_path: Optional[str]
    #: False for a dry run, when no output path was given, or when essential entries could not be recovered.
    written: bool
    #: True when at least one repair was applied (or would be applied on a dry run).
    repaired: bool
    input_bytes: int
    output_bytes: Optional[int]
    entries_recovered: int
    entries_lost: int
    fixes: List[str] = field(default_factory=list)
    unrepaired: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    def format_text(self) -> str:
        def fmt(n: Optional[int]) -> str:
            return "-" if n is None else _format_bytes(n)

        lines = [
            f"Input:        {self.input_path} ({fmt(self.input_bytes)})",
            f"Entries:      {self.entries_recovered:,} recovered, {self.entries_lost:,} lost",
            f"Repaired:     {'yes' if self.repaired else 'no'} ({len(self.fixes):,} fix(es))",
        ]
        for fix in self.fixes:
            lines.append(f"  + {fix}")
        if self.unrepaired:
            lines.append(f"Unrepaired:   {len(self.unrepaired):,} issue(s)")
            for item in self.unrepaired:
                lines.append(f"  ! {item}")
        if self.written:
            lines.append(f"Output:       {self.output_path} ({fmt(self.output_bytes)})")
        elif self.output_path is None:
            lines.append("Output:       not written (dry run)")
        else:
            lines.append("Output:       not written")
        lines.extend(f"Note:         {n}" for n in self.notes)
        return "\n".join(lines)


@dataclass
class _Entry:
    name_bytes: bytes
    u8_name: str
    flag: int
    method: int
    crc: int
    csize: int
    usize: int
    internal_attr: int
    payload_offset: int
    plain: Optional[bytes] = None


def _decode_zip_name(name_bytes: bytes, flag: int) -> str:
    if flag & 0x0800:
        return name_bytes.decode("utf-8", errors="replace")
    try:
        return name_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return name_bytes.decode("cp437", errors="replace")


def _parse_local_zip64_extra(extra: bytes, csize: int, usize: int) -> Tuple[int, int]:
    pos = 0
    n = len(extra)
    while pos + 4 <= n:
        tag, sz = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if pos + sz > n:
            break
        if tag == _ZIP64_EXTRA_TAG:
            ep = pos
            if usize == _ZIP64_SENTINEL and ep + 8 <= pos + sz:
                (usize,) = struct.unpack_from("<Q", extra, ep)
                ep += 8
            if csize == _ZIP64_SENTINEL and ep + 8 <= pos + sz:
                (csize,) = struct.unpack_from("<Q", extra, ep)
                ep += 8
            break
        pos += sz
    return csize, usize


def _verify_entry_stream(
    fp,
    payload_offset: int,
    method: int,
    csize: int,
    expected_usize: int,
    expected_crc: int,
    *,
    capture_plain: bool = False,
) -> Tuple[bool, Optional[bytes], str]:
    """Verify compressed bytes at *payload_offset*; optionally return decompressed bytes."""
    fp.seek(payload_offset)
    if method not in (0, 8):
        return False, None, f"unsupported compression method {method}"
    decomp = zlib.decompressobj(-15) if method == 8 else None
    crc = 0
    actual_usize = 0
    captured = bytearray() if capture_plain else None
    left = csize
    try:
        while left:
            chunk = fp.read(min(left, _CHUNK))
            if not chunk:
                return False, None, "compressed stream truncated"
            left -= len(chunk)
            if decomp is not None:
                plain = decomp.decompress(chunk)
            else:
                plain = chunk
            if plain:
                crc = zlib.crc32(plain, crc)
                actual_usize += len(plain)
                if captured is not None:
                    captured += plain
        if decomp is not None:
            tail = decomp.flush()
            if tail:
                crc = zlib.crc32(tail, crc)
                actual_usize += len(tail)
                if captured is not None:
                    captured += tail
            if not decomp.eof:
                return False, None, "compressed DEFLATE stream ended before EOF marker"
    except zlib.error as exc:
        return False, None, f"corrupt DEFLATE stream ({exc})"

    crc &= 0xFFFFFFFF
    if crc != (expected_crc & 0xFFFFFFFF):
        return False, None, f"CRC-32 mismatch (stored {expected_crc:#010x}, actual {crc:#010x})"
    if actual_usize != expected_usize:
        return False, None, f"uncompressed size mismatch (stored {expected_usize}, actual {actual_usize})"
    return True, (bytes(captured) if captured is not None else None), ""


def _walk_local_entries(
    fp,
    zip_at: int,
    file_size: int,
    unrepaired: List[str],
) -> Tuple[List[_Entry], int]:
    """Scan local ``PK\\x03\\x04`` entries sequentially from *zip_at*.

    Returns ``(recovered_entries, lost_count)``.
    """
    entries: List[_Entry] = []
    lost = 0
    pos = zip_at
    while pos + 4 <= file_size:
        fp.seek(pos)
        sig = fp.read(4)
        if sig == ZIP_CENTRAL or sig == ZIP_END or sig == _ZIP64_EOCD:
            break
        if sig != ZIP_LOCAL:
            if entries:
                unrepaired.append(
                    f"unexpected bytes after last intact archive entry at offset 0x{pos:X}"
                )
            break
        if pos + 30 > file_size:
            unrepaired.append(f"truncated ZIP local header at offset 0x{pos:X}")
            lost += 1
            break
        rest = fp.read(26)
        (
            _ver,
            flag,
            method,
            _mtime,
            _mdate,
            crc,
            csize,
            usize,
            nlen,
            xlen,
        ) = struct.unpack("<HHHHHIIIHH", rest)
        if pos + 30 + nlen + xlen > file_size:
            unrepaired.append(f"truncated ZIP entry header metadata at offset 0x{pos:X}")
            lost += 1
            break
        name_bytes = fp.read(nlen)
        extra = fp.read(xlen)
        u8_name = _decode_zip_name(name_bytes, flag)
        csize, usize = _parse_local_zip64_extra(extra, csize, usize)
        payload_off = pos + 30 + nlen + xlen
        if (flag & 0x0008) and csize == 0 and usize == 0:
            unrepaired.append(
                f"archive entry {u8_name!r} uses a trailing data descriptor without local sizes"
            )
            lost += 1
            break
        if payload_off + csize > file_size:
            unrepaired.append(
                f"archive entry {u8_name!r} is cut short "
                f"({file_size - payload_off} of {csize} compressed bytes)"
            )
            lost += 1
            break
        ok, plain, reason = _verify_entry_stream(
            fp,
            payload_off,
            method,
            csize,
            usize,
            crc,
            capture_plain=(u8_name == "model.dat"),
        )
        if not ok:
            unrepaired.append(f"archive entry {u8_name!r} could not be recovered: {reason}")
            lost += 1
            pos = payload_off + csize
            continue
        internal_attr = 1 if (flag != 0 and u8_name.endswith(".xml")) else 0
        entries.append(
            _Entry(
                name_bytes=name_bytes,
                u8_name=u8_name,
                flag=flag & ~0x0008,
                method=method,
                crc=crc & 0xFFFFFFFF,
                csize=csize,
                usize=usize,
                internal_attr=internal_attr,
                payload_offset=payload_off,
                plain=plain,
            )
        )
        pos = payload_off + csize
    return entries, lost


def _load_archive(
    src_path: pathlib.Path,
    zip_at: int,
    file_size: int,
    fixes: List[str],
    unrepaired: List[str],
) -> Tuple[List[_Entry], int, bool]:
    """Load and verify archive entries, rebuilding from local headers if the directory is damaged.

    Returns ``(entries, lost_count, directory_rebuilt)``.
    """
    cd_ok = False
    entries: List[_Entry] = []
    lost = 0

    try:
        with zipfile.ZipFile(src_path, "r") as zf, open(src_path, "rb") as fp:
            infos = zf.infolist()
            cd_valid_entries: List[_Entry] = []
            cd_had_error = False
            for info in infos:
                lpos = int(info.header_offset)
                fp.seek(lpos)
                lh = fp.read(30)
                if len(lh) != 30 or lh[:4] != ZIP_LOCAL:
                    lpos = zip_at + int(info.header_offset)
                    fp.seek(lpos)
                    lh = fp.read(30)
                if len(lh) != 30 or lh[:4] != ZIP_LOCAL:
                    cd_had_error = True
                    break
                l_flag = struct.unpack_from("<H", lh, 6)[0]
                nlen, xlen = struct.unpack_from("<HH", lh, 26)
                name_bytes = fp.read(nlen)
                if len(name_bytes) != nlen:
                    cd_had_error = True
                    break
                u8_name = _decode_zip_name(name_bytes, l_flag)
                payload_off = lpos + 30 + nlen + xlen
                csize = int(info.compress_size)
                usize = int(info.file_size)
                if payload_off + csize > file_size:
                    cd_had_error = True
                    break
                ok, plain, reason = _verify_entry_stream(
                    fp,
                    payload_off,
                    info.compress_type,
                    csize,
                    usize,
                    info.CRC & 0xFFFFFFFF,
                    capture_plain=(u8_name == "model.dat"),
                )
                if not ok:
                    unrepaired.append(
                        f"archive entry {u8_name!r} is damaged: {reason}"
                    )
                    lost += 1
                    continue
                cd_valid_entries.append(
                    _Entry(
                        name_bytes=name_bytes,
                        u8_name=u8_name,
                        flag=info.flag_bits & ~0x0008,
                        method=info.compress_type,
                        crc=info.CRC & 0xFFFFFFFF,
                        csize=csize,
                        usize=usize,
                        internal_attr=info.internal_attr,
                        payload_offset=payload_off,
                        plain=plain,
                    )
                )
            if not cd_had_error:
                cd_ok = True
                entries = cd_valid_entries
    except (zipfile.BadZipFile, EOFError, OSError, struct.error, ValueError):
        cd_ok = False

    if cd_ok:
        return entries, lost, False

    # Central directory missing, cut, or inconsistent: rebuild from local headers.
    unrepaired.clear()
    with open(src_path, "rb") as fp:
        entries, lost = _walk_local_entries(fp, zip_at, file_size, unrepaired)
    return entries, lost, True


def _parse_container_head(
    md: bytes, pos: int, expected_tag: int
) -> Optional[Tuple[int, int, bool]]:
    """Parse a container header and optional ``0063`` high-size record.

    Returns ``(stored_size, body_pos, has_size_word)``, or ``None`` if *md*
    does not carry *expected_tag* at *pos*. SketchUp 2021.0 and 2021.1 omit
    the 10-byte ``0063`` record on ``F401``, ``F901``, ``7017``, and ``7117``.
    """
    total = len(md)
    if pos + 6 > total:
        return None
    tag, low = struct.unpack_from("<HI", md, pos)
    if tag != expected_tag:
        return None
    if pos + 16 <= total:
        htag, hsize = struct.unpack_from("<HI", md, pos + 6)
        if htag == _SIZE_HIGH and hsize == 4:
            (high,) = struct.unpack_from("<I", md, pos + 12)
            return (high << 32) | low, pos + 16, True
    return low, pos + 6, False


def _check_unrepaired_references(
    md: bytes,
    by_name: Dict[str, _Entry],
    unrepaired: List[str],
) -> None:
    """Report missing referenced definitions, materials, or material.xml files."""
    total = len(md)
    f4 = _parse_container_head(md, 0, _F401)
    if f4 is None:
        return
    pos = f4[1]
    def_ids: set[int] = set()
    mat_ids: set[int] = set()
    def_refs: set[int] = set()
    mat_refs: set[int] = set()
    missing_mat_xml: List[str] = []

    while pos + 6 <= total:
        tag, sz = struct.unpack_from("<HI", md, pos)
        if tag == _F901:
            f9 = _parse_container_head(md, pos, _F901)
            c70 = _parse_container_head(md, f9[1], _7017) if f9 is not None else None
            c71 = _parse_container_head(md, c70[1], _7117) if c70 is not None else None
            if c71 is None:
                return
            dpos = c71[1]
            while dpos + 6 <= total:
                dt, ds = struct.unpack_from("<HI", md, dpos)
                if dt != _7C15 or dpos + 6 + ds > total:
                    break
                rec = md[dpos : dpos + 6 + ds]
                did = _entity_id_from_tlv_span(rec, 0, len(rec))
                if did is not None:
                    def_ids.add(did)
                def_refs |= _refs(_DEF_REF, rec)
                mat_refs |= _refs(_MAT_REF, rec)
                dpos += 6 + ds
            pos = dpos
            continue
        if pos + 6 + sz > total:
            return
        payload = md[pos + 6 : pos + 6 + sz]
        if tag == _F701:
            top = _children(payload)
            if top and len(top) == 1 and top[0][0] == _D430:
                mgr = _children(top[0][1]) or []
                for mt, mb in mgr:
                    if mt == _D530:
                        for mtag, rec in (_children(mb) or []):
                            if mtag != _C832:
                                continue
                            mid = _material_id(rec)
                            if mid is not None:
                                mat_ids.add(mid)
                            fields = _children(rec) or []
                            folder = next(
                                (
                                    b.decode("utf-8", errors="replace")
                                    for t, b in fields
                                    if t == _CC32
                                ),
                                "",
                            )
                            if folder and f"materials/{folder}/material.xml" not in by_name:
                                missing_mat_xml.append(folder)
        elif tag not in (0x01F8, 0x0206):
            def_refs |= _refs(_DEF_REF, payload)
            mat_refs |= _refs(_MAT_REF, payload)
        pos += 6 + sz

    missing_defs = sorted(d for d in (def_refs - def_ids) if d != 0)
    if missing_defs:
        sample = ", ".join(str(d) for d in missing_defs[:5])
        suffix = f" (+{len(missing_defs) - 5} more)" if len(missing_defs) > 5 else ""
        unrepaired.append(
            f"dangling definition reference(s) in model.dat: id {sample}{suffix} (not yet repaired)"
        )
    missing_mats = sorted(m for m in (mat_refs - mat_ids) if m != 0)
    if missing_mats:
        sample = ", ".join(str(m) for m in missing_mats[:5])
        suffix = f" (+{len(missing_mats) - 5} more)" if len(missing_mats) > 5 else ""
        unrepaired.append(
            f"dangling material reference(s) in model.dat: id {sample}{suffix} (not yet repaired)"
        )
    if missing_mat_xml:
        sample = ", ".join(repr(f) for f in missing_mat_xml[:5])
        suffix = f" (+{len(missing_mat_xml) - 5} more)" if len(missing_mat_xml) > 5 else ""
        unrepaired.append(
            f"missing material.xml archive entr{'y' if len(missing_mat_xml) == 1 else 'ies'} "
            f"for {sample}{suffix} (not yet repaired)"
        )


def _check_definition_inner_records(md: bytes, def_pos: int, def_size: int) -> Optional[str]:
    """Check direct child TLV records inside a ``7C15`` definition for size overruns."""
    pos = def_pos + 6
    end = def_pos + 6 + def_size
    while pos + 6 <= end:
        ctag, csz = struct.unpack_from("<HI", md, pos)
        if pos + 6 + csz > end:
            return (
                f"inner record {ctag:04x} inside definition at offset 0x{def_pos:X} "
                f"declares {csz} bytes but only {end - pos - 6} remain (not repaired)"
            )
        pos += 6 + csz
    return None


def _repair_model_dat_containers(
    md: bytes,
    fixes: List[str],
    unrepaired: List[str],
) -> Tuple[bytes, bool]:
    """Verify and recompute ``F401``, ``F901``, ``7017``, and ``7117`` container sizes.

    Checks both the 32-bit length word and the ``0063`` upper-32-bit size word
    on each container, only rewriting containers when exact top-level record
    boundaries from offset 0 through ``len(md)`` are verified cleanly.
    Returns ``(new_model_dat, modified)``.
    """
    total = len(md)
    if total < 6:
        unrepaired.append("model.dat is too short to hold an F401 header")
        return md, False

    f4 = _parse_container_head(md, 0, _F401)
    if f4 is None:
        unrepaired.append("model.dat does not begin with an F401 container header")
        return md, False
    stored_f4, pos, f4_has_63 = f4

    # Walk actual top-level records inside F401 without trusting F401/F901/7017/7117 sizes.
    f9_info: Optional[Tuple[int, bool, int, bool, int, bool, int, int, int, int]] = None
    # (f9_pos, f9_has_63, p70, w70_has_63, p71, l71_has_63, defs_end, stored_f9, stored_70, stored_71)
    inner_issues: List[str] = []

    while pos < total:
        if pos + 6 > total:
            unrepaired.append(
                f"model.dat has {total - pos} trailing bytes at offset 0x{pos:X} "
                "(container sizes not guessed)"
            )
            return md, False
        tag, low = struct.unpack_from("<HI", md, pos)
        if tag == _F901:
            if f9_info is not None:
                unrepaired.append("model.dat contains multiple F901 sections (not repaired)")
                return md, False
            if pos + 18 > total:
                unrepaired.append(f"F901 section at offset 0x{pos:X} is truncated")
                return md, False
            f9 = _parse_container_head(md, pos, _F901)
            c70 = _parse_container_head(md, f9[1], _7017) if f9 is not None else None
            c71 = _parse_container_head(md, c70[1], _7117) if c70 is not None else None
            if f9 is None or c70 is None or c71 is None:
                unrepaired.append(
                    f"F901 at offset 0x{pos:X} does not follow F901 > 7017 > 7117 layout"
                )
                return md, False
            stored_f9, p70, f9_has_63 = f9
            stored_70, p71, w70_has_63 = c70
            stored_71, dpos, l71_has_63 = c71

            while dpos + 6 <= total:
                dtag, dsz = struct.unpack_from("<HI", md, dpos)
                if dtag != _7C15:
                    break
                if dpos + 6 + dsz > total:
                    unrepaired.append(
                        f"definition 7C15 at offset 0x{dpos:X} declares {dsz} bytes "
                        f"exceeding model.dat end ({total - dpos - 6} remaining)"
                    )
                    return md, False
                inner_err = _check_definition_inner_records(md, dpos, dsz)
                if inner_err is not None:
                    inner_issues.append(inner_err)
                dpos += 6 + dsz
            f9_info = (
                pos,
                f9_has_63,
                p70,
                w70_has_63,
                p71,
                l71_has_63,
                dpos,
                stored_f9,
                stored_70,
                stored_71,
            )
            pos = dpos
            continue

        if pos + 6 + low > total:
            unrepaired.append(
                f"top-level record {tag:04x} at offset 0x{pos:X} declares {low} bytes "
                f"exceeding model.dat end ({total - pos - 6} remaining)"
            )
            return md, False
        pos += 6 + low

    if inner_issues:
        unrepaired.extend(inner_issues)

    # Every top-level record boundary from 0 to total is now verified cleanly.
    buf = bytearray(md)
    modified = False

    def _fix_container(
        name: str, cpos: int, has_63: bool, stored: int, true_size: int
    ) -> None:
        nonlocal modified
        if stored == true_size:
            return
        if not has_63 and true_size >= (1 << 32):
            unrepaired.append(
                f"{name} container at 0x{cpos:X} requires {true_size} bytes "
                "(>= 4 GiB) but has no 0063 high-size word (not repaired)"
            )
            return
        struct.pack_into("<I", buf, cpos + 2, true_size & 0xFFFFFFFF)
        if has_63:
            old_high = stored >> 32
            new_high = true_size >> 32
            struct.pack_into("<I", buf, cpos + 12, new_high)
            fixes.append(
                f"recomputed {name} container size at 0x{cpos:X}: "
                f"{stored} -> {true_size} bytes (0063: {old_high} -> {new_high})"
            )
        else:
            fixes.append(
                f"recomputed {name} container size at 0x{cpos:X}: "
                f"{stored} -> {true_size} bytes"
            )
        modified = True

    _fix_container("F401", 0, f4_has_63, stored_f4, total - 6)
    if f9_info is not None:
        (
            f9_pos,
            f9_has_63,
            p70,
            w70_has_63,
            p71,
            l71_has_63,
            defs_end,
            stored_f9,
            stored_70,
            stored_71,
        ) = f9_info
        _fix_container("F901", f9_pos, f9_has_63, stored_f9, defs_end - f9_pos - 6)
        _fix_container("7017", p70, w70_has_63, stored_70, defs_end - p70 - 6)
        _fix_container("7117", p71, l71_has_63, stored_71, defs_end - p71 - 6)

    return (bytes(buf) if modified else md), modified


def _write_repaired_archive(
    src_path: pathlib.Path,
    dst_path: pathlib.Path,
    header: bytes,
    entries: List[_Entry],
    new_model_dat: Optional[bytes],
) -> List[int]:
    """Write repaired VFF ZIP archive atomically; return output CRC list."""
    tmp_path = dst_path.with_name(dst_path.name + ".repair-tmp")
    crcs: List[int] = []
    try:
        with open(src_path, "rb") as raw_fp, open(tmp_path, "wb") as out:
            out.write(header)
            base = out.tell()
            central = bytearray()

            def _emit_local(name_b: bytes, flag: int, method: int, crc: int, csz: int, usz: int) -> None:
                if csz >= _ZIP64_SENTINEL or usz >= _ZIP64_SENTINEL:
                    hc, hu = _ZIP64_SENTINEL, _ZIP64_SENTINEL
                    extra = struct.pack("<HHQQ", _ZIP64_EXTRA_TAG, 16, usz, csz)
                else:
                    hc, hu = csz, usz
                    extra = _ZIP64_EXTRA
                out.write(
                    _LOCAL.pack(
                        int.from_bytes(ZIP_LOCAL, "little"),
                        _VERSION_NEEDED,
                        flag,
                        method,
                        0,
                        _DOS_DATE,
                        crc,
                        hc,
                        hu,
                        len(name_b),
                        len(extra),
                    )
                )
                out.write(name_b)
                out.write(extra)

            def _emit_cd(
                name_b: bytes,
                flag: int,
                method: int,
                crc: int,
                csz: int,
                usz: int,
                internal: int,
                off: int,
            ) -> None:
                extra_vals: List[int] = []
                if usz >= _ZIP64_SENTINEL:
                    cd_u = _ZIP64_SENTINEL
                    extra_vals.append(usz)
                else:
                    cd_u = usz
                if csz >= _ZIP64_SENTINEL:
                    cd_c = _ZIP64_SENTINEL
                    extra_vals.append(csz)
                else:
                    cd_c = csz
                if off >= _ZIP64_SENTINEL:
                    cd_o = _ZIP64_SENTINEL
                    extra_vals.append(off)
                else:
                    cd_o = off
                if extra_vals:
                    cd_extra = struct.pack(
                        f"<HH{'Q' * len(extra_vals)}",
                        _ZIP64_EXTRA_TAG,
                        8 * len(extra_vals),
                        *extra_vals,
                    )
                    vm, vn = _VERSION_NEEDED, _VERSION_NEEDED
                else:
                    cd_extra = b""
                    vm, vn = 0, _CENTRAL_VERSION_NEEDED
                central.extend(
                    _CENTRAL.pack(
                        int.from_bytes(ZIP_CENTRAL, "little"),
                        vm,
                        vn,
                        flag,
                        method,
                        0,
                        _DOS_DATE,
                        crc,
                        cd_c,
                        cd_u,
                        len(name_b),
                        len(cd_extra),
                        0,
                        0,
                        internal,
                        0,
                        cd_o,
                    )
                )
                central.extend(name_b)
                central.extend(cd_extra)
                crcs.append(crc & 0xFFFFFFFF)

            for entry in entries:
                off = out.tell() - base
                if entry.u8_name == "model.dat" and new_model_dat is not None:
                    flag = 0
                    _emit_local(entry.name_bytes, flag, zipfile.ZIP_DEFLATED, 0, 0, 0)
                    start = out.tell()
                    comp = zlib.compressobj(_COMPRESSION_LEVEL, zlib.DEFLATED, -15)
                    crc = 0
                    mv = memoryview(new_model_dat)
                    for pos in range(0, len(new_model_dat), _CHUNK):
                        piece = bytes(mv[pos : pos + _CHUNK])
                        crc = zlib.crc32(piece, crc)
                        chunk = comp.compress(piece)
                        if chunk:
                            out.write(chunk)
                    tail = comp.flush()
                    if tail:
                        out.write(tail)
                    end = out.tell()
                    csz = end - start
                    usz = len(new_model_dat)
                    crc &= 0xFFFFFFFF
                    if usz >= _ZIP64_SENTINEL or csz >= _ZIP64_SENTINEL:
                        out.seek(base + off + 14)
                        out.write(struct.pack("<III", crc, _ZIP64_SENTINEL, _ZIP64_SENTINEL))
                        out.seek(base + off + 30 + len(entry.name_bytes))
                        out.write(struct.pack("<HHQQ", _ZIP64_EXTRA_TAG, 16, usz, csz))
                    else:
                        out.seek(base + off + 14)
                        out.write(struct.pack("<III", crc, csz, usz))
                    out.seek(end)
                    _emit_cd(
                        entry.name_bytes,
                        flag,
                        zipfile.ZIP_DEFLATED,
                        crc,
                        csz,
                        usz,
                        entry.internal_attr,
                        off,
                    )
                else:
                    _emit_local(
                        entry.name_bytes,
                        entry.flag,
                        entry.method,
                        entry.crc,
                        entry.csize,
                        entry.usize,
                    )
                    raw_fp.seek(entry.payload_offset)
                    left = entry.csize
                    while left:
                        chunk = raw_fp.read(min(left, _CHUNK))
                        if not chunk:
                            raise EOFError(f"archive entry {entry.u8_name!r} truncated while copying")
                        out.write(chunk)
                        left -= len(chunk)
                    _emit_cd(
                        entry.name_bytes,
                        entry.flag,
                        entry.method,
                        entry.crc,
                        entry.csize,
                        entry.usize,
                        entry.internal_attr,
                        off,
                    )

            cd_off = out.tell() - base
            cd_size = len(central)
            out.write(central)
            count = len(crcs)
            need_z64 = (
                count >= _ZIP64_COUNT_SENTINEL
                or cd_size >= _ZIP64_SENTINEL
                or cd_off >= _ZIP64_SENTINEL
            )
            if need_z64:
                e64_off = out.tell() - base
                out.write(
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
                        cd_off,
                    )
                )
                out.write(
                    _ZIP64_LOCATOR_STRUCT.pack(
                        int.from_bytes(_ZIP64_LOCATOR, "little"),
                        0,
                        e64_off,
                        1,
                    )
                )
                ec = _ZIP64_COUNT_SENTINEL if count >= _ZIP64_COUNT_SENTINEL else count
                es = _ZIP64_SENTINEL if cd_size >= _ZIP64_SENTINEL else cd_size
                eo = _ZIP64_SENTINEL if cd_off >= _ZIP64_SENTINEL else cd_off
            else:
                ec, es, eo = count, cd_size, cd_off
            out.write(
                _END.pack(
                    int.from_bytes(ZIP_END, "little"),
                    0,
                    0,
                    ec,
                    ec,
                    es,
                    eo,
                    0,
                )
            )
            try:
                word_off = _header_word_offset(header)
            except ValueError:
                word_off = -1
            if word_off >= 0:
                word = _vff_integrity_word_from_crcs(crcs)
                out.seek(word_off)
                out.write(struct.pack("<I", word))
        os.replace(tmp_path, dst_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return crcs


def repair(
    src: "str | os.PathLike[str]",
    dst: "Optional[str | os.PathLike[str]]" = None,
    *,
    dry_run: bool = False,
) -> RepairResult:
    """Write a repaired copy of *src* to *dst* without modifying *src*.

    With ``dry_run=True`` (or ``dst=None``), inspects *src* and reports what
    would be repaired and what could not be repaired without writing a file.
    Refuses to overwrite *src*.

    Only SketchUp 2021+ (VFF) files are supported.

    Raises:
        ValueError: *dst* resolves to *src*, or *src* is not a SketchUp 2021+ file.
    """
    src_path = pathlib.Path(src)
    dst_path = pathlib.Path(dst) if dst is not None else None
    write = dst_path is not None and not dry_run
    if dst_path is not None and (
        src_path.resolve() == dst_path.resolve()
        or (dst_path.exists() and os.path.samefile(src_path, dst_path))
    ):
        raise ValueError(f"Refusing to overwrite input file: {dst_path} is the input {src_path}")

    file_size = src_path.stat().st_size
    with open(src_path, "rb") as fp:
        head = fp.read(4096)
    zip_at = head.find(ZIP_LOCAL)
    if zip_at < 0 or head.find(b"VFF\x08\x00\x01\x00") < 0:
        raise ValueError(
            f"{src_path} is not a SketchUp 2021+ file; repair does not support older files yet"
        )
    header = bytes(head[:zip_at])

    fixes: List[str] = []
    unrepaired: List[str] = []
    notes: List[str] = []

    entries, lost, dir_rebuilt = _load_archive(src_path, zip_at, file_size, fixes, unrepaired)
    by_name = {e.u8_name: e for e in entries}

    has_model = "model.dat" in by_name and by_name["model.dat"].plain is not None
    has_meta = "meta/meta.dat" in by_name
    if not has_model:
        unrepaired.append("essential entry 'model.dat' is missing or unreadable")
    if not has_meta:
        unrepaired.append("essential entry 'meta/meta.dat' is missing or unreadable")

    can_write = has_model and has_meta
    if can_write and dir_rebuilt:
        fixes.append(
            f"rebuilt missing or damaged ZIP archive directory ({len(entries)} intact entries)"
        )
    elif can_write and lost > 0:
        fixes.append(
            f"omitted {lost} damaged non-essential archive "
            f"{'entry' if lost == 1 else 'entries'} and rebuilt archive directory"
        )

    if can_write and not any(n.startswith("styles/") and n.endswith("/style.xml") for n in by_name):
        unrepaired.append("styles are missing from the archive (style synthesis not yet supported)")

    new_model_dat: Optional[bytes] = None
    model_modified = False
    if has_model:
        orig_md = by_name["model.dat"].plain
        assert orig_md is not None
        unrepaired_before_md = len(unrepaired)
        repaired_md, model_modified = _repair_model_dat_containers(orig_md, fixes, unrepaired)
        if model_modified:
            new_model_dat = repaired_md
        if len(unrepaired) == unrepaired_before_md:
            _check_unrepaired_references(repaired_md, by_name, unrepaired)

    # Check VFF header integrity word against current and final entry CRCs.
    if can_write:
        try:
            word_off = _header_word_offset(header)
            (stored_word,) = struct.unpack_from("<I", header, word_off)
            orig_crcs = [e.crc for e in entries]
            expected_orig = _vff_integrity_word_from_crcs(orig_crcs)
            final_crcs = [
                (zlib.crc32(new_model_dat) & 0xFFFFFFFF)
                if (e.u8_name == "model.dat" and new_model_dat is not None)
                else e.crc
                for e in entries
            ]
            expected_final = _vff_integrity_word_from_crcs(final_crcs)
            if stored_word != expected_orig:
                fixes.append(
                    f"recomputed VFF header integrity word "
                    f"({stored_word:#010x} -> {expected_final:#010x})"
                )
            elif expected_final != stored_word:
                notes.append(
                    f"updated VFF header integrity word "
                    f"({stored_word:#010x} -> {expected_final:#010x})"
                )
        except (ValueError, struct.error):
            unrepaired.append("VFF file header has no integrity word slot")

    should_write = write and can_write and (bool(fixes) or not unrepaired)
    result = RepairResult(
        input_path=str(src_path),
        output_path=str(dst_path) if dst_path is not None else None,
        written=False,
        repaired=bool(fixes),
        input_bytes=file_size,
        output_bytes=None,
        entries_recovered=len(entries),
        entries_lost=lost,
        fixes=fixes,
        unrepaired=unrepaired,
        notes=notes,
    )

    if not should_write:
        if write and not can_write:
            notes.append("output file was not written because essential entries could not be recovered")
        elif write and unrepaired:
            notes.append("output file was not written because the detected damage cannot be repaired yet")
        return result

    assert dst_path is not None
    _write_repaired_archive(src_path, dst_path, header, entries, new_model_dat)
    result.written = True
    result.output_bytes = dst_path.stat().st_size
    return result
