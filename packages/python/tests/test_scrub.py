"""Tests for ``openskp.scrub`` and ``openskp scrub`` (#731)."""

from __future__ import annotations

import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import zipfile

import pytest

import openskp
from openskp import (
    ALL_SCRUB_CATEGORIES,
    DEFAULT_SCRUB_CATEGORIES,
    OPTIONAL_SCRUB_CATEGORIES,
    ScrubResult,
    SkpFile,
    SkpParseError,
    provenance,
    provenance_report,
    scrub,
)
from openskp._blank_document import extract_classic_defaults
from openskp._core import parse_tlv_recursive
from openskp._vff_writer.archive import _header_word_offset
from openskp.scrub import (
    _compress_like_member,
    _compute_vff_header_word,
    _patch_material_xml_dicts,
    _read_raw_vff_zip,
    _scrub_basename,
    _scrub_classification_path,
    _splice_tlv,
    _write_raw_vff_zip,
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CPP_FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "cpp" / "tests" / "fixtures"
PROV_2021 = FIXTURES / "provenance_traces_2021.skp"
PROV_2017 = FIXTURES / "provenance_traces_2017.skp"
PROV_CLS_STYLE_2021 = FIXTURES / "provenance_classifications_style_2021.skp"
PROV_CLS_2017 = FIXTURES / "provenance_classifications_2017.skp"

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _scene_signature(skp_path: pathlib.Path) -> dict:
    """Deterministic model + scene geometry/material/instance signature."""
    skp = SkpFile.open(skp_path)
    model = skp.parse()
    scene = skp.build_scene(original_textures=True)
    mats = []
    for m in sorted(model.materials, key=lambda x: x.name):
        tex = m.texture
        mats.append(
            (
                m.name,
                m.color,
                round(m.transparency, 6),
                m.colorized,
                tex is not None,
                round(tex.width, 6) if tex else 0.0,
                round(tex.height, 6) if tex else 0.0,
                tex.data if tex else None,
            )
        )
    return {
        "layers": sorted(
            (ly.name, ly.hidden, ly.color_r, ly.color_g, ly.color_b, ly.line_style)
            for ly in model.layers
        ),
        "materials": mats,
        "definitions": [
            (
                d.name,
                d.is_group,
                d.is_image,
                len(d.vertices),
                len(d.faces),
                len(d.edges),
                len(d.instances),
            )
            for d in model.definitions.values()
        ],
        "root_geom": (
            len(model.root.vertices),
            len(model.root.faces),
            len(model.root.edges),
            sorted(
                (round(v.x, 6), round(v.y, 6), round(v.z, 6))
                for v in model.root.vertices.values()
            ),
        ),
        "root_instances": [
            (
                inst.name,
                inst.ref_idx,
                tuple(round(v, 6) for v in inst.matrix),
                inst.hidden,
            )
            for inst in model.root.instances
        ],
        "texts": [
            (t.text, tuple(round(c, 6) for c in (t.point or (0.0, 0.0, 0.0))))
            for t in model.root.texts
        ],
        "dimensions": [d.text for d in model.root.dimensions],
        "pages": [s.name for s in model.pages],
        "styles": [(st.name, st.front_color, st.back_color) for st in model.styles],
        "scene_primitives": [
            (
                tuple(round(v, 6) for v in p.positions),
                tuple(p.indices),
                tuple(round(v, 6) for v in p.uvs),
                p.material_index,
            )
            for p in scene.glb_primitives
        ],
        "scene_textures": [t.data for t in scene.textures],
    }


def test_scrub_basename_matches_sketchup_filename_semantics() -> None:
    assert _scrub_basename(r"C:\Users\example-user\Documents\Textures\brick.png") == "brick.png"
    assert _scrub_basename(r"\\example-server\share\materials\stucco.png") == "stucco.png"
    assert _scrub_basename(r"\\example-server\share") == ""
    assert _scrub_basename(r"D:\Documents and Settings\example-winxp\My Documents\oak.png") == "oak.png"
    assert _scrub_basename("/Users/example-mac/Pictures/site_plan.png") == "site_plan.png"
    assert _scrub_basename("/Users/example-mac/Pictures/") == ""
    assert _scrub_basename(r"C:\Users\example-user\\") == ""
    assert _scrub_basename("file:///Users/example-mac/") == ""
    assert _scrub_basename("components/ext_window.skp") == "ext_window.skp"
    assert _scrub_basename("brick.png") == "brick.png"
    assert _scrub_basename("file:///Users/example-mac/Textures/tile%2001.png") == "tile 01.png"
    assert _scrub_basename("") == ""

    assert _scrub_classification_path("C:/Users/example-user/Classifications") == ""
    assert _scrub_classification_path("C:/Users/example-user") == ""
    assert _scrub_classification_path("C:/Users/example-user/Classifications/IFC 2x3.skc") == "IFC 2x3.skc"
    assert _scrub_classification_path("IFC 2x3.skc") == "IFC 2x3.skc"
    assert _scrub_classification_path("/Users/example-mac/Schemas/Custom.xsd") == "Custom.xsd"


@pytest.mark.parametrize("fixture_path", [PROV_2021, PROV_2017])
def test_default_scrub_removes_only_default_traces_and_preserves_model(
    fixture_path: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    src_bytes = fixture_path.read_bytes()
    before = provenance_report(fixture_path)
    out_path = tmp_path / f"scrubbed_{fixture_path.name}"

    res = scrub(fixture_path, out_path)
    assert isinstance(res, ScrubResult)
    assert res.categories == DEFAULT_SCRUB_CATEGORIES
    assert res.dry_run is False
    assert len(res.not_removed) == 0
    assert fixture_path.read_bytes() == src_bytes

    after = provenance_report(out_path)
    assert after.contributor_records == ()
    assert after.items_of_kind("definition_load_time") == ()
    assert after.items_of_kind("model_path") == ()

    assert {it.source.entity_name: it.value for it in after.texture_paths} == {
        "BrickWall": "brick.png",
        "StuccoWall": "stucco.png",
        "LegacyOak": "oak.png",
    }
    assert {it.source.entity_name: it.value for it in after.definition_paths} == {
        "WindowUnit": "ext_window.skp",
    }
    assert [it.value for it in after.image_paths] == ["site_plan.png"]

    # Derived path signals are completely gone
    assert after.derived.user_folders == ()
    assert after.derived.drive_letters == ()
    assert after.derived.network_shares == ()
    assert after.derived.operating_systems == ()
    assert after.derived.items == ()

    # Non-default provenance items & user strings remain untouched
    assert after.file_guid == before.file_guid
    assert [it.value for it in after.definition_guids] == [
        it.value for it in before.definition_guids
    ]
    assert [it.value for it in after.items_of_kind("save_time")] == [
        it.value for it in before.items_of_kind("save_time")
    ]
    assert [it.value for it in after.geolocation] == [
        it.value for it in before.geolocation
    ]
    assert [it.value for it in after.warehouse_dictionaries] == [
        it.value for it in before.warehouse_dictionaries
    ]
    assert [it.value for it in after.plugin_dictionaries] == [
        it.value for it in before.plugin_dictionaries
    ]
    assert after.model_name == before.model_name
    assert after.model_description == before.model_description
    assert {it.value for it in after.email_addresses} == {
        it.value for it in before.email_addresses
    }
    assert {it.value for it in after.web_addresses} == {
        it.value for it in before.web_addresses
    }

    # Same model & scene geometry/materials/instances
    assert _scene_signature(out_path) == _scene_signature(fixture_path)


@pytest.mark.parametrize("fixture_path", [PROV_2021, PROV_2017])
def test_optional_categories_and_remove_all(
    fixture_path: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    before = provenance_report(fixture_path)

    # 1. location only (while keeping defaults)
    out_loc = tmp_path / f"loc_{fixture_path.name}"
    res_loc = scrub(
        fixture_path,
        out_loc,
        remove=["location"],
        keep=DEFAULT_SCRUB_CATEGORIES,
    )
    assert res_loc.categories == ("location",)
    assert len(res_loc.not_removed) == 0
    rep_loc = provenance_report(out_loc)
    assert rep_loc.geolocation == ()
    assert len(rep_loc.contributor_records) == 1
    assert len(rep_loc.warehouse_dictionaries) == 1
    assert len(rep_loc.plugin_dictionaries) == 2

    # 2. history + guids
    out_hg = tmp_path / f"hg_{fixture_path.name}"
    res_hg = scrub(
        fixture_path,
        out_hg,
        remove=["history", "guids"],
        keep=DEFAULT_SCRUB_CATEGORIES,
    )
    assert res_hg.categories == ("history", "guids")
    rep_hg = provenance_report(out_hg)
    assert rep_hg.items_of_kind("save_client") == ()
    assert rep_hg.items_of_kind("save_time") == ()
    assert rep_hg.file_guid != before.file_guid
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
        rep_hg.file_guid,
    )
    after_dguids = [it.value for it in rep_hg.definition_guids]
    before_dguids = [it.value for it in before.definition_guids]
    assert len(after_dguids) == len(before_dguids) == 2
    assert all(a != b and len(a) == 22 for a, b in zip(after_dguids, before_dguids))

    # 3. plugin-dictionaries vs warehouse
    out_plug = tmp_path / f"plug_{fixture_path.name}"
    scrub(
        fixture_path,
        out_plug,
        remove=["plugin-dictionaries"],
        keep=DEFAULT_SCRUB_CATEGORIES,
    )
    rep_plug = provenance_report(out_plug)
    assert rep_plug.plugin_dictionaries == ()
    assert len(rep_plug.warehouse_dictionaries) == 1

    out_wh = tmp_path / f"wh_{fixture_path.name}"
    scrub(
        fixture_path,
        out_wh,
        remove=["warehouse"],
        keep=DEFAULT_SCRUB_CATEGORIES,
    )
    rep_wh = provenance_report(out_wh)
    assert rep_wh.warehouse_dictionaries == ()
    assert len(rep_wh.plugin_dictionaries) == 2

    # 4. remove="all": user-authored strings/emails/URLs in descriptions are still kept
    out_all = tmp_path / f"all_{fixture_path.name}"
    res_all = scrub(fixture_path, out_all, remove="all")
    assert res_all.categories == ALL_SCRUB_CATEGORIES
    assert len(res_all.not_removed) == 0
    rep_all = provenance_report(out_all)
    assert rep_all.contributor_records == ()
    assert rep_all.geolocation == ()
    assert rep_all.warehouse_dictionaries == ()
    assert rep_all.plugin_dictionaries == ()
    assert rep_all.items_of_kind("save_client") == ()
    assert rep_all.items_of_kind("save_time") == ()
    assert rep_all.items_of_kind("definition_load_time") == ()
    assert rep_all.derived.items == ()
    # User-typed model name, description, and emails/URLs inside descriptions are NEVER touched
    assert rep_all.model_name == "Example Provenance Model"
    assert (
        rep_all.model_description
        == "Contact someone@example.com or visit https://example.com/model-spec for details."
    )
    assert {it.value for it in rep_all.email_addresses} == {
        "someone@example.com",
        "qa-team@example.org",
    }
    assert {it.value for it in rep_all.web_addresses} == {
        "https://example.com/model-spec",
    }
    assert _scene_signature(out_all) == _scene_signature(fixture_path)


@pytest.mark.parametrize("version", ["v6", "2017", "2020", "2021"])
def test_location_scrub_resets_a_turned_north(version: str, tmp_path: pathlib.Path) -> None:
    out = tmp_path / "scrubbed.skp"
    res = scrub(CPP_FIXTURES / f"sdk_shadow_info_{version}.skp", out, remove=["location"])
    assert "\u5317\u4eac" in [it.value.get("city") for it in res.removed if it.kind == "geolocation"]
    assert provenance_report(out).geolocation == ()

    if version == "2021":
        model_dat = zipfile.ZipFile(out).read("model.dat")
        at = model_dat.index(b"\x98\x65" + struct.pack("<I", 24))  # tag 9865, 24 bytes
        north = struct.unpack_from("<3d", model_dat, at + 6)
    else:
        north = extract_classic_defaults(out.read_bytes()).north
    assert north == (0.0, 1.0, 0.0)


_PLACES = [("\u5317\u4eac", "\u4e2d\u56fd"), ("Sydney", "Australia")]  # of the model, of its scene
_NO_COORDINATES = struct.pack("<6d", 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)  # longitude to north


def _mfc_string(text: str) -> bytes:
    return b"\xff\xfe\xff" + bytes([len(text)]) + text.encode("utf-16-le")


def _tlv_leaves(skp_path: pathlib.Path) -> list[tuple[str, bytes]]:
    containers = {"F401", "0402", "9065", "0702", "606D", "616D", "4871", "4E71"}
    data = zipfile.ZipFile(skp_path).read("model.dat")

    def walk(nodes):
        for node in nodes:
            if node.children:
                yield from walk(node.children)
            else:
                yield node.tag, bytes(node.payload)

    return list(walk(parse_tlv_recursive(data, 0, len(data), containers)))


@pytest.mark.parametrize("version", ["v6", "2017", "2020"])
def test_location_scrub_clears_scenes_in_classic_files(version: str, tmp_path: pathlib.Path) -> None:
    src = CPP_FIXTURES / f"sdk_shadow_info_{version}.skp"
    out = tmp_path / "scrubbed.skp"
    res = scrub(src, out, remove=["location"])
    assert [it.value["city"] for it in res.removed] == [city for city, _ in _PLACES]
    assert provenance_report(out).geolocation == ()

    # Nothing but the two places differs.
    expected = src.read_bytes()
    for city, country in _PLACES:
        names = _mfc_string(city) + _mfc_string(country)
        assert expected.count(names) == 1
        at = expected.index(names)
        after = at + len(names) + len(_NO_COORDINATES)
        expected = expected[:at] + _mfc_string("") * 2 + _NO_COORDINATES + expected[after:]
    assert out.read_bytes() == expected


def test_location_scrub_clears_scenes_in_2021_files(tmp_path: pathlib.Path) -> None:
    src = CPP_FIXTURES / "sdk_shadow_info_2021.skp"
    out = tmp_path / "scrubbed.skp"
    res = scrub(src, out, remove=["location"])
    assert [it.value["city"] for it in res.removed] == [city for city, _ in _PLACES]
    assert provenance_report(out).geolocation == ()

    place = {
        "9365": b"",
        "9465": b"",
        "9565": _NO_COORDINATES[:8],
        "9665": _NO_COORDINATES[8:16],
        "9765": _NO_COORDINATES[16:24],
        "9865": _NO_COORDINATES[24:],
    }
    before = _tlv_leaves(src)
    assert [tag for tag, _ in before].count("9365") == len(_PLACES)
    assert _tlv_leaves(out) == [(tag, place.get(tag, payload)) for tag, payload in before]


@pytest.mark.parametrize("scenes_readable", [True, False])
@pytest.mark.parametrize("year", [2015, 2020])
def test_location_scrub_keeps_the_other_scenes(
    year: int, scenes_readable: bool, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = CPP_FIXTURES / f"scene_capture_flags_{year}.skp"
    out = tmp_path / "scrubbed.skp"
    pages = SkpFile.open(src).parse().pages
    with monkeypatch.context() as patch:
        if not scenes_readable:
            patch.setattr(provenance, "_read_page_list", lambda data, ar: None)
        scrub(src, out, remove=["location"])
    assert _mfc_string("Boulder (CO)") not in out.read_bytes()
    assert SkpFile.open(out).parse().pages == pages


def test_vff_untouched_zip_entries_and_header_word_exact(tmp_path: pathlib.Path) -> None:
    out_path = tmp_path / "scrubbed_2021.skp"
    res = scrub(PROV_2021, out_path)

    src_raw = PROV_2021.read_bytes()
    dst_raw = out_path.read_bytes()
    src_zo = src_raw.find(b"PK\x03\x04")
    dst_zo = dst_raw.find(b"PK\x03\x04")
    assert src_zo == dst_zo

    src_members, _ = _read_raw_vff_zip(src_raw, src_zo)
    dst_members, _ = _read_raw_vff_zip(dst_raw, dst_zo)
    assert [m.name for m in src_members] == [m.name for m in dst_members]

    changed_names = {ch.name for ch in res.changed_archive_entries}
    assert changed_names == {
        "materials/BrickWall/material.xml",
        "materials/StuccoWall/material.xml",
        "materials/LegacyOak/material.xml",
        "materials/_auto_/material.xml",
        "model.dat",
    }
    for sm, dm in zip(src_members, dst_members):
        if sm.name not in changed_names:
            # Exact compressed stream, CRC, method, flags, and timestamps preserved
            assert dm.raw_compressed == sm.raw_compressed
            assert dm.crc == sm.crc
            assert dm.method == sm.method
            assert dm.flag == sm.flag
            assert dm.mod_time == sm.mod_time
            assert dm.mod_date == sm.mod_date
        else:
            diff = next(ch for ch in res.changed_archive_entries if ch.name == sm.name)
            assert diff.before_bytes == len(sm.uncompressed)
            assert diff.after_bytes == len(dm.uncompressed)
            assert diff.delta_bytes == len(dm.uncompressed) - len(sm.uncompressed)

    # Header integrity word matches recomputed VFF checksum
    woff = _header_word_offset(dst_raw[:dst_zo])
    stored_word = struct.unpack_from("<I", dst_raw, woff)[0]
    assert stored_word == _compute_vff_header_word(dst_members)


@pytest.mark.parametrize("fixture_path", [PROV_2021, PROV_2017])
def test_keep_all_defaults_produces_byte_identical_copy_and_dry_run_writes_nothing(
    fixture_path: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    noop_out = tmp_path / f"noop_{fixture_path.name}"
    res_noop = scrub(fixture_path, noop_out, keep=DEFAULT_SCRUB_CATEGORIES)
    assert res_noop.categories == ()
    assert res_noop.removed == ()
    assert res_noop.not_removed == ()
    assert res_noop.changed_archive_entries == ()
    assert res_noop.changed_byte_ranges == 0
    assert noop_out.read_bytes() == fixture_path.read_bytes()

    dry_out = tmp_path / "subdir" / f"dry_{fixture_path.name}"
    res_dry = scrub(fixture_path, dry_out, remove="all", keep=["guids"], dry_run=True)
    assert res_dry.dry_run is True
    assert not dry_out.exists()

    real_out = tmp_path / f"real_{fixture_path.name}"
    res_real = scrub(fixture_path, real_out, remove="all", keep=["guids"], dry_run=False)
    assert res_dry.removed == res_real.removed
    assert res_dry.kept == res_real.kept
    assert res_dry.not_removed == res_real.not_removed
    assert res_dry.changed_archive_entries == res_real.changed_archive_entries
    assert res_dry.changed_byte_ranges == res_real.changed_byte_ranges


def test_refuses_input_as_output_and_validates_categories(tmp_path: pathlib.Path) -> None:
    work_copy = tmp_path / "input.skp"
    work_copy.write_bytes(PROV_2021.read_bytes())
    orig_bytes = work_copy.read_bytes()

    with pytest.raises(ValueError, match="Refusing to overwrite input file"):
        scrub(work_copy, work_copy)

    rel_copy = work_copy.parent / "." / "input.skp"
    with pytest.raises(ValueError, match="Refusing to overwrite input file"):
        scrub(work_copy, rel_copy)

    hardlink = tmp_path / "hardlink.skp"
    try:
        os.link(work_copy, hardlink)
    except OSError:
        hardlink = None
    if hardlink is not None:
        with pytest.raises(ValueError, match="Refusing to overwrite input file"):
            scrub(work_copy, hardlink)

    assert work_copy.read_bytes() == orig_bytes

    with pytest.raises(ValueError, match="Unknown remove category"):
        scrub(work_copy, tmp_path / "out.skp", remove=["nonexistent"])

    with pytest.raises(ValueError, match="both remove and keep"):
        scrub(work_copy, tmp_path / "out.skp", remove=["paths"], keep=["paths"])

    assert set(DEFAULT_SCRUB_CATEGORIES).isdisjoint(OPTIONAL_SCRUB_CATEGORIES)


def test_synthetic_vff_unnamed_groups_and_entity_dicts(tmp_path: pathlib.Path) -> None:
    src = tmp_path / "synth.skp"
    dst = tmp_path / "synth_clean.skp"

    b = openskp.create_vff()
    b.set_model_attributes(
        attribute_dicts=[
            ("GSU_ContributorsInfo", {"LastModifiedByKey": "u-synth"}),
            ("CustomPlugin", {"secret_url": "https://plugin.example.com/key"}),
        ]
    )
    mat = b.add_texture_material(
        "Tile",
        TINY_PNG,
        applied_width=12.0,
        applied_height=12.0,
        filename=r"C:\Users\example-user\Textures\tile.png",
    )
    with b.add_group() as g1:
        g1.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], material=mat)
    with b.add_group() as g2:
        g2.add_face([(20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0)], material=mat)
    b.add_text("Call eng@example.org", (0.0, 0.0, 5.0), (1.0, 1.0, 6.0))
    b.add_section_plane((0, 0, 0), (0, 0, 1), name="Cut architect@example.com", symbol="S1")
    b.save(src)

    res = scrub(src, dst, remove=["guids", "plugin-dictionaries", "history"])
    assert len(res.not_removed) == 0
    rep = provenance_report(dst)
    assert rep.items_of_kind("model_path") == ()
    assert rep.contributor_records == ()
    assert rep.plugin_dictionaries == ()
    assert [it.value for it in rep.texture_paths] == ["tile.png"]
    assert {it.value for it in rep.email_addresses} == {
        "architect@example.com",
        "eng@example.org",
    }
    assert rep.web_addresses == ()
    # Both unnamed group definitions received distinct replacement GUIDs
    dguids = [it.value for it in rep.definition_guids]
    assert len(dguids) == 2 and dguids[0] != dguids[1]
    assert _scene_signature(dst) == _scene_signature(src)


def test_cli_openskp_scrub_text_json_and_errors(tmp_path: pathlib.Path) -> None:
    out_vff = tmp_path / "cli_out_2021.skp"
    proc_txt = subprocess.run(
        [sys.executable, "-m", "openskp.cli", "scrub", str(PROV_2021), str(out_vff)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_txt.returncode == 0, proc_txt.stderr
    assert "Active categories: contributor, paths, definition-load-times" in proc_txt.stdout
    assert "Removed (8):" in proc_txt.stdout
    assert out_vff.exists()

    dry_classic = tmp_path / "cli_dry_2017.skp"
    proc_json = subprocess.run(
        [
            sys.executable,
            "-m",
            "openskp.cli",
            "scrub",
            str(PROV_2017),
            str(dry_classic),
            "--remove",
            "location",
            "warehouse",
            "--keep",
            "definition-load-times",
            "--dry-run",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_json.returncode == 0, proc_json.stderr
    assert not dry_classic.exists()
    payload = json.loads(proc_json.stdout)
    assert payload["format"] == "classic"
    assert payload["dry_run"] is True
    assert payload["categories"] == ["contributor", "paths", "location", "warehouse"]
    assert payload["not_removed_count"] == 0
    assert payload["changed_byte_ranges"] > 0

    # Refuses overwriting input file
    proc_same = subprocess.run(
        [sys.executable, "-m", "openskp.cli", "scrub", str(out_vff), str(out_vff)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_same.returncode == 1
    assert "Refusing to overwrite input file" in proc_same.stderr

    # Corrupt file raises SkpParseError (exit 1 on CLI)
    bad = tmp_path / "bad.skp"
    bad.write_bytes(b"not a sketchup file")
    with pytest.raises(SkpParseError):
        scrub(bad, tmp_path / "bad_out.skp")
    proc_bad = subprocess.run(
        [sys.executable, "-m", "openskp.cli", "scrub", str(bad), str(tmp_path / "bad_out.skp")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bad.returncode == 1


@pytest.mark.parametrize("fixture_path", [PROV_CLS_STYLE_2021, PROV_CLS_2017])
def test_scrub_classifications_style_watermarks_and_kept_dictionary_hints(
    fixture_path: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    out_default = tmp_path / f"default_{fixture_path.name}"
    res = scrub(fixture_path, out_default)
    assert len(res.not_removed) == 0

    after = provenance_report(out_default)
    # Classification directory path emptied completely
    assert after.classification_paths == ()
    assert any(
        it.kind == "classification_path" and it.after == ""
        for it in res.removed
    )
    # Style .style path and watermark info_filename reduced to bare filenames
    assert {it.value for it in after.style_paths} == {
        "ExampleWatermark.style",
        "watermark_logo.png",
    }
    assert after.derived.user_folders == ()
    assert after.derived.drive_letters == ()
    assert after.derived.operating_systems == ()

    # Kept plugin dictionaries remain intact on default scrub with explicit --remove hints
    kept_plugs = {
        (it.value["name"], it.source.entity_type, it.source.entity_name): it
        for it in res.kept
        if it.kind == "plugin_dictionary"
    }
    assert set(kept_plugs) == {
        ("ExampleRendererMtl", "material", "RenderBrick"),
        ("ExampleRenderScene", "model", ""),
    }
    assert (
        kept_plugs[("ExampleRendererMtl", "material", "RenderBrick")].hint
        == "holds 2 folder path(s); use --remove plugin-dictionaries"
    )
    assert (
        kept_plugs[("ExampleRenderScene", "model", "")].hint
        == "holds 1 folder path(s); use --remove plugin-dictionaries"
    )
    txt = res.format_text()
    assert "(holds 2 folder path(s); use --remove plugin-dictionaries)" in txt
    assert "(holds 1 folder path(s); use --remove plugin-dictionaries)" in txt
    for secret_val in ("brick_albedo.png", "brick_bump.png", "studio_4k.hdr"):
        assert secret_val not in txt
        assert secret_val not in json.dumps(res.to_dict())
    assert _scene_signature(out_default) == _scene_signature(fixture_path)

    # Passing remove=["plugin-dictionaries"] removes both material.xml and model.dat/classic dicts
    out_clean = tmp_path / f"no_plugins_{fixture_path.name}"
    res_clean = scrub(fixture_path, out_clean, remove=["plugin-dictionaries"])
    assert len(res_clean.not_removed) == 0
    after_clean = provenance_report(out_clean)
    assert after_clean.plugin_dictionaries == ()
    assert after_clean.derived.dictionary_paths == ()
    assert after_clean.derived.items == ()
    assert _scene_signature(out_clean) == _scene_signature(fixture_path)

    raw_clean = out_clean.read_bytes()
    assert b"example-user" not in raw_clean
    assert b"example-mac" not in raw_clean
    assert "example-user".encode("utf-16-le") not in raw_clean
    assert "example-mac".encode("utf-16-le") not in raw_clean


def test_scrub_classification_skc_filename_kept_and_mixed_material_xml_dicts(
    tmp_path: pathlib.Path,
) -> None:
    import zlib

    # 1. VFF with explicit .skc filename in 8567 and directory-only info_filename in style.xml
    raw = PROV_CLS_STYLE_2021.read_bytes()
    zo = raw.find(b"PK\x03\x04")
    hdr = bytearray(raw[:zo])
    members, comment = _read_raw_vff_zip(raw, zo, decompress_all=True)
    for m in members:
        if m.name == "model.dat":
            def xform_top(t: int, b: bytes, s0: int, s1: int):
                if t == 0x01F4:
                    return _splice_tlv(b, s0, s1, xform_top)
                if t == 0x0205:
                    return _splice_tlv(
                        b,
                        s0,
                        s1,
                        lambda t84, b84, p0, p1: (
                            _splice_tlv(
                                b84,
                                p0,
                                p1,
                                lambda ct, _cb, _a0, _a1: (
                                    b"/Users/example-mac/Schemas/CustomSchema.skc"
                                    if ct == 0x6785
                                    else None
                                ),
                            )
                            if t84 == 0x6784
                            else None
                        ),
                    )
                return None

            m.uncompressed = _splice_tlv(m.uncompressed, 0, len(m.uncompressed), xform_top)
        elif m.name == "styles/ExampleWatermarkedStyle/style.xml":
            m.uncompressed = m.uncompressed.replace(
                b'info_filename="/Users/example-mac/Pictures/watermark_logo.png"',
                b'info_filename="/Users/example-mac/Pictures/"',
            )
        m.raw_compressed, m.method, m.flag = _compress_like_member(m.uncompressed, m)
        m.uncompressed_size = len(m.uncompressed)
        m.crc = zlib.crc32(m.uncompressed) & 0xFFFFFFFF
    woff = _header_word_offset(bytes(hdr))
    struct.pack_into("<I", hdr, woff, _compute_vff_header_word(members))
    src_mod = tmp_path / "mod_2021.skp"
    src_mod.write_bytes(bytes(hdr) + _write_raw_vff_zip(members, comment))

    dst_mod = tmp_path / "mod_2021_scrubbed.skp"
    res = scrub(src_mod, dst_mod)
    assert len(res.not_removed) == 0
    rep_after = provenance_report(dst_mod)
    assert [it.value for it in rep_after.classification_paths] == ["CustomSchema.skc"]
    assert rep_after.derived.user_folders == ()
    assert any(
        it.kind == "style_path"
        and it.value == "/Users/example-mac/Pictures/"
        and it.after == ""
        for it in res.removed
    )
    # Second scrub is a clean no-op
    dst_mod2 = tmp_path / "mod_2021_scrubbed2.skp"
    res2 = scrub(dst_mod, dst_mod2)
    assert res2.removed == ()
    assert res2.changed_archive_entries == ()

    # 2. Mixed kept (3DWarehouse) + removed (plugin) dictionaries inside material.xml
    sample_mat_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="no" ?>\n'
        b'<mat:materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material" '
        b'xmlns:n0="http://sketchup.google.com/schemas/1.0/types">\n'
        b'  <mat:material name="MatMixed" type="0" colorRed="255" colorGreen="255" colorBlue="255" colorizeType="0" trans="0" useTrans="0" hasTexture="0">\n'
        b'    <n0:AttributeDictionaries count="2">\n'
        b'      <n0:AttributeDictionary count="1" name="3DWarehouse">\n'
        b'        <n0:Attribute key="ModelID" type="10"><![CDATA[wh-123]]></n0:Attribute>\n'
        b'      </n0:AttributeDictionary>\n'
        b'      <n0:AttributeDictionary count="1" name="ExamplePlugin">\n'
        b'        <n0:Attribute key="tex" type="10"><![CDATA[C:\\Users\\example-user\\a.png]]></n0:Attribute>\n'
        b'        <n0:AttributeDictionaries count="1">\n'
        b'          <n0:AttributeDictionary count="1" name="NestedBitmap">\n'
        b'            <n0:Attribute key="file" type="10"><![CDATA[/Users/example-mac/Render/b.png]]></n0:Attribute>\n'
        b'          </n0:AttributeDictionary>\n'
        b'        </n0:AttributeDictionaries>\n'
        b'      </n0:AttributeDictionary>\n'
        b'    </n0:AttributeDictionaries>\n'
        b'  </mat:material>\n'
        b'</mat:materialDocument>\n'
    )
    import defusedxml.ElementTree as ET
    from openskp.provenance import (
        _count_dict_folder_paths,
        _parse_dc05_dicts_bytes,
        _parse_xml_attribute_dictionaries,
    )

    mat_root = ET.fromstring(sample_mat_xml)
    mat_el = mat_root.find(
        ".//{http://sketchup.google.com/schemas/sketchup/1.0/material}material"
    )
    parsed_xml_dicts = _parse_xml_attribute_dictionaries(mat_el)
    assert _count_dict_folder_paths(parsed_xml_dicts["ExamplePlugin"]) == 2

    patched_xml, errs = _patch_material_xml_dicts(sample_mat_xml, {"plugin-dictionaries"})
    assert errs == []
    assert patched_xml is not None
    assert b'count="1"' in patched_xml
    assert b"3DWarehouse" in patched_xml
    assert b"ExamplePlugin" not in patched_xml
    assert b"NestedBitmap" not in patched_xml

    # 3. Nested B336 sub-dictionary inside VFF DC05
    def _tlv(tag_u16: int, payload: bytes) -> bytes:
        return struct.pack("<HI", tag_u16, len(payload)) + payload

    str_val = _tlv(0x38A4, _tlv(0x38AD, b"/Users/example-mac/Assets/wood.jpg"))
    child_b336 = _tlv(
        0x36B3,
        _tlv(0x36B4, b"ChildBitmap")
        + _tlv(0x36B5, _tlv(0x36B6, b"file") + str_val),
    )
    parent_b336 = _tlv(
        0x36B3,
        _tlv(0x36B4, b"OuterRenderer")
        + _tlv(
            0x36B5,
            _tlv(0x36B6, b"version")
            + _tlv(0x38A4, _tlv(0x38A7, struct.pack("<i", 5))),
        )
        + _tlv(
            0x36B0,
            _tlv(0x05DC, _tlv(0x05DD, _tlv(0x36B1, _tlv(0x36B2, child_b336)))),
        ),
    )
    dc05_pl = _tlv(0x05DD, _tlv(0x36B1, _tlv(0x36B2, parent_b336)))
    parsed_dc05 = _parse_dc05_dicts_bytes(dc05_pl, 0, len(dc05_pl))
    assert "OuterRenderer" in parsed_dc05
    assert _count_dict_folder_paths(parsed_dc05["OuterRenderer"]) == 1
