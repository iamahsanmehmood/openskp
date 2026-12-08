"""Tests for ``openskp.purge`` and ``openskp purge`` (#825)."""

from __future__ import annotations

import io
import json
import pathlib
import struct
import zipfile
import zlib

import pytest

import openskp
from openskp import PurgeResult, SkpFile, SkpParseError, health_report, purge
from openskp._core import _zip_entry_utf8
from openskp._vff_writer.archive import ZIP_LOCAL, _header_word_offset, build_zip, read_zip
from openskp.health import _vff_integrity_word_from_crcs
from openskp.purge import _Stream, _children, _filter_materials, _pack, _size_fields

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
PRE_2021 = FIXTURES / "provenance_traces_2017.skp"

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)
SQUARE = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]

USED_DEFINITIONS = {"A group", "Nested", "Placed"}
UNUSED_DEFINITIONS = {"Orphan", "Orphan child"}
USED_MATERIALS = {
    "In a placed definition",
    "On a back face",
    "On a root face",
    "On an instance",
    "Used texture",
}
UNUSED_MATERIALS = {"Never used", "Only in an unused definition", "Unused texture"}


def _build(path: pathlib.Path, *, bloated: bool = True) -> pathlib.Path:
    """Build a small VFF model with (when *bloated*) unused nested definitions and materials."""
    b = openskp.create_vff()
    m_root = b.add_material("On a root face", (200, 30, 30, 255))
    m_placed = b.add_material("In a placed definition", (30, 200, 30, 255))
    m_instance = b.add_material("On an instance", (30, 30, 200, 255))
    m_back = b.add_material("On a back face", (200, 200, 30, 255))
    textured = b.add_texture_material_bytes("Used texture", TINY_PNG, filename="used.png")
    if bloated:
        m_orphan = b.add_material("Only in an unused definition", (90, 90, 90, 255))
        b.add_material("Never used", (1, 2, 3, 255))
        b.add_texture_material_bytes("Unused texture", TINY_PNG, filename="unused.png")

    nested = b.add_component_definition("Nested")
    nested.add_face(SQUARE, material=m_placed)
    nested.close()
    placed = b.add_component_definition("Placed")
    placed.add_face(SQUARE, material=textured, back_material=m_back)
    placed.add_instance(nested, translation=(0, 0, 5))
    placed.close()
    if bloated:
        # "Orphan child" is placed, but only inside a definition nothing places.
        orphan_child = b.add_component_definition("Orphan child")
        orphan_child.add_face(SQUARE, material=m_orphan)
        orphan_child.close()
        orphan = b.add_component_definition("Orphan")
        orphan.add_face(SQUARE)
        orphan.add_instance(orphan_child)
        orphan.close()

    b.add_instance(placed, translation=(20, 0, 0), material=m_instance)
    b.add_instance(placed, translation=(40, 0, 0))
    group = b.add_group("A group")
    group.add_face(SQUARE)
    group.close()
    b.add_face(SQUARE, material=m_root)
    b.save(str(path))
    return path


def _names(path: pathlib.Path) -> tuple[set[str], set[str]]:
    model = SkpFile.open(path).parse()
    return (
        {d.name for d in model.definitions.values()},
        {m.name for m in model.materials},
    )


def _scene(path: pathlib.Path) -> tuple:
    """Reachable scene DAG from ROOT with resolved material names (O(|D| + |I|))."""
    model = SkpFile.open(path).parse()
    by_id = model.materials_by_id

    def material(ident):
        if ident is None:
            return ""
        assert ident in by_id, f"material {ident} is used but missing"
        return by_id[ident].name

    def block_sig(entities):
        faces = tuple(
            sorted(
                (material(f.material_id), material(f.back_material_id), len(f.loops), f.normal)
                for f in entities.faces.values()
            )
        )
        insts = tuple(
            sorted(
                (
                    model.definitions[inst.ref_idx].name,
                    tuple(round(v, 6) for v in inst.matrix),
                    material(inst.material_id),
                )
                for inst in entities.instances
            )
        )
        return (len(entities.vertices), len(entities.edges), faces, insts)

    seen: set[int] = set()
    stack = [inst.ref_idx for inst in model.root.instances]
    while stack:
        ref = stack.pop()
        assert ref in model.definitions, f"an instance references missing definition {ref}"
        if ref in seen:
            continue
        seen.add(ref)
        stack.extend(inst.ref_idx for inst in model.definitions[ref].instances)

    defs_sig = tuple(
        sorted((model.definitions[ref].name, block_sig(model.definitions[ref])) for ref in seen)
    )
    return (block_sig(model.root), defs_sig)


def _model_data(path: pathlib.Path) -> bytes:
    with zipfile.ZipFile(path) as zf:
        return zf.read("model.dat")


def _entry_names(path: pathlib.Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        return [_zip_entry_utf8(zf, i.filename) for i in zf.infolist()]


def _rewrite_vff(src: pathlib.Path, dst: pathlib.Path, mutate_entries) -> pathlib.Path:
    """Helper to mutate entries of a VFF file and rewrite a valid VFF header integrity word."""
    raw = src.read_bytes()
    z = raw.index(ZIP_LOCAL)
    hdr = bytearray(raw[:z])
    entries = read_zip(raw, z)
    entries = mutate_entries(entries)
    zbytes = build_zip(entries)
    crcs = [zlib.crc32(e.data) & 0xFFFFFFFF for e in entries]
    struct.pack_into("<I", hdr, _header_word_offset(bytes(hdr)), _vff_integrity_word_from_crcs(crcs))
    dst.write_bytes(bytes(hdr) + zbytes)
    return dst


def _inject_selected_material_tag(model_dat: bytes, selected_id: int) -> bytes:
    """Inject a ``30D6`` selected-material tag into ``F701 > 30D4`` of *model_dat*."""
    top_kids = _children(model_dat[16:])
    assert top_kids is not None
    out_kids = []
    for tag, payload in top_kids:
        if tag != 0x01F7:
            out_kids.append((tag, payload))
            continue
        d4 = _children(payload)
        assert d4 is not None and len(d4) == 1 and d4[0][0] == 0x30D4
        mgr = _children(d4[0][1])
        assert mgr is not None
        sel_bytes = selected_id.to_bytes((selected_id.bit_length() + 7) // 8 or 1, "little")
        mgr = [item for item in mgr if item[0] != 0x30D6]
        mgr.append((0x30D6, sel_bytes))
        out_kids.append((tag, _pack(0x30D4, b"".join(_pack(t, b) for t, b in mgr))))
    body = model_dat[6:16] + b"".join(_pack(t, p) for t, p in out_kids)
    return _pack(0x01F4, body)


def test_purge_removes_what_nothing_uses(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    assert _names(src) == (
        USED_DEFINITIONS | UNUSED_DEFINITIONS,
        USED_MATERIALS | UNUSED_MATERIALS,
    )
    dst = tmp_path / "purged.skp"

    result = purge(src, dst)

    assert isinstance(result, PurgeResult)
    assert result.written is True
    assert (result.definitions_before, result.definitions_removed) == (5, 2)
    assert (result.materials_before, result.materials_removed) == (8, 3)
    assert result.definition_bytes_removed > 0
    assert result.model_data_bytes_after < result.model_data_bytes_before
    assert result.model_data_bytes_after == len(_model_data(dst))
    assert result.output_bytes == dst.stat().st_size
    assert result.notes == []
    assert _names(dst) == (USED_DEFINITIONS, USED_MATERIALS)

    report = health_report(dst)
    assert report.damage.has_damage is False
    assert report.damage.integrity_word_valid is True
    assert report.broken_reference_count == 0
    assert report.unused_definition_count == 0
    assert report.unreachable_definition_count == 0
    assert report.unused_material_count == 0


def test_purge_keeps_what_the_model_draws(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    dst = tmp_path / "purged.skp"
    purge(src, dst)
    assert _scene(dst) == _scene(src)


def test_purge_matches_a_model_that_never_had_the_unused_things(tmp_path):
    bloated = _build(tmp_path / "bloated.skp")
    clean = _build(tmp_path / "clean.skp", bloated=False)
    dst = tmp_path / "purged.skp"
    purge(bloated, dst)
    assert _names(dst) == _names(clean)
    assert _scene(dst) == _scene(clean)


def test_purge_removes_the_files_of_removed_materials(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    dst = tmp_path / "purged.skp"
    result = purge(src, dst)

    before, after = _entry_names(src), _entry_names(dst)
    removed = [n for n in before if n not in after]
    assert sorted(removed) == [
        "materials/Never used/material.xml",
        "materials/Only in an unused definition/material.xml",
        "materials/Unused texture/Unused texture.png",
        "materials/Unused texture/material.xml",
    ]
    assert result.archive_entries_removed == len(removed)
    # Everything kept stays in its original order.
    assert after == [n for n in before if n in after]
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst) as b:
        assert b.testzip() is None
        for name in after:
            if name != "model.dat":
                assert b.read(name) == a.read(name)


def test_purge_keeps_selected_material_30d6_and_omits_dangling_30d6(tmp_path):
    """Tag 30D6 keeps the selected material when present, and is omitted whenever
    its material ID is not kept (otherwise SketchUp's C API refuses the file)."""
    src = _build(tmp_path / "bloated.skp")
    parsed = SkpFile.open(src).parse()
    never_id = next(m.id for m in parsed.materials if m.name == "Never used")

    # 1. Unused material selected via 30D6 is kept along with its 30D6 tag and XML.
    with_sel = _rewrite_vff(
        src,
        tmp_path / "with_selected.skp",
        lambda entries: [
            type(e)(
                e.name,
                _inject_selected_material_tag(e.data, never_id) if e.name == "model.dat" else e.data,
                e.flag,
                e.internal_attr,
            )
            for e in entries
        ],
    )
    out_sel = tmp_path / "purged_selected.skp"
    res = purge(with_sel, out_sel)
    assert res.materials_removed == 2  # Never used kept because 30D6 selects it
    defs, mats = _names(out_sel)
    assert defs == USED_DEFINITIONS
    assert mats == USED_MATERIALS | {"Never used"}
    assert "materials/Never used/material.xml" in _entry_names(out_sel)
    assert b"\xd6\x30" in _model_data(out_sel)

    # 2. If 30D6 points to a material that is not kept (dangling in input, or
    #    explicitly removed via keep_selected=False), 30D6 must be omitted.
    with_dangling = _rewrite_vff(
        src,
        tmp_path / "with_dangling_30d6.skp",
        lambda entries: [
            type(e)(
                e.name,
                _inject_selected_material_tag(e.data, 999999) if e.name == "model.dat" else e.data,
                e.flag,
                e.internal_attr,
            )
            for e in entries
        ],
    )
    out_fixed = tmp_path / "purged_dangling_30d6.skp"
    res2 = purge(with_dangling, out_fixed)
    assert res2.materials_removed == 3
    assert b"\xd6\x30" not in _model_data(out_fixed)
    assert health_report(out_fixed).damage.has_damage is False

    # Direct unit test of _filter_materials(..., keep_selected=False): removes material AND omits 30D6.
    md = _model_data(with_sel)
    f7_payload = next(p for t, p in (_children(md[16:]) or ()) if t == 0x01F7)
    rebuilt_drop, total, removed_drop, kept_drop = _filter_materials(
        f7_payload, set(), keep_selected=False
    )
    assert total == 8
    assert "Never used" in removed_drop
    assert "Never used" not in kept_drop
    assert b"\xd6\x30" not in rebuilt_drop


def test_purge_removes_only_unused_definition_thumbnails(tmp_path):
    """Thumbnails referenced only by removed definitions are dropped; thumbnails
    referenced by kept definitions (even if also referenced by removed ones) stay."""
    from openskp._vff_writer.archive import ZipEntry

    src = _build(tmp_path / "bloated.skp")

    def add_thumbnails(entries):
        out = list(entries)
        out.append(ZipEntry("thumbnails/orphan_only.png", TINY_PNG, flag=0))
        out.append(ZipEntry("thumbnails/kept_def.png", TINY_PNG, flag=0))
        out.append(ZipEntry("thumbnails/shared.png", TINY_PNG, flag=0))
        for e in out:
            if e.name != "model.dat":
                continue
            md = e.data
            top_kids = _children(md[16:])
            new_kids = []
            for tag, payload in top_kids:
                if tag != 0x01F9:
                    new_kids.append((tag, payload))
                    continue
                # F901 -> 0063 + 7017 -> 0063 + 7117 -> 0063 + 7C15 records
                w7017 = payload[10:]
                t70, s70 = struct.unpack_from("<HI", w7017, 0)
                assert t70 == 0x1770
                w7117 = w7017[16 : 6 + s70]
                t71, s71 = struct.unpack_from("<HI", w7117, 0)
                assert t71 == 0x1771
                defs = _children(w7117[16 : 6 + s71])
                new_defs = []
                for dt, dp in defs:
                    if b"Orphan child" in dp:
                        dp += _pack(0x232A, b"thumbnails/orphan_only.png")
                        dp += _pack(0x232A, b"thumbnails/shared.png")
                    elif b"Placed" in dp:
                        dp += _pack(0x232A, b"thumbnails/kept_def.png")
                        dp += _pack(0x232A, b"thumbnails/shared.png")
                    new_defs.append((dt, dp))
                d_bytes = b"".join(_pack(dt, dp) for dt, dp in new_defs)
                l_rec = _pack(0x1771, w7117[6:16] + d_bytes)
                w_rec = _pack(0x1770, w7017[6:16] + l_rec)
                new_kids.append((0x01F9, payload[:10] + w_rec))
            e.data = _pack(0x01F4, md[6:16] + b"".join(_pack(t, p) for t, p in new_kids))
        return out

    with_thumbs = _rewrite_vff(src, tmp_path / "with_thumbs.skp", add_thumbnails)
    dst = tmp_path / "purged_thumbs.skp"
    purge(with_thumbs, dst)

    after = _entry_names(dst)
    assert "thumbnails/orphan_only.png" not in after
    assert "thumbnails/kept_def.png" in after
    assert "thumbnails/shared.png" in after
    assert _scene(dst) == _scene(with_thumbs)


def test_purge_keeps_shared_texture_folder_for_kept_material(tmp_path):
    """When an unused material's folder holds a texture referenced by a kept
    material's XML (e.g. colourized or PBR shared image), the folder is kept."""
    src = _build(tmp_path / "bloated.skp")

    def link_shared_texture(entries):
        out = []
        for e in entries:
            data = e.data
            if e.name == "materials/Used texture/material.xml":
                assert b'path="./Used texture.png"' in data
                data = data.replace(
                    b'path="./Used texture.png"',
                    b'path="materials/Unused texture/Unused texture.png"',
                )
            out.append(type(e)(e.name, data, e.flag, e.internal_attr))
        return out

    shared = _rewrite_vff(src, tmp_path / "shared_tex.skp", link_shared_texture)
    dst = tmp_path / "purged_shared.skp"
    res = purge(shared, dst)

    assert res.materials_removed == 3
    after = _entry_names(dst)
    assert "materials/Unused texture/Unused texture.png" in after
    assert "materials/Never used/material.xml" not in after


def test_purge_preserves_layer_material_with_same_xml_name(tmp_path):
    """A user paint material named ``Layer_Foo`` (unused) must not delete the
    layer material folder ``materials/Layer_Foo_1/material.xml`` referenced in F801."""
    src = FIXTURES / "sdk_saved_layer_named_material_2021.skp"
    # Verify fixture has both Layer_Foo and Layer_Foo_1 folders
    before = _entry_names(src)
    assert "materials/Layer_Foo/material.xml" in before
    assert "materials/Layer_Foo_1/material.xml" in before

    dst = tmp_path / "purged_layer_named.skp"
    res = purge(src, dst)
    after = _entry_names(dst)
    # Layer_Foo_1 belongs to layer Foo in F801 and must always be kept.
    assert "materials/Layer_Foo_1/material.xml" in after
    assert res.notes == []
    assert health_report(dst).damage.has_damage is False


def test_purge_preserves_non_ascii_utf8_zip_filenames(tmp_path):
    """Non-ASCII UTF-8 ZIP entry names written without ZIP bit 11 must not be
    corrupted by CP437 double-encoding."""
    src = FIXTURES / "annotation_layers_vff.skp"
    before = _entry_names(src)
    assert any(ord(ch) > 127 for name in before for ch in name)

    dst = tmp_path / "purged_utf8.skp"
    purge(src, dst)
    after = _entry_names(dst)
    assert after == before
    assert health_report(dst).damage.has_damage is False


def test_purge_writes_a_valid_integrity_word(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    dst = tmp_path / "purged.skp"
    purge(src, dst)

    data = dst.read_bytes()
    header = data[: data.index(b"PK\x03\x04")]
    (stored,) = struct.unpack_from("<I", header, _header_word_offset(header))
    with zipfile.ZipFile(dst) as zf:
        crcs = [i.CRC & 0xFFFFFFFF for i in zf.infolist()]
    assert stored == _vff_integrity_word_from_crcs(crcs)


def test_purge_meta_at_index_one_has_valid_integrity_word_without_notes(tmp_path):
    """SDK-saved files with meta/meta.dat at index 1 use the universal integrity
    word rule and emit no spurious integrity warning note."""
    src = FIXTURES / "definition_attribute_dictionaries_2026.skp"
    dst = tmp_path / "purged_meta1.skp"
    res = purge(src, dst)
    assert res.notes == []
    report = health_report(dst)
    assert report.damage.integrity_word_valid is True


def test_purging_again_changes_nothing(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    once = tmp_path / "once.skp"
    twice = tmp_path / "twice.skp"
    purge(src, once)

    result = purge(once, twice)

    assert result.definitions_removed == 0
    assert result.materials_removed == 0
    assert result.archive_entries_removed == 0
    assert _model_data(twice) == _model_data(once)


def test_a_model_with_nothing_unused_keeps_its_model_data(tmp_path):
    src = _build(tmp_path / "clean.skp", bloated=False)
    dst = tmp_path / "purged.skp"
    result = purge(src, dst)
    assert result.definitions_removed == 0
    assert result.materials_removed == 0
    assert _model_data(dst) == _model_data(src)
    assert _entry_names(dst) == _entry_names(src)


def test_dry_run_reports_and_writes_nothing(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    dst = tmp_path / "purged.skp"
    before = src.read_bytes()

    result = purge(src, dst, dry_run=True)

    assert result.written is False
    assert result.output_bytes is None
    assert (result.definitions_removed, result.materials_removed) == (2, 3)
    assert not dst.exists()
    assert src.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bloated.skp"]

    without_output = purge(src)
    assert without_output.written is False
    assert without_output.definitions_removed == 2


def test_the_input_is_never_changed(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    before = src.read_bytes()
    purge(src, tmp_path / "purged.skp")
    assert src.read_bytes() == before


def test_purge_refuses_to_write_over_the_input(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    before = src.read_bytes()
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        purge(src, src)
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        purge(src, tmp_path / "sub" / ".." / "bloated.skp")
    assert src.read_bytes() == before


def test_purge_says_older_files_are_not_supported(tmp_path):
    with pytest.raises(ValueError, match=r"not a SketchUp 2021\+ file"):
        purge(PRE_2021, tmp_path / "out.skp")
    assert list(tmp_path.iterdir()) == []


def test_a_damaged_file_is_refused_and_leaves_nothing_behind(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    data = src.read_bytes()
    cut = tmp_path / "cut.skp"
    cut.write_bytes(data[: len(data) - 200])

    with pytest.raises(SkpParseError):
        purge(cut, tmp_path / "out.skp")

    assert sorted(p.name for p in tmp_path.iterdir()) == ["bloated.skp", "cut.skp"]


def test_model_data_cut_short_is_refused(tmp_path):
    """model.dat whose outer record claims more bytes than the entry holds."""
    src = _build(tmp_path / "bloated.skp")
    broken = tmp_path / "broken.skp"
    data = src.read_bytes()
    zip_at = data.index(b"PK\x03\x04")
    with zipfile.ZipFile(src) as zin, open(broken, "wb") as out:
        out.write(data[:zip_at])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                payload = zin.read(info)
                if info.filename == "model.dat":
                    payload = payload[: len(payload) // 2]
                zout.writestr(info.filename, payload)
        out.write(buf.getvalue())

    with pytest.raises(SkpParseError, match="cannot purge"):
        purge(broken, tmp_path / "out.skp")
    assert not (tmp_path / "out.skp").exists()
    assert not (tmp_path / "out.skp.purge-tmp").exists()


def test_a_wrong_checksum_on_the_model_data_is_refused(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    data = bytearray(src.read_bytes())
    zip_at = data.index(b"PK\x03\x04")
    with zipfile.ZipFile(src) as zf:
        info = zf.getinfo("model.dat")
    wrong = struct.pack("<I", info.CRC ^ 0xFFFFFFFF)
    local_off = info.header_offset if data[info.header_offset : info.header_offset + 4] == b"PK\x03\x04" else zip_at + info.header_offset
    data[local_off + 14 : local_off + 18] = wrong
    central = data.rindex(b"PK\x01\x02", 0, data.rindex(b"model.dat"))
    data[central + 16 : central + 20] = wrong
    broken = tmp_path / "broken.skp"
    broken.write_bytes(bytes(data))

    with pytest.raises(SkpParseError, match="damaged"):
        purge(broken, tmp_path / "out.skp")
    with pytest.raises(SkpParseError, match="damaged"):
        purge(broken, dry_run=True)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bloated.skp", "broken.skp"]


def test_sizes_over_4_gib_use_the_high_word():
    """A container's size is 64 bits: the header's u32 and the 0063 word after it."""
    low, record = _size_fields(5 * 2**30 + 7)
    assert low == 2**30 + 7
    assert record == struct.pack("<HII", 0x0063, 4, 1)
    assert _size_fields(1234) == (1234, struct.pack("<HII", 0x0063, 4, 0))

    stream = _Stream(io.BytesIO(struct.pack("<HI", 0x01F4, 16) + record), 16)
    assert stream.container(0x01F4) == 6 + (1 << 32) + 16


def test_all_vff_repo_fixtures_purge_cleanly(tmp_path):
    """Every 2021+ VFF fixture in the repository purges cleanly without losing
    any placed geometry or breaking ZIP integrity."""
    vff_count = 0
    for src in sorted(FIXTURES.glob("*.skp")):
        raw = src.read_bytes()
        z = raw.find(ZIP_LOCAL)
        if z < 0 or b"VFF\x08\x00\x01\x00" not in raw[:z]:
            continue
        vff_count += 1
        dst = tmp_path / f"purged_{src.name}"
        res = purge(src, dst)
        assert res.written is True
        assert _scene(dst) == _scene(src), f"placed scene differed for {src.name}"
        with zipfile.ZipFile(dst) as zf:
            assert zf.testzip() is None
    assert vff_count >= 30


def test_result_text_and_dict(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    result = purge(src, tmp_path / "purged.skp")
    as_dict = result.to_dict()
    assert as_dict["definitions_removed"] == 2
    assert json.loads(json.dumps(as_dict)) == as_dict
    text = result.format_text()
    assert text.isascii()
    assert "Definitions:  5 -> 3 (2 unused" in text
    assert "Materials:    8 -> 5 (3 unused)" in text


def test_cli_purge(tmp_path, capsys):
    src = _build(tmp_path / "bloated.skp")
    dst = tmp_path / "purged.skp"

    assert openskp.main(["purge", str(src), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "not written (dry run)" in out
    assert not dst.exists()

    assert openskp.main(["purge", str(src), str(dst), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["written"] is True
    assert report["definitions_removed"] == 2
    assert report["materials_removed"] == 3
    assert _names(dst) == (USED_DEFINITIONS, USED_MATERIALS)


def test_cli_purge_errors(tmp_path, capsys):
    src = _build(tmp_path / "bloated.skp")

    assert openskp.main(["purge", str(src)]) == 1
    assert "give an output path" in capsys.readouterr().err

    assert openskp.main(["purge", str(src), str(src)]) == 1
    assert "Refusing to overwrite" in capsys.readouterr().err

    assert openskp.main(["purge", str(PRE_2021), str(tmp_path / "out.skp")]) == 1
    assert "not a SketchUp 2021+ file" in capsys.readouterr().err
    assert not (tmp_path / "out.skp").exists()
