"""Tests for face-adjacency graphs and seeded labelled point clouds (#731)."""

from __future__ import annotations

import math
import pathlib
import time

import numpy as np
import pytest

from openskp import (
    SkpModel,
    SkpParseError,
    build_face_graph,
    create,
    create_vff,
    quantities,
    sample_point_cloud,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAIR_AND_TABLE = REPO_ROOT / "examples" / "web-viewer" / "samples" / "chair_and_table.skp"


def _add_box(target, dx: float, dy: float, dz: float, *, material=None):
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


@pytest.mark.parametrize("use_vff", [False, True])
def test_face_graph_box_nodes_edges_and_angles(tmp_path: pathlib.Path, use_vff: bool) -> None:
    b = create_vff() if use_vff else create()
    wood = b.add_material("Wood", (180, 120, 60))
    tag = b.add_layer("Structure")
    with b.add_component_definition("Cube") as cube:
        _add_box(cube, 10.0, 10.0, 10.0, material=wood)
    b.add_instance(cube, translation=(0.0, 0.0, 0.0), name="Cube1", layer=tag)
    p = tmp_path / ("cube_vff.skp" if use_vff else "cube_classic.skp")
    p.write_bytes(b.to_bytes())

    g = build_face_graph(p, units="in")
    assert g.num_nodes == 6
    assert g.num_edges == 12
    assert g.edge_index(undirected=False).shape == (2, 12)
    assert g.edge_index(undirected=True).shape == (2, 24)
    assert g.node_features().shape == (6, 7)
    assert g.edge_features(undirected=True).shape == (24, 4)

    for node in g.nodes:
        assert node.definition == "Cube"
        assert node.material == "Wood"
        assert node.tag == "Structure"
        assert node.area == pytest.approx(100.0)
        assert math.hypot(*node.normal) == pytest.approx(1.0)

    for edge in g.edges:
        assert edge.angle_deg == pytest.approx(90.0, abs=1e-6)
        assert edge.angle_rad == pytest.approx(math.pi / 2.0, abs=1e-6)
        assert edge.length == pytest.approx(10.0)
        assert edge.soft is False
        assert edge.smooth is False

    # Determinism across repeated calls
    assert g.to_dict() == build_face_graph(p, units="in").to_dict()


def test_face_graph_soft_smooth_and_dihedral_angles(tmp_path: pathlib.Path) -> None:
    b = create()
    # Two faces meeting at 45 degrees along the X axis (y=0, z=0 -> x=10)
    b.add_face(
        [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
        soft_edges=True,
        smooth_edges=True,
    )
    b.add_face(
        [(0.0, 0.0, 0.0), (0.0, -10.0, 10.0), (10.0, -10.0, 10.0), (10.0, 0.0, 0.0)],
        soft_edges=True,
        smooth_edges=True,
    )
    p = tmp_path / "ramp.skp"
    p.write_bytes(b.to_bytes())

    g = build_face_graph(p, units="in")
    assert g.num_nodes == 2
    assert g.num_edges == 1
    link = g.edges[0]
    assert link.angle_deg == pytest.approx(45.0, abs=1e-6)
    assert link.soft is True
    assert link.smooth is True
    assert link.length == pytest.approx(10.0)

    arrs = g.to_arrays(undirected=False)
    assert bool(arrs["edge_soft"][0]) is True
    assert bool(arrs["edge_smooth"][0]) is True
    assert float(arrs["edge_angles_rad"][0]) == pytest.approx(math.pi / 4.0, abs=1e-5)


def test_point_cloud_seeded_determinism_and_area_weighting(tmp_path: pathlib.Path) -> None:
    b = create()
    big_mat = b.add_material("BigMat", (200, 60, 60))
    small_mat = b.add_material("SmallMat", (60, 60, 200))
    big_tag = b.add_layer("BigTag")
    small_tag = b.add_layer("SmallTag")

    # 900 sq in vs 100 sq in -> exact 90% / 10% surface area split
    with b.add_component_definition("BigPlate") as bp:
        bp.add_face(
            [(0.0, 0.0, 0.0), (30.0, 0.0, 0.0), (30.0, 30.0, 0.0), (0.0, 30.0, 0.0)],
            material=big_mat,
        )
    with b.add_component_definition("SmallPlate") as sp:
        sp.add_face(
            [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            material=small_mat,
        )
    b.add_instance(bp, translation=(0.0, 0.0, 0.0), layer=big_tag)
    b.add_instance(sp, translation=(40.0, 0.0, 0.0), layer=small_tag)
    p = tmp_path / "weighted.skp"
    p.write_bytes(b.to_bytes())

    c1 = sample_point_cloud(p, 20_000, seed=42, units="in")
    c2 = sample_point_cloud(p, 20_000, seed=42, units="in")
    c3 = sample_point_cloud(p, 20_000, seed=99, units="in")

    # Bit-for-bit identical for same seed
    assert np.array_equal(c1.points, c2.points)
    assert np.array_equal(c1.normals, c2.normals)
    assert np.array_equal(c1.face_indices, c2.face_indices)
    assert np.array_equal(c1.definition_ids, c2.definition_ids)
    assert np.array_equal(c1.material_ids, c2.material_ids)
    assert np.array_equal(c1.tag_ids, c2.tag_ids)

    # Different seed produces different samples
    assert not np.array_equal(c1.points, c3.points)

    # Exact area weighting (90% BigPlate / 10% SmallPlate)
    big_def_idx = c1.definitions.index("BigPlate")
    big_mat_idx = c1.materials.index("BigMat")
    big_tag_idx = c1.tags.index("BigTag")
    frac_big = float(np.mean(c1.definition_ids == big_def_idx))
    assert frac_big == pytest.approx(0.90, abs=0.01)
    assert np.array_equal(c1.definition_ids == big_def_idx, c1.material_ids == big_mat_idx)
    assert np.array_equal(c1.definition_ids == big_def_idx, c1.tag_ids == big_tag_idx)
    assert c1.total_surface_area == pytest.approx(1000.0)

    # Deterministic .npz save
    npz1 = c1.save_npz(tmp_path / "a.npz")
    npz2 = c2.save_npz(tmp_path / "b.npz")
    assert npz1.read_bytes() == npz2.read_bytes()


def test_point_cloud_respects_holes_and_aligns_with_face_graph(tmp_path: pathlib.Path) -> None:
    b = create_vff()
    mat = b.add_material("FrameMat", (100, 140, 180))
    tag = b.add_layer("Opening")
    with b.add_component_definition("WindowFrame") as wf:
        wf.add_face(
            [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)],
            holes=[[(6.0, 6.0, 0.0), (14.0, 6.0, 0.0), (14.0, 14.0, 0.0), (6.0, 14.0, 0.0)]],
            material=mat,
        )
    b.add_instance(wf, translation=(0.0, 0.0, 0.0), layer=tag)
    p = tmp_path / "hole.skp"
    p.write_bytes(b.to_bytes())

    g = build_face_graph(p, units="in")
    c = sample_point_cloud(p, 5_000, seed=7, units="in")

    assert g.num_nodes == 1
    assert g.nodes[0].hole_count == 1
    assert g.nodes[0].area == pytest.approx(400.0 - 64.0)
    assert c.total_surface_area == pytest.approx(400.0 - 64.0)

    # Zero points may fall strictly inside the 8x8 hole (6, 14) x (6, 14)
    xs = c.points[:, 0]
    ys = c.points[:, 1]
    in_hole = (xs > 6.001) & (xs < 13.999) & (ys > 6.001) & (ys < 13.999)
    assert int(np.sum(in_hole)) == 0

    # Every sampled point's face_index aligns 1-to-1 with FaceGraph.nodes
    for i in range(0, c.num_points, 250):
        node = g.nodes[int(c.face_indices[i])]
        assert c.definitions[int(c.definition_ids[i])] == node.definition
        assert c.materials[int(c.material_ids[i])] == node.material
        assert c.tags[int(c.tag_ids[i])] == node.tag


def test_real_fixtures_graph_and_cloud_alignment() -> None:
    for path in (
        CHAIR_AND_TABLE,
        FIXTURES / "SU_File.skp",
        FIXTURES / "Untitled.skp",
        FIXTURES / "gondola_v20.skp",
        FIXTURES / "capilla_quiroz_v17.skp",
    ):
        q = quantities(path)
        g = build_face_graph(path, units="m")
        c = sample_point_cloud(path, 512, seed=123, units="m")
        assert g.num_nodes == q.total_face_count
        assert sum(n.area for n in g.nodes) == pytest.approx(q.total_face_area_sq_m, rel=1e-6)
        if path.name != "Untitled.skp":
            # Untitled.skp has 4 faces with overlapping holes whose merged union
            # has slightly higher true geometric area than outer - sum(holes).
            assert c.total_surface_area == pytest.approx(q.total_face_area_sq_m, rel=1e-6)
        else:
            # Merging overlapping holes preserves all triangles (no silent drops)
            assert c.total_surface_area > q.total_face_area_sq_m
            assert c.total_surface_area == pytest.approx(q.total_face_area_sq_m, rel=1e-4)

        assert c.num_points == 512
        assert np.all((c.face_indices >= 0) & (c.face_indices < g.num_nodes))
        for i in range(0, 512, 16):
            node = g.nodes[int(c.face_indices[i])]
            assert c.definitions[int(c.definition_ids[i])] == node.definition
            mat_i = int(c.material_ids[i])
            assert (c.materials[mat_i] if mat_i >= 0 else "") == node.material
            assert c.tags[int(c.tag_ids[i])] == node.tag
            assert np.allclose(c.normals[i], node.normal, atol=1e-5)


def test_mirrored_and_non_uniform_scale_normals_and_areas(tmp_path: pathlib.Path) -> None:
    b = create()
    with b.add_component_definition("UnitCube") as cube:
        _add_box(cube, 10.0, 10.0, 10.0)
    # Mirror across YZ plane: [0, 10]^3 -> [-10, 0] x [0, 10] x [0, 10]
    b.add_instance(
        cube,
        matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
        name="MirroredCube",
    )
    p_mir = tmp_path / "mirrored.skp"
    p_mir.write_bytes(b.to_bytes())

    g_mir = build_face_graph(p_mir, units="in")
    c_mir = sample_point_cloud(p_mir, 1024, seed=11, units="in")
    assert g_mir.num_nodes == 6
    assert c_mir.total_surface_area == pytest.approx(600.0)
    # Every outward normal of the mirrored cube must point away from its center (-5, 5, 5)
    center = (-5.0, 5.0, 5.0)
    for node in g_mir.nodes:
        to_face = (
            node.centroid[0] - center[0],
            node.centroid[1] - center[1],
            node.centroid[2] - center[2],
        )
        dot = (
            to_face[0] * node.normal[0]
            + to_face[1] * node.normal[1]
            + to_face[2] * node.normal[2]
        )
        assert dot > 0.0, f"mirrored face normal pointed inward: {node}"
    for i in range(0, c_mir.num_points, 32):
        node = g_mir.nodes[int(c_mir.face_indices[i])]
        assert np.allclose(c_mir.normals[i], node.normal, atol=1e-5)

    # Non-uniform scale (2, 1, 1) on a 45-degree ramp (x + z = 10 -> x/2 + z = 10)
    # Outward normal must become (1, 0, 2) / sqrt(5), and area scales by sqrt(5/2)
    b2 = create()
    with b2.add_component_definition("Ramp") as ramp:
        ramp.add_face(
            [(0.0, 0.0, 10.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 10.0)]
        )
    b2.add_instance(
        ramp,
        matrix3x3=(2.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
        name="StretchedRamp",
    )
    p_nu = tmp_path / "non_uniform.skp"
    p_nu.write_bytes(b2.to_bytes())

    g_nu = build_face_graph(p_nu, units="in")
    c_nu = sample_point_cloud(p_nu, 512, seed=5, units="in")
    expected_area = 10.0 * math.sqrt(20.0**2 + 10.0**2)  # 100 * sqrt(5)
    expected_n = (1.0 / math.sqrt(5.0), 0.0, 2.0 / math.sqrt(5.0))
    assert g_nu.num_nodes == 1
    assert g_nu.nodes[0].area == pytest.approx(expected_area, rel=1e-6)
    assert c_nu.total_surface_area == pytest.approx(expected_area, rel=1e-6)
    assert np.allclose(g_nu.nodes[0].normal, expected_n, atol=1e-6)
    assert np.allclose(c_nu.normals[0], expected_n, atol=1e-5)

    # Non-uniformly scaled box: scale (4, 1, 1) on 10x10x10 cube
    # 2 YZ faces have area 100 each (200 total), 4 other faces have area 400 each (1600 total)
    # -> YZ faces must receive 200 / 1800 = 1/9 of sampled points
    b3 = create()
    with b3.add_component_definition("StretchedBox") as sbox:
        _add_box(sbox, 10.0, 10.0, 10.0)
    b3.add_instance(
        sbox,
        matrix3x3=(4.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
        name="Box4x",
    )
    p_box = tmp_path / "stretched_box.skp"
    p_box.write_bytes(b3.to_bytes())

    g_box = build_face_graph(p_box, units="in")
    c_box = sample_point_cloud(p_box, 18_000, seed=17, units="in")
    assert sum(n.area for n in g_box.nodes) == pytest.approx(1800.0)
    assert c_box.total_surface_area == pytest.approx(1800.0)
    yz_mask = np.abs(c_box.normals[:, 0]) > 0.9
    assert float(np.mean(yz_mask)) == pytest.approx(200.0 / 1800.0, abs=0.015)


def test_point_cloud_overlapping_holes_preserves_synthetic_vertices(tmp_path: pathlib.Path) -> None:
    # 20x20 square with two overlapping 6x6 holes: [4,10]x[4,10] and [8,14]x[8,14]
    # Overlap is [8,10]x[8,10] = 4 sq in -> union hole area = 36 + 36 - 4 = 68 sq in
    # True net area = 400 - 68 = 332 sq in.
    b = create()
    b.add_face(
        [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)],
        holes=[
            [(4.0, 4.0, 0.0), (10.0, 4.0, 0.0), (10.0, 10.0, 0.0), (4.0, 10.0, 0.0)],
            [(8.0, 8.0, 0.0), (14.0, 8.0, 0.0), (14.0, 14.0, 0.0), (8.0, 14.0, 0.0)],
        ],
    )
    p = tmp_path / "overlapping_holes.skp"
    p.write_bytes(b.to_bytes())

    c = sample_point_cloud(p, 5_000, seed=23, units="in")
    assert c.num_points == 5_000
    assert c.total_surface_area == pytest.approx(332.0, abs=1e-4)

    xs = c.points[:, 0]
    ys = c.points[:, 1]
    in_hole1 = (xs > 4.001) & (xs < 9.999) & (ys > 4.001) & (ys < 9.999)
    in_hole2 = (xs > 8.001) & (xs < 13.999) & (ys > 8.001) & (ys < 13.999)
    assert int(np.sum(in_hole1 | in_hole2)) == 0


def test_vff_doubling_chain_fails_fast_for_graph_and_samples_cloud_fast() -> None:
    src = FIXTURES / "vff_doubling_chain.skp"
    q = quantities(src)

    # build_face_graph must fail fast via O(|D|+|I|) preflight instead of hanging
    t0 = time.perf_counter()
    with pytest.raises(SkpParseError, match="4,194,304"):
        build_face_graph(src, units="m")
    assert (time.perf_counter() - t0) < 2.0

    # sample_point_cloud scales over the definition DAG without expanding all 4.2M faces
    t1 = time.perf_counter()
    c1 = sample_point_cloud(src, 2048, seed=42, units="m")
    elapsed = time.perf_counter() - t1
    assert elapsed < 5.0
    assert c1.num_points == 2048
    assert c1.total_surface_area == pytest.approx(q.total_face_area_sq_m, rel=1e-9)
    assert c1.face_indices.dtype == np.int32
    assert int(c1.face_indices.min()) >= 0
    assert int(c1.face_indices.max()) < q.total_face_count

    c2 = sample_point_cloud(src, 2048, seed=42, units="m")
    assert np.array_equal(c1.points, c2.points)
    assert np.array_equal(c1.face_indices, c2.face_indices)


def test_edge_cases_empty_zero_points_and_validation(tmp_path: pathlib.Path) -> None:
    empty_model = SkpModel()

    g = build_face_graph(empty_model)
    assert g.num_nodes == 0
    assert g.num_edges == 0
    assert g.edge_index().shape == (2, 0)
    assert g.node_features().shape == (0, 7)
    assert g.edge_features().shape == (0, 4)

    c = sample_point_cloud(empty_model, 100, seed=0)
    assert c.num_points == 0
    assert c.points.shape == (0, 3)

    c_zero = sample_point_cloud(FIXTURES / "SU_File.skp", 0, seed=0)
    assert c_zero.num_points == 0

    with pytest.raises(ValueError, match="non-negative"):
        sample_point_cloud(empty_model, -1)
    with pytest.raises(ValueError, match="unsupported units"):
        build_face_graph(empty_model, units="cm")
    with pytest.raises(ValueError, match="max_faces"):
        build_face_graph(empty_model, max_faces=-1)

    # Tight max_faces guard on a normal 6-face cube + explicit tags with no Layer0 faces
    b = create()
    wall_tag = b.add_layer("Walls")
    with b.add_component_definition("TaggedCube") as cube:
        _add_box(cube, 10.0, 10.0, 10.0)
    b.add_instance(cube, layer=wall_tag)
    p = tmp_path / "tagged_cube.skp"
    p.write_bytes(b.to_bytes())

    with pytest.raises(SkpParseError, match="max_faces=3"):
        build_face_graph(p, max_faces=3)
    c_tagged = sample_point_cloud(p, 128, seed=1, units="in")
    assert c_tagged.tags == ("Walls",)
    assert np.all(c_tagged.tag_ids == 0)
    assert np.all(c_tagged.material_ids == -1)
