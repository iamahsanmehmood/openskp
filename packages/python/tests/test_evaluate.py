"""Tests for generated-model evaluation kit (``openskp.evaluate_model`` and ``openskp evaluate``, #731)."""

from __future__ import annotations

import importlib.util
import json
import math
import pathlib
import random
import sys
import time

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
        assert cmp.chamfer_l1 == pytest.approx(0.0)
        assert cmp.chamfer_l2 == pytest.approx(0.0)
        assert cmp.hausdorff == pytest.approx(0.0)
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

    rep_big = evaluate_model(p_big, reference=p_ref, num_points=1024, seed=0, units="in")
    assert rep_big.comparison is not None
    assert rep_big.comparison.bbox_iou == pytest.approx(0.5, abs=1e-6)
    assert rep_big.comparison.volume_abs_error == pytest.approx(1000.0)
    assert rep_big.comparison.volume_rel_error == pytest.approx(1.0)
    assert rep_big.comparison.area_abs_error == pytest.approx(400.0)
    assert rep_big.comparison.bbox_size_delta == pytest.approx((10.0, 0.0, 0.0))

    # Candidate C: loose root geometry (no components at all) vs component reuse
    b_loose = create()
    _add_box(b_loose, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    p_loose = tmp_path / "loose.skp"
    p_loose.write_bytes(b_loose.to_bytes())
    rep_loose = evaluate_model(p_loose, units="in")
    assert rep_loose.opens is True
    assert rep_loose.metrics is not None
    assert rep_loose.metrics.component_reuse.has_component_reuse is False
    assert rep_loose.metrics.component_reuse.total_instances == 0
    assert rep_loose.metrics.component_reuse.loose_root_face_count == 6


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
    assert rep.comparison.chamfer_l1 == pytest.approx(0.0)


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
    assert math.isclose(payload["comparison"]["chamfer_l1"], 0.0)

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
