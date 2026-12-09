"""Tests for #824: reading 0063 container high-size words, container size warnings,
and streaming model.dat (with temp-file mmap fallback) instead of loading it whole."""

from __future__ import annotations

import logging
import struct
import zipfile
from pathlib import Path

import pytest

import openskp
from openskp import SkpFile, _core
from openskp._vff_writer.archive import ZIP_LOCAL, _header_word_offset
from openskp.export.obj import to_obj
from openskp.health import _vff_integrity_word_from_crcs, health_report


def _build_rich_vff(path: Path) -> Path:
    """Create a writer-made 2021+ VFF file with definitions, instances, materials,
    tags, annotations (root + nested), and scenes."""
    b = openskp.create_vff()
    m_red = b.add_material("Red", (200, 30, 30))
    t_wall = b.add_layer("Wall", (40, 120, 200))

    d_box = b.add_component_definition(
        "Box",
        attributes={"note": "kept-value"},
        attribute_dict_name="info",
    )
    d_box.add_face(
        [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
        material=m_red,
        layer=t_wall,
    )
    d_box.add_text("BoxLabel", (5, 5, 1))
    d_box.close()

    b.add_instance(d_box, translation=(0, 0, 0))
    b.add_instance(d_box, translation=(20, 0, 0))
    b.add_face([(0, 20, 0), (10, 20, 0), (10, 30, 0), (0, 30, 0)], material=m_red)
    b.add_text("RootLabel", (5, 25, 1))
    b.add_dimension((0, 20, 0), (10, 20, 0), offset=3.0)
    b.add_scene("Main", (50, -50, 50), (10, 10, 0))
    b.save(path)
    return path


def _rewrite_model_dat(src: Path, dst: Path, new_md: bytes) -> Path:
    raw = src.read_bytes()
    zip_at = raw.find(ZIP_LOCAL)
    header = bytearray(raw[:zip_at])
    with zipfile.ZipFile(src, "r") as zin:
        entries = [(i, zin.read(i.filename)) for i in zin.infolist()]
    with open(dst, "wb") as fp:
        fp.write(header)
        with zipfile.ZipFile(fp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            crcs = []
            for info, data in entries:
                payload = new_md if info.filename == "model.dat" else data
                zout.writestr(info.filename, payload)
                crcs.append(zout.getinfo(info.filename).CRC & 0xFFFFFFFF)
        word = _vff_integrity_word_from_crcs(crcs)
        fp.seek(_header_word_offset(bytes(header)))
        fp.write(struct.pack("<I", word))
    return dst


def _find_container_offsets(md: bytes) -> dict[str, tuple[int, int]]:
    """Return ``tag_name -> (header_offset, high_word_value_offset)`` for F401/F901/7017/7117."""
    out: dict[str, tuple[int, int]] = {}
    t0, _ = struct.unpack_from("<HI", md, 0)
    assert t0 == 0x01F4
    ht, hs = struct.unpack_from("<HI", md, 6)
    assert (ht, hs) == (0x0063, 4)
    out["F401"] = (0, 12)
    pos = 16
    while pos + 6 <= len(md):
        t, sz = struct.unpack_from("<HI", md, pos)
        if t == 0x01F9:
            out["F901"] = (pos, pos + 12)
            p70 = pos + 16
            assert struct.unpack_from("<HI", md, p70)[0] == 0x1770
            out["7017"] = (p70, p70 + 12)
            p71 = p70 + 16
            assert struct.unpack_from("<HI", md, p71)[0] == 0x1771
            out["7117"] = (p71, p71 + 12)
            break
        pos += 6 + sz
    return out


def test_full_parse_streams_model_dat_without_whole_read(tmp_path, monkeypatch):
    src = _build_rich_vff(tmp_path / "rich.skp")

    read_calls: list[str] = []
    real_read = zipfile.ZipFile.read

    def spy_read(self, name, pwd=None):
        entry = name.filename if isinstance(name, zipfile.ZipInfo) else name
        read_calls.append(entry)
        if entry == "model.dat":
            raise AssertionError("full_parse() must stream model.dat instead of calling ZipFile.read('model.dat')")
        return real_read(self, name, pwd)

    monkeypatch.setattr(zipfile.ZipFile, "read", spy_read)
    model = SkpFile.open(src).parse()
    assert "model.dat" not in read_calls
    defs = list(model.definitions.values())
    assert [d.name for d in defs] == ["Box"]
    assert defs[0].attribute_dictionaries["info"]["note"] == "kept-value"
    assert len(model.root.instances) == 2
    assert len(model.root.faces) == 1
    assert [t.text for t in model.root.texts] == ["RootLabel"]
    assert [t.text for t in defs[0].texts] == ["BoxLabel"]
    assert len(model.dimensions) == 1
    assert [p.name for p in model.pages] == ["Main"]


@pytest.mark.parametrize("container", ["F401", "F901", "7017", "7117"])
def test_bad_0063_high_word_warns_in_reader_and_flags_health(tmp_path, caplog, container):
    src = _build_rich_vff(tmp_path / "base.skp")
    with zipfile.ZipFile(src) as zf:
        md = bytearray(zf.read("model.dat"))
    offsets = _find_container_offsets(bytes(md))
    _, high_off = offsets[container]
    struct.pack_into("<I", md, high_off, 1)
    bad = _rewrite_model_dat(src, tmp_path / f"bad_0063_{container}.skp", bytes(md))

    with caplog.at_level(logging.WARNING, logger="openskp"):
        model = SkpFile.open(bad).parse()

    assert any(container in r.message and "0063=1" in r.message for r in caplog.records)
    # Falls back safely to low 32-bit size instead of returning an empty model.
    assert [d.name for d in model.definitions.values()] == ["Box"]
    assert len(model.root.instances) == 2

    hr = health_report(bad)
    assert hr.verdict == "needs_repair"
    assert any(w.tag == container and "0063=1" in w.detail for w in hr.damage.wrong_size_words)


def test_shrunk_f401_and_f901_containers_emit_warnings(tmp_path, caplog):
    src = _build_rich_vff(tmp_path / "base.skp")
    with zipfile.ZipFile(src) as zf:
        orig_md = zf.read("model.dat")
    offsets = _find_container_offsets(orig_md)

    # 1. Shrink F401 so trailing records sit outside its declared size.
    md_f4 = bytearray(orig_md)
    old_f4 = struct.unpack_from("<I", md_f4, 2)[0]
    struct.pack_into("<I", md_f4, 2, old_f4 - 20)
    bad_f4 = _rewrite_model_dat(src, tmp_path / "shrunk_f401.skp", bytes(md_f4))
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="openskp"):
        SkpFile.open(bad_f4).parse()
    assert any("F401" in r.message and "trailing" in r.message for r in caplog.records)

    # 2. Shrink 7117 so its definitions exceed 7117's declared end.
    md_71 = bytearray(orig_md)
    p71, _ = offsets["7117"]
    old_71 = struct.unpack_from("<I", md_71, p71 + 2)[0]
    struct.pack_into("<I", md_71, p71 + 2, max(10, old_71 - 24))
    bad_71 = _rewrite_model_dat(src, tmp_path / "shrunk_7117.skp", bytes(md_71))
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="openskp"):
        SkpFile.open(bad_71).parse()
    assert any("7117" in r.message for r in caplog.records)


def test_mmap_fallback_path_matches_streaming(tmp_path, monkeypatch):
    src = _build_rich_vff(tmp_path / "rich.skp")
    expected_obj = to_obj(SkpFile.open(src).build_scene())

    # Strip the 0063 word inside F901 (updating F401/F901 sizes) so the
    # streaming fast path triggers _FallbackToBuffer and exercises the
    # temp-file mmap fallback when _MMAP_FALLBACK_THRESHOLD = 1.
    with zipfile.ZipFile(src) as zf:
        orig_md = zf.read("model.dat")
    offsets = _find_container_offsets(orig_md)
    p9, _ = offsets["F901"]
    f9_sz = struct.unpack_from("<I", orig_md, p9 + 2)[0]
    f4_sz = struct.unpack_from("<I", orig_md, 2)[0]
    patched = bytearray(orig_md[: p9 + 6] + orig_md[p9 + 16 :])
    struct.pack_into("<I", patched, p9 + 2, f9_sz - 10)
    struct.pack_into("<I", patched, 2, f4_sz - 10)
    fallback_skp = _rewrite_model_dat(src, tmp_path / "fallback.skp", bytes(patched))

    monkeypatch.setattr(_core, "_MMAP_FALLBACK_THRESHOLD", 1)
    model = SkpFile.open(fallback_skp).parse()
    assert [d.name for d in model.definitions.values()] == ["Box"]
    assert len(model.root.instances) == 2
    assert to_obj(SkpFile.open(fallback_skp).build_scene()) == expected_obj


def test_scan_model_headers_0063_warns_when_0063_missing_on_over_4gib(caplog):
    # Minimal virtual buffer view: simulates F401 with 0063=0 on a >4 GiB model.dat
    class _FakeOver4G:
        def __init__(self, header: bytes, size: int) -> None:
            self._header = header
            self._size = size

        def __len__(self) -> int:
            return self._size

        def __getitem__(self, item):
            return self._header[item]

    total = (1 << 32) + 128
    low = (total - 6) & 0xFFFFFFFF
    hdr = struct.pack("<HIHII", 0x01F4, low, 0x0063, 4, 0)
    fake = _FakeOver4G(hdr, total)
    # _unpack_header uses struct.unpack_from on a buffer, so test via monkeypatch
    orig_unpack = _core._unpack_header
    _core._unpack_header = lambda d, p: orig_unpack(d._header, p)
    try:
        orig_from = struct.unpack_from
        with caplog.at_level(logging.WARNING, logger="openskp"):
            res = _core._scan_model_headers_0063(hdr, total) if False else None
            # Verify via a patched _read_container_high_word on the virtual object
            orig_hw = _core._read_container_high_word
            _core._read_container_high_word = lambda d, p, e: 0 if p == 0 else None
            try:
                res = _core._scan_model_headers_0063(fake, total)
            finally:
                _core._read_container_high_word = orig_hw
        assert res is None
        assert any("0063=0" in r.message and "wrapped-length recovery" in r.message for r in caplog.records)
        _ = orig_from
    finally:
        _core._unpack_header = orig_unpack


def test_streamed_instance_offsets_match_non_streamed_path(monkeypatch):
    fixture = Path(__file__).parent / "fixtures" / "nesting_2021.skp"
    streamed = _core.full_parse(str(fixture))

    def force_fallback(zf, total_size):
        raise _core._FallbackToBuffer()

    monkeypatch.setattr(_core, "_iter_vff_model_dat_records", force_fallback)
    buffered = _core.full_parse(str(fixture))

    with zipfile.ZipFile(fixture, "r") as zf:
        model_dat = zf.read("model.dat")

    def _collect_offsets(parsed):
        out = {}
        for def_id, info in parsed["defs_dict"].items():
            insts = info["builder"].instances
            if not insts:
                continue
            out[def_id] = [
                (inst["offset"], [c.offset for c in inst["children"]])
                for inst in insts
            ]
        return out

    streamed_offsets = _collect_offsets(streamed)
    buffered_offsets = _collect_offsets(buffered)
    assert streamed_offsets == buffered_offsets
    # Verify both root and nested-definition instances were checked and point to
    # exact 6419 headers inside model.dat.
    assert "ROOT" in streamed_offsets
    assert any(k != "ROOT" for k in streamed_offsets)
    for entries in streamed_offsets.values():
        for inst_off, child_offs in entries:
            assert model_dat[inst_off : inst_off + 2] == b"\x64\x19"
            assert all(child_off > inst_off for child_off in child_offs)
