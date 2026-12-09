"""Tests for ``openskp.repair`` and ``openskp repair`` CLI (SketchUp 2021+ VFF)."""

from __future__ import annotations

import hashlib
import json
import pathlib
import struct
import sys
import zipfile
import zlib

import pytest

import openskp
from openskp._vff_writer.archive import (
    ZIP_LOCAL,
    ZipEntry,
    _header_word_offset,
    build_zip,
    read_zip,
)
from openskp.cli import main as cli_main
from openskp.health import _vff_integrity_word_from_crcs

_PURGE_MOD = sys.modules["openskp.purge"]


def _make_png_2x2() -> bytes:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    raw = b"\x00" + b"\xff\x00\x00\x00\xff\x00" + b"\x00" + b"\x00\x00\xff\xff\xff\x00"
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


def _build_writer_model(path: pathlib.Path) -> pathlib.Path:
    """Build a self-contained VFF model using openskp's own writer."""
    b = openskp.create_vff()
    walls = b.add_layer("Walls")
    brick = b.add_texture_material_bytes(
        "RedBrick", _make_png_2x2(), 12.0, 12.0, filename="brick.png"
    )
    blue = b.add_material("BluePaint", (40, 90, 200, 255))
    b.add_face(
        [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
        material=brick,
        layer=walls,
    )
    with b.add_component_definition("BoxA") as d1:
        d1.add_face([(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)], material=blue)
        d1.add_face([(0, 0, 4), (0, 4, 4), (4, 4, 4), (4, 0, 4)], material=blue)
    with b.add_component_definition("BoxB") as d2:
        d2.add_face([(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)], material=brick)
    b.add_instance(d1, translation=(20, 0, 0), layer=walls)
    b.add_instance(d2, translation=(30, 0, 0))
    b.add_scene("Front", eye=(0, -50, 20), target=(10, 5, 2))
    b.save(path)
    return path


def _rewrite_vff(
    src: pathlib.Path,
    dst: pathlib.Path,
    *,
    md_fn=None,
    filter_entry=None,
    word_xor: int = 0,
) -> pathlib.Path:
    raw = src.read_bytes()
    zip_at = raw.index(ZIP_LOCAL)
    header = bytearray(raw[:zip_at])
    entries = read_zip(raw, zip_at)
    new_entries = []
    for e in entries:
        if filter_entry is not None and not filter_entry(e.name):
            continue
        data = e.data
        if e.name == "model.dat" and md_fn is not None:
            buf = bytearray(data)
            res = md_fn(buf)
            data = bytes(res if res is not None else buf)
        new_entries.append(
            ZipEntry(name=e.name, data=data, flag=e.flag, internal_attr=e.internal_attr)
        )
    crcs = [zlib.crc32(e.data) & 0xFFFFFFFF for e in new_entries]
    word = _vff_integrity_word_from_crcs(crcs) ^ word_xor
    struct.pack_into("<I", header, _header_word_offset(bytes(header)), word & 0xFFFFFFFF)
    dst.write_bytes(bytes(header) + build_zip(new_entries))
    return dst


def _find_containers(md: bytes) -> dict[str, int]:
    pos = 16
    while pos + 6 <= len(md):
        tag, sz = struct.unpack_from("<HI", md, pos)
        if tag == 0x01F9:
            return {"F401": 0, "F901": pos, "7017": pos + 16, "7117": pos + 32}
        pos += 6 + sz
    return {"F401": 0}


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _assert_clean_model(path: pathlib.Path) -> None:
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None
    model = openskp.SkpFile.open(path).parse()
    assert len(model.definitions) == 2
    assert len(model.root.faces) == 1
    assert len(model.root.instances) == 2
    assert len(model.materials) == 2
    assert len(model.pages) == 1
    report = openskp.health_report(path)
    assert report.verdict == "fine"
    assert not report.damage.has_damage


def test_repair_healthy_file_is_noop_copy(tmp_path: pathlib.Path) -> None:
    src = _build_writer_model(tmp_path / "healthy.skp")
    dst = tmp_path / "out.skp"
    before_hash = _sha256(src)

    res = openskp.repair(src, dst)

    assert _sha256(src) == before_hash
    assert res.written is True
    assert res.repaired is False
    assert res.fixes == []
    assert res.unrepaired == []
    assert res.entries_lost == 0
    assert res.output_bytes == dst.stat().st_size
    _assert_clean_model(dst)


@pytest.mark.parametrize(
    "mode",
    ["no_directory", "inside_directory", "last_100_bytes"],
)
def test_repair_rebuilds_cut_archive_directory(tmp_path: pathlib.Path, mode: str) -> None:
    src = _build_writer_model(tmp_path / "base.skp")
    raw = src.read_bytes()
    zip_at = raw.index(ZIP_LOCAL)
    with zipfile.ZipFile(src) as zf:
        start_cd = zf.start_dir
    if mode == "no_directory":
        cut = raw[: zip_at + start_cd]
    elif mode == "inside_directory":
        cut = raw[: zip_at + start_cd + 120]
    else:
        cut = raw[:-100]

    dmg = tmp_path / f"dmg_{mode}.skp"
    dmg.write_bytes(cut)
    before_hash = _sha256(dmg)
    dst = tmp_path / f"rep_{mode}.skp"

    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(dmg)

    res = openskp.repair(dmg, dst)

    assert _sha256(dmg) == before_hash
    assert res.written is True
    assert res.repaired is True
    assert res.entries_lost == 0
    assert res.unrepaired == []
    assert any("ZIP archive directory" in f for f in res.fixes)
    _assert_clean_model(dst)


def test_repair_recomputes_wrong_integrity_word(tmp_path: pathlib.Path) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    dmg = _rewrite_vff(base, tmp_path / "dmg_word.skp", word_xor=0x5A5A5A5A)
    dst = tmp_path / "rep_word.skp"

    assert openskp.health_report(dmg).damage.integrity_word_valid is False

    res = openskp.repair(dmg, dst)

    assert res.written is True
    assert res.repaired is True
    assert res.unrepaired == []
    assert any("integrity word" in f for f in res.fixes)
    _assert_clean_model(dst)


@pytest.mark.parametrize(
    ("container", "delta"),
    [
        ("F401", 100),
        ("F401", -100),
        ("F901", 100),
        ("7017", -100),
        ("7117", 100),
    ],
)
def test_repair_recomputes_wrong_container_low_sizes(
    tmp_path: pathlib.Path, container: str, delta: int
) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    with zipfile.ZipFile(base) as zf:
        cs = _find_containers(zf.read("model.dat"))
    cpos = cs[container]

    def _corrupt(buf: bytearray) -> None:
        (v,) = struct.unpack_from("<I", buf, cpos + 2)
        struct.pack_into("<I", buf, cpos + 2, (v + delta) & 0xFFFFFFFF)

    dmg = _rewrite_vff(base, tmp_path / f"dmg_{container}_{delta}.skp", md_fn=_corrupt)
    dst = tmp_path / f"rep_{container}_{delta}.skp"

    res = openskp.repair(dmg, dst)

    assert res.written is True
    assert res.repaired is True
    assert res.unrepaired == []
    assert any(f"recomputed {container} container size" in f for f in res.fixes)
    _assert_clean_model(dst)


@pytest.mark.parametrize("targets", [("F401",), ("F901",), ("7017",), ("7117",), ("F401", "F901", "7017", "7117")])
def test_repair_recomputes_wrong_0063_high_words(
    tmp_path: pathlib.Path, targets: tuple[str, ...]
) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    with zipfile.ZipFile(base) as zf:
        cs = _find_containers(zf.read("model.dat"))

    def _corrupt(buf: bytearray) -> None:
        for t in targets:
            struct.pack_into("<I", buf, cs[t] + 12, 1)

    dmg = _rewrite_vff(base, tmp_path / f"dmg_high_{'_'.join(targets)}.skp", md_fn=_corrupt)
    dst = tmp_path / f"rep_high_{'_'.join(targets)}.skp"

    res = openskp.repair(dmg, dst)

    assert res.written is True
    assert res.repaired is True
    assert res.unrepaired == []
    for t in targets:
        assert any(f"recomputed {t} container size" in f and "0063: 1 -> 0" in f for f in res.fixes)
    _assert_clean_model(dst)


def test_repair_combined_directory_containers_and_integrity_word(tmp_path: pathlib.Path) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    with zipfile.ZipFile(base) as zf:
        cs = _find_containers(zf.read("model.dat"))

    def _corrupt(buf: bytearray) -> None:
        (v0,) = struct.unpack_from("<I", buf, cs["F401"] + 2)
        struct.pack_into("<I", buf, cs["F401"] + 2, v0 + 100)
        struct.pack_into("<I", buf, cs["F901"] + 12, 1)
        (v71,) = struct.unpack_from("<I", buf, cs["7117"] + 2)
        struct.pack_into("<I", buf, cs["7117"] + 2, v71 - 50)

    tmp_mod = _rewrite_vff(base, tmp_path / "tmp_combo.skp", md_fn=_corrupt, word_xor=0x12345678)
    raw = tmp_mod.read_bytes()
    with zipfile.ZipFile(tmp_mod) as zf:
        cd_off = zf.start_dir
    dmg = tmp_path / "dmg_combo.skp"
    dmg.write_bytes(raw[: raw.index(ZIP_LOCAL) + cd_off])

    preview = openskp.repair(dmg, dry_run=True)
    assert preview.written is False
    assert preview.repaired is True
    assert len(preview.fixes) == 5
    assert preview.unrepaired == []

    dst = tmp_path / "rep_combo.skp"
    res = openskp.repair(dmg, dst)
    assert res.written is True
    assert res.repaired is True
    assert res.fixes == preview.fixes
    assert res.unrepaired == []
    _assert_clean_model(dst)


def test_repair_omits_damaged_non_essential_texture_and_reports_it(tmp_path: pathlib.Path) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    raw = bytearray(base.read_bytes())
    with zipfile.ZipFile(base) as zf:
        tex_info = next(
            i for i in zf.infolist() if i.filename.startswith("materials/") and i.filename.endswith(".png")
        )
    flip_at = (
        tex_info.header_offset
        + 30
        + len(tex_info.filename.encode("utf-8"))
        + 20
        + tex_info.compress_size // 2
    )
    raw[flip_at] ^= 0xFF
    dmg = tmp_path / "dmg_tex.skp"
    dmg.write_bytes(bytes(raw))
    dst = tmp_path / "rep_tex.skp"

    res = openskp.repair(dmg, dst)

    assert res.written is True
    assert res.repaired is True
    assert res.entries_lost == 1
    assert any(tex_info.filename in u for u in res.unrepaired)
    assert any("omitted 1 damaged non-essential" in f for f in res.fixes)
    _assert_clean_model(dst)


@pytest.mark.parametrize("kind", ["cut_inside_model", "cut_before_model", "corrupt_model_byte"])
def test_repair_refuses_unrecoverable_model_dat(tmp_path: pathlib.Path, kind: str) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    raw = base.read_bytes()
    with zipfile.ZipFile(base) as zf:
        mi = zf.getinfo("model.dat")
    if kind == "cut_inside_model":
        damaged = raw[: mi.header_offset + 30 + 9 + mi.compress_size // 2]
    elif kind == "cut_before_model":
        damaged = raw[: mi.header_offset]
    else:
        buf = bytearray(raw)
        buf[mi.header_offset + 30 + 9 + 20 + mi.compress_size // 2] ^= 0xFF
        damaged = bytes(buf)

    dmg = tmp_path / f"dmg_{kind}.skp"
    dmg.write_bytes(damaged)
    dst = tmp_path / f"rep_{kind}.skp"

    res = openskp.repair(dmg, dst)

    assert res.written is False
    assert res.repaired is False
    assert not dst.exists()
    assert any("model.dat" in u for u in res.unrepaired)


def test_repair_reports_unrepaired_structural_and_reference_damage(tmp_path: pathlib.Path) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    with zipfile.ZipFile(base) as zf:
        survey = _PURGE_MOD._survey(zf)
        cs = _find_containers(zf.read("model.dat"))

    # 1. Inner record inside definition claims too many bytes.
    def _break_inner(buf: bytearray) -> None:
        struct.pack_into("<I", buf, survey.definitions_start + 6 + 2, 0x00FFFFFF)

    dmg_inner = _rewrite_vff(base, tmp_path / "dmg_inner.skp", md_fn=_break_inner)
    dst_inner = tmp_path / "rep_inner.skp"
    res_inner = openskp.repair(dmg_inner, dst_inner)
    assert res_inner.written is False
    assert not dst_inner.exists()
    assert any("inner record" in u for u in res_inner.unrepaired)

    # 2. Placed definition missing.
    def _drop_def(buf: bytearray) -> bytearray:
        pos = survey.definitions_start
        (sz,) = struct.unpack_from("<I", buf, pos + 2)
        new = bytearray(buf[:pos] + buf[pos + 6 + sz :])
        for k in ("F401", "F901", "7017", "7117"):
            (v,) = struct.unpack_from("<I", new, cs[k] + 2)
            struct.pack_into("<I", new, cs[k] + 2, v - (6 + sz))
        return new

    dmg_def = _rewrite_vff(base, tmp_path / "dmg_def.skp", md_fn=_drop_def)
    dst_def = tmp_path / "rep_def.skp"
    res_def = openskp.repair(dmg_def, dst_def)
    assert res_def.written is False
    assert not dst_def.exists()
    assert any("dangling definition reference" in u for u in res_def.unrepaired)

    # 3. Used material missing from F701 list.
    def _drop_mat(buf: bytearray) -> bytearray:
        pos = 16
        while pos + 6 <= len(buf):
            tag, sz = struct.unpack_from("<HI", buf, pos)
            if tag == 0x01F7:
                payload = bytes(buf[pos + 6 : pos + 6 + sz])
                mid = next(iter(survey.root_materials))
                used = set(survey.root_materials)
                for d in survey.definitions.values():
                    used |= d.materials
                got = _PURGE_MOD._filter_materials(payload, used - {mid})
                assert got is not None and got[2]
                new_p = got[0]
                delta = len(new_p) - sz
                new = bytearray(
                    buf[:pos] + struct.pack("<HI", tag, len(new_p)) + new_p + buf[pos + 6 + sz :]
                )
                (v,) = struct.unpack_from("<I", new, 2)
                struct.pack_into("<I", new, 2, v + delta)
                return new
            pos += 6 + sz
        raise AssertionError("F701 not found")

    dmg_mat = _rewrite_vff(base, tmp_path / "dmg_mat.skp", md_fn=_drop_mat)
    dst_mat = tmp_path / "rep_mat.skp"
    res_mat = openskp.repair(dmg_mat, dst_mat)
    assert res_mat.written is False
    assert not dst_mat.exists()
    assert any("dangling material reference" in u for u in res_mat.unrepaired)

    # 4. Styles missing from archive.
    dmg_styles = _rewrite_vff(
        base,
        tmp_path / "dmg_styles.skp",
        filter_entry=lambda n: not n.startswith("styles/"),
    )
    dst_styles = tmp_path / "rep_styles.skp"
    res_styles = openskp.repair(dmg_styles, dst_styles)
    assert res_styles.written is False
    assert not dst_styles.exists()
    assert any("styles are missing" in u for u in res_styles.unrepaired)


def test_repair_refuses_overwrite_and_pre_2021_files(tmp_path: pathlib.Path) -> None:
    src = _build_writer_model(tmp_path / "model.skp")
    with pytest.raises(ValueError, match="overwrite"):
        openskp.repair(src, src)

    classic = tmp_path / "classic.skp"
    b = openskp.create()
    b.add_face([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)])
    b.save(classic)
    with pytest.raises(ValueError, match="SketchUp 2021"):
        openskp.repair(classic, tmp_path / "out.skp")


def test_repair_cli_text_json_dry_run_and_errors(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    raw = base.read_bytes()
    with zipfile.ZipFile(base) as zf:
        start_cd = zf.start_dir
        mi = zf.getinfo("model.dat")
    dmg = tmp_path / "cut.skp"
    dmg.write_bytes(raw[: raw.index(ZIP_LOCAL) + start_cd])
    dst = tmp_path / "fixed.skp"

    # Missing output without --dry-run -> exit 1
    assert cli_main(["repair", str(dmg)]) == 1
    assert "output path is required" in capsys.readouterr().err

    # --dry-run --json -> exit 0, nothing written
    assert cli_main(["repair", str(dmg), "--dry-run", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["written"] is False
    assert payload["repaired"] is True
    assert len(payload["fixes"]) == 1
    assert not dst.exists()

    # Actual write -> exit 0, repaired file clean
    assert cli_main(["repair", str(dmg), str(dst)]) == 0
    out_text = capsys.readouterr().out
    assert "Repaired:     yes" in out_text
    assert dst.exists()
    _assert_clean_model(dst)

    # Unrecoverable file -> exit 1 and no output written
    unrec = tmp_path / "unrec.skp"
    unrec.write_bytes(raw[: mi.header_offset])
    unrec_dst = tmp_path / "unrec_out.skp"
    assert cli_main(["repair", str(unrec), str(unrec_dst)]) == 1
    assert "Unrepaired:" in capsys.readouterr().out
    assert not unrec_dst.exists()


def _strip_0063_records(src: pathlib.Path, dst: pathlib.Path) -> pathlib.Path:
    """Create a SketchUp 2021.0/2021.1-style VFF copy with all four 0063 records removed."""
    with zipfile.ZipFile(src) as zf:
        md = zf.read("model.dat")
    t0, f4_sz = struct.unpack_from("<HI", md, 0)
    assert t0 == 0x01F4 and struct.unpack_from("<HI", md, 6) == (0x0063, 4)
    pos = 16
    f9_pos = -1
    while pos + 6 <= len(md):
        t, sz = struct.unpack_from("<HI", md, pos)
        if t == 0x01F9:
            f9_pos = pos
            break
        pos += 6 + sz
    assert f9_pos > 0
    p70 = f9_pos + 16
    p71 = p70 + 16
    f9_sz = struct.unpack_from("<I", md, f9_pos + 2)[0]
    w70_sz = struct.unpack_from("<I", md, p70 + 2)[0]
    l71_sz = struct.unpack_from("<I", md, p71 + 2)[0]
    stripped = (
        struct.pack("<HI", 0x01F4, f4_sz - 40)
        + md[16:f9_pos]
        + struct.pack("<HI", 0x01F9, f9_sz - 30)
        + struct.pack("<HI", 0x1770, w70_sz - 20)
        + struct.pack("<HI", 0x1771, l71_sz - 10)
        + md[p71 + 16 :]
    )
    assert len(stripped) == len(md) - 40
    return _rewrite_vff(src, dst, md_fn=lambda _: stripped)


def _find_no63_containers(md: bytes) -> dict[str, int]:
    out: dict[str, int] = {"F401": 0}
    assert struct.unpack_from("<H", md, 0)[0] == 0x01F4
    assert struct.unpack_from("<H", md, 6)[0] != 0x0063
    pos = 6
    while pos + 6 <= len(md):
        t, sz = struct.unpack_from("<HI", md, pos)
        if t == 0x01F9:
            out["F901"] = pos
            out["7017"] = pos + 6
            out["7117"] = pos + 12
            assert struct.unpack_from("<H", md, pos + 6)[0] == 0x1770
            assert struct.unpack_from("<H", md, pos + 12)[0] == 0x1771
            break
        pos += 6 + sz
    return out


def test_repair_sketchup_2021_0_without_0063_clean_and_damaged(tmp_path: pathlib.Path) -> None:
    base = _build_writer_model(tmp_path / "base.skp")
    no63 = _strip_0063_records(base, tmp_path / "no63.skp")

    # 1. Undamaged no-0063 file dry-runs clean (no fixes, no unrepaired, nothing written).
    clean_dry = openskp.repair(no63, dry_run=True)
    assert clean_dry.written is False
    assert clean_dry.repaired is False
    assert clean_dry.fixes == []
    assert clean_dry.unrepaired == []
    assert openskp.health_report(no63).verdict == "fine"

    # 2. Wrong container sizes (F401, F901, 7017, 7117) on a no-0063 file repair
    #    cleanly WITHOUT inventing any 0063 records.
    with zipfile.ZipFile(no63) as zf:
        orig_md = zf.read("model.dat")
    offs = _find_no63_containers(orig_md)
    bad_md = bytearray(orig_md)
    for tag_name in ("F401", "F901", "7017", "7117"):
        cpos = offs[tag_name]
        cur = struct.unpack_from("<I", bad_md, cpos + 2)[0]
        struct.pack_into("<I", bad_md, cpos + 2, cur + 123)
    dmg_sizes = _rewrite_vff(no63, tmp_path / "dmg_sizes.skp", md_fn=lambda _: bytes(bad_md))
    # Also cut off the ZIP archive directory and corrupt the header integrity word.
    raw_dmg = bytearray(dmg_sizes.read_bytes())
    with zipfile.ZipFile(dmg_sizes) as zf:
        start_cd = zf.start_dir
    word_off = _header_word_offset(bytes(raw_dmg[: raw_dmg.index(ZIP_LOCAL)]))
    struct.pack_into("<I", raw_dmg, word_off, struct.unpack_from("<I", raw_dmg, word_off)[0] ^ 0x55AA55AA)
    dmg_combo = tmp_path / "dmg_combo.skp"
    dmg_combo.write_bytes(bytes(raw_dmg[: raw_dmg.index(ZIP_LOCAL) + start_cd]))

    fixed = tmp_path / "fixed_no63.skp"
    res = openskp.repair(dmg_combo, fixed)
    assert res.written is True
    assert res.repaired is True
    assert res.unrepaired == []
    assert any("F401" in f and "0063" not in f for f in res.fixes)
    assert any("F901" in f and "0063" not in f for f in res.fixes)
    assert any("7017" in f and "0063" not in f for f in res.fixes)
    assert any("7117" in f and "0063" not in f for f in res.fixes)

    # Output model.dat must match the undamaged no-0063 bytes exactly (no 0063 invented!).
    with zipfile.ZipFile(fixed) as zf:
        fixed_md = zf.read("model.dat")
    assert fixed_md == orig_md
    _assert_clean_model(fixed)
