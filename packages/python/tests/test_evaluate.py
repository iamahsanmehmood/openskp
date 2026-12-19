"""Tests for generated-model evaluation kit (``openskp.evaluate_model`` and ``openskp evaluate``, #731)."""

from __future__ import annotations

import importlib.util
import json
import math
import pathlib
import random
import sys
import time
from typing import Any

import pytest

import openskp
from openskp import SkpModel, create, evaluate_model

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
SYNTH_SCRIPT = REPO_ROOT / "examples" / "python" / "synthetic_dataset.py"


def _load_synthetic_generator():
    spec = importlib.util.spec_from_file_location("synthetic_dataset", SYNTH_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _add_box(target, x0: float, y0: float, z0: float, dx: float, dy: float, dz: float) -> None:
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
        target.add_face(pts)


def test_evaluate_synthetic_dataset_categories_and_self_reference(tmp_path: pathlib.Path) -> None:
    sd = _load_synthetic_generator()
    out_dir = tmp_path / "synth"
    records = sd.generate_dataset(out_dir, count=16, seed=42, fmt="mixed")
    assert len(records) == 16

    for rec in records:
        skp_path = out_dir / rec.path
        rep = evaluate_model(skp_path, reference=skp_path, num_points=256, seed=7, units="in")
        assert rep.opens is True
        assert rep.error is None
        assert rep.metrics is not None
        assert rep.reference_metrics is not None
        assert rep.comparison is not None

        # Solid counts and analytical volume match synthetic_dataset ground truth
        assert rep.metrics.solid_instance_count == rec.expected_solid_instances
        assert rep.metrics.non_solid_instance_count == rec.expected_non_solid_instances
        assert rep.metrics.solid_volume == pytest.approx(
            rec.expected_solid_volume_cu_in, rel=1e-9
        )

        # Component reuse matches each category's structure
        reuse = rep.metrics.component_reuse
        assert reuse.loose_root_face_count == 0
        if rec.category in ("stairs", "frame"):
            # Stairs reuse Step & Stringer; frames reuse Column, Beams, optional Diagonal Brace
            assert reuse.has_component_reuse is True
            assert reuse.reused_definition_count >= 2
            assert reuse.reused_instance_share > 0.5
            assert reuse.dedup_savings_ratio > 0.0
        elif rec.category in ("box", "room"):
            # Boxes and rooms place each component definition once
            assert reuse.has_component_reuse is False
            assert reuse.reused_definition_count == 0
            assert reuse.dedup_savings_ratio == 0.0

        # Self-reference comparison must be exact zero error & IoU == 1, F1 == 1
        cmp = rep.comparison
        assert cmp.bbox_iou == pytest.approx(1.0)
        assert cmp.bbox_center_distance == pytest.approx(0.0)
        assert cmp.bbox_max_corner_error == pytest.approx(0.0)
        assert cmp.area_abs_error == pytest.approx(0.0)
        assert cmp.area_rel_error == pytest.approx(0.0)
        assert cmp.volume_abs_error == pytest.approx(0.0)
        assert cmp.volume_rel_error == pytest.approx(0.0)
        assert cmp.chamfer_l1 == pytest.approx(0.0, abs=1e-9)
        assert cmp.chamfer_l2 == pytest.approx(0.0, abs=1e-12)
        assert cmp.hausdorff == pytest.approx(0.0, abs=1e-9)
        assert cmp.f_score == pytest.approx(1.0)


def test_evaluate_classic_vs_vff_same_synthetic_model_matches_closely(
    tmp_path: pathlib.Path,
) -> None:
    sd = _load_synthetic_generator()
    # Build the exact same stairs and room models in classic and VFF formats
    for builder_fn in (sd.build_stairs_model, sd.build_frame_model, sd.build_room_model):
        b_classic, _ = builder_fn(random.Random(101), fmt="classic")
        b_vff, _ = builder_fn(random.Random(101), fmt="vff")
        p_classic = tmp_path / f"{builder_fn.__name__}_classic.skp"
        p_vff = tmp_path / f"{builder_fn.__name__}_vff.skp"
        p_classic.write_bytes(b_classic.to_bytes())
        p_vff.write_bytes(b_vff.to_bytes())

        rep = evaluate_model(p_vff, reference=p_classic, num_points=1024, seed=42, units="m")
        assert rep.opens is True
        assert rep.comparison is not None
        assert rep.comparison.bbox_iou == pytest.approx(1.0, abs=1e-6)
        assert rep.comparison.area_rel_error == pytest.approx(0.0, abs=1e-9)
        assert rep.comparison.volume_rel_error == pytest.approx(0.0, abs=1e-9)
        assert rep.comparison.f_score is not None and rep.comparison.f_score > 0.99


def test_evaluate_detects_shift_scale_and_different_categories(tmp_path: pathlib.Path) -> None:
    # Reference: 10x10x10 cube at (0,0,0)
    b_ref = create()
    with b_ref.add_component_definition("Cube") as c_ref:
        _add_box(c_ref, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    b_ref.add_instance(c_ref, translation=(0.0, 0.0, 0.0))
    p_ref = tmp_path / "ref.skp"
    p_ref.write_bytes(b_ref.to_bytes())

    # Candidate A: shifted by +5 in along X -> half overlap:
    # intersection volume = 5*10*10 = 500, union = 1000 + 1000 - 500 = 1500 -> IoU = 1/3
    b_shift = create()
    with b_shift.add_component_definition("Cube") as c_shift:
        _add_box(c_shift, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    b_shift.add_instance(c_shift, translation=(5.0, 0.0, 0.0))
    p_shift = tmp_path / "shift.skp"
    p_shift.write_bytes(b_shift.to_bytes())

    rep_shift = evaluate_model(
        p_shift, reference=p_ref, num_points=1024, seed=0, units="in", f_score_threshold=1.0
    )
    assert rep_shift.opens is True
    assert rep_shift.comparison is not None
    cmp = rep_shift.comparison
    assert cmp.distance_method == "surface"
    assert cmp.distance_noise_floor == 0.0
    assert cmp.bbox_iou == pytest.approx(1.0 / 3.0, abs=1e-6)
    assert cmp.bbox_center_distance == pytest.approx(5.0, abs=1e-6)
    assert cmp.bbox_max_corner_error == pytest.approx(5.0, abs=1e-6)
    assert cmp.area_abs_error == pytest.approx(0.0, abs=1e-6)
    assert cmp.volume_abs_error == pytest.approx(0.0, abs=1e-6)
    assert cmp.chamfer_l1 is not None and cmp.chamfer_l1 > 0.5
    assert cmp.hausdorff is not None and cmp.hausdorff == pytest.approx(5.0, abs=0.4)
    assert cmp.f_score is not None and 0.0 < cmp.f_score < 0.9

    # Candidate B: 20x10x10 stretched cube (double volume, larger area, larger bbox)
    b_big = create()
    with b_big.add_component_definition("BigCube") as c_big:
        _add_box(c_big, 0.0, 0.0, 0.0, 20.0, 10.0, 10.0)
    b_big.add_instance(c_big)
    p_big = tmp_path / "big.skp"
    p_big.write_bytes(b_big.to_bytes())

    rep_big = evaluate_model(
        p_big, reference=p_ref, num_points=1024, seed=0, units="in", f_score_threshold=1.0
    )
    assert rep_big.comparison is not None
    assert rep_big.comparison.distance_method == "surface"
    assert rep_big.comparison.bbox_iou == pytest.approx(0.5, abs=1e-6)
    assert rep_big.comparison.volume_abs_error == pytest.approx(1000.0)
    assert rep_big.comparison.volume_rel_error == pytest.approx(1.0)
    assert rep_big.comparison.area_abs_error == pytest.approx(400.0)
    assert rep_big.comparison.bbox_size_delta == pytest.approx((10.0, 0.0, 0.0))
    assert rep_big.comparison.chamfer_l1 is not None and rep_big.comparison.chamfer_l1 > 1.0
    assert rep_big.comparison.hausdorff is not None and rep_big.comparison.hausdorff > 9.0
    assert rep_big.comparison.f_score is not None and rep_big.comparison.f_score < 0.9

    # Candidate C: loose root geometry (no components at all) vs component reuse
    b_loose = create()
    _add_box(b_loose, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    p_loose = tmp_path / "loose.skp"
    p_loose.write_bytes(b_loose.to_bytes())
    rep_loose = evaluate_model(p_loose, units="in")
    assert rep_loose.opens is True
    assert rep_loose.metrics is not None
    assert rep_loose.metrics.solid_volume == pytest.approx(0.0)
    assert rep_loose.metrics.component_reuse.has_component_reuse is False
    assert rep_loose.metrics.component_reuse.total_instances == 0
    assert rep_loose.metrics.component_reuse.loose_root_face_count == 6


def test_evaluate_reordered_cube_and_split_components_score_perfect(
    tmp_path: pathlib.Path,
) -> None:
    s = 1.0 / 0.0254  # exact 1.0 m in SketchUp inches
    cube_faces = [
        [(0.0, 0.0, 0.0), (0.0, s, 0.0), (s, s, 0.0), (s, 0.0, 0.0)],
        [(0.0, 0.0, s), (s, 0.0, s), (s, s, s), (0.0, s, s)],
        [(0.0, 0.0, 0.0), (s, 0.0, 0.0), (s, 0.0, s), (0.0, 0.0, s)],
        [(0.0, s, 0.0), (0.0, s, s), (s, s, s), (s, s, 0.0)],
        [(0.0, 0.0, 0.0), (0.0, 0.0, s), (0.0, s, s), (0.0, s, 0.0)],
        [(s, 0.0, 0.0), (s, s, 0.0), (s, s, s), (s, 0.0, s)],
    ]

    # Reference 1 m cube in forward face order
    b_ref = create()
    with b_ref.add_component_definition("CubeA") as d_ref:
        for pts in cube_faces:
            d_ref.add_face(pts)
    b_ref.add_instance(d_ref)
    p_ref = tmp_path / "cube_ref.skp"
    p_ref.write_bytes(b_ref.to_bytes())

    # Candidate 1: exact same 1 m cube with faces written in reversed/permuted order
    b_reord = create()
    with b_reord.add_component_definition("CubeB") as d_reord:
        for idx in (5, 2, 0, 4, 1, 3):
            # Also rotate vertex starting index around each face loop
            pts = cube_faces[idx]
            d_reord.add_face(pts[2:] + pts[:2])
    b_reord.add_instance(d_reord)
    p_reord = tmp_path / "cube_reordered.skp"
    p_reord.write_bytes(b_reord.to_bytes())

    for n_pts in (256, 2048):
        rep = evaluate_model(p_reord, reference=p_ref, num_points=n_pts, seed=0, units="m")
        assert rep.opens is True
        assert rep.comparison is not None
        assert rep.comparison.distance_method == "surface"
        assert rep.comparison.distance_noise_floor == 0.0
        assert rep.comparison.f_score == pytest.approx(1.0)
        assert rep.comparison.chamfer_l1 is not None and rep.comparison.chamfer_l1 < 1e-6
        assert rep.comparison.chamfer_l2 is not None and rep.comparison.chamfer_l2 < 1e-12
        assert rep.comparison.hausdorff is not None and rep.comparison.hausdorff < 1e-6

    # Candidate 2: exact same 1 m cube surface split across two separate components (3 faces each)
    b_split = create()
    with b_split.add_component_definition("ShellA") as d_a:
        for pts in cube_faces[:3]:
            d_a.add_face(pts)
    with b_split.add_component_definition("ShellB") as d_b:
        for pts in cube_faces[3:]:
            d_b.add_face(pts)
    b_split.add_instance(d_a)
    b_split.add_instance(d_b)
    p_split = tmp_path / "cube_split.skp"
    p_split.write_bytes(b_split.to_bytes())

    rep_split = evaluate_model(p_split, reference=p_ref, num_points=256, seed=0, units="m")
    assert rep_split.comparison is not None
    assert rep_split.comparison.distance_method == "surface"
    assert rep_split.comparison.f_score == pytest.approx(1.0)
    assert rep_split.comparison.chamfer_l1 is not None and rep_split.comparison.chamfer_l1 < 1e-6
    assert rep_split.comparison.hausdorff is not None and rep_split.comparison.hausdorff < 1e-6

    # Candidate 3: two separated cubes built as ONE merged component vs TWO reused instances
    b_merged = create()
    with b_merged.add_component_definition("TwoCubes") as d_m:
        _add_box(d_m, 0.0, 0.0, 0.0, s, s, s)
        _add_box(d_m, 3.0 * s, 0.0, 0.0, s, s, s)
    b_merged.add_instance(d_m)
    p_merged = tmp_path / "two_merged.skp"
    p_merged.write_bytes(b_merged.to_bytes())

    b_reused = create()
    with b_reused.add_component_definition("UnitCube") as d_u:
        _add_box(d_u, 0.0, 0.0, 0.0, s, s, s)
    b_reused.add_instance(d_u, translation=(0.0, 0.0, 0.0))
    b_reused.add_instance(d_u, translation=(3.0 * s, 0.0, 0.0))
    p_reused = tmp_path / "two_reused.skp"
    p_reused.write_bytes(b_reused.to_bytes())

    rep_reused = evaluate_model(p_reused, reference=p_merged, num_points=512, seed=0, units="m")
    assert rep_reused.metrics is not None and rep_reused.reference_metrics is not None
    assert rep_reused.metrics.component_reuse.has_component_reuse is True
    assert rep_reused.reference_metrics.component_reuse.has_component_reuse is False
    assert rep_reused.comparison is not None
    assert rep_reused.comparison.f_score == pytest.approx(1.0)
    assert rep_reused.comparison.chamfer_l1 is not None and rep_reused.comparison.chamfer_l1 < 1e-6
    assert rep_reused.comparison.hausdorff is not None and rep_reused.comparison.hausdorff < 1e-6


def test_evaluate_reports_unread_root_entities_on_partial_classic_file(
    tmp_path: pathlib.Path,
) -> None:
    # Build a classic file whose root entity list stops early at a corrupted
    # second CText string marker, leaving unread root entities behind.
    b_partial = create()
    _add_box(b_partial, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    b_partial.add_text("AlphaNote", (0.0, 0.0, 0.0))
    b_partial.add_text("BrokenNote", (5.0, 0.0, 0.0))
    _add_box(b_partial, 20.0, 0.0, 0.0, 30.0, 10.0, 10.0)
    raw = bytearray(b_partial.to_bytes())
    marker = b"\x01\xff\xfe\xff\x0aB\x00r\x00o\x00"
    at = raw.find(marker)
    assert at >= 0
    raw[at : at + 4] = b"\x00\x00\x00\x00"
    partial_path = tmp_path / "partial.skp"
    partial_path.write_bytes(raw)
    expected_unread = openskp.SkpFile.open(partial_path).parse().unread_root_entities
    assert expected_unread > 0

    b_clean = create()
    with b_clean.add_component_definition("Box") as d_box:
        _add_box(d_box, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    b_clean.add_instance(d_box)
    clean_path = tmp_path / "clean.skp"
    clean_path.write_bytes(b_clean.to_bytes())

    # Candidate is partially read
    rep_cand = evaluate_model(partial_path, reference=clean_path, num_points=64, units="m")
    assert rep_cand.opens is True
    assert rep_cand.metrics is not None and rep_cand.reference_metrics is not None
    assert rep_cand.metrics.unread_root_entities == expected_unread
    assert rep_cand.reference_metrics.unread_root_entities == 0
    txt_cand = rep_cand.format_text()
    assert f"PARTIAL READ: {expected_unread} unread root entities" in txt_cand
    assert f"candidate={expected_unread}" in txt_cand
    payload_cand = rep_cand.to_dict()
    assert payload_cand["metrics"]["unread_root_entities"] == expected_unread
    assert payload_cand["reference_metrics"]["unread_root_entities"] == 0
    json.dumps(payload_cand, allow_nan=False)

    # Reference is partially read
    rep_ref = evaluate_model(clean_path, reference=partial_path, num_points=64, units="m")
    assert rep_ref.opens is True
    assert rep_ref.metrics is not None and rep_ref.reference_metrics is not None
    assert rep_ref.metrics.unread_root_entities == 0
    assert rep_ref.reference_metrics.unread_root_entities == expected_unread
    txt_ref = rep_ref.format_text()
    assert f"reference={expected_unread}" in txt_ref
    assert "PARTIAL READ" in txt_ref
    payload_ref = rep_ref.to_dict()
    assert payload_ref["metrics"]["unread_root_entities"] == 0
    assert payload_ref["reference_metrics"]["unread_root_entities"] == expected_unread


def test_surface_bvh_matches_brute_force_on_real_fixture() -> None:
    from openskp.evaluate import (
        _TriangleSurfaceIndex,
        _extract_world_triangles,
        _points_to_triangles_d2,
    )
    from openskp.point_cloud import _sample_point_cloud_impl

    sample = REPO_ROOT / "examples" / "web-viewer" / "samples" / "chair_and_table.skp"
    model = openskp.SkpFile.open(sample).parse()
    n_tris, tris = _extract_world_triangles(model, include_hidden=False, scale=0.0254)
    assert n_tris > 128 and tris is not None
    v0, v1, v2 = tris
    index = _TriangleSurfaceIndex(v0, v1, v2)
    assert index._num_leaves > 1

    # Query both on-surface points and shifted off-surface points
    cloud = _sample_point_cloud_impl(model, num_points=128, seed=11, units="m", points_dtype=float)
    query_pts = cloud.points.copy()
    query_pts[64:] += 0.15  # shifted off the surface

    bvh_d = index.min_distances(query_pts)
    ab = v1 - v0
    ac = v2 - v0
    aa = (ab * ab).sum(axis=1)
    ab_ac = (ab * ac).sum(axis=1)
    cc = (ac * ac).sum(axis=1)
    brute_d = _points_to_triangles_d2(query_pts, v0, ab, ac, aa, ab_ac, cc) ** 0.5

    assert float(max(abs(bvh_d - brute_d))) < 1e-14
    assert float(max(bvh_d[:64])) < 1e-12


def test_evaluate_broken_and_empty_candidates_and_validation(tmp_path: pathlib.Path) -> None:
    sd = _load_synthetic_generator()
    b_ref, _ = sd.build_box_model(random.Random(9), fmt="vff")
    p_ref = tmp_path / "ref.skp"
    p_ref.write_bytes(b_ref.to_bytes())

    # Corrupt candidate returns opens=False instead of raising, while still reporting reference_metrics
    corrupt = tmp_path / "corrupt.skp"
    corrupt.write_bytes(b"not a valid sketchup file")
    rep_bad = evaluate_model(corrupt, reference=p_ref)
    assert rep_bad.opens is False
    assert rep_bad.error is not None and len(rep_bad.error) > 0
    assert rep_bad.metrics is None
    assert rep_bad.comparison is None
    assert rep_bad.reference_metrics is not None
    assert "Opens:     no" in rep_bad.format_text()
    # Strict JSON-serializable payload
    json.dumps(rep_bad.to_dict(), allow_nan=False)

    # Missing candidate also returns opens=False
    rep_missing = evaluate_model(tmp_path / "does_not_exist.skp")
    assert rep_missing.opens is False
    assert rep_missing.error is not None

    # Broken reference MUST raise (caller error)
    with pytest.raises(FileNotFoundError):
        evaluate_model(p_ref, reference=tmp_path / "missing_ref.skp")

    # Empty in-memory model opens cleanly with zero geometry
    empty = SkpModel()
    rep_empty = evaluate_model(empty, reference=empty, num_points=64)
    assert rep_empty.opens is True
    assert rep_empty.metrics is not None
    assert rep_empty.metrics.face_count == 0
    assert rep_empty.metrics.bounds_min is None
    assert rep_empty.comparison is not None
    assert rep_empty.comparison.f_score == 1.0
    json.dumps(rep_empty.to_dict(), allow_nan=False)

    # num_points=0 skips point-cloud sampling cleanly
    rep_no_cloud = evaluate_model(p_ref, reference=p_ref, num_points=0)
    assert rep_no_cloud.opens is True
    assert rep_no_cloud.comparison is not None
    assert rep_no_cloud.comparison.chamfer_l1 is None
    assert "skipped — num_points=0" in rep_no_cloud.format_text()

    # Parameter validation
    with pytest.raises(ValueError, match="unsupported units"):
        evaluate_model(empty, units="cm")
    with pytest.raises(ValueError, match="non-negative"):
        evaluate_model(empty, num_points=-1)
    with pytest.raises(ValueError, match="f_score_threshold"):
        evaluate_model(empty, f_score_threshold=-0.1)
    with pytest.raises(ValueError, match="f_score_threshold"):
        evaluate_model(empty, f_score_threshold=float("nan"))
    with pytest.raises(ValueError, match="f_score_threshold"):
        evaluate_model(empty, f_score_threshold=float("inf"))


def test_evaluate_vff_doubling_chain_completes_fast() -> None:
    src = FIXTURES / "vff_doubling_chain.skp"
    t0 = time.perf_counter()
    rep = evaluate_model(src, reference=src, num_points=512, seed=42, units="m")
    elapsed = time.perf_counter() - t0
    assert elapsed < 5.0
    assert rep.opens is True
    assert rep.metrics is not None
    assert rep.metrics.face_count == 4_194_304
    assert rep.metrics.component_reuse.total_instances == 8_388_606
    assert rep.metrics.component_reuse.has_component_reuse is True
    assert rep.metrics.component_reuse.reused_definition_count == 22
    assert rep.metrics.bounds_min is not None and rep.metrics.bounds_max is not None
    assert rep.comparison is not None
    assert rep.comparison.bbox_iou == pytest.approx(1.0)
    # Exceeds the 200,000-triangle surface threshold -> dense target fallback with reported noise floor
    assert rep.comparison.distance_method == "dense_point_cloud"
    assert (
        rep.comparison.distance_noise_floor is not None
        and rep.comparison.distance_noise_floor > 0.0
    )
    assert rep.comparison.chamfer_l1 is not None
    assert rep.comparison.chamfer_l1 <= 3.0 * rep.comparison.distance_noise_floor
    txt = rep.format_text()
    assert "method=dense_point_cloud" in txt
    assert "noise_floor~" in txt


def test_cli_evaluate_text_and_json(tmp_path: pathlib.Path, capsys) -> None:
    sd = _load_synthetic_generator()
    b_stairs, _ = sd.build_stairs_model(random.Random(55), fmt="vff")
    p_stairs = tmp_path / "stairs.skp"
    p_stairs.write_bytes(b_stairs.to_bytes())

    # JSON output with reference
    rc = openskp.main(
        ["evaluate", str(p_stairs), "--reference", str(p_stairs), "--points", "128", "--json"]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["opens"] is True
    assert payload["metrics"]["component_reuse"]["has_component_reuse"] is True
    assert math.isclose(payload["comparison"]["bbox_iou"], 1.0)
    assert math.isclose(payload["comparison"]["chamfer_l1"], 0.0, abs_tol=1e-9)

    # Human-readable text output on a corrupt candidate still returns 0 with Opens: no
    bad = tmp_path / "broken.skp"
    bad.write_bytes(b"corrupt")
    rc_bad = openskp.main(["evaluate", str(bad)])
    assert rc_bad == 0
    out_txt = capsys.readouterr().out
    assert "Opens:     no" in out_txt

    # Missing reference file returns exit code 1
    rc_err = openskp.main(["evaluate", str(p_stairs), "--reference", str(tmp_path / "nope.skp")])
    assert rc_err == 1
    assert "Error:" in capsys.readouterr().err


def _make_in_memory_box_def(
    did: int,
    name: str,
    *,
    hidden_face: bool = False,
    edges_visible: bool = False,
):
    from openskp.model import Definition, Edge, Face, Vertex

    d = Definition(id=did, name=name)
    coords = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
        (0.0, 0.0, 10.0),
        (10.0, 0.0, 10.0),
        (10.0, 10.0, 10.0),
        (0.0, 10.0, 10.0),
    ]
    for i, (x, y, z) in enumerate(coords, 1):
        d.vertices[i] = Vertex(i, x, y, z)
    if hidden_face:
        for i, (u, v) in enumerate([(1, 2), (2, 3), (3, 4), (4, 1)], 1):
            d.edges[i] = Edge(i, u, v, hidden=not edges_visible)
        d.faces[1] = Face(1, loops=[[(1, 1), (2, 1), (3, 1), (4, 1)]], hidden=True)
    else:
        quads = [
            (1, 4, 3, 2),
            (5, 6, 7, 8),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 4, 8, 7),
            (4, 1, 5, 8),
        ]
        emap: dict[tuple[int, int], int] = {}
        eid = 1
        for fid, q in enumerate(quads, 1):
            loop = []
            for k in range(4):
                u, v = q[k], q[(k + 1) % 4]
                if (u, v) in emap:
                    loop.append((emap[(u, v)], 1))
                elif (v, u) in emap:
                    loop.append((emap[(v, u)], -1))
                else:
                    emap[(u, v)] = eid
                    d.edges[eid] = Edge(eid, u, v)
                    loop.append((eid, 1))
                    eid += 1
            d.faces[fid] = Face(fid, loops=[loop])
    return d


def _build_doubling_chain_model(
    levels: int,
    *,
    hidden_leaf: bool = True,
    edges_visible: bool = False,
    back_cycle: bool = False,
    diamond: bool = False,
    with_cube: bool = True,
) -> SkpModel:
    from openskp.model import Definition, Instance

    m = SkpModel(version="{25.0.0}")
    ident = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    shift = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 10.0, 0.0, 0.0, 1.0]
    if with_cube:
        m.definitions[1000] = _make_in_memory_box_def(1000, "VisibleCube", hidden_face=False)

    leaf = _make_in_memory_box_def(
        1, "Leaf", hidden_face=hidden_leaf, edges_visible=edges_visible
    )
    m.definitions[1] = leaf
    nid = 100
    for lvl in range(2, levels + 1):
        d = Definition(id=lvl, name=f"Lvl_{lvl}")
        if diamond:
            a = Definition(id=nid, name=f"A_{lvl}")
            nid += 1
            b = Definition(id=nid, name=f"B_{lvl}")
            nid += 1
            a.instances.append(Instance(name="x", ref_idx=lvl - 1, matrix=ident))
            b.instances.append(Instance(name="y", ref_idx=lvl - 1, matrix=shift))
            m.definitions[a.id] = a
            m.definitions[b.id] = b
            d.instances.append(Instance(name="a", ref_idx=a.id, matrix=ident))
            d.instances.append(Instance(name="b", ref_idx=b.id, matrix=shift))
        else:
            d.instances.append(Instance(name="a", ref_idx=lvl - 1, matrix=ident))
            d.instances.append(Instance(name="b", ref_idx=lvl - 1, matrix=shift))
        m.definitions[lvl] = d
    if back_cycle:
        leaf.instances.append(Instance(name="back", ref_idx=levels, matrix=ident))
    m.root.instances.append(Instance(name="chain", ref_idx=levels, matrix=ident))
    if with_cube:
        m.root.instances.append(Instance(name="cube", ref_idx=1000, matrix=ident))
    return m


def test_evaluate_skips_30_level_empty_and_hidden_doubling_subtrees() -> None:
    # 30-level doubling chain of hidden-face components (2^30 - 1 empty placements) + 1 visible cube
    m_hidden = _build_doubling_chain_model(30, hidden_leaf=True, edges_visible=False)
    t0 = time.perf_counter()
    rep = evaluate_model(m_hidden, reference=m_hidden, num_points=256, seed=0, units="in")
    elapsed = time.perf_counter() - t0
    assert elapsed < 2.0
    assert rep.opens is True
    assert rep.metrics is not None
    assert rep.metrics.face_count == 6
    assert rep.metrics.bounds_min == pytest.approx((0.0, 0.0, 0.0))
    assert rep.metrics.bounds_max == pytest.approx((10.0, 10.0, 10.0))
    assert rep.comparison is not None
    assert rep.comparison.distance_method == "surface"
    assert rep.comparison.f_score == pytest.approx(1.0)
    assert rep.comparison.chamfer_l1 is not None and rep.comparison.chamfer_l1 < 1e-6
    assert rep.comparison.hausdorff is not None and rep.comparison.hausdorff < 1e-6

    # 30-level doubling chain with visible loose edges (0 faces/triangles) + 1 visible cube
    m_edges = _build_doubling_chain_model(30, hidden_leaf=True, edges_visible=True)
    t1 = time.perf_counter()
    rep_edges = evaluate_model(m_edges, reference=m_edges, num_points=256, seed=0, units="in")
    assert (time.perf_counter() - t1) < 2.0
    assert rep_edges.comparison is not None
    assert rep_edges.comparison.distance_method == "surface"
    assert rep_edges.comparison.f_score == pytest.approx(1.0)


def test_evaluate_30_level_cyclic_doubling_and_diamond_chains_stay_fast() -> None:
    # Cycle looping back to top of a 30-level empty doubling chain + visible cube
    m_cyc_empty = _build_doubling_chain_model(30, hidden_leaf=True, back_cycle=True)
    t0 = time.perf_counter()
    rep_e = evaluate_model(m_cyc_empty, reference=m_cyc_empty, num_points=256, seed=0, units="m")
    assert (time.perf_counter() - t0) < 2.0
    assert rep_e.comparison is not None
    assert rep_e.comparison.distance_method == "surface"
    assert rep_e.comparison.f_score == pytest.approx(1.0)

    # Diamond 30-level doubling DAG with cycle back to top (empty leaf + visible cube)
    m_dia_empty = _build_doubling_chain_model(
        30, hidden_leaf=True, diamond=True, back_cycle=True
    )
    t1 = time.perf_counter()
    rep_de = evaluate_model(m_dia_empty, reference=m_dia_empty, num_points=256, seed=0, units="m")
    assert (time.perf_counter() - t1) < 2.0
    assert rep_de.comparison is not None
    assert rep_de.comparison.distance_method == "surface"
    assert rep_de.comparison.f_score == pytest.approx(1.0)

    # Diamond 30-level doubling DAG with visible leaf and cycle back to top:
    # verify O(|D|+|I|) bounds, reuse, quantities, and triangle-count preflight stay sub-second
    from openskp.evaluate import _extract_world_triangles

    m_dia_vis = _build_doubling_chain_model(
        30, hidden_leaf=False, diamond=True, back_cycle=True, with_cube=False
    )
    t2 = time.perf_counter()
    rep_dv = evaluate_model(m_dia_vis, reference=m_dia_vis, num_points=0, seed=0, units="m")
    n_tris, tris = _extract_world_triangles(m_dia_vis, include_hidden=False, scale=0.0254)
    assert (time.perf_counter() - t2) < 2.0
    assert rep_dv.opens is True
    assert tris is None and n_tris > 200_000

    # 30-level diamond chain above an internal 2-node bottom cycle (Lvl_2 <-> Leaf):
    # exercises cyclic-cache reuse when external blocked set is empty but any_blocked is True
    m_dia_bot = _build_doubling_chain_model(
        30, hidden_leaf=False, diamond=True, back_cycle=False, with_cube=False
    )
    from openskp.model import Instance

    ident = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    m_dia_bot.definitions[1].instances.append(Instance(name="bot_loop", ref_idx=2, matrix=ident))
    t3 = time.perf_counter()
    rep_db = evaluate_model(m_dia_bot, reference=m_dia_bot, num_points=0, seed=0, units="m")
    n_tris_db, tris_db = _extract_world_triangles(m_dia_bot, include_hidden=False, scale=0.0254)
    assert (time.perf_counter() - t3) < 2.0
    assert rep_db.opens is True
    assert tris_db is None and n_tris_db > 200_000


def _make_unit_quad_def(def_id: int, name: str, *, hidden: bool = False) -> Any:
    from openskp.model import Definition, Edge, Face, Vertex

    d = Definition(id=def_id, name=name)
    coords = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
    for i, (x, y, z) in enumerate(coords, 1):
        d.vertices[i] = Vertex(i, x, y, z)
    for i, (u, v) in enumerate([(1, 2), (2, 3), (3, 4), (4, 1)], 1):
        d.edges[i] = Edge(i, u, v, hidden=hidden)
    d.faces[1] = Face(1, loops=[[(1, 1), (2, 1), (3, 1), (4, 1)]], hidden=hidden)
    return d


def _trans_mat(tx: float, ty: float = 0.0, tz: float = 0.0, s: float = 1.0) -> list[float]:
    return [s, 0.0, 0.0, 0.0, s, 0.0, 0.0, 0.0, s, tx, ty, tz, 1.0]


def _plain_walk_reference(model: SkpModel, *, include_hidden: bool = False) -> dict[str, Any]:
    """Uncached ancestor-guarded DFS oracle for looped component graphs."""
    import numpy as np

    from openskp.evaluate import _aabb_corners, _local_active_vertices
    from openskp.face_graph import _IDENTITY_4X4, _normalize_matrix_4x4
    from openskp.point_cloud import _triangulate_definition_local

    # 1. Placement counts per definition
    def_counts: dict[int, int] = {}

    def _walk_counts(defn: Any, ancestors: set[int]) -> None:
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions or ref in ancestors:
                continue
            def_counts[ref] = def_counts.get(ref, 0) + 1
            ancestors.add(ref)
            _walk_counts(model.definitions[ref], ancestors)
            ancestors.discard(ref)

    _walk_counts(model.root, set())

    # 2. Exact world bounds & uncached 8-corner AABB bounds
    exact_min: Any = None
    exact_max: Any = None

    def _walk_exact_bounds(defn: Any, world_m: Any, ancestors: set[int]) -> None:
        nonlocal exact_min, exact_max
        verts = _local_active_vertices(defn, include_hidden=include_hidden)
        if verts.shape[0] > 0:
            w = verts @ world_m[:3, :3].T + world_m[:3, 3]
            mn = np.min(w, axis=0)
            mx = np.max(w, axis=0)
            if exact_min is None:
                exact_min, exact_max = mn, mx
            else:
                exact_min = np.minimum(exact_min, mn)
                exact_max = np.maximum(exact_max, mx)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions or ref in ancestors:
                continue
            ancestors.add(ref)
            _walk_exact_bounds(
                model.definitions[ref], world_m @ _normalize_matrix_4x4(inst.matrix), ancestors
            )
            ancestors.discard(ref)

    _walk_exact_bounds(model.root, _IDENTITY_4X4, set())

    def _walk_aabb_bounds(defn: Any, ancestors: set[int]) -> tuple[Any, Any]:
        verts = _local_active_vertices(defn, include_hidden=include_hidden)
        bmin = np.min(verts, axis=0) if verts.shape[0] > 0 else None
        bmax = np.max(verts, axis=0) if verts.shape[0] > 0 else None
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions or ref in ancestors:
                continue
            ancestors.add(ref)
            cmin, cmax = _walk_aabb_bounds(model.definitions[ref], ancestors)
            ancestors.discard(ref)
            if cmin is not None and cmax is not None:
                m4 = _normalize_matrix_4x4(inst.matrix)
                corners = _aabb_corners(cmin, cmax) @ m4[:3, :3].T + m4[:3, 3]
                tmn = np.min(corners, axis=0)
                tmx = np.max(corners, axis=0)
                if bmin is None:
                    bmin, bmax = tmn, tmx
                else:
                    bmin = np.minimum(bmin, tmn)
                    bmax = np.maximum(bmax, tmx)
        return bmin, bmax

    aabb_min, aabb_max = _walk_aabb_bounds(model.root, set())

    # 3. Triangle count & world triangles + exact total area & per-placement face offsets
    local_tris: dict[Any, Any] = {}

    def _get_lt(dkey: Any, defn: Any) -> Any:
        if dkey not in local_tris:
            local_tris[dkey] = _triangulate_definition_local(
                defn, model, include_hidden=include_hidden
            )
        return local_tris[dkey]

    tri_chunks: list[tuple[Any, Any, Any, Any]] = []
    face_cursor = 0

    def _walk_tris(dkey: Any, defn: Any, world_m: Any, ancestors: set[int]) -> None:
        nonlocal face_cursor
        lt = _get_lt(dkey, defn)
        if lt.v0.shape[0] > 0:
            rot_t = world_m[:3, :3].T
            trans = world_m[:3, 3]
            w0 = lt.v0 @ rot_t + trans
            w1 = lt.v1 @ rot_t + trans
            w2 = lt.v2 @ rot_t + trans
            fids = face_cursor + lt.tri_face_idx.astype(np.int64)
            tri_chunks.append((w0, w1, w2, fids))
        face_cursor += lt.face_count
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions or ref in ancestors:
                continue
            ancestors.add(ref)
            _walk_tris(
                ref, model.definitions[ref], world_m @ _normalize_matrix_4x4(inst.matrix), ancestors
            )
            ancestors.discard(ref)

    _walk_tris("ROOT", model.root, _IDENTITY_4X4, set())
    if tri_chunks:
        wv0 = np.concatenate([c[0] for c in tri_chunks], axis=0)
        wv1 = np.concatenate([c[1] for c in tri_chunks], axis=0)
        wv2 = np.concatenate([c[2] for c in tri_chunks], axis=0)
        wfids = np.concatenate([c[3] for c in tri_chunks], axis=0)
        tri_areas = 0.5 * np.linalg.norm(np.cross(wv1 - wv0, wv2 - wv0), axis=1)
        total_area = float(np.sum(tri_areas))
        total_tris = int(wv0.shape[0])
    else:
        wv0 = wv1 = wv2 = np.zeros((0, 3), dtype=np.float64)
        wfids = np.zeros((0,), dtype=np.int64)
        tri_areas = np.zeros((0,), dtype=np.float64)
        total_area = 0.0
        total_tris = 0

    return {
        "def_counts": def_counts,
        "total_instances": sum(def_counts.values()),
        "exact_bounds": (
            tuple(float(v) for v in exact_min) if exact_min is not None else None,
            tuple(float(v) for v in exact_max) if exact_max is not None else None,
        ),
        "aabb_bounds": (
            tuple(float(v) for v in aabb_min) if aabb_min is not None else None,
            tuple(float(v) for v in aabb_max) if aabb_max is not None else None,
        ),
        "total_tris": total_tris,
        "total_area": total_area,
        "wv0": wv0,
        "wv1": wv1,
        "wv2": wv2,
        "wfids": wfids,
        "tri_areas": tri_areas,
    }


def _plain_sample_points(
    ref_data: dict[str, Any], *, num_points: int, seed: int
) -> tuple[Any, Any]:
    """Deterministic Osada point sampling over the plain uncached world triangles."""
    import numpy as np

    total_area = ref_data["total_area"]
    if num_points == 0 or total_area <= 0.0:
        return np.zeros((0, 3), dtype=np.float32), np.zeros((0,), dtype=np.int64)
    tri_areas = ref_data["tri_areas"]
    pos = tri_areas > 1e-18
    v0 = ref_data["wv0"][pos]
    v1 = ref_data["wv1"][pos]
    v2 = ref_data["wv2"][pos]
    fids = ref_data["wfids"][pos]
    cdf = np.cumsum(tri_areas[pos])
    rng = np.random.default_rng(int(seed))
    u = rng.random(num_points) * float(cdf[-1])
    r1 = np.sqrt(rng.random(num_points))
    r2 = rng.random(num_points)
    idx = np.clip(np.searchsorted(cdf, u, side="right"), 0, cdf.size - 1)
    w0 = (1.0 - r1)[:, None]
    w1 = (r1 * (1.0 - r2))[:, None]
    w2 = (r1 * r2)[:, None]
    pts = (w0 * v0[idx] + w1 * v1[idx] + w2 * v2[idx]).astype(np.float32)
    return pts, fids[idx]


def test_evaluate_looped_ab_and_parent_of_loop_match_plain_walk() -> None:
    import numpy as np

    from openskp import sample_point_cloud
    from openskp.evaluate import (
        _compute_world_bounds,
        _count_placed_instances_and_reuse,
        _extract_world_triangles,
    )
    from openskp.model import Definition, Instance

    # Minimal 2-node mutual loop: A places B@x=10, B places A@x=100; root places A@0 and B@0.
    # Valid placements are A@0, A->B@10, B@0, B->A@100 -> bounds 0..101, never 0..111 (B->A->B).
    m = SkpModel(version="{25.0.0}")
    def_a = _make_unit_quad_def(1, "A")
    def_b = _make_unit_quad_def(2, "B")
    def_a.instances.append(Instance(name="b_in_a", ref_idx=2, matrix=_trans_mat(10.0)))
    def_b.instances.append(Instance(name="a_in_b", ref_idx=1, matrix=_trans_mat(100.0)))
    m.definitions[1] = def_a
    m.definitions[2] = def_b
    m.root.instances.append(Instance(name="root_a", ref_idx=1, matrix=_trans_mat(0.0)))
    m.root.instances.append(Instance(name="root_b", ref_idx=2, matrix=_trans_mat(0.0)))

    total_inst, reuse = _count_placed_instances_and_reuse(m, include_hidden=False)
    assert total_inst == 4
    assert dict(reuse.top_reused_definitions) == {"A": 2, "B": 2}

    rep = evaluate_model(m, reference=m, num_points=512, seed=0, units="in")
    assert rep.metrics is not None
    assert rep.metrics.bounds_min == pytest.approx((0.0, 0.0, 0.0))
    assert rep.metrics.bounds_max == pytest.approx((101.0, 1.0, 0.0))
    assert rep.metrics.total_surface_area == pytest.approx(4.0)

    # Also exercise _subtree_bounds directly via the large-instance AABB fallback path
    aabb_min, aabb_max = _compute_world_bounds(
        m, include_hidden=False, scale=1.0, total_instances=100_000
    )
    assert aabb_min == pytest.approx((0.0, 0.0, 0.0))
    assert aabb_max == pytest.approx((101.0, 1.0, 0.0))

    n_tris, tris = _extract_world_triangles(m, include_hidden=False, scale=1.0)
    assert n_tris == 8 and tris is not None
    assert float(np.max(tris[0][:, 0])) <= 101.0 + 1e-12
    assert float(np.max(tris[1][:, 0])) <= 101.0 + 1e-12
    assert float(np.max(tris[2][:, 0])) <= 101.0 + 1e-12

    cloud = sample_point_cloud(m, num_points=2048, seed=0, units="in")
    assert cloud.total_surface_area == pytest.approx(4.0)
    xs = cloud.points[:, 0]
    in_valid_bands = (
        ((xs >= -1e-5) & (xs <= 1.0 + 1e-5))
        | ((xs >= 10.0 - 1e-5) & (xs <= 11.0 + 1e-5))
        | ((xs >= 100.0 - 1e-5) & (xs <= 101.0 + 1e-5))
    )
    assert bool(np.all(in_valid_bands))
    assert not bool(np.any(xs > 101.0 + 1e-5))

    # Parent P of looped definition A (P -> A <-> B, B -> P), with root placing A, P, B in order
    # so A is cached first with empty external blocked set and P must inherit A's desc_visited={B}.
    m2 = SkpModel(version="{25.0.0}")
    p_def = Definition(id=3, name="P")
    a2 = _make_unit_quad_def(1, "A")
    b2 = _make_unit_quad_def(2, "B")
    a2.instances.append(Instance(name="ab", ref_idx=2, matrix=_trans_mat(10.0)))
    b2.instances.append(Instance(name="ba", ref_idx=1, matrix=_trans_mat(100.0)))
    b2.instances.append(Instance(name="bp", ref_idx=3, matrix=_trans_mat(1000.0)))
    p_def.instances.append(Instance(name="pa", ref_idx=1, matrix=_trans_mat(10000.0)))
    m2.definitions[1] = a2
    m2.definitions[2] = b2
    m2.definitions[3] = p_def
    m2.root.instances.append(Instance(name="r_a", ref_idx=1, matrix=_trans_mat(0.0)))
    m2.root.instances.append(Instance(name="r_p", ref_idx=3, matrix=_trans_mat(0.0)))
    m2.root.instances.append(Instance(name="r_b", ref_idx=2, matrix=_trans_mat(0.0)))

    oracle = _plain_walk_reference(m2)
    t_inst, _ = _count_placed_instances_and_reuse(m2, include_hidden=False)
    assert t_inst == oracle["total_instances"]
    bmin_e, bmax_e = _compute_world_bounds(m2, include_hidden=False, scale=1.0, total_instances=t_inst)
    assert bmin_e == pytest.approx(oracle["exact_bounds"][0])
    assert bmax_e == pytest.approx(oracle["exact_bounds"][1])
    bmin_a, bmax_a = _compute_world_bounds(
        m2, include_hidden=False, scale=1.0, total_instances=100_000
    )
    assert bmin_a == pytest.approx(oracle["aabb_bounds"][0])
    assert bmax_a == pytest.approx(oracle["aabb_bounds"][1])
    n_t2, _ = _extract_world_triangles(m2, include_hidden=False, scale=1.0)
    assert n_t2 == oracle["total_tris"]
    c2 = sample_point_cloud(m2, num_points=256, seed=7, units="in")
    p2, f2 = _plain_sample_points(oracle, num_points=256, seed=7)
    assert c2.total_surface_area == pytest.approx(oracle["total_area"])
    assert np.allclose(c2.points, p2, atol=1e-4)
    assert np.array_equal(c2.face_indices, f2)


def test_evaluate_random_looped_graphs_match_plain_walk() -> None:
    import numpy as np

    from openskp import sample_point_cloud
    from openskp.evaluate import (
        _compute_world_bounds,
        _count_placed_instances_and_reuse,
        _extract_world_triangles,
    )
    from openskp.model import Definition, Instance

    rng = random.Random(20261215)
    for trial in range(60):
        n_defs = rng.randint(3, 6)
        m = SkpModel(version="{25.0.0}")
        for did in range(1, n_defs + 1):
            has_face = rng.random() < 0.75
            if has_face:
                d = _make_unit_quad_def(did, f"D{did}", hidden=(rng.random() < 0.15))
            else:
                d = Definition(id=did, name=f"D{did}")
            m.definitions[did] = d

        # Add directed edges with guaranteed cycles and occasional parallel/hidden placements
        for did in range(1, n_defs + 1):
            n_out = rng.randint(1, 3)
            for j in range(n_out):
                target = rng.randint(1, n_defs)
                tx = rng.uniform(-50.0, 50.0)
                ty = rng.uniform(-50.0, 50.0)
                tz = rng.uniform(-50.0, 50.0)
                s = rng.choice([0.5, 1.0, 1.5, 2.0])
                m.definitions[did].instances.append(
                    Instance(
                        name=f"e_{did}_{j}",
                        ref_idx=target,
                        matrix=_trans_mat(tx, ty, tz, s=s),
                        hidden=(rng.random() < 0.1),
                    )
                )

        # Ensure at least one 2-cycle so every graph exercises cyclic memoisation
        if not any(inst.ref_idx == 2 for inst in m.definitions[1].instances):
            m.definitions[1].instances.append(
                Instance(name="cyc12", ref_idx=2, matrix=_trans_mat(7.0))
            )
        if not any(inst.ref_idx == 1 for inst in m.definitions[2].instances):
            m.definitions[2].instances.append(
                Instance(name="cyc21", ref_idx=1, matrix=_trans_mat(13.0))
            )

        n_root = rng.randint(2, n_defs + 1)
        for j in range(n_root):
            target = rng.randint(1, n_defs)
            m.root.instances.append(
                Instance(
                    name=f"r_{j}",
                    ref_idx=target,
                    matrix=_trans_mat(
                        rng.uniform(-20.0, 20.0),
                        rng.uniform(-20.0, 20.0),
                        rng.uniform(-20.0, 20.0),
                    ),
                )
            )

        oracle = _plain_walk_reference(m)

        # 1. Placement counts
        total_inst, _ = _count_placed_instances_and_reuse(m, include_hidden=False)
        assert total_inst == oracle["total_instances"], f"trial {trial}: placement count mismatch"

        # 2. Exact bounds & bottom-up AABB bounds (_subtree_bounds)
        bmin_e, bmax_e = _compute_world_bounds(
            m, include_hidden=False, scale=1.0, total_instances=total_inst
        )
        assert bmin_e == pytest.approx(oracle["exact_bounds"][0], abs=1e-6), f"trial {trial}"
        assert bmax_e == pytest.approx(oracle["exact_bounds"][1], abs=1e-6), f"trial {trial}"

        bmin_a, bmax_a = _compute_world_bounds(
            m, include_hidden=False, scale=1.0, total_instances=100_000
        )
        assert bmin_a == pytest.approx(oracle["aabb_bounds"][0], abs=1e-6), f"trial {trial}"
        assert bmax_a == pytest.approx(oracle["aabb_bounds"][1], abs=1e-6), f"trial {trial}"

        # 3. Triangle count
        n_tris, _ = _extract_world_triangles(m, include_hidden=False, scale=1.0)
        assert n_tris == oracle["total_tris"], f"trial {trial}: tri count mismatch"

        # 4. Sampled points & face indices
        cloud = sample_point_cloud(m, num_points=64, seed=trial, units="in")
        ref_pts, ref_fids = _plain_sample_points(oracle, num_points=64, seed=trial)
        assert cloud.total_surface_area == pytest.approx(oracle["total_area"], rel=1e-6, abs=1e-9)
        assert np.allclose(cloud.points, ref_pts, atol=1e-4, rtol=1e-5), f"trial {trial}: points"
        assert np.array_equal(cloud.face_indices, ref_fids), f"trial {trial}: face_indices"
