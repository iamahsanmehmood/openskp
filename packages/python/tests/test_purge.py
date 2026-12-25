"""Tests for ``openskp.purge`` and ``openskp purge`` (#825)."""

from __future__ import annotations

import io
import json
import pathlib
import struct
import sys
import zipfile
import zlib

import pytest

import openskp
from openskp import PurgeResult, SkpFile, SkpParseError, health_report, purge, purge_check
from openskp._core import _zip_entry_utf8
from openskp._vff_writer.archive import ZIP_LOCAL, _header_word_offset, build_zip, read_zip
from openskp.health import _vff_integrity_word_from_crcs
from openskp.purge import _Stream, _children, _filter_materials, _pack, _size_fields

purge_module = sys.modules["openskp.purge"]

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


def _material_30d6_tags(f7_payload: bytes) -> list[bytes]:
    """Return every ``30D6`` selected-material payload inside ``F701 > 30D4``."""
    d4 = _children(f7_payload)
    assert d4 is not None and len(d4) == 1 and d4[0][0] == 0x30D4
    mgr = _children(d4[0][1])
    assert mgr is not None
    return [payload for tag, payload in mgr if tag == 0x30D6]


def _model_30d6_tags(model_dat: bytes) -> list[bytes]:
    """Return every ``30D6`` selected-material payload inside ``F401 > F701 > 30D4``."""
    start = 16 if len(model_dat) >= 16 and struct.unpack_from("<H", model_dat, 6)[0] == 0x0063 else 6
    top_kids = _children(model_dat[start:])
    assert top_kids is not None
    f7_payload = next(payload for tag, payload in top_kids if tag == 0x01F7)
    return _material_30d6_tags(f7_payload)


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
    sel_tags = _model_30d6_tags(_model_data(out_sel))
    assert len(sel_tags) == 1 and int.from_bytes(sel_tags[0], "little") == never_id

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
    assert _model_30d6_tags(_model_data(out_fixed)) == []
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
    assert _material_30d6_tags(rebuilt_drop) == []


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
    """When a user paint material named ``Layer_Foo`` is unused while tag ``Foo``
    (backed by ``materials/Layer_Foo_1/material.xml``) is used, purging removes
    only the unused paint material and keeps the tag's material folder; when tag
    ``Foo`` itself is also unused, both folders are removed cleanly."""
    # 1. Tag Foo used + unused paint material Layer_Foo -> Layer_Foo dropped, Layer_Foo_1 kept
    src_used = tmp_path / "used_tag_layer_foo.skp"
    b = openskp.create_vff()
    ly_foo = b.add_layer("Foo", (30, 140, 200))
    b.add_material("Layer_Foo", (200, 10, 10, 255))
    b.add_face(SQUARE, layer=ly_foo)
    b.save(str(src_used))

    dst_used = tmp_path / "purged_used_tag_layer_foo.skp"
    res_used = purge(src_used, dst_used)
    assert res_used.materials_removed == 1
    assert res_used.tags_removed == 0
    assert {ly.name for ly in SkpFile.open(dst_used).parse().layers} == {"Layer0", "Foo"}
    assert health_report(dst_used).damage.has_damage is False

    # 2. Fixture where both tag Foo and paint material Layer_Foo are unused -> both purged
    src_fix = FIXTURES / "sdk_saved_layer_named_material_2021.skp"
    before = _entry_names(src_fix)
    assert "materials/Layer_Foo/material.xml" in before
    assert "materials/Layer_Foo_1/material.xml" in before

    dst_fix = tmp_path / "purged_layer_named.skp"
    res_fix = purge(src_fix, dst_fix)
    after_fix = _entry_names(dst_fix)
    assert res_fix.materials_removed == 1
    assert res_fix.tags_removed == 1
    assert "materials/Layer_Foo/material.xml" not in after_fix
    assert "materials/Layer_Foo_1/material.xml" not in after_fix
    assert "materials/Layer_Layer0/material.xml" in after_fix
    assert res_fix.notes == []
    assert health_report(dst_fix).verdict == "fine"


def _pack_id_runs(ids: list[int]) -> bytes:
    out = bytearray()
    for val in ids:
        raw = val.to_bytes((val.bit_length() + 7) // 8 or 1, "little")
        out.append(len(raw))
        out += raw
    return bytes(out)


def _make_folder_record(folder_id: int, name: str, layer_ids: list[int], children: list[bytes] = ()) -> bytes:
    raw_id = folder_id.to_bytes((folder_id.bit_length() + 7) // 8 or 1, "little")
    body = (
        _pack(0x05DC, _pack(0x05DE, raw_id))
        + _pack(0x3E81, name.encode("utf-8"))
        + _pack(0x3E83, b"".join(children))
        + _pack(0x3E84, _pack_id_runs(layer_ids))
        + _pack(0x3E82, b"\x00")
        + _pack(0x3E85, b"\x00")
    )
    return _pack(0x3E80, body)


def _read_active_layer_id(skp_path: pathlib.Path) -> int:
    md = _model_data(skp_path)
    f8 = next(p for t, p in (_children(md[16:]) or ()) if t == 0x01F8)
    mgr = _children((_children(f8) or ())[0][1]) or ()
    raw = next(b for t, b in mgr if t == 0x3A9A)
    return int.from_bytes(raw, "little")


def _read_folder_names(skp_path: pathlib.Path) -> list[str]:
    md = _model_data(skp_path)
    f8 = next(p for t, p in (_children(md[16:]) or ()) if t == 0x01F8)
    mgr = _children((_children(f8) or ())[0][1]) or ()
    b9 = next(b for t, b in mgr if t == 0x3A9B)

    def walk(buf: bytes, is_root: bool) -> list[str]:
        names: list[str] = []
        for t, p in _children(buf) or ():
            if t != 0x3E80:
                continue
            fields = _children(p) or ()
            if not is_root:
                nm = next((v.decode("utf-8") for ft, v in fields if ft == 0x3E81), "")
                names.append(nm)
            for ft, v in fields:
                if ft == 0x3E83:
                    names.extend(walk(v, False))
        return names

    return sorted(walk(b9, True))


def test_purge_removes_unused_tags_keeps_hidden_nested_layer0_and_resets_active(tmp_path):
    """Unused tags, tags used only by unused definitions, the unused active tag
    (reset to Layer0), and tags only hidden in a scene (stripped from 7150) are
    removed in one pass; Layer0 and tags on visible, hidden, nested, edge, or
    instance entities stay."""
    src_raw = tmp_path / "tags_raw.skp"
    b = openskp.create_vff()
    t_root = b.add_layer("Tag_Root", (200, 40, 40))
    t_hidden = b.add_layer("Tag_Hidden", (40, 200, 40))
    t_nested = b.add_layer("Tag_Nested", (40, 40, 200))
    t_inst = b.add_layer("Tag_Instance", (200, 200, 40))
    t_edge = b.add_layer("Tag_Edge", (200, 40, 200))
    t_unused_def = b.add_layer("Tag_OnlyInUnusedDef", (120, 120, 120))
    b.add_layer("Tag_Unused", (10, 20, 30))
    b.add_layer("Tag_UnusedActive", (40, 50, 60))
    t_unused_scene = b.add_layer("Tag_UnusedInScene", (70, 80, 90))

    b.add_face(SQUARE, layer=t_root)
    b.add_face([(20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0)], layer=t_hidden, hidden=True)
    b.add_polyline([(40, 0, 0), (50, 0, 0)], layer=t_edge)

    d_inner = b.add_component_definition("Inner")
    d_inner.add_face(SQUARE, layer=t_nested)
    d_inner.close()

    d_outer = b.add_component_definition("Outer")
    d_outer.add_instance(d_inner)
    d_outer.close()
    b.add_instance(d_outer, translation=(0, 30, 0), layer=t_inst)

    d_orphan = b.add_component_definition("Orphan")
    d_orphan.add_face(SQUARE, layer=t_unused_def)
    d_orphan.close()

    b.add_scene("Scene_1", (50, -50, 50), (0, 0, 0), hidden_layers=[t_root, t_unused_scene])
    b.save(str(src_raw))

    # Set active layer (3A9A) to Tag_UnusedActive
    skp_r = SkpFile.open(src_raw)
    skp_r.parse()
    lmap = skp_r._parsed["layer_id_to_name"]
    name_to_id = {nm: lid for lid, nm in lmap.items()}
    active_unused_id = name_to_id["Tag_UnusedActive"]
    layer0_id = name_to_id["Layer0"]

    def set_active_layer(entries):
        out = []
        for e in entries:
            data = e.data
            if e.name == "model.dat":
                top = _children(data[16:]) or ()
                new_top = []
                for t, p in top:
                    if t == 0x01F8:
                        mgr = _children((_children(p) or ())[0][1]) or ()
                        raw_act = active_unused_id.to_bytes(
                            (active_unused_id.bit_length() + 7) // 8 or 1, "little"
                        )
                        new_mgr = [
                            (mt, raw_act if mt == 0x3A9A else mb)
                            for mt, mb in mgr
                        ]
                        p = _pack(0x3A98, b"".join(_pack(mt, mb) for mt, mb in new_mgr))
                    new_top.append((t, p))
                data = _pack(0x01F4, data[6:16] + b"".join(_pack(t, p) for t, p in new_top))
            out.append(type(e)(e.name, data, e.flag, e.internal_attr))
        return out

    src = _rewrite_vff(src_raw, tmp_path / "tags_bloated.skp", set_active_layer)
    assert _read_active_layer_id(src) == active_unused_id

    # Dry-run reports tags accurately without writing
    dry = purge(src, dry_run=True)
    assert dry.written is False
    assert (dry.definitions_before, dry.definitions_removed) == (3, 1)
    assert (dry.tags_before, dry.tags_removed) == (10, 4)
    assert "Tags:         10 -> 6 (4 unused)" in dry.format_text()

    dst = tmp_path / "tags_purged.skp"
    res = purge(src, dst)
    assert res.written is True
    assert (res.definitions_before, res.definitions_removed) == (3, 1)
    assert (res.tags_before, res.tags_removed) == (10, 4)
    assert res.notes == []

    # Layer0 + 5 used tags kept; 4 unused tags removed; active layer reset to Layer0
    m_after = SkpFile.open(dst).parse()
    assert {ly.name for ly in m_after.layers} == {
        "Layer0",
        "Tag_Root",
        "Tag_Hidden",
        "Tag_Nested",
        "Tag_Instance",
        "Tag_Edge",
    }
    assert _read_active_layer_id(dst) == layer0_id

    # Scene_1 keeps Tag_Root hidden and drops Tag_UnusedInScene
    assert len(m_after.pages) == 1
    assert sorted(m_after.pages[0].hidden_layers) == ["Tag_Root"]

    # Layer_* material folders for removed tags are dropped from the ZIP
    after_entries = _entry_names(dst)
    for removed_tag in ("Tag_OnlyInUnusedDef", "Tag_Unused", "Tag_UnusedActive", "Tag_UnusedInScene"):
        assert f"materials/Layer_{removed_tag}/material.xml" not in after_entries
    for kept_tag in ("Layer0", "Tag_Root", "Tag_Hidden", "Tag_Nested", "Tag_Instance", "Tag_Edge"):
        assert f"materials/Layer_{kept_tag}/material.xml" in after_entries

    assert _scene(dst) == _scene(src)
    hr = health_report(dst)
    assert hr.verdict == "fine"
    assert hr.unused_tag_count == 0
    assert hr.broken_reference_count == 0
    assert hr.damage.has_damage is False


def test_purge_prunes_empty_and_becomes_empty_tag_folders_and_cleans_scene_7159(tmp_path):
    """Empty tag folders and nested folders whose tags are all purged are removed
    from F801 > 3A9B, and their IDs are stripped from scene 7159 hidden-folder runs."""
    src_raw = tmp_path / "folders_raw.skp"
    b = openskp.create_vff()
    t_used = b.add_layer("Tag_InFolderUsed", (200, 50, 50))
    t_deep_used = b.add_layer("Tag_DeepUsed", (50, 200, 50))
    b.add_layer("Tag_InFolderUnused", (50, 50, 200))
    b.add_layer("Tag_DeepUnused", (150, 150, 50))
    b.add_face(SQUARE, layer=t_used)
    b.add_face([(20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0)], layer=t_deep_used)
    b.add_scene("Scene_1", (50, -50, 50), (0, 0, 0), hidden_layers=[t_used])
    b.save(str(src_raw))

    skp_r = SkpFile.open(src_raw)
    skp_r.parse()
    lmap = skp_r._parsed["layer_id_to_name"]
    lid = {nm: i for i, nm in lmap.items()}

    f_empty_id = 5001
    f_kept_id = 5003
    root_folder_body = (
        _pack(0x3E81, b"")
        + _pack(
            0x3E83,
            b"".join(
                [
                    _make_folder_record(f_empty_id, "Folder_Empty", []),
                    _make_folder_record(5002, "Folder_BecomesEmpty", [lid["Tag_InFolderUnused"]]),
                    _make_folder_record(f_kept_id, "Folder_Kept", [lid["Tag_InFolderUsed"]]),
                    _make_folder_record(
                        5004,
                        "Folder_NestedParent",
                        [],
                        children=[
                            _make_folder_record(5005, "Folder_NestedEmpty", []),
                            _make_folder_record(5006, "Folder_NestedKept", [lid["Tag_DeepUsed"]]),
                        ],
                    ),
                    _make_folder_record(
                        5007,
                        "Folder_EmptyParent",
                        [],
                        children=[
                            _make_folder_record(5008, "Folder_EmptyChild", [lid["Tag_DeepUnused"]]),
                        ],
                    ),
                ]
            ),
        )
        + _pack(0x3E84, b"")
        + _pack(0x3E82, b"\x00")
        + _pack(0x3E85, b"\x00")
    )

    def inject_folders_and_scene_7159(entries):
        out = []
        for e in entries:
            data = e.data
            if e.name == "model.dat":
                top = _children(data[16:]) or ()
                new_top = []
                for t, p in top:
                    if t == 0x01F8:
                        mgr = _children((_children(p) or ())[0][1]) or ()
                        new_mgr = [
                            (mt, _pack(0x3E80, root_folder_body) if mt == 0x3A9B else mb)
                            for mt, mb in mgr
                        ]
                        p = _pack(0x3A98, b"".join(_pack(mt, mb) for mt, mb in new_mgr))
                    elif t == 0x0207:
                        # Inject 7159 hiding Folder_Empty (5001) and Folder_Kept (5003)
                        t60 = _children(p) or ()
                        out60 = []
                        for a, b60 in t60:
                            if a == 0x6D60:
                                out61 = []
                                for c, d61 in _children(b60) or ():
                                    if c == 0x6D61:
                                        out48 = []
                                        for e48, f48 in _children(d61) or ():
                                            if e48 == 0x7148:
                                                kids48 = [
                                                    (k, v) for k, v in (_children(f48) or ()) if k != 0x7159
                                                ]
                                                kids48.append((0x7159, _pack_id_runs([f_empty_id, f_kept_id])))
                                                f48 = b"".join(_pack(k, v) for k, v in kids48)
                                            out48.append(_pack(e48, f48))
                                        d61 = b"".join(out48)
                                    out61.append(_pack(c, d61))
                                b60 = b"".join(out61)
                            out60.append(_pack(a, b60))
                        p = b"".join(out60)
                    new_top.append((t, p))
                data = _pack(0x01F4, data[6:16] + b"".join(_pack(t, p) for t, p in new_top))
            out.append(type(e)(e.name, data, e.flag, e.internal_attr))
        return out

    src = _rewrite_vff(src_raw, tmp_path / "folders_bloated.skp", inject_folders_and_scene_7159)
    assert len(_read_folder_names(src)) == 8

    dry = purge(src, dry_run=True)
    assert (dry.tags_before, dry.tags_removed) == (5, 2)
    assert (dry.tag_folders_before, dry.tag_folders_removed) == (8, 5)
    assert "Tag folders:  8 -> 3 (5 empty)" in dry.format_text()

    dst = tmp_path / "folders_purged.skp"
    res = purge(src, dst)
    assert (res.tag_folders_before, res.tag_folders_removed) == (8, 5)
    assert _read_folder_names(dst) == ["Folder_Kept", "Folder_NestedKept", "Folder_NestedParent"]

    # Verify scene 7159 stripped Folder_Empty (5001) and kept Folder_Kept (5003)
    md = _model_data(dst)
    p07 = next(p for t, p in (_children(md[16:]) or ()) if t == 0x0207)
    p60 = next(p for t, p in (_children(p07) or ()) if t == 0x6D60)
    p61 = next(p for t, p in (_children(p60) or ()) if t == 0x6D61)
    p48 = next(p for t, p in (_children(p61) or ()) if t == 0x7148)
    raw_7159 = next(v for k, v in (_children(p48) or ()) if k == 0x7159)
    assert raw_7159 == _pack_id_runs([f_kept_id])
    assert health_report(dst).verdict == "fine"


def test_purge_removes_unused_styles_keeps_active_working_copy_and_scene_style(tmp_path):
    """Unused styles and their styles/<folder>/* archive entries are removed;
    the active style (697A), its working copy (697B), any style used by a scene
    (0702 > 714C), and any style folder referenced by a kept style.xml stay."""
    from openskp._vff_writer.archive import ZipEntry

    src_raw = tmp_path / "styles_raw.skp"
    b = openskp.create_vff()
    b.add_face(SQUARE)
    b.add_scene("Scene_1", (50, -50, 50), (0, 0, 0))
    b.save(str(src_raw))

    def style_rec(sid: int, guid16: bytes, folder: str) -> bytes:
        raw_id = sid.to_bytes((sid.bit_length() + 7) // 8 or 1, "little")
        return _pack(
            0x6B6C,
            _pack(0x05DC, _pack(0x05DE, raw_id))
            + _pack(0x6B6D, guid16)
            + _pack(0x6B6E, b"")
            + _pack(0x6B6F, folder.encode("utf-8")),
        )

    def inject_styles(entries):
        base_style_xml = next(e.data for e in entries if e.name.endswith("/style.xml"))
        out = [e for e in entries if not e.name.startswith("styles/")]
        active_xml = base_style_xml.replace(
            b"</styleDocument>",
            b"<!-- ref styles/Style_UnusedShared/shared.png --></styleDocument>",
        )
        out.append(ZipEntry("styles/Style_Active/style.xml", active_xml))
        out.append(ZipEntry("styles/Style_Active_1/style.xml", base_style_xml))
        out.append(ZipEntry("styles/Style_SceneOnly/style.xml", base_style_xml))
        out.append(ZipEntry("styles/Style_Unused1/style.xml", base_style_xml))
        out.append(ZipEntry("styles/Style_Unused1/watermark.png", TINY_PNG, flag=0))
        out.append(ZipEntry("styles/Style_UnusedShared/style.xml", base_style_xml))
        out.append(ZipEntry("styles/Style_UnusedShared/shared.png", TINY_PNG, flag=0))

        for idx, e in enumerate(out):
            if e.name != "model.dat":
                continue
            md = e.data
            top = _children(md[16:]) or ()
            new_top = []
            for t, p in top:
                if t == 0x0206:
                    cat = (
                        style_rec(101, b"\x01" * 16, "Style_Active")
                        + style_rec(102, b"\x02" * 16, "Style_SceneOnly")
                        + style_rec(103, b"\x03" * 16, "Style_Unused1")
                        + style_rec(104, b"\x04" * 16, "Style_UnusedShared")
                    )
                    work = _pack(
                        0x6B6C,
                        _pack(0x6B6D, b"\x01" * 16)
                        + _pack(0x6B6E, b"")
                        + _pack(0x6B6F, b"Style_Active_1"),
                    )
                    mgr = (
                        _pack(0x6979, cat)
                        + _pack(0x697A, bytes([101]))
                        + _pack(0x697B, work)
                        + _pack(0x697C, b"\x00")
                    )
                    p = _pack(0x6978, mgr)
                elif t == 0x0207:
                    # Point Scene_1 (714C) to Style_SceneOnly (102)
                    t60 = _children(p) or ()
                    out60 = []
                    for a, b60 in t60:
                        if a == 0x6D60:
                            out61 = []
                            for c, d61 in _children(b60) or ():
                                if c == 0x6D61:
                                    out48 = []
                                    for e48, f48 in _children(d61) or ():
                                        if e48 == 0x7148:
                                            kids48 = [
                                                (k, v) for k, v in (_children(f48) or ()) if k != 0x714C
                                            ]
                                            kids48.append((0x714C, bytes([102])))
                                            f48 = b"".join(_pack(k, v) for k, v in kids48)
                                        out48.append(_pack(e48, f48))
                                    d61 = b"".join(out48)
                                out61.append(_pack(c, d61))
                            b60 = b"".join(out61)
                        out60.append(_pack(a, b60))
                    p = b"".join(out60)
                new_top.append((t, p))
            out[idx] = type(e)(
                e.name,
                _pack(0x01F4, md[6:16] + b"".join(_pack(t, p) for t, p in new_top)),
                e.flag,
                e.internal_attr,
            )
        return out

    src = _rewrite_vff(src_raw, tmp_path / "styles_bloated.skp", inject_styles)

    dry = purge(src, dry_run=True)
    assert (dry.styles_before, dry.styles_removed) == (4, 2)
    assert "Styles:       4 -> 2 (2 unused)" in dry.format_text()

    dst = tmp_path / "styles_purged.skp"
    res = purge(src, dst)
    assert (res.styles_before, res.styles_removed) == (4, 2)
    assert res.notes == []

    after_entries = _entry_names(dst)
    assert "styles/Style_Active/style.xml" in after_entries
    assert "styles/Style_Active_1/style.xml" in after_entries
    assert "styles/Style_SceneOnly/style.xml" in after_entries
    assert "styles/Style_Unused1/style.xml" not in after_entries
    assert "styles/Style_Unused1/watermark.png" not in after_entries
    # Shared asset referenced by kept Style_Active/style.xml is protected
    assert "styles/Style_UnusedShared/shared.png" in after_entries

    hr = health_report(dst)
    assert hr.damage.has_damage is False
    assert hr.broken_reference_count == 0
    assert hr.verdict == "fine"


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


def _assert_check_matches_dry_run(path: pathlib.Path) -> openskp.PurgeCheck:
    check = purge_check(path)
    dry = purge(path, dry_run=True)
    assert check.definitions == dry.definitions_before
    assert check.unused_definitions == dry.definitions_removed
    assert check.unused_definition_bytes == dry.definition_bytes_removed
    assert check.model_data_bytes == dry.model_data_bytes_before
    return check


def test_purge_check_finds_the_same_unused_definitions_as_a_dry_run(tmp_path):
    src = _build(tmp_path / "bloated.skp")
    before = src.read_bytes()

    check = _assert_check_matches_dry_run(src)

    assert (check.definitions, check.unused_definitions) == (5, 2)
    assert check.unused_share == check.unused_definition_bytes / len(_model_data(src))
    assert check.worth_purging(check.unused_share / 2) is True
    assert check.worth_purging(check.unused_share) is False
    assert json.loads(json.dumps(check.to_dict())) == {
        "input_path": str(src),
        "model_data_bytes": len(_model_data(src)),
        "definitions": 5,
        "unused_definitions": 2,
        "unused_definition_bytes": check.unused_definition_bytes,
        "unused_share": check.unused_share,
    }
    assert src.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bloated.skp"]


def test_purge_check_of_a_model_with_nothing_unused(tmp_path):
    check = _assert_check_matches_dry_run(_build(tmp_path / "clean.skp", bloated=False))
    assert (check.definitions, check.unused_definitions) == (3, 0)
    assert check.unused_share == 0.0
    assert check.worth_purging(0.0) is False


def test_purge_check_matches_a_dry_run_on_the_repo_fixtures():
    checked = 0
    for path in sorted(FIXTURES.glob("*.skp")):
        try:
            purge(path, dry_run=True)
        except ValueError:
            with pytest.raises(ValueError, match="does not support older files yet"):
                purge_check(path)
            continue
        _assert_check_matches_dry_run(path)
        checked += 1
    assert checked > 0


def test_purge_check_scans_only_for_definition_references(tmp_path, monkeypatch):
    src = _build(tmp_path / "bloated.skp")
    patterns = []
    real_refs = purge_module._refs

    def refs(pattern, buf):
        patterns.append(pattern)
        return real_refs(pattern, buf)

    def not_needed(buf):
        raise AssertionError("purge_check looked for more than definition references")

    monkeypatch.setattr(purge_module, "_refs", refs)
    monkeypatch.setattr(purge_module, "_thumbnail_refs", not_needed)
    monkeypatch.setattr(purge_module, "_cc32_strings", not_needed)

    assert purge_check(src).unused_definitions == 2
    assert set(patterns) == {purge_module._DEF_REF}


def test_purge_check_refuses_older_and_damaged_files(tmp_path):
    with pytest.raises(ValueError, match="does not support older files yet"):
        purge_check(PRE_2021)

    data = _build(tmp_path / "bloated.skp").read_bytes()
    cut = tmp_path / "cut.skp"
    cut.write_bytes(data[: len(data) - 200])
    with pytest.raises(SkpParseError, match="damaged"):
        purge_check(cut)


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
    with pytest.raises(SkpParseError, match="damaged"):
        purge_check(broken)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bloated.skp", "broken.skp"]


def test_sizes_over_4_gib_use_the_high_word():
    """A container's size is 64 bits: the header's u32 and the 0063 word after it."""
    low, record = _size_fields(5 * 2**30 + 7)
    assert low == 2**30 + 7
    assert record == struct.pack("<HII", 0x0063, 4, 1)
    assert _size_fields(1234) == (1234, struct.pack("<HII", 0x0063, 4, 0))

    stream = _Stream(io.BytesIO(struct.pack("<HI", 0x01F4, 16) + record), 16)
    assert stream.container(0x01F4) == (6 + (1 << 32) + 16, True)

    # SketchUp 2021.0/2021.1 omits 0063: container() reads 6 bytes and leaves the next record unread.
    bare = struct.pack("<HI", 0x01F4, 10) + struct.pack("<HI", 0x020A, 4) + b"test"
    s_bare = _Stream(io.BytesIO(bare), len(bare))
    assert s_bare.container(0x01F4) == (16, False)
    assert s_bare.pos == 6
    assert s_bare.header() == (0x020A, 4)
    assert s_bare.read(4) == b"test"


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
    assert as_dict["tags_before"] == 1 and as_dict["tags_removed"] == 0
    assert as_dict["tag_folders_before"] == 0 and as_dict["tag_folders_removed"] == 0
    assert as_dict["styles_before"] == 1 and as_dict["styles_removed"] == 0
    assert json.loads(json.dumps(as_dict)) == as_dict
    text = result.format_text()
    assert text.isascii()
    assert "Definitions:  5 -> 3 (2 unused" in text
    assert "Materials:    8 -> 5 (3 unused)" in text
    assert "Tags:         1 -> 1 (0 unused)" in text
    assert "Tag folders:  0 -> 0 (0 empty)" in text
    assert "Styles:       1 -> 1 (0 unused)" in text


def test_cli_purge(tmp_path, capsys):
    src = _build(tmp_path / "bloated.skp")
    dst = tmp_path / "purged.skp"

    assert openskp.main(["purge", str(src), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "not written (dry run)" in out
    assert "Tags:" in out and "Styles:" in out
    assert not dst.exists()

    assert openskp.main(["purge", str(src), str(dst), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["written"] is True
    assert report["definitions_removed"] == 2
    assert report["materials_removed"] == 3
    assert report["tags_removed"] == 0
    assert report["styles_removed"] == 0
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


def test_size_fields_and_stream_container_over_4gib():
    import io
    from openskp.purge import _F401, _Stream, _size_fields

    for payload_size, expected_high in [
        (10, 0),
        (0xFFFFFFFF, 0),
        (1 << 32, 1),
        ((1 << 32) + 12345, 1),
        ((2 << 32) + 99, 2),
    ]:
        low, rec = _size_fields(payload_size)
        assert low == (payload_size & 0xFFFFFFFF)
        tag, rsz, high = struct.unpack("<HII", rec)
        assert (tag, rsz, high) == (0x0063, 4, expected_high)
        header_bytes = struct.pack("<HI", _F401, low) + rec
        s = _Stream(io.BytesIO(header_bytes), 6 + payload_size)
        assert s.container(_F401) == (6 + payload_size, True)


def test_archive_writer_zip64_entry_and_eocd64(tmp_path):
    from openskp.purge import (
        _ZIP64_EOCD,
        _ZIP64_EOCD_STRUCT,
        _ZIP64_LIMIT,
        _ZIP64_LOCATOR,
        _ZIP64_LOCATOR_STRUCT,
        _ArchiveWriter,
    )

    preamble = b"VFF_PREAMBLE_69_BYTES_" + b"\x00" * 47
    assert len(preamble) == 69

    # Case 1: entry uncompressed size triggers ZIP64 while compressed size,
    # offset, CD size, and entry count stay under the limit -> matches
    # SketchUp's >4 GiB model.dat layout (ZIP64 local+CD extra, no EOCD64).
    p1 = tmp_path / "entry_z64_only.skp"
    big_text = b"A" * 1024  # compresses to ~16 bytes (< 256), uncompressed 1024 (>= 256)
    small_text = b"hello"
    with open(p1, "wb") as fp:
        fp.write(preamble)
        w = _ArchiveWriter(fp, zip64_limit=256, zip64_count_limit=100)
        zi_small = zipfile.ZipInfo("meta/meta.dat")
        zi_small.compress_type = zipfile.ZIP_DEFLATED
        w.stream(zi_small, b"meta/meta.dat", [small_text])
        zi_big = zipfile.ZipInfo("model.dat")
        zi_big.compress_type = zipfile.ZIP_DEFLATED
        assert w.stream(zi_big, b"model.dat", [big_text]) == len(big_text)
        w.finish()

    raw1 = p1.read_bytes()
    assert _ZIP64_EOCD not in raw1
    assert _ZIP64_LOCATOR not in raw1
    with zipfile.ZipFile(p1) as zf:
        assert zf.read("meta/meta.dat") == small_text
        assert zf.read("model.dat") == big_text
        info_big = zf.getinfo("model.dat")
        assert info_big.extract_version == 45
        assert info_big.create_version == 45
        assert info_big.file_size == len(big_text)
        # Verify local header wrote 0xFFFFFFFF sentinels + 20-byte ZIP64 extra
        lh_off = info_big.header_offset
        _, _, _, _, _, _, _, lh_c, lh_u, nlen, xlen = struct.unpack_from("<IHHHHHIIIHH", raw1, lh_off)
        assert (lh_c, lh_u, xlen) == (_ZIP64_LIMIT, _ZIP64_LIMIT, 20)
        xtag, xsz, x_u, x_c = struct.unpack_from("<HHQQ", raw1, lh_off + 30 + nlen)
        assert (xtag, xsz, x_u, x_c) == (0x0001, 16, len(big_text), info_big.compress_size)

    # Case 2: offset + CD offset + entry count trigger ZIP64 EOCD + Locator
    # (verifying relative offset to VFF preamble works with zipfile.ZipFile).
    p2 = tmp_path / "eocd64_full.skp"
    payloads = [
        ("a.bin", bytes(range(256)) * 2),
        ("b.bin", bytes(range(255, -1, -1)) * 2),
        ("c.bin", b"final-entry-after-offset-limit"),
    ]
    with open(p2, "wb") as fp:
        fp.write(preamble)
        w = _ArchiveWriter(fp, zip64_limit=200, zip64_count_limit=2)
        for name, data in payloads:
            zi = zipfile.ZipInfo(name)
            zi.compress_type = zipfile.ZIP_DEFLATED
            assert w.stream(zi, name.encode("utf-8"), [data]) == len(data)
        w.finish()

    raw2 = p2.read_bytes()
    e64_pos = raw2.rfind(_ZIP64_EOCD)
    loc_pos = raw2.rfind(_ZIP64_LOCATOR)
    assert e64_pos > len(preamble)
    assert loc_pos == e64_pos + _ZIP64_EOCD_STRUCT.size
    _, _, rel_e64, total_disks = _ZIP64_LOCATOR_STRUCT.unpack_from(raw2, loc_pos)
    assert rel_e64 == e64_pos - len(preamble)
    assert total_disks == 1
    with zipfile.ZipFile(p2) as zf:
        assert zf.testzip() is None
        for name, data in payloads:
            assert zf.read(name) == data


def test_purge_zip64_roundtrip_and_re_purge(tmp_path, monkeypatch):
    import sys
    from openskp.health import health_report

    purge_mod = sys.modules["openskp.purge"]

    src = _build(tmp_path / "bloated.skp")
    dst1 = tmp_path / "purged_z64.skp"
    dst2 = tmp_path / "purged_z64_again.skp"

    # Lower ZIP64 threshold so model.dat and CD offsets exercise full ZIP64
    # output (local extra, CD extra, ZIP64 EOCD + Locator) end-to-end.
    monkeypatch.setattr(purge_mod, "_ZIP64_LIMIT", 512)
    monkeypatch.setattr(purge_mod, "_ZIP64_COUNT_LIMIT", 2)

    r1 = purge(src, dst1)
    assert r1.written is True
    assert r1.definitions_removed == 2
    assert r1.materials_removed == 3
    raw = dst1.read_bytes()
    assert purge_mod._ZIP64_EOCD in raw
    assert purge_mod._ZIP64_LOCATOR in raw

    with zipfile.ZipFile(dst1) as zf:
        assert zf.testzip() is None
    assert _names(dst1) == (USED_DEFINITIONS, USED_MATERIALS)
    assert health_report(dst1).verdict == "fine"

    # Purging the ZIP64 archive a second time must read it back cleanly
    # (including copy_from on ZIP64-offset entries) with zero further removals.
    r2 = purge(dst1, dst2)
    assert r2.written is True
    assert r2.definitions_removed == 0
    assert r2.materials_removed == 0
    assert _names(dst2) == (USED_DEFINITIONS, USED_MATERIALS)
    assert health_report(dst2).verdict == "fine"


def _strip_container_size_words_skp(src: pathlib.Path, dst: pathlib.Path) -> pathlib.Path:
    """Create a SketchUp 2021.0/2021.1-style VFF copy with all four 0063 records removed."""
    from openskp._vff_writer.archive import _header_word_offset
    from openskp.health import _vff_integrity_word_from_crcs

    raw = src.read_bytes()
    zip_at = raw.index(ZIP_LOCAL)
    header = bytearray(raw[:zip_at])
    with zipfile.ZipFile(src) as zin:
        entries = [(i, zin.read(i.filename)) for i in zin.infolist()]
    md = dict((i.filename, d) for i, d in entries)["model.dat"]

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

    new_md = (
        struct.pack("<HI", 0x01F4, f4_sz - 40)
        + md[16:f9_pos]
        + struct.pack("<HI", 0x01F9, f9_sz - 30)
        + struct.pack("<HI", 0x1770, w70_sz - 20)
        + struct.pack("<HI", 0x1771, l71_sz - 10)
        + md[p71 + 16 :]
    )
    assert len(new_md) == len(md) - 40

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


def test_purge_sketchup_2021_0_without_0063_size_words(tmp_path):
    from openskp.health import health_report

    with63 = _build(tmp_path / "with63.skp")
    no63 = _strip_container_size_words_skp(with63, tmp_path / "no63.skp")
    ref_dst = tmp_path / "ref_purged.skp"
    out_dst = tmp_path / "no63_purged.skp"

    # Confirm the fixture matches SketchUp 2021.0/2021.1 layout (F401 -> 0A02, no 0063).
    with zipfile.ZipFile(no63) as zf:
        in_md = zf.read("model.dat")
    assert struct.unpack_from("<H", in_md, 0)[0] == 0x01F4
    assert struct.unpack_from("<H", in_md, 6)[0] != 0x0063

    ref = purge(with63, ref_dst)
    dry = purge(no63, dry_run=True)
    assert dry.written is False
    assert dry.definitions_removed == ref.definitions_removed
    assert dry.materials_removed == ref.materials_removed
    assert dry.model_data_bytes_after == ref.model_data_bytes_after - 40

    res = purge(no63, out_dst)
    assert res.written is True
    assert res.definitions_removed == ref.definitions_removed
    assert res.materials_removed == ref.materials_removed
    assert res.model_data_bytes_after == ref.model_data_bytes_after - 40
    assert _names(out_dst) == (USED_DEFINITIONS, USED_MATERIALS)
    assert _scene(out_dst) == _scene(no63)
    assert health_report(out_dst).verdict == "fine"

    # Output preserves the no-0063 container layout (does not invent 0063 records).
    with zipfile.ZipFile(out_dst) as zf:
        out_md = zf.read("model.dat")
    assert struct.unpack_from("<H", out_md, 0)[0] == 0x01F4
    assert struct.unpack_from("<H", out_md, 6)[0] != 0x0063
    assert len(out_md) == ref.model_data_bytes_after - 40

    # Re-purging is a no-op.
    second = purge(out_dst, dry_run=True)
    assert second.definitions_removed == 0
    assert second.materials_removed == 0


def test_purge_strips_removed_definition_entities_from_scene_714b(tmp_path):
    """When a scene's 714B hidden-entities list references an entity inside an
    unused definition, purge strips that ID while preserving kept entity IDs."""
    import importlib
    from openskp._vff_writer.archive import _header_word_offset
    from openskp.health import _vff_integrity_word_from_crcs, health_report

    pmod = importlib.import_module("openskp.purge")

    b = openskp.create_vff()
    with b.add_component_definition("KeptDef") as dk:
        dk.add_face([(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)])
    with b.add_component_definition("UnusedDef") as du:
        du.add_face([(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)])
    b.add_instance(dk, translation=(0, 0, 0))
    b.add_scene("Plan", eye=(0, -30, 20), target=(0, 0, 0))
    src = tmp_path / "base.skp"
    b.save(src)

    # Grab one entity ID inside KeptDef and one inside UnusedDef, and inject
    # both into the scene's 714B hidden-entities list.
    with zipfile.ZipFile(src) as zf:
        md = zf.read("model.dat")
        entries = [(i, zf.read(i.filename)) for i in zf.infolist()]
    m = openskp.SkpFile.open(src).parse()
    kept_def_id = next(did for did, d in m.definitions.items() if d.name == "KeptDef")
    unused_def_id = next(did for did, d in m.definitions.items() if d.name == "UnusedDef")
    kept_ent_id = next(iter(m.definitions[kept_def_id].faces.keys()))
    unused_ent_id = next(iter(m.definitions[unused_def_id].faces.keys()))

    def _encode_id_run(eid: int) -> bytes:
        raw_id = eid.to_bytes((eid.bit_length() + 7) // 8 or 1, "little")
        return bytes([len(raw_id)]) + raw_id

    hidden_blob = _encode_id_run(kept_ent_id) + _encode_id_run(unused_ent_id)

    # Inject 714B into the 0702 scene record.
    pos = 16
    parts = [md[:16]]
    while pos + 6 <= len(md):
        t, sz = struct.unpack_from("<HI", md, pos)
        body = md[pos + 6 : pos + 6 + sz]
        if t == 0x0207:
            top = pmod._children(body)
            d60 = pmod._children(top[0][1])
            new_d60 = []
            for dt, db in d60:
                if dt != 0x6D61:
                    new_d60.append((dt, db))
                    continue
                new_sc = []
                for st, sb in pmod._children(db):
                    fields = pmod._children(sb)
                    replaced = False
                    new_fields = []
                    for ft, fb in fields:
                        if ft == 0x714B:
                            new_fields.append((ft, hidden_blob))
                            replaced = True
                        else:
                            new_fields.append((ft, fb))
                    if not replaced:
                        new_fields.append((0x714B, hidden_blob))
                    new_sc.append((st, b"".join(pmod._pack(a, x) for a, x in new_fields)))
                new_d60.append((dt, b"".join(pmod._pack(a, x) for a, x in new_sc)))
            body = pmod._pack(top[0][0], b"".join(pmod._pack(a, x) for a, x in new_d60))
        parts.append(pmod._pack(t, body))
        pos += 6 + sz
    patched_md = bytearray(b"".join(parts))
    struct.pack_into("<I", patched_md, 2, len(patched_md) - 6)

    raw_src = src.read_bytes()
    zip_at = raw_src.index(ZIP_LOCAL)
    header = bytearray(raw_src[:zip_at])
    with_714b = tmp_path / "with_714b.skp"
    with open(with_714b, "wb") as fp:
        fp.write(header)
        with zipfile.ZipFile(fp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            crcs = []
            for info, data in entries:
                payload = bytes(patched_md) if info.filename == "model.dat" else data
                zout.writestr(info.filename, payload)
                crcs.append(zout.getinfo(info.filename).CRC & 0xFFFFFFFF)
        word = _vff_integrity_word_from_crcs(crcs)
        fp.seek(_header_word_offset(bytes(header)))
        fp.write(struct.pack("<I", word))

    out = tmp_path / "purged_714b.skp"
    res = purge(with_714b, out)
    assert res.written is True
    assert res.definitions_removed == 1
    assert health_report(out).verdict == "fine"

    # Verify unused_ent_id was stripped from 714B while kept_ent_id remains!
    with zipfile.ZipFile(out) as zf:
        out_md = zf.read("model.dat")
    pos = 16
    remaining_714b: set[int] = set()
    while pos + 6 <= len(out_md):
        t, sz = struct.unpack_from("<HI", out_md, pos)
        if t == 0x0207:
            remaining_714b = pmod._collect_scene_hidden_entity_ids([(t, out_md[pos + 6 : pos + 6 + sz])])
            break
        pos += 6 + sz
    assert remaining_714b == {kept_ent_id}
