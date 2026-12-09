"""Tests for content-based semantic diff (``openskp.diff`` and ``openskp diff``, #731)."""

from __future__ import annotations

import json
import math
import pathlib
from typing import Optional, Sequence, Tuple

import pytest

import openskp
from openskp import create, create_vff, diff
from openskp.cli import main as cli_main

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _add_box(
    target,
    dx: float,
    dy: float,
    dz: float,
    *,
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    material: Optional[int] = None,
) -> None:
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + dx, y0 + dy, z0 + dz
    faces = [
        [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)],
        [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
        [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
        [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)],
        [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)],
        [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
    ]
    for pts in faces:
        target.add_face(pts, material=material)


def _write_pair_model(
    path: pathlib.Path,
    *,
    use_vff: bool = False,
    reverse_order: bool = False,
    chair_pos: Tuple[float, float, float] = (30.0, 0.0, 0.0),
    chair_rot_deg: float = 0.0,
    chair_layer: Optional[str] = "Furniture",
    chair_material: Optional[str] = None,
    oak_rgb: Tuple[int, int, int] = (180, 130, 75),
    oak_opacity: Optional[float] = None,
    include_lamp: bool = True,
    add_bench: bool = False,
    table_size: Tuple[float, float, float] = (48.0, 30.0, 30.0),
    extra_table_face: bool = False,
    furniture_tag_rgb: Tuple[int, int, int] = (40, 120, 200),
    furniture_tag_hidden: bool = False,
    include_lighting_tag: bool = True,
    add_outdoor_tag: bool = False,
) -> pathlib.Path:
    b = create_vff() if use_vff else create()

    if reverse_order:
        if oak_opacity is not None:
            oak = b.add_material("Oak", oak_rgb, opacity=oak_opacity)
        else:
            oak = b.add_material("Oak", oak_rgb)
        brass = b.add_material("Brass", (212, 175, 55))
        if add_outdoor_tag:
            b.add_layer("Outdoor", color=(60, 160, 80))
        if include_lighting_tag:
            lighting = b.add_layer("Lighting", color=(240, 200, 40))
        else:
            lighting = None
        furniture = b.add_layer(
            "Furniture", color=furniture_tag_rgb, hidden=furniture_tag_hidden
        )
    else:
        brass = b.add_material("Brass", (212, 175, 55))
        if oak_opacity is not None:
            oak = b.add_material("Oak", oak_rgb, opacity=oak_opacity)
        else:
            oak = b.add_material("Oak", oak_rgb)
        furniture = b.add_layer(
            "Furniture", color=furniture_tag_rgb, hidden=furniture_tag_hidden
        )
        if include_lighting_tag:
            lighting = b.add_layer("Lighting", color=(240, 200, 40))
        else:
            lighting = None
        if add_outdoor_tag:
            b.add_layer("Outdoor", color=(60, 160, 80))

    mat_handles = {"Oak": oak, "Brass": brass}
    layer_handles = {"Furniture": furniture}
    if lighting is not None:
        layer_handles["Lighting"] = lighting

    def _build_table():
        with b.add_component_definition("Table") as d:
            _add_box(d, *table_size, material=oak)
            if extra_table_face:
                d.add_face(
                    [(0.0, 0.0, table_size[2] + 5.0),
                     (10.0, 0.0, table_size[2] + 5.0),
                     (10.0, 10.0, table_size[2] + 5.0),
                     (0.0, 10.0, table_size[2] + 5.0)],
                    material=brass,
                )
        return d

    def _build_chair():
        with b.add_component_definition("Chair") as d:
            _add_box(d, 18.0, 18.0, 32.0, material=oak)
        return d

    def _build_lamp():
        with b.add_component_definition("Lamp") as d:
            _add_box(d, 8.0, 8.0, 16.0, material=brass)
        return d

    if reverse_order:
        lamp_def = _build_lamp() if include_lamp else None
        chair_def = _build_chair()
        table_def = _build_table()
    else:
        table_def = _build_table()
        chair_def = _build_chair()
        lamp_def = _build_lamp() if include_lamp else None

    bench_def = None
    if add_bench:
        with b.add_component_definition("Bench") as bench_def:
            _add_box(bench_def, 40.0, 14.0, 18.0, material=oak)

    b.add_instance(table_def, translation=(0.0, 0.0, 0.0), name="MainTable", layer=furniture)
    chair_kwargs: dict = {
        "translation": chair_pos,
        "name": "SideChair",
        "layer": layer_handles.get(chair_layer) if chair_layer else None,
    }
    if chair_material is not None:
        chair_kwargs["material"] = mat_handles[chair_material]
    if chair_rot_deg != 0.0:
        chair_kwargs["rotation"] = ((0.0, 0.0, 1.0), math.radians(chair_rot_deg))
    b.add_instance(chair_def, **chair_kwargs)
    if lamp_def is not None:
        b.add_instance(lamp_def, translation=(10.0, 10.0, 30.0), name="DeskLamp", layer=lighting)
    if bench_def is not None:
        b.add_instance(bench_def, translation=(0.0, 40.0, 0.0), name="Bench1", layer=furniture)

    path.write_bytes(b.to_bytes())
    return path


def test_identical_content_different_ids_and_order_has_no_changes(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(tmp_path / "a.skp", reverse_order=False)
    b = _write_pair_model(tmp_path / "b.skp", reverse_order=True)

    rep = diff(a, b)
    assert rep.has_changes is False
    assert rep.root_changed is None
    assert rep.definitions_added == []
    assert rep.definitions_removed == []
    assert rep.definitions_changed == []
    assert rep.instances_added == []
    assert rep.instances_removed == []
    assert rep.instances_moved == []
    assert rep.instances_changed == []
    assert rep.materials_added == []
    assert rep.materials_removed == []
    assert rep.materials_changed == []
    assert rep.tags_added == []
    assert rep.tags_removed == []
    assert rep.tags_changed == []
    assert "No differences found." in rep.format_text()


def test_classic_vs_vff_same_content_has_no_changes(tmp_path: pathlib.Path) -> None:
    # Classic MFC uses archive slot IDs; VFF uses persistent TLV IDs.
    # Content matching must report zero differences across formats.
    a = _write_pair_model(tmp_path / "classic.skp", use_vff=False)
    b = _write_pair_model(tmp_path / "vff.skp", use_vff=True, reverse_order=True)

    rep = diff(a, b)
    assert rep.has_changes is False
    assert rep.definitions_changed == []
    assert rep.instances_moved == []
    assert rep.materials_changed == []
    assert rep.tags_changed == []


def test_move_one_instance(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(tmp_path / "a.skp", chair_pos=(30.0, 0.0, 0.0))
    b = _write_pair_model(tmp_path / "b.skp", chair_pos=(42.0, 15.0, 0.0))

    rep = diff(a, b)
    assert rep.has_changes is True
    assert rep.root_changed is None
    assert rep.definitions_added == []
    assert rep.definitions_removed == []
    assert rep.definitions_changed == []
    assert rep.materials_changed == []
    assert rep.tags_changed == []
    assert len(rep.instances_moved) == 1

    mv = rep.instances_moved[0]
    assert mv.parent_definition == "ROOT"
    assert mv.definition_name == "Chair"
    assert mv.before_name == "SideChair"
    assert mv.after_name == "SideChair"
    assert mv.transform_changed is True
    assert mv.rotation_or_scale_changed is False
    assert mv.before_translation == pytest.approx((30.0, 0.0, 0.0))
    assert mv.after_translation == pytest.approx((42.0, 15.0, 0.0))
    assert mv.translation_delta == pytest.approx((12.0, 15.0, 0.0))
    assert mv.changed_fields == ("transform",)

    text = rep.format_text()
    assert "Chair" in text
    assert "SideChair" in text
    assert "(12, 15, 0)" in text


def test_rotate_instance_sets_rotation_or_scale_changed(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(tmp_path / "a.skp", chair_rot_deg=0.0)
    b = _write_pair_model(tmp_path / "b.skp", chair_rot_deg=90.0)

    rep = diff(a, b)
    assert len(rep.instances_moved) == 1
    mv = rep.instances_moved[0]
    assert mv.transform_changed is True
    assert mv.rotation_or_scale_changed is True
    assert mv.translation_delta == pytest.approx((0.0, 0.0, 0.0))
    assert "rotation/scale changed" in rep.format_text()


def test_move_one_of_multiple_unnamed_instances(tmp_path: pathlib.Path) -> None:
    def _make(positions: Sequence[Tuple[float, float, float]], out: pathlib.Path) -> pathlib.Path:
        b = create()
        with b.add_component_definition("Step") as step:
            _add_box(step, 36.0, 11.0, 2.0)
        for pos in positions:
            b.add_instance(step, translation=pos)
        out.write_bytes(b.to_bytes())
        return out

    base_pos = [(0.0, 0.0, i * 7.0) for i in range(5)]
    mod_pos = list(base_pos)
    mod_pos[3] = (4.0, 0.0, 21.0)

    rep = diff(_make(base_pos, tmp_path / "a.skp"), _make(mod_pos, tmp_path / "b.skp"))
    assert rep.has_changes is True
    assert rep.instances_added == []
    assert rep.instances_removed == []
    assert len(rep.instances_moved) == 1
    mv = rep.instances_moved[0]
    assert mv.definition_name == "Step"
    assert mv.before_translation == pytest.approx((0.0, 0.0, 21.0))
    assert mv.after_translation == pytest.approx((4.0, 0.0, 21.0))
    assert mv.translation_delta == pytest.approx((4.0, 0.0, 0.0))


def test_recolour_and_opacity_change_material(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(tmp_path / "a.skp", oak_rgb=(180, 130, 75))
    b = _write_pair_model(tmp_path / "b.skp", oak_rgb=(90, 50, 30), oak_opacity=0.6)

    rep = diff(a, b)
    assert rep.has_changes is True
    assert rep.definitions_changed == []
    assert rep.instances_moved == []
    assert len(rep.materials_changed) == 1

    mc = rep.materials_changed[0]
    assert mc.name == "Oak"
    assert mc.recoloured is True
    assert mc.opacity_changed is True
    assert mc.before.color[:3] == (180, 130, 75)
    assert mc.after.color[:3] == (90, 50, 30)
    assert mc.before.transparency == pytest.approx(1.0)
    assert mc.after.transparency == pytest.approx(0.6)
    assert mc.changed_fields == ("color", "opacity")

    text = rep.format_text()
    assert "Oak" in text
    assert "rgb(180, 130, 75) -> rgb(90, 50, 30)" in text


def test_delete_and_add_definition(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(tmp_path / "a.skp", include_lamp=True, add_bench=False)
    b = _write_pair_model(tmp_path / "b.skp", include_lamp=False, add_bench=True)

    rep = diff(a, b)
    assert rep.has_changes is True
    assert [d.name for d in rep.definitions_removed] == ["Lamp"]
    assert rep.definitions_removed[0].face_count == 6
    assert [d.name for d in rep.definitions_added] == ["Bench"]
    assert rep.definitions_added[0].face_count == 6
    assert [i.definition_name for i in rep.instances_removed] == ["Lamp"]
    assert [i.definition_name for i in rep.instances_added] == ["Bench"]
    assert rep.instances_moved == []

    text = rep.format_text()
    assert "- Lamp" in text
    assert "+ Bench" in text


def test_modify_definition_face_count_and_bounds(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(
        tmp_path / "a.skp",
        table_size=(48.0, 30.0, 30.0),
        extra_table_face=False,
    )
    b = _write_pair_model(
        tmp_path / "b.skp",
        table_size=(60.0, 30.0, 30.0),
        extra_table_face=True,
    )

    rep = diff(a, b)
    assert rep.has_changes is True
    assert len(rep.definitions_changed) == 1
    dc = rep.definitions_changed[0]
    assert dc.name == "Table"
    assert dc.before.face_count == 6
    assert dc.after.face_count == 7
    assert dc.face_count_delta == 1
    assert dc.bounds_changed is True
    assert dc.geometry_changed is True
    assert dc.before.bounds is not None and dc.after.bounds is not None
    assert dc.before.bounds.max == pytest.approx((48.0, 30.0, 30.0))
    assert dc.after.bounds.max == pytest.approx((60.0, 30.0, 35.0))
    assert "face_count" in dc.changed_fields
    assert "bounds" in dc.changed_fields

    text = rep.format_text()
    assert "Table" in text
    assert "faces 6 -> 7" in text


def test_tags_added_removed_recoloured_and_visibility(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(
        tmp_path / "a.skp",
        furniture_tag_rgb=(40, 120, 200),
        furniture_tag_hidden=False,
        include_lighting_tag=True,
        add_outdoor_tag=False,
    )
    b = _write_pair_model(
        tmp_path / "b.skp",
        furniture_tag_rgb=(200, 60, 40),
        furniture_tag_hidden=True,
        include_lighting_tag=False,
        add_outdoor_tag=True,
        include_lamp=False,
    )

    rep = diff(a, b)
    assert [t.name for t in rep.tags_added] == ["Outdoor"]
    assert [t.name for t in rep.tags_removed] == ["Lighting"]
    assert len(rep.tags_changed) == 1
    tc = rep.tags_changed[0]
    assert tc.name == "Furniture"
    assert tc.recoloured is True
    assert tc.visibility_changed is True
    assert tc.before.color == (40, 120, 200)
    assert tc.after.color == (200, 60, 40)
    assert tc.before.hidden is False
    assert tc.after.hidden is True


def test_instance_metadata_only_change(tmp_path: pathlib.Path) -> None:
    a = _write_pair_model(tmp_path / "a.skp", chair_material=None)
    b = _write_pair_model(tmp_path / "b.skp", chair_material="Brass")

    rep = diff(a, b)
    assert rep.has_changes is True
    assert rep.instances_moved == []
    assert len(rep.instances_changed) == 1
    ch = rep.instances_changed[0]
    assert ch.definition_name == "Chair"
    assert ch.transform_changed is False
    assert ch.material_changed is True
    assert ch.before_material is None
    assert ch.after_material == "Brass"


def test_nested_instance_move_is_scoped_to_parent_definition(tmp_path: pathlib.Path) -> None:
    def _make(knob_z: float, door_x: float, out: pathlib.Path) -> pathlib.Path:
        b = create()
        with b.add_component_definition("Knob") as knob:
            _add_box(knob, 2.0, 2.0, 2.0)
        with b.add_component_definition("Door") as door:
            _add_box(door, 36.0, 2.0, 80.0)
            door.add_instance(knob, translation=(32.0, -2.0, knob_z), name="Handle")
        b.add_instance(door, translation=(door_x, 0.0, 0.0), name="FrontDoor")
        b.add_instance(door, translation=(100.0, 0.0, 0.0), name="BackDoor")
        out.write_bytes(b.to_bytes())
        return out

    # Moving the door itself reports 1 ROOT move, NOT duplicate nested knob moves
    rep_root = diff(
        _make(36.0, 0.0, tmp_path / "d1.skp"),
        _make(36.0, 24.0, tmp_path / "d2.skp"),
    )
    assert len(rep_root.instances_moved) == 1
    assert rep_root.instances_moved[0].parent_definition == "ROOT"
    assert rep_root.instances_moved[0].after_name == "FrontDoor"
    assert rep_root.instances_moved[0].translation_delta == pytest.approx((24.0, 0.0, 0.0))

    # Moving the knob inside Door reports 1 move scoped to [Door]
    rep_nested = diff(
        _make(36.0, 0.0, tmp_path / "k1.skp"),
        _make(40.0, 0.0, tmp_path / "k2.skp"),
    )
    assert len(rep_nested.instances_moved) == 1
    assert rep_nested.instances_moved[0].parent_definition == "Door"
    assert rep_nested.instances_moved[0].definition_name == "Knob"
    assert rep_nested.instances_moved[0].translation_delta == pytest.approx((0.0, 0.0, 4.0))


def test_root_loose_geometry_change(tmp_path: pathlib.Path) -> None:
    b1 = create()
    b1.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    p1 = tmp_path / "r1.skp"
    p1.write_bytes(b1.to_bytes())

    b2 = create()
    b2.add_face([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    p2 = tmp_path / "r2.skp"
    p2.write_bytes(b2.to_bytes())

    rep = diff(p1, p2)
    assert rep.has_changes is True
    assert rep.root_changed is not None
    assert rep.root_changed.bounds_changed is True
    assert rep.root_changed.geometry_changed is True
    assert "Root geometry:" in rep.format_text()


def test_cli_diff_text_and_json_and_errors(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    a = _write_pair_model(tmp_path / "a.skp")
    b = _write_pair_model(
        tmp_path / "b.skp",
        chair_pos=(40.0, 0.0, 0.0),
        oak_rgb=(100, 60, 30),
        include_lamp=False,
    )

    rc = openskp.main(["diff", str(a), str(b)])
    assert rc == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert "Definitions:" in out
    assert "- Lamp" in out
    assert "Instances:" in out
    assert "SideChair" in out
    assert "Materials:" in out
    assert "Oak" in out

    rc_json = cli_main(["diff", str(a), str(b), "--json"])
    assert rc_json == 0
    j_out, j_err = capsys.readouterr()
    assert j_err == ""
    payload = json.loads(j_out)
    assert payload["has_changes"] is True
    assert payload["summary"]["definitions_removed"] == 1
    assert payload["summary"]["instances_moved"] == 1
    assert payload["summary"]["materials_changed"] == 1
    assert payload["materials"]["changed"][0]["recoloured"] is True

    # Missing file returns exit code 1
    rc_missing = cli_main(["diff", str(a), str(tmp_path / "does_not_exist.skp")])
    assert rc_missing == 1
    _, err_missing = capsys.readouterr()
    assert "Error:" in err_missing

    # Negative tolerance raises ValueError / CLI exit code 1
    rc_bad_tol = cli_main(["diff", str(a), str(b), "--tolerance", "-1"])
    assert rc_bad_tol == 1
    _, err_tol = capsys.readouterr()
    assert "Error:" in err_tol


def test_real_fixture_diff_against_itself_is_empty() -> None:
    fixture = FIXTURES / "SU_File.skp"
    rep = diff(fixture, fixture)
    assert rep.has_changes is False
    assert rep.to_dict()["has_changes"] is False


def test_renamed_definition_matched_by_content(tmp_path: pathlib.Path) -> None:
    b1 = create()
    with b1.add_component_definition("Crate") as d1:
        _add_box(d1, 12.0, 12.0, 12.0)
    b1.add_instance(d1, translation=(5.0, 0.0, 0.0), name="BoxInst")
    p1 = tmp_path / "c1.skp"
    p1.write_bytes(b1.to_bytes())

    b2 = create()
    with b2.add_component_definition("ShippingCrate") as d2:
        _add_box(d2, 12.0, 12.0, 12.0)
    b2.add_instance(d2, translation=(5.0, 0.0, 0.0), name="BoxInst")
    p2 = tmp_path / "c2.skp"
    p2.write_bytes(b2.to_bytes())

    rep = diff(p1, p2)
    assert rep.has_changes is True
    assert rep.definitions_added == []
    assert rep.definitions_removed == []
    assert len(rep.definitions_changed) == 1
    dc = rep.definitions_changed[0]
    assert dc.matched_by == "content"
    assert dc.name_changed is True
    assert dc.before.name == "Crate"
    assert dc.after.name == "ShippingCrate"
    assert dc.geometry_changed is False
    assert rep.instances_added == []
    assert rep.instances_removed == []
    assert rep.instances_moved == []


def test_real_classic_vs_vff_same_cube_has_no_changes() -> None:
    c2020 = FIXTURES / "openskptestcube_1_2020.skp"
    c2025 = FIXTURES / "openskptestcube_1_2025.skp"
    if c2020.exists() and c2025.exists():
        rep = diff(c2020, c2025)
        assert rep.definitions_added == []
        assert rep.definitions_removed == []
        assert rep.instances_added == []
        assert rep.instances_removed == []
        assert rep.instances_moved == []


def test_format_text_escapes_control_chars_and_shows_edge_spaces(
    tmp_path: pathlib.Path,
) -> None:
    # Real fixture pair: 2017 stores CRLF in the material name, 2021 stores LF.
    f2017 = FIXTURES / "attribute_string_whitespace_2017.skp"
    f2021 = FIXTURES / "attribute_string_whitespace_2021.skp"
    rep = diff(f2017, f2021)

    assert rep.has_changes is True
    assert [m.name for m in rep.materials_removed] == ["CR\r\nLF Mat\r\n"]
    assert [m.name for m in rep.materials_added] == ["CR\nLF Mat\n"]

    # JSON output keeps raw stored names unchanged.
    payload = rep.to_dict()
    assert payload["materials"]["removed"][0]["name"] == "CR\r\nLF Mat\r\n"
    assert payload["materials"]["added"][0]["name"] == "CR\nLF Mat\n"

    # Text output escapes control characters on a single line per entry (no raw \r).
    text = rep.format_text()
    assert "\r" not in text
    lines = text.splitlines()
    assert len(lines) == 5  # Before, After, Materials:, +, -
    assert lines[2] == "Materials:"
    assert lines[3].startswith("  + CR\\nLF Mat\\n (")
    assert lines[4].startswith("  - CR\\r\\nLF Mat\\r\\n (")

    # Writer-built pair with tabs, newlines, leading/trailing spaces, and all-space names.
    b1 = create()
    b1.add_material("Base", (200, 200, 200))
    b1.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    p1 = tmp_path / "ws_before.skp"
    p1.write_bytes(b1.to_bytes())

    b2 = create()
    b2.add_material("Base", (200, 200, 200))
    b2.add_material("  Padded Mat  ", (10, 20, 30))
    b2.add_material("\tTabbed\nMat\n", (40, 50, 60))
    b2.add_material("   ", (70, 80, 90))
    b2.add_layer("  Padded Tag  ", color=(12, 34, 56))
    with b2.add_component_definition("  Spaced\tDef  ") as d_ws:
        _add_box(d_ws, 4.0, 4.0, 4.0)
    b2.add_instance(d_ws, name="Inst\nLine2")
    b2.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    p2 = tmp_path / "ws_after.skp"
    p2.write_bytes(b2.to_bytes())

    rep2 = diff(p1, p2)
    text2 = rep2.format_text()
    assert "\r" not in text2
    assert "  + '  Padded Mat  ' (" in text2
    assert "  + \\tTabbed\\nMat\\n (" in text2
    assert "  + '   ' (" in text2
    assert "  + '  Padded Tag  ' (" in text2
    assert "  + '  Spaced\\tDef  ' (" in text2
    assert "  + '  Spaced\\tDef  ' 'Inst\\nLine2' at " in text2
    # Every added entity stays on its own single line (no embedded newlines inside names).
    assert not any("Line2'" == ln.strip() for ln in text2.splitlines())
    # Raw names remain intact in JSON.
    d2 = rep2.to_dict()
    added_mat_names = {m["name"] for m in d2["materials"]["added"]}
    assert added_mat_names == {"  Padded Mat  ", "\tTabbed\nMat\n", "   "}
    assert d2["tags"]["added"][0]["name"] == "  Padded Tag  "
    assert d2["definitions"]["added"][0]["name"] == "  Spaced\tDef  "
    assert d2["instances"]["added"][0]["instance_name"] == "Inst\nLine2"

