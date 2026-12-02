"""Tests for :mod:`openskp.dataset` and ``openskp dataset build`` (#731).

All test ``.skp`` models are built on the fly with OpenSKP's own writers
(:func:`openskp.create` and :func:`openskp.create_vff`) using made-up names only.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import zipfile

import numpy as np
import pytest

import openskp
from openskp import DatasetBuildSummary, create, create_vff
from openskp.dataset import SCHEMA_VERSION


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _populate_sample_workshop(builder) -> None:
    """Populate a rich multi-level model using methods shared by create() and create_vff()."""
    oak = builder.add_material("OakTop", (196, 148, 92))
    steel = builder.add_material("BrushedSteel", (168, 176, 184))
    dark_back = builder.add_material("DarkBack", (45, 50, 58))

    furniture_tag = builder.add_layer("Furniture", color=(210, 120, 40))
    hardware_tag = builder.add_layer("Hardware", color=(60, 130, 200))
    notes_tag = builder.add_layer("ShopNotes", color=(90, 180, 90), hidden=True)

    # Leaf component: 2 faces — one untagged/unpainted (inherits from enclosing instance),
    # one explicitly painted OakTop on Hardware tag (overrides enclosing instance).
    with builder.add_component_definition("SteelLeg") as leg_def:
        leg_def.add_face(
            [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (2.0, 2.0, 0.0), (0.0, 2.0, 0.0)],
        )
        leg_def.add_face(
            [(0.0, 0.0, 28.0), (2.0, 0.0, 28.0), (2.0, 2.0, 28.0), (0.0, 2.0, 28.0)],
            material=oak,
            back_material=dark_back,
            layer=hardware_tag,
        )

    # Assembly component: 1 unpainted tabletop face + 2 unnamed placements of SteelLeg
    # (one standard, one mirrored across X with det < 0).
    with builder.add_component_definition("WorkTable") as table_def:
        table_def.add_face(
            [(0.0, 0.0, 28.0), (60.0, 0.0, 28.0), (60.0, 30.0, 28.0), (0.0, 30.0, 28.0)],
        )
        table_def.add_instance(leg_def, name="", translation=(2.0, 2.0, 0.0))
        table_def.add_instance(
            leg_def,
            name="",
            translation=(58.0, 2.0, 0.0),
            matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
        )

    # Root floor slab with an interior cutout hole (1 SketchUp face -> >= 8 triangles), unpainted.
    outer = [(0.0, 0.0, 0.0), (200.0, 0.0, 0.0), (200.0, 120.0, 0.0), (0.0, 120.0, 0.0)]
    hole = [(80.0, 40.0, 0.0), (120.0, 40.0, 0.0), (120.0, 80.0, 0.0), (80.0, 80.0, 0.0)]
    builder.add_face(outer, holes=[hole], back_material=dark_back)

    # Hidden root face (omitted unless include_hidden=True).
    builder.add_face(
        [(0.0, 0.0, -5.0), (10.0, 0.0, -5.0), (10.0, 10.0, -5.0)],
        hidden=True,
    )

    # Two visible root placements of WorkTable + one hidden placement:
    # - TableWest painted BrushedSteel on Furniture tag
    # - TableEast unpainted on Layer0
    builder.add_instance(
        table_def,
        name="TableWest",
        translation=(10.0, 10.0, 0.0),
        material=steel,
        layer=furniture_tag,
    )
    builder.add_instance(
        table_def,
        name="TableEast",
        translation=(110.0, 10.0, 0.0),
    )
    builder.add_instance(
        table_def,
        name="TableSpareHidden",
        translation=(110.0, 70.0, 0.0),
        hidden=True,
    )

    # Annotations and scenes
    builder.add_text("Check bolt torque", (10.0, 10.0, 30.0), (8.0, 8.0, 12.0), layer=notes_tag)
    builder.add_dimension((10.0, 10.0, 28.0), (70.0, 10.0, 28.0), offset=12.0, layer=furniture_tag)
    builder.add_scene(
        "Overview",
        eye=(240.0, -180.0, 140.0),
        target=(100.0, 60.0, 14.0),
        perspective=True,
        fov=40.0,
    )
    builder.add_scene(
        "PlanOrtho",
        eye=(100.0, 60.0, 300.0),
        target=(100.0, 60.0, 0.0),
        up=(0.0, 1.0, 0.0),
        perspective=False,
        ortho_height=180.0,
        hidden_layers=[notes_tag],
    )


@pytest.mark.parametrize("writer_kind", ["classic", "vff"])
def test_extract_model_mesh_labels_scene_graph_texts_and_cameras(
    tmp_path: pathlib.Path, writer_kind: str
) -> None:
    skp_path = tmp_path / f"workshop_{writer_kind}.skp"
    builder = create() if writer_kind == "classic" else create_vff()
    _populate_sample_workshop(builder)
    builder.save(str(skp_path))

    rec, arrays = openskp.dataset.extract_model(skp_path)

    assert rec["schema_version"] == SCHEMA_VERSION
    assert rec["format"] == writer_kind
    assert rec["partial_read"] is False
    assert rec["unread_root_entities"] == 0
    assert rec["warnings"] == []

    # Visible faces:
    # - 1 root floor face (with hole)
    # - 2 visible WorkTable placements * (1 tabletop face + 2 SteelLeg placements * 2 faces) = 10
    # Total = 11 faces (hidden root face & hidden TableSpareHidden excluded).
    assert rec["mesh"]["face_count"] == 11
    assert rec["mesh"]["definition_face_count"] == 10
    assert rec["mesh"]["triangle_count"] >= 28  # holed root face >= 8 tris + 10 quads * 2 = 28

    verts = arrays["vertices"]
    norms = arrays["normals"]
    uvs = arrays["uvs"]
    tris = arrays["triangles"]
    tri_fidx = arrays["triangle_face_index"]

    assert verts.dtype == np.dtype("<f4")
    assert norms.dtype == np.dtype("<f4")
    assert uvs.dtype == np.dtype("<f4")
    assert tris.dtype == np.dtype("<i4")
    assert tri_fidx.dtype == np.dtype("<i4")
    assert verts.shape == (rec["mesh"]["vertex_count"], 3)
    assert norms.shape == (rec["mesh"]["vertex_count"], 3)
    assert uvs.shape == (rec["mesh"]["vertex_count"], 2)
    assert tris.shape == (rec["mesh"]["triangle_count"], 3)
    assert tri_fidx.shape == (rec["mesh"]["triangle_count"],)
    assert int(tri_fidx.min()) == 0
    assert int(tri_fidx.max()) == 10

    # Holed root face is face 0 and must expand to >= 8 triangles.
    assert int(np.count_nonzero(tri_fidx == 0)) >= 8

    # Outward winding consistency across both unmirrored and mirrored (det < 0) placements:
    # geometric cross product of every triangle must align with stored vertex normals.
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    geom_cross = np.cross(v1 - v0, v2 - v0)
    tri_n = norms[tris[:, 0]]
    dots = np.sum(geom_cross * tri_n, axis=1)
    assert np.all(dots > 0.0), f"Triangle winding reversed vs normal: min dot={dots.min()}"

    # Label vocabularies & per-face label inheritance
    tags = rec["labels"]["tags"]
    mats = rec["labels"]["materials"]
    defs = rec["labels"]["definitions"]
    inst_paths = rec["labels"]["instance_paths"]

    assert tags == ["Furniture", "Hardware", "Layer0", "ShopNotes"]
    assert mats == ["BrushedSteel", "DarkBack", "OakTop"]
    assert defs == ["ROOT", "SteelLeg", "WorkTable"]
    assert [d["label"] for d in rec["scene_graph"]["definitions"]] == defs

    # Scene graph nodes: ROOT + TableWest + 2 legs + TableEast + 2 legs = 7 nodes
    assert len(inst_paths) == 7
    assert inst_paths == [
        "ROOT",
        "ROOT / TableWest",
        "ROOT / TableWest / SteelLeg[0]",
        "ROOT / TableWest / SteelLeg[1]",
        "ROOT / TableEast",
        "ROOT / TableEast / SteelLeg[0]",
        "ROOT / TableEast / SteelLeg[1]",
    ]

    f_tags = [tags[i] for i in arrays["face_tag"].tolist()]
    f_mats = [mats[i] if i >= 0 else None for i in arrays["face_material"].tolist()]
    f_back_mats = [mats[i] if i >= 0 else None for i in arrays["face_back_material"].tolist()]
    f_defs = [defs[i] for i in arrays["face_definition"].tolist()]
    f_paths = [inst_paths[i] for i in arrays["face_instance_path"].tolist()]

    by_path_and_def = list(zip(f_paths, f_defs, f_tags, f_mats, f_back_mats))

    # Root floor: unpainted front (-1 -> None), DarkBack back, Layer0
    assert ("ROOT", "ROOT", "Layer0", None, "DarkBack") in by_path_and_def
    # TableWest tabletop: inherits BrushedSteel & Furniture from TableWest placement
    assert (
        "ROOT / TableWest",
        "WorkTable",
        "Furniture",
        "BrushedSteel",
        "BrushedSteel",
    ) in by_path_and_def
    # TableWest SteelLeg[0]:
    # - untagged/unpainted face inherits Furniture + BrushedSteel
    # - explicit Hardware + OakTop/DarkBack face overrides TableWest's tag & paint
    assert (
        "ROOT / TableWest / SteelLeg[0]",
        "SteelLeg",
        "Furniture",
        "BrushedSteel",
        "BrushedSteel",
    ) in by_path_and_def
    assert (
        "ROOT / TableWest / SteelLeg[0]",
        "SteelLeg",
        "Hardware",
        "OakTop",
        "DarkBack",
    ) in by_path_and_def
    # TableEast tabletop: unpainted & Layer0
    assert ("ROOT / TableEast", "WorkTable", "Layer0", None, None) in by_path_and_def
    # TableEast SteelLeg[1] (mirrored): untagged face stays Layer0/None, explicit face has Hardware/OakTop
    assert ("ROOT / TableEast / SteelLeg[1]", "SteelLeg", "Layer0", None, None) in by_path_and_def
    assert (
        "ROOT / TableEast / SteelLeg[1]",
        "SteelLeg",
        "Hardware",
        "OakTop",
        "DarkBack",
    ) in by_path_and_def

    # Transform composition: world == parent_world @ local for every node
    local_m = arrays["instance_local_matrices"]
    world_m = arrays["instance_world_matrices"]
    assert local_m.shape == (7, 4, 4)
    assert world_m.shape == (7, 4, 4)
    np.testing.assert_allclose(world_m[0], np.eye(4, dtype=np.float32), atol=1e-6)
    for node in rec["scene_graph"]["nodes"][1:]:
        n_idx = node["node_index"]
        p_idx = node["parent_index"]
        composed = world_m[p_idx].astype(np.float64) @ local_m[n_idx].astype(np.float64)
        np.testing.assert_allclose(world_m[n_idx], composed, atol=1e-5)

    # Text, dimension, name, and camera fields
    tf = rec["text_fields"]
    assert len(tf["texts"]) == 1
    assert tf["texts"][0]["text"] == "Check bolt torque"
    assert tf["texts"][0]["tag"] == "ShopNotes"
    assert len(tf["dimension_texts"]) == 1
    assert tf["dimension_texts"][0]["measured_length_in"] == pytest.approx(60.0, abs=1e-4)
    assert tf["dimension_texts"][0]["tag"] == "Furniture"
    assert tf["names"]["definitions"] == ["SteelLeg", "WorkTable"]
    assert tf["names"]["tags"] == ["Furniture", "Hardware", "Layer0", "ShopNotes"]
    assert tf["names"]["materials"] == ["BrushedSteel", "DarkBack", "OakTop"]
    assert tf["names"]["scenes"] == ["Overview", "PlanOrtho"]

    cams = rec["cameras"]
    assert cams["model_camera"] is not None
    assert cams["model_camera"]["fov_deg"] == pytest.approx(35.0)
    assert len(cams["scenes"]) == 2
    assert cams["scenes"][0]["name"] == "Overview"
    assert cams["scenes"][0]["parallel"] is False
    assert cams["scenes"][0]["fov_deg"] == pytest.approx(40.0)
    assert cams["scenes"][1]["name"] == "PlanOrtho"
    assert cams["scenes"][1]["parallel"] is True
    assert cams["scenes"][1]["ortho_height_in"] == pytest.approx(180.0)
    assert cams["scenes"][1]["hidden_tags"] == ["ShopNotes"]

    # include_hidden=True brings in the hidden root face + hidden TableSpareHidden (1 + 5 = 6 more faces)
    rec_hidden, _ = openskp.dataset.extract_model(skp_path, include_hidden=True)
    assert rec_hidden["mesh"]["face_count"] == 17


def test_dataset_build_byte_for_byte_determinism_and_parallel_workers(
    tmp_path: pathlib.Path,
) -> None:
    src_dir = tmp_path / "corpus"
    (src_dir / "sub").mkdir(parents=True)

    b1 = create()
    _populate_sample_workshop(b1)
    b1.save(str(src_dir / "b_classic_workshop.skp"))

    b2 = create_vff()
    _populate_sample_workshop(b2)
    b2.save(str(src_dir / "a_vff_workshop.skp"))

    b3 = create_vff()
    mat = b3.add_material(" Terracotta ", (190, 90, 65))
    b3.add_face([(0.0, 0.0, 0.0), (24.0, 0.0, 0.0), (24.0, 24.0, 0.0)], material=mat)
    b3.save(str(src_dir / "sub" / "a_vff_workshop.skp"))  # colliding stem in subfolder

    out1 = tmp_path / "out_w1"
    out2 = tmp_path / "out_w2"

    s1 = openskp.dataset.build(src_dir, out1, workers=1, parquet=False)
    s2 = openskp.dataset.build(src_dir, out2, workers=2, parquet=False)

    assert isinstance(s1, DatasetBuildSummary)
    assert s1.total_files == 3
    assert s1.succeeded_count == 3
    assert s1.failed_count == 0
    assert s1.partial_read_count == 0
    assert s1.to_dict() == s2.to_dict()

    # Zero wall-clock timestamps in summary.json
    summary_raw = json.loads((out1 / "summary.json").read_text(encoding="utf-8"))
    assert "elapsed_seconds" not in summary_raw
    assert "timestamp" not in summary_raw

    # Exact SHA-256 match across models.jsonl, summary.json, and every .npz archive
    assert _sha256(out1 / "models.jsonl") == _sha256(out2 / "models.jsonl")
    assert _sha256(out1 / "summary.json") == _sha256(out2 / "summary.json")

    npz1 = sorted((out1 / "arrays").glob("*.npz"))
    npz2 = sorted((out2 / "arrays").glob("*.npz"))
    assert [p.name for p in npz1] == [p.name for p in npz2]
    assert len(npz1) == 3

    for p1, p2 in zip(npz1, npz2):
        assert _sha256(p1) == _sha256(p2)
        with zipfile.ZipFile(p1, "r") as zf:
            for zi in zf.infolist():
                assert zi.date_time == (1980, 1, 1, 0, 0, 0)
        with np.load(p1, allow_pickle=False) as loaded:
            assert sorted(loaded.files) == [
                "face_back_material",
                "face_definition",
                "face_instance_path",
                "face_material",
                "face_tag",
                "instance_local_matrices",
                "instance_world_matrices",
                "normals",
                "triangle_face_index",
                "triangles",
                "uvs",
                "vertices",
            ]

    # Records in models.jsonl are sorted deterministically by POSIX relative source_file
    lines = [
        json.loads(line)
        for line in (out1 / "models.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [r["source_file"] for r in lines] == [
        "a_vff_workshop.skp",
        "b_classic_workshop.skp",
        "sub/a_vff_workshop.skp",
    ]


def test_partial_reads_warnings_failures_and_timeouts(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_dir = tmp_path / "mixed"
    src_dir.mkdir()

    # 1. Clean valid file
    clean_b = create_vff()
    clean_b.add_face([(0.0, 0.0, 0.0), (12.0, 0.0, 0.0), (12.0, 12.0, 0.0), (0.0, 12.0, 0.0)])
    clean_b.save(str(src_dir / "01_clean.skp"))

    # 2. Classic file with unread_root_entities > 0 (corrupt second CText string marker)
    part_b = create()
    part_b.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    part_b.add_text("AlphaNote", (0.0, 0.0, 0.0))
    part_b.add_text("BrokenNote", (5.0, 0.0, 0.0))
    part_b.add_face([(20.0, 0.0, 0.0), (30.0, 0.0, 0.0), (30.0, 10.0, 0.0), (20.0, 10.0, 0.0)])
    raw = bytearray(part_b.to_bytes())
    marker = b"\x01\xff\xfe\xff\x0aB\x00r\x00o\x00"
    at = raw.find(marker)
    assert at >= 0
    raw[at : at + 4] = b"\x00\x00\x00\x00"
    (src_dir / "02_partial.skp").write_bytes(raw)

    # 3. Corrupt file -> parse_error
    (src_dir / "03_corrupt.skp").write_bytes(b"not-a-sketchup-archive")

    out_dir = tmp_path / "out_mixed"
    summary = openskp.dataset.build(src_dir, out_dir, workers=2, parquet=False)

    assert summary.total_files == 3
    assert summary.succeeded_count == 2
    assert summary.partial_read_count == 1
    assert summary.warning_file_count == 1
    assert summary.failed_count == 1

    assert len(summary.partial_files) == 1
    pf = summary.partial_files[0]
    assert pf.source_file == "02_partial.skp"
    assert pf.unread_root_entities > 0
    assert any("stopped early" in w for w in pf.warnings)

    assert len(summary.failed_files) == 1
    ff = summary.failed_files[0]
    assert ff.source_file == "03_corrupt.skp"
    assert ff.reason == "parse_error"
    assert not (out_dir / "arrays" / "03_corrupt.npz").exists()

    # 4. Deterministic per-file timeout test via a temporary sitecustomize hook in child PYTHONPATH
    hook_dir = tmp_path / "slow_hook"
    hook_dir.mkdir()
    (hook_dir / "sitecustomize.py").write_text(
        "import os, sys, time\n"
        "if os.environ.get('OPENSKP_TEST_SLOW_SKP') and any('02_partial.skp' in a for a in sys.argv):\n"
        "    time.sleep(5.0)\n",
        encoding="utf-8",
    )
    orig_worker_env = openskp.dataset._worker_env

    def _patched_env():
        env = orig_worker_env()
        env["OPENSKP_TEST_SLOW_SKP"] = "1"
        env["PYTHONPATH"] = str(hook_dir) + (
            (os.pathsep + env["PYTHONPATH"]) if env.get("PYTHONPATH") else ""
        )
        return env

    import os

    monkeypatch.setattr(openskp.dataset, "_worker_env", _patched_env)
    out_timeout = tmp_path / "out_timeout"
    t_summary = openskp.dataset.build(
        src_dir, out_timeout, workers=2, timeout=1.5, parquet=False
    )
    assert t_summary.total_files == 3
    assert t_summary.succeeded_count == 1
    assert t_summary.failed_count == 2
    reasons = {f.source_file: f.reason for f in t_summary.failed_files}
    assert reasons["02_partial.skp"] == "timeout"
    assert reasons["03_corrupt.skp"] == "parse_error"


def test_parquet_optional_dependency_handling(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_dir = tmp_path / "pq_src"
    src_dir.mkdir()
    b = create_vff()
    b.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0)])
    b.save(str(src_dir / "sample.skp"))

    # Simulate pyarrow absent: parquet=None skips cleanly, parquet=True raises ImportError
    monkeypatch.setattr(openskp.dataset, "_has_pyarrow", lambda: False)
    out_no_pa = tmp_path / "out_no_pa"
    s_auto = openskp.dataset.build(src_dir, out_no_pa, parquet=None)
    assert s_auto.parquet_written is False
    assert not (out_no_pa / "models.parquet").exists()

    with pytest.raises(ImportError, match=r"openskp\[parquet\]"):
        openskp.dataset.build(src_dir, tmp_path / "out_err", parquet=True)


def test_parquet_roundtrip_and_determinism_when_pyarrow_installed(
    tmp_path: pathlib.Path,
) -> None:
    pq = pytest.importorskip("pyarrow.parquet")

    src_dir = tmp_path / "pq_real_src"
    src_dir.mkdir()
    b = create_vff()
    _populate_sample_workshop(b)
    b.save(str(src_dir / "workshop.skp"))

    out_a = tmp_path / "pq_out_a"
    out_b = tmp_path / "pq_out_b"
    sa = openskp.dataset.build(src_dir, out_a, parquet=True)
    sb = openskp.dataset.build(src_dir, out_b, parquet=True)

    assert sa.parquet_written is True
    assert sb.parquet_written is True
    assert _sha256(out_a / "models.parquet") == _sha256(out_b / "models.parquet")

    table = pq.read_table(out_a / "models.parquet")
    rows = table.to_pylist()
    jsonl_rows = [
        json.loads(line)
        for line in (out_a / "models.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 1
    assert rows[0]["model_id"] == jsonl_rows[0]["model_id"]
    assert rows[0]["mesh"] == jsonl_rows[0]["mesh"]
    assert rows[0]["labels"] == jsonl_rows[0]["labels"]
    assert rows[0]["text_fields"] == jsonl_rows[0]["text_fields"]


def test_cli_dataset_subcommand(tmp_path: pathlib.Path, capsys) -> None:
    assert openskp.main(["dataset"]) == 0
    help_out = capsys.readouterr().out
    assert "build" in help_out

    src_dir = tmp_path / "cli_src"
    src_dir.mkdir()
    b = create()
    b.add_face([(0.0, 0.0, 0.0), (15.0, 0.0, 0.0), (15.0, 15.0, 0.0), (0.0, 15.0, 0.0)])
    b.save(str(src_dir / "unit_panel.skp"))

    out_dir = tmp_path / "cli_out"
    rc = openskp.main(
        ["dataset", "build", str(src_dir), str(out_dir), "--workers", "1", "--no-parquet", "--json"]
    )
    assert rc == 0
    cli_json = json.loads(capsys.readouterr().out)
    disk_json = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert cli_json == disk_json
    assert cli_json["succeeded_count"] == 1
    assert (out_dir / "arrays" / "unit_panel.npz").is_file()


def test_packed_geometry_tables_above_256mb_threshold(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise PackedVertices / PackedEdges / PackedFaces (>=1024 elements with _COMPACT_MODEL_BYTES=0)."""
    monkeypatch.setattr(openskp._core, "_COMPACT_MODEL_BYTES", 0)

    b = create_vff()
    mat = b.add_material("TileSlate", (90, 105, 120))
    tag = b.add_layer("RoofTiles", color=(120, 140, 160))
    with b.add_component_definition("DenseTilePanel") as panel:
        # 33 x 33 = 1,089 disconnected quads -> >= 1,089 faces, >= 4,356 edges & vertices (> 1,024 threshold)
        for ix in range(33):
            for iy in range(33):
                x0 = float(ix * 4)
                y0 = float(iy * 4)
                panel.add_face(
                    [(x0, y0, 0.0), (x0 + 3.0, y0, 0.0), (x0 + 3.0, y0 + 3.0, 0.0), (x0, y0 + 3.0, 0.0)],
                    material=mat,
                    layer=tag,
                )
    b.add_instance(panel, name="PanelA", translation=(0.0, 0.0, 0.0))
    skp_path = tmp_path / "dense_packed.skp"
    b.save(str(skp_path))

    rec, arrs = openskp.dataset.extract_model(skp_path)
    assert rec["mesh"]["face_count"] == 1089
    assert rec["mesh"]["triangle_count"] == 2178
    assert rec["scene_graph"]["definitions"][1]["own_face_count"] == 1089
    assert int(np.count_nonzero(arrs["face_material"] >= 0)) == 1089

