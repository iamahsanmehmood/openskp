"""Tests for quantity takeoff (``openskp.quantities`` and ``openskp quantities``, #731)."""

from __future__ import annotations

import csv
import io
import json
import math
import pathlib
import time
from typing import Optional

import pytest

import openskp
from openskp import create, create_vff, quantities
from openskp.cli import main as cli_main
from openskp.model import Definition, Edge, Face, Instance, SkpModel, Vertex
from openskp.quantities import CSV_COLUMNS, CU_IN_TO_CU_M, INCHES_TO_M, SQ_IN_TO_SQ_M

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAIR_AND_TABLE = REPO_ROOT / "examples" / "web-viewer" / "samples" / "chair_and_table.skp"


def _add_box(target, dx: float, dy: float, dz: float, *, material: Optional[int] = None) -> None:
    faces = [
        [(0.0, 0.0, 0.0), (0.0, dy, 0.0), (dx, dy, 0.0), (dx, 0.0, 0.0)],
        [(0.0, 0.0, dz), (dx, 0.0, dz), (dx, dy, dz), (0.0, dy, dz)],
        [(0.0, 0.0, 0.0), (dx, 0.0, 0.0), (dx, 0.0, dz), (0.0, 0.0, dz)],
        [(0.0, dy, 0.0), (0.0, dy, dz), (dx, dy, dz), (dx, dy, 0.0)],
        [(0.0, 0.0, 0.0), (0.0, 0.0, dz), (0.0, dy, dz), (0.0, dy, 0.0)],
        [(dx, 0.0, 0.0), (dx, dy, 0.0), (dx, dy, dz), (dx, 0.0, dz)],
    ]
    for pts in faces:
        target.add_face(pts, material=material)


def _make_sample_model(path: pathlib.Path, *, use_vff: bool = False) -> pathlib.Path:
    b = create_vff() if use_vff else create()
    wood = b.add_material("Wood", (180, 120, 60))
    steel = b.add_material("Steel", (120, 130, 140))
    tag_frame = b.add_layer("Frame")
    tag_panel = b.add_layer("Panel")

    # Closed solid 10 x 20 x 30 in:
    #   area = 2*(200+300+600) = 2200 sq in, volume = 6000 cu in, edge_len = 4*(10+20+30) = 240 in
    with b.add_component_definition("SolidBox") as box:
        _add_box(box, 10.0, 20.0, 30.0, material=wood)

    # Open planar face 20x20 with 4x4 hole -> area = 384 sq in, edge_len = 80+16 = 96 in, 8 open edges
    with b.add_component_definition("WindowPanel") as panel:
        panel.add_face(
            [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)],
            holes=[[(8.0, 8.0, 0.0), (12.0, 8.0, 0.0), (12.0, 12.0, 0.0), (8.0, 12.0, 0.0)]],
            material=steel,
        )

    b.add_instance(box, translation=(0.0, 0.0, 0.0), name="Box1", layer=tag_frame)
    # Scaled 2x along X:
    #   area = 2*(400+600+600) = 3200 sq in, volume = 12000 cu in, edge_len = 4*(20+20+30) = 280 in
    b.add_instance(
        box,
        translation=(50.0, 0.0, 0.0),
        matrix3x3=(2.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
        name="Box2Scaled",
        layer=tag_frame,
    )
    b.add_instance(panel, translation=(0.0, 50.0, 0.0), name="Panel1", layer=tag_panel)

    path.write_bytes(b.to_bytes())
    return path


@pytest.mark.parametrize("use_vff", [False, True])
def test_writer_model_quantities_and_cross_grouping_invariance(
    tmp_path: pathlib.Path, use_vff: bool
) -> None:
    src = _make_sample_model(tmp_path / ("vff.skp" if use_vff else "classic.skp"), use_vff=use_vff)

    rep_comp = quantities(src, by="component")
    rep_tag = quantities(src, by="tag")
    rep_mat = quantities(src, by="material")

    # Verified against SketchUpAPI.dll SUFaceGetAreaWithTransform / SUComponentInstanceComputeVolume:
    for rep in (rep_comp, rep_tag, rep_mat):
        assert rep.total_instance_count == 3
        assert rep.total_solid_instance_count == 2
        assert rep.total_skipped_non_solid_count == 1
        assert rep.total_face_count == 13
        assert rep.total_face_area_sq_in == pytest.approx(5784.0, rel=1e-9)
        assert rep.total_face_area_sq_m == pytest.approx(5784.0 * SQ_IN_TO_SQ_M, rel=1e-9)
        assert rep.total_edge_count == 32
        assert rep.total_edge_length_in == pytest.approx(616.0, rel=1e-9)
        assert rep.total_edge_length_m == pytest.approx(616.0 * INCHES_TO_M, rel=1e-9)
        assert rep.total_solid_volume_cu_in == pytest.approx(18000.0, rel=1e-9)
        assert rep.total_solid_volume_cu_m == pytest.approx(18000.0 * CU_IN_TO_CU_M, rel=1e-9)

        # Non-solid explicitly reported with reason
        assert len(rep.skipped_non_solids) == 1
        sk = rep.skipped_non_solids[0]
        assert sk.definition_name == "WindowPanel"
        assert sk.instance_count == 1
        assert sk.open_edge_count == 8
        assert "open edges (8)" in sk.reasons

    # Component breakdown
    by_comp = {r.group: r for r in rep_comp.rows}
    assert set(by_comp) == {"SolidBox", "WindowPanel"}
    assert by_comp["SolidBox"].instance_count == 2
    assert by_comp["SolidBox"].solid_instance_count == 2
    assert by_comp["SolidBox"].skipped_non_solid_count == 0
    assert by_comp["SolidBox"].face_area_sq_in == pytest.approx(5400.0)
    assert by_comp["SolidBox"].edge_length_in == pytest.approx(520.0)
    assert by_comp["SolidBox"].solid_volume_cu_in == pytest.approx(18000.0)
    assert by_comp["WindowPanel"].instance_count == 1
    assert by_comp["WindowPanel"].solid_instance_count == 0
    assert by_comp["WindowPanel"].skipped_non_solid_count == 1
    assert by_comp["WindowPanel"].face_area_sq_in == pytest.approx(384.0)
    assert by_comp["WindowPanel"].solid_volume_cu_in == pytest.approx(0.0)
    assert any("open edges (8)" in r for r in by_comp["WindowPanel"].skipped_non_solid_reasons)

    # Tag breakdown
    by_tag = {r.group: r for r in rep_tag.rows}
    assert set(by_tag) == {"Frame", "Panel"}
    assert by_tag["Frame"].solid_volume_cu_in == pytest.approx(18000.0)
    assert by_tag["Panel"].face_area_sq_in == pytest.approx(384.0)
    assert by_tag["Panel"].skipped_non_solid_count == 1

    # Material breakdown
    by_mat = {r.group: r for r in rep_mat.rows}
    assert set(by_mat) == {"Wood", "Steel", "(unpainted)"}
    assert by_mat["Wood"].face_area_sq_in == pytest.approx(5400.0)
    assert by_mat["Wood"].solid_volume_cu_in == pytest.approx(18000.0)
    assert by_mat["Steel"].face_area_sq_in == pytest.approx(384.0)


def test_nested_assembly_is_skipped_while_solid_children_count_once(
    tmp_path: pathlib.Path,
) -> None:
    b = create()
    with b.add_component_definition("Leg") as leg:
        _add_box(leg, 2.0, 2.0, 28.0)  # vol = 112 cu in
    with b.add_component_definition("Table") as table:
        table.add_instance(leg, translation=(0.0, 0.0, 0.0))
        table.add_instance(leg, translation=(30.0, 0.0, 0.0))
        table.add_instance(leg, translation=(0.0, 20.0, 0.0))
        table.add_instance(leg, translation=(30.0, 20.0, 0.0))
    b.add_instance(table, translation=(0.0, 0.0, 0.0))
    p = tmp_path / "nested.skp"
    p.write_bytes(b.to_bytes())

    rep = quantities(p, by="component")
    by_comp = {r.group: r for r in rep.rows}
    assert by_comp["Table"].instance_count == 1
    assert by_comp["Table"].solid_instance_count == 0
    assert by_comp["Table"].skipped_non_solid_count == 1
    assert by_comp["Leg"].instance_count == 4
    assert by_comp["Leg"].solid_instance_count == 4
    assert by_comp["Leg"].solid_volume_cu_in == pytest.approx(4 * 112.0)
    assert rep.total_solid_volume_cu_in == pytest.approx(4 * 112.0)

    sk = {s.definition_name: s for s in rep.skipped_non_solids}
    assert "Table" in sk
    assert "contains nested instances (4)" in sk["Table"].reasons


def test_mirrored_solid_keeps_positive_volume_and_area(tmp_path: pathlib.Path) -> None:
    b = create()
    with b.add_component_definition("Cube") as cube:
        _add_box(cube, 10.0, 10.0, 10.0)
    b.add_instance(
        cube,
        matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    )
    p = tmp_path / "mirrored.skp"
    p.write_bytes(b.to_bytes())

    rep = quantities(p, by="component")
    assert rep.total_solid_instance_count == 1
    assert rep.total_solid_volume_cu_in == pytest.approx(1000.0)
    assert rep.total_face_area_sq_in == pytest.approx(600.0)


def test_hidden_instances_excluded_by_default_and_included_when_requested(
    tmp_path: pathlib.Path,
) -> None:
    b = create()
    with b.add_component_definition("Cube") as cube:
        _add_box(cube, 10.0, 10.0, 10.0)
    b.add_instance(cube, translation=(0.0, 0.0, 0.0), hidden=False)
    b.add_instance(cube, translation=(20.0, 0.0, 0.0), hidden=True)
    p = tmp_path / "hidden.skp"
    p.write_bytes(b.to_bytes())

    vis = quantities(p, by="component", include_hidden=False)
    all_rep = quantities(p, by="component", include_hidden=True)
    assert vis.total_instance_count == 1
    assert vis.total_solid_volume_cu_in == pytest.approx(1000.0)
    assert all_rep.total_instance_count == 2
    assert all_rep.total_solid_volume_cu_in == pytest.approx(2000.0)


@pytest.mark.parametrize(
    ("path", "exp_faces", "exp_edges", "exp_insts", "exp_solids", "exp_area", "exp_len", "exp_vol"),
    [
        # Ground truth from SketchUp 2025 C API (SUFaceGetAreaWithTransform,
        # SUEdgeGetLengthWithTransform, SUComponentInstanceComputeVolume):
        (CHAIR_AND_TABLE, 128, 368, 15, 4, 4261.6065, 1908.5369, 1619.5000),
        (FIXTURES / "SU_File.skp", 32, 84, 0, 0, 21306.8456, 1773.0118, 0.0),
        (FIXTURES / "capilla_quiroz_v17.skp", 192, 516, 3, 0, 231159.2616, 11668.4184, 0.0),
        (FIXTURES / "gondola_v20.skp", 39352, 74756, 98, 25, 317279.0050, 114715.6455, 11602.8432),
        (FIXTURES / "Untitled.skp", 1588, 12762, 46, 6, 143804.5871, 35128.0586, 60.9818),
    ],
)
def test_repository_files_match_sketchup_c_api(
    path: pathlib.Path,
    exp_faces: int,
    exp_edges: int,
    exp_insts: int,
    exp_solids: int,
    exp_area: float,
    exp_len: float,
    exp_vol: float,
) -> None:
    rep = quantities(path, by="component")
    assert rep.total_face_count == exp_faces
    assert rep.total_edge_count == exp_edges
    assert rep.total_instance_count == exp_insts
    assert rep.total_solid_instance_count == exp_solids
    assert rep.total_face_area_sq_in == pytest.approx(exp_area, rel=1e-6, abs=1e-3)
    assert rep.total_edge_length_in == pytest.approx(exp_len, rel=1e-6, abs=1e-3)
    assert rep.total_solid_volume_cu_in == pytest.approx(exp_vol, rel=1e-6, abs=1e-3)

    # All three groupings preserve identical totals
    for mode in ("tag", "material"):
        other = quantities(path, by=mode)
        assert other.total_face_count == exp_faces
        assert other.total_edge_count == exp_edges
        assert other.total_instance_count == exp_insts
        assert other.total_solid_instance_count == exp_solids
        assert other.total_face_area_sq_in == pytest.approx(rep.total_face_area_sq_in, rel=1e-9)
        assert other.total_solid_volume_cu_in == pytest.approx(rep.total_solid_volume_cu_in, rel=1e-9)


def test_cli_quantities_csv_json_output_and_errors(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = _make_sample_model(tmp_path / "sample.skp")

    # Default stdout CSV
    rc = openskp.main(["quantities", str(src), "--by", "component"])
    assert rc == 0
    out, err = capsys.readouterr()
    assert err == ""
    rows = list(csv.DictReader(io.StringIO(out)))
    assert tuple(rows[0].keys()) == CSV_COLUMNS
    by_grp = {r["group"]: r for r in rows}
    assert float(by_grp["SolidBox"]["solid_volume_cu_in"]) == pytest.approx(18000.0)
    assert "open edges (8)" in by_grp["WindowPanel"]["skipped_non_solid_reasons"]

    # JSON output to file via --output
    json_path = tmp_path / "qty.json"
    rc_j = cli_main(["quantities", str(src), "--by", "tag", "--json", "--output", str(json_path)])
    assert rc_j == 0
    out_j, err_j = capsys.readouterr()
    assert out_j == "" and err_j == ""
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["by"] == "tag"
    assert payload["totals"]["solid_volume_cu_in"] == pytest.approx(18000.0)
    assert payload["skipped_non_solids"][0]["definition_name"] == "WindowPanel"

    # CSV to file
    csv_path = tmp_path / "qty.csv"
    rc_c = cli_main(["quantities", str(src), "--by", "material", "-o", str(csv_path)])
    assert rc_c == 0
    csv_rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert len(csv_rows) == 3

    # Missing file returns exit code 1
    rc_missing = cli_main(["quantities", str(tmp_path / "missing.skp")])
    assert rc_missing == 1
    _, err_m = capsys.readouterr()
    assert "Error:" in err_m

    # Invalid grouping via Python API raises ValueError
    with pytest.raises(ValueError, match="unsupported grouping"):
        quantities(src, by="invalid")


def test_format_text_escapes_control_chars_while_csv_and_json_keep_raw_names() -> None:
    src = FIXTURES / "attribute_string_whitespace_2017.skp"
    rep = quantities(src, by="component")

    # Text report escapes control chars and keeps leading/trailing spaces visible on one line each.
    text = rep.format_text()
    assert "\r" not in text
    assert "  '  Padded Def  ':" in text
    assert "  \\tTabbed\\nDef\\n:" in text
    assert "  CR\\r\\nLF Def\\r\\n:" in text
    assert "  '   ':" in text

    # JSON and RFC-4180 CSV preserve raw stored names intact.
    raw_groups = {row["group"] for row in rep.to_dict()["rows"]}
    assert {"  Padded Def  ", "\tTabbed\nDef\n", "CR\r\nLF Def\r\n", "   "}.issubset(raw_groups)
    csv_rows = list(csv.DictReader(io.StringIO(rep.to_csv(), newline="")))
    assert {r["group"] for r in csv_rows} == raw_groups


def test_vff_doubling_chain_completes_fast_with_exact_counts() -> None:
    src = FIXTURES / "vff_doubling_chain.skp"
    t0 = time.perf_counter()
    rep_comp = quantities(src, by="component")
    elapsed = time.perf_counter() - t0
    assert elapsed < 5.0

    # 22 levels (Chain_21 down to Chain_0), doubling at each level:
    # Chain_k appears 2**(22 - k) times; total instances = sum_{j=1..22} 2**j = 2**23 - 2.
    expected_leaf = 1 << 22
    expected_total_instances = (1 << 23) - 2
    assert rep_comp.total_instance_count == expected_total_instances
    assert rep_comp.total_solid_instance_count == 0
    assert rep_comp.total_skipped_non_solid_count == expected_total_instances
    assert rep_comp.total_face_count == expected_leaf
    assert rep_comp.total_face_area_sq_in == pytest.approx(expected_leaf * 16.0, rel=1e-12)
    assert rep_comp.total_edge_count == expected_leaf * 4
    assert rep_comp.total_edge_length_in == pytest.approx(expected_leaf * 16.0, rel=1e-12)
    assert rep_comp.total_solid_volume_cu_in == 0.0

    by_comp = {r.group: r for r in rep_comp.rows}
    assert len(by_comp) == 22
    for level in range(22):
        assert by_comp[f"Chain_{level}"].instance_count == (1 << (22 - level))
    assert by_comp["Chain_0"].face_count == expected_leaf
    assert by_comp["Chain_0"].face_area_sq_in == pytest.approx(expected_leaf * 16.0, rel=1e-12)
    assert by_comp["Chain_0"].edge_count == expected_leaf * 4
    assert by_comp["Chain_0"].edge_length_in == pytest.approx(expected_leaf * 16.0, rel=1e-12)

    # All three groupings finish quickly and preserve exact whole-model totals.
    for mode in ("tag", "material"):
        t1 = time.perf_counter()
        other = quantities(src, by=mode)
        assert (time.perf_counter() - t1) < 5.0
        assert other.total_instance_count == expected_total_instances
        assert other.total_face_count == expected_leaf
        assert other.total_face_area_sq_in == pytest.approx(expected_leaf * 16.0, rel=1e-12)
        assert other.total_edge_count == expected_leaf * 4
        assert other.total_edge_length_in == pytest.approx(expected_leaf * 16.0, rel=1e-12)


def test_doubling_chain_with_uniform_scales_rotations_and_mirrors(
    tmp_path: pathlib.Path,
) -> None:
    b = create()
    # Solid box 2 x 3 x 4 in: area = 52, edge_length = 36, volume = 24
    with b.add_component_definition("LeafSolid") as leaf:
        _add_box(leaf, 2.0, 3.0, 4.0)

    c = math.cos(math.radians(30.0))
    s = math.sin(math.radians(30.0))
    rot30 = (c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0)
    mirror_scale_1p5 = (-1.5, 0.0, 0.0, 0.0, 1.5, 0.0, 0.0, 0.0, 1.5)

    levels = 20
    prev = leaf
    for lvl in range(1, levels + 1):
        with b.add_component_definition(f"Lvl_{lvl}") as cur:
            cur.add_instance(prev, translation=(0.0, 0.0, 0.0), matrix3x3=rot30)
            cur.add_instance(prev, translation=(10.0, 0.0, 0.0), matrix3x3=mirror_scale_1p5)
        prev = cur
    b.add_instance(prev, translation=(0.0, 0.0, 0.0))

    p = tmp_path / "scaled_chain.skp"
    p.write_bytes(b.to_bytes())

    t0 = time.perf_counter()
    rep = quantities(p, by="component")
    assert (time.perf_counter() - t0) < 2.0

    # 1 + 2 + 4 + ... + 2**20 = 2**21 - 1 total instances (2**20 solid LeafSolid leaves).
    expected_leaves = 1 << levels
    assert rep.total_instance_count == (1 << (levels + 1)) - 1
    assert rep.total_solid_instance_count == expected_leaves
    assert rep.total_skipped_non_solid_count == (1 << levels) - 1
    assert rep.total_face_count == expected_leaves * 6
    assert rep.total_edge_count == expected_leaves * 12
    assert rep.total_face_area_sq_in == pytest.approx(52.0 * (1.0 + 1.5**2) ** levels, rel=1e-11)
    assert rep.total_edge_length_in == pytest.approx(36.0 * (1.0 + 1.5) ** levels, rel=1e-11)
    assert rep.total_solid_volume_cu_in == pytest.approx(24.0 * (1.0 + 1.5**3) ** levels, rel=1e-11)


def test_non_uniform_scale_with_holes_rotation_and_degenerate_transforms(
    tmp_path: pathlib.Path,
) -> None:
    b = create()
    with b.add_component_definition("UnitBox") as box:
        _add_box(box, 10.0, 10.0, 10.0)
    with b.add_component_definition("HoledPlate") as plate:
        # 20 x 10 in XY with 4 x 2 hole -> local area = 200 - 8 = 192, edges = 60 + 12 = 72
        plate.add_face(
            [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            holes=[[(8.0, 4.0, 0.0), (12.0, 4.0, 0.0), (12.0, 6.0, 0.0), (8.0, 6.0, 0.0)]],
        )

    # Wrap non-uniformly scaled instances inside a rotated & mirrored parent
    with b.add_component_definition("Assembly") as asm:
        # Non-uniform (2, 3, 0.5) on box:
        #   area = 2*(20*30 + 20*5 + 30*5) = 1700, edge_len = 4*(20+30+5) = 220, vol = 3000
        asm.add_instance(box, matrix3x3=(2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.5))
        # Rank-2 flattened (2, 3, 0) on box:
        #   only top/bottom XY faces survive: area = 2*(20*30) = 1200,
        #   edge_len = 4*(20+30+0) = 200, vol = 0
        asm.add_instance(box, matrix3x3=(2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.0))
        # Zero-scale (0, 0, 0) on box: counted as solid instance, 0 area/length/volume
        asm.add_instance(box, matrix3x3=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
        # Non-uniform (2, 3, 1) on holed XY plate:
        #   area = 192 * 6 = 1152, edge_len = 2*(40+30) + 2*(8+6) = 168
        asm.add_instance(plate, matrix3x3=(2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 1.0))

    # Place two copies of Assembly: one rotated 45 deg, one mirrored across X
    c45 = math.cos(math.radians(45.0))
    s45 = math.sin(math.radians(45.0))
    b.add_instance(asm, matrix3x3=(c45, -s45, 0.0, s45, c45, 0.0, 0.0, 0.0, 1.0))
    b.add_instance(
        asm,
        translation=(100.0, 0.0, 0.0),
        matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    )

    p = tmp_path / "non_uniform_and_degenerate.skp"
    p.write_bytes(b.to_bytes())

    rep = quantities(p, by="component")
    by_comp = {r.group: r for r in rep.rows}
    assert by_comp["Assembly"].instance_count == 2
    assert by_comp["UnitBox"].instance_count == 6
    assert by_comp["UnitBox"].solid_instance_count == 6
    assert by_comp["UnitBox"].face_area_sq_in == pytest.approx(2 * (1700.0 + 1200.0), rel=1e-12)
    assert by_comp["UnitBox"].edge_length_in == pytest.approx(2 * (220.0 + 200.0), rel=1e-12)
    assert by_comp["UnitBox"].solid_volume_cu_in == pytest.approx(2 * 3000.0, rel=1e-12)
    assert by_comp["HoledPlate"].instance_count == 2
    assert by_comp["HoledPlate"].face_area_sq_in == pytest.approx(2 * 1152.0, rel=1e-12)
    assert by_comp["HoledPlate"].edge_length_in == pytest.approx(2 * 168.0, rel=1e-12)


def test_cyclic_definition_references_terminate_without_double_counting() -> None:
    # Build a minimal in-memory SkpModel with ROOT -> A, ROOT -> B, and cycle A <-> B.
    def _single_square_def(name: str, side: float) -> Definition:
        verts = {
            1: Vertex(1, 0.0, 0.0, 0.0),
            2: Vertex(2, side, 0.0, 0.0),
            3: Vertex(3, side, side, 0.0),
            4: Vertex(4, 0.0, side, 0.0),
        }
        edges = {
            1: Edge(1, 1, 2),
            2: Edge(2, 2, 3),
            3: Edge(3, 3, 4),
            4: Edge(4, 4, 1),
        }
        faces = {
            1: Face(1, loops=[[(1, 1), (2, 1), (3, 1), (4, 1)]]),
        }
        return Definition(name=name, vertices=verts, edges=edges, faces=faces)

    def_a = _single_square_def("DefA", 2.0)  # area = 4, edge_len = 8
    def_b = _single_square_def("DefB", 3.0)  # area = 9, edge_len = 12
    def_a.instances.append(Instance(id=10, ref_idx=2))
    def_b.instances.append(Instance(id=11, ref_idx=1))

    root = Definition(name="ROOT")
    root.instances.append(Instance(id=1, ref_idx=1))
    root.instances.append(Instance(id=2, ref_idx=2))

    model = SkpModel(version="{21.0.0}", root=root, definitions={1: def_a, 2: def_b})
    rep = quantities(model, by="component")
    by_comp = {r.group: r for r in rep.rows}
    # Simple paths: ROOT->A->B (A once, B once) and ROOT->B->A (B once, A once)
    assert by_comp["DefA"].instance_count == 2
    assert by_comp["DefB"].instance_count == 2
    assert by_comp["DefA"].face_area_sq_in == pytest.approx(8.0)
    assert by_comp["DefB"].face_area_sq_in == pytest.approx(18.0)
    assert rep.total_face_area_sq_in == pytest.approx(26.0)
    assert rep.total_edge_length_in == pytest.approx(40.0)
