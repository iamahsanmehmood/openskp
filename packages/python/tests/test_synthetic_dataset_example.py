"""Tests for the synthetic dataset generator and notebook example (#731)."""

from __future__ import annotations

import csv
import importlib.util
import json
import pathlib
import sys

import numpy as np
import pytest

import openskp

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SCRIPT_PATH = REPO_ROOT / "examples" / "python" / "synthetic_dataset.py"
NOTEBOOK_PATH = REPO_ROOT / "examples" / "python" / "synthetic_dataset.ipynb"


def _load_script_module():
    spec = importlib.util.spec_from_file_location("synthetic_dataset", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_generate_200_models_matches_quantities_and_graph(tmp_path):
    sd = _load_script_module()
    out_dir = tmp_path / "synthetic_200"

    records = sd.generate_dataset(out_dir, count=200, seed=42, fmt="mixed")
    assert len(records) == 200

    # Even distribution across all four categories and both formats
    by_cat: dict[str, int] = {}
    by_fmt: dict[str, int] = {}
    by_split: dict[str, int] = {}
    for rec in records:
        by_cat[rec.category] = by_cat.get(rec.category, 0) + 1
        by_fmt[rec.format] = by_fmt.get(rec.format, 0) + 1
        by_split[rec.split] = by_split.get(rec.split, 0) + 1
        assert (out_dir / rec.path).is_file()

    assert by_cat == {"box": 50, "stairs": 50, "frame": 50, "room": 50}
    assert by_fmt == {"classic": 100, "vff": 100}
    assert set(by_split) == {"train", "val", "test"}

    # Check CSV and JSONL label files stay in sync
    with (out_dir / "labels.csv").open("r", encoding="utf-8", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    jsonl_rows = [
        json.loads(line)
        for line in (out_dir / "manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(csv_rows) == 200
    assert len(jsonl_rows) == 200
    assert [r["model_id"] for r in csv_rows] == [r["model_id"] for r in jsonl_rows]

    # Verify every single generated model parses cleanly and matches analytical solid volume
    seen_room_non_solid = False
    for rec in records:
        model = openskp.SkpFile.open(out_dir / rec.path).parse()
        report = openskp.quantities(model, by="tag")
        assert report.total_solid_instance_count == rec.expected_solid_instances
        assert report.total_skipped_non_solid_count == rec.expected_non_solid_instances
        assert report.total_solid_volume_cu_in == pytest.approx(
            rec.expected_solid_volume_cu_in, rel=1e-9
        )
        if rec.category == "room":
            skipped_names = [s.definition_name for s in report.skipped_non_solids]
            assert "Window Glazing" in skipped_names
            seen_room_non_solid = True

    assert seen_room_non_solid

    # Spot-check face graphs and labelled point clouds on both formats of each category
    for cat in sd.CATEGORIES:
        cat_recs = [r for r in records if r.category == cat][:2]
        assert {r.format for r in cat_recs} == {"classic", "vff"}
        for rec in cat_recs:
            model = openskp.SkpFile.open(out_dir / rec.path).parse()
            graph = openskp.build_face_graph(model, units="m")
            cloud = openskp.sample_point_cloud(
                model, num_points=128, seed=rec.seed, units="m"
            )
            assert len(graph.nodes) > 0
            assert len(graph.edges) > 0
            assert cloud.num_points == 128
            assert int(cloud.face_indices.max()) < len(graph.nodes)
            assert set(cloud.tags).issubset(set(rec.tags) | {"Layer0"})


def test_generation_is_deterministic_for_a_seed(tmp_path):
    sd = _load_script_module()
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"

    recs_a = sd.generate_dataset(dir_a, count=12, seed=7, fmt="mixed")
    recs_b = sd.generate_dataset(dir_b, count=12, seed=7, fmt="mixed")

    assert recs_a == recs_b
    assert (dir_a / "labels.csv").read_bytes() == (dir_b / "labels.csv").read_bytes()
    assert (dir_a / "manifest.jsonl").read_bytes() == (
        dir_b / "manifest.jsonl"
    ).read_bytes()

    for rec in recs_a:
        cloud_a = openskp.sample_point_cloud(
            dir_a / rec.path, num_points=64, seed=rec.seed
        )
        cloud_b = openskp.sample_point_cloud(
            dir_b / rec.path, num_points=64, seed=rec.seed
        )
        assert np.array_equal(cloud_a.points, cloud_b.points)
        assert np.array_equal(cloud_a.face_indices, cloud_b.face_indices)


def test_refuses_non_empty_output_dir_without_overwrite(tmp_path):
    sd = _load_script_module()
    target = tmp_path / "existing"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="not empty"):
        sd.generate_dataset(target, count=4, seed=1)

    assert (target / "keep.txt").exists()

    recs = sd.generate_dataset(target, count=4, seed=1, overwrite=True)
    assert len(recs) == 4
    assert not (target / "keep.txt").exists()


def test_cli_entrypoint(tmp_path, capsys):
    sd = _load_script_module()
    out_dir = tmp_path / "cli_out"
    rc = sd.main(
        ["--out", str(out_dir), "--count", "8", "--seed", "99", "--format", "classic"]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "Wrote 8 models" in captured.out
    assert (out_dir / "labels.csv").is_file()
    assert (out_dir / "manifest.jsonl").is_file()


def test_notebook_structure_and_execution(tmp_path, monkeypatch):
    nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    code_cells = [c for c in nb["cells"] if c.get("cell_type") == "code"]
    assert len(code_cells) >= 4
    for cell in code_cells:
        assert cell.get("outputs") == []
        assert cell.get("execution_count") is None

    nb_dir = tmp_path / "nb_dataset"
    monkeypatch.chdir(SCRIPT_PATH.parent)
    monkeypatch.setenv("OPENSKP_SYNTHETIC_DIR", str(nb_dir))
    monkeypatch.setenv("OPENSKP_SYNTHETIC_COUNT", "20")
    monkeypatch.setenv("OPENSKP_SYNTHETIC_POINTS", "64")
    monkeypatch.setenv("OPENSKP_SYNTHETIC_SEED", "123")

    namespace: dict[str, object] = {}
    for cell in code_cells:
        source = "".join(cell["source"])
        exec(
            compile(source, f"{NOTEBOOK_PATH.name}#{cell.get('id', '?')}", "exec"),
            namespace,
        )

    assert len(namespace["records"]) == 20
    assert namespace["max_rel_vol_error"] < 1e-9
    assert namespace["X"].shape == (20, 64, 3)
    assert namespace["y"].shape == (20,)
    assert (nb_dir / "sample_cloud.npz").is_file()
    # Non-owned OPENSKP_SYNTHETIC_DIR must be preserved by the cleanup cell
    assert (nb_dir / "labels.csv").is_file()


def test_notebook_setup_cell_stops_clearly_on_older_openskp(monkeypatch):
    import types

    nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
    first_code_cell = next(c for c in nb["cells"] if c.get("cell_type") == "code")
    source = "".join(first_code_cell["source"])

    fake_old_openskp = types.ModuleType("openskp")
    monkeypatch.setitem(sys.modules, "openskp", fake_old_openskp)
    monkeypatch.chdir(SCRIPT_PATH.parent)

    with pytest.raises(RuntimeError, match=r"pip install \./packages/python jupyter"):
        exec(compile(source, f"{NOTEBOOK_PATH.name}#setup", "exec"), {})
