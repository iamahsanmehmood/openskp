"""Meshes far from the origin keep their millimetres (openskp#834).

Scene positions are float32 metres. At 3,000 km the spacing between
representable float32 values is about 0.25 m, so a 254 mm edge used to come
back as 250 mm. Meshes out there are stored relative to a per-mesh origin
instead, and the origin rides on the node so the file still opens in the
right place.
"""

from __future__ import annotations

import pathlib

import pytest

from openskp import SkpFile, create
from openskp.export import glb
from openskp.scene import MESH_ORIGIN_THRESHOLD_M

BOX_MM = (254.0, 508.0, 254.0)
FAR_MM = 3_000_000_000.0  # 3,000 km, the distance from the issue
MM = 1 / 25.4


def _build(path: pathlib.Path, far_mm: float = 0.0, draw_far: bool = False) -> str:
    """Save a 254 x 508 x 254 mm box, either placed far out or drawn far out."""
    b = create()
    x, y, z = [value * MM for value in BOX_MM]
    ox = far_mm * MM if draw_far else 0.0
    with b.add_component_definition("Box") as box:
        box.add_face([(ox, 0, 0), (ox + x, 0, 0), (ox + x, y, 0), (ox, y, 0)])
        box.add_face([(ox, 0, z), (ox + x, 0, z), (ox + x, y, z), (ox, y, z)])
    b.add_instance(box, translation=(0.0 if draw_far else far_mm * MM, 0.0, 0.0))
    out = str(path / "box.skp")
    b.save(out)
    return out


def _world_extents(primitives, origin=(0.0, 0.0, 0.0)):
    xs, ys, zs = [], [], []
    for prim in primitives:
        ox, oy, oz = origin if origin != (0.0, 0.0, 0.0) else prim.origin
        for i in range(0, len(prim.positions), 3):
            xs.append(prim.positions[i] + ox)
            ys.append(prim.positions[i + 1] + oy)
            zs.append(prim.positions[i + 2] + oz)
    return (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)), min(xs)


@pytest.mark.parametrize("far_mm", [0.0, FAR_MM])
def test_baked_scene_keeps_the_box_size(tmp_path: pathlib.Path, far_mm: float) -> None:
    scene = SkpFile.open(_build(tmp_path, far_mm)).build_scene()

    size, x_min = _world_extents(scene.glb_primitives)

    assert [round(value * 1000, 3) for value in size] == [254.0, 254.0, 508.0]
    assert x_min == pytest.approx(far_mm / 1000.0, abs=1e-3)


def test_near_origin_meshes_keep_an_empty_origin(tmp_path: pathlib.Path) -> None:
    """Models near the origin must keep writing the same vertex data as before."""
    scene = SkpFile.open(_build(tmp_path)).build_scene()

    assert all(prim.origin == (0.0, 0.0, 0.0) for prim in scene.glb_primitives)
    assert all(meta.origin == (0.0, 0.0, 0.0) for meta in scene.mesh_index.values())


def test_far_mesh_reports_its_origin(tmp_path: pathlib.Path) -> None:
    scene = SkpFile.open(_build(tmp_path, FAR_MM)).build_scene()

    origins = {prim.origin for prim in scene.glb_primitives}
    assert len(origins) == 1
    origin = origins.pop()
    # The bounds centre, rounded to whole metres, and carried on the metadata too.
    assert origin[0] == pytest.approx(FAR_MM / 1000.0, abs=1.0)
    assert origin[1] == 0.0
    assert origin[2] == 0.0
    assert {meta.origin for meta in scene.mesh_index.values()} == {origin}
    assert abs(origin[0]) > MESH_ORIGIN_THRESHOLD_M


@pytest.mark.parametrize("units", ["m", "mm"])
def test_glb_opens_at_the_right_place_and_size(tmp_path: pathlib.Path, units: str) -> None:
    trimesh = pytest.importorskip("trimesh")

    skp = SkpFile.open(_build(tmp_path, FAR_MM))
    skp.parse()
    out = str(tmp_path / "far.glb")
    glb.export(skp, out, units=units)

    scene = trimesh.load(out)
    points = []
    for name, geometry in scene.geometry.items():
        transform = scene.graph.get(name)[0]
        points.extend(trimesh.transform_points(geometry.vertices, transform).tolist())
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    zs = [point[2] for point in points]
    scale_to_mm = 1000.0 if units == "m" else 1.0

    assert (max(xs) - min(xs)) * scale_to_mm == pytest.approx(254.0, abs=0.01)
    assert (max(ys) - min(ys)) * scale_to_mm == pytest.approx(254.0, abs=0.01)
    assert (max(zs) - min(zs)) * scale_to_mm == pytest.approx(508.0, abs=0.01)
    expected_x_m = FAR_MM / 1000.0
    assert min(xs) * scale_to_mm / 1000.0 == pytest.approx(expected_x_m, abs=0.01)


def test_glb_bytes_are_unchanged_for_a_model_near_the_origin(tmp_path: pathlib.Path) -> None:
    """The origin stays zero near the origin, so the bytes must not move."""
    first = str(tmp_path / "a.glb")
    second = str(tmp_path / "b.glb")
    for out in (first, second):
        skp = SkpFile.open(_build(tmp_path, 0.0))
        skp.parse()
        glb.export(skp, out, units="m")

    assert pathlib.Path(first).read_bytes() == pathlib.Path(second).read_bytes()


@pytest.mark.parametrize("far_mm", [0.0, FAR_MM])
def test_instanced_scene_keeps_the_box_size(tmp_path: pathlib.Path, far_mm: float) -> None:
    """Geometry drawn far from a definition's origin is stored the same way."""
    scene = SkpFile.open(_build(tmp_path, far_mm, draw_far=True)).build_instanced_scene()

    primitives = [prim for resource in scene.mesh_resources for prim in resource.primitives]
    sizes = []
    for resource in scene.mesh_resources:
        xs = [prim.positions[i] for prim in resource.primitives for i in range(0, len(prim.positions), 3)]
        sizes.append(round((max(xs) - min(xs)) * 1000, 3))

    assert primitives
    assert set(sizes) == {254.0}
    assert round(scene.bounds.size[0] * 1000, 3) == 254.0
    assert round(scene.bounds.size[1] * 1000, 3) == 254.0
    assert round(scene.bounds.size[2] * 1000, 3) == 508.0


def test_instanced_node_carries_the_origin(tmp_path: pathlib.Path) -> None:
    scene = SkpFile.open(_build(tmp_path, FAR_MM, draw_far=True)).build_instanced_scene()

    nodes = [node for node in scene.scene_hierarchy.children]
    assert nodes
    origins = {node.mesh_origin for node in nodes}
    assert len(origins) == 1
    origin = origins.pop()
    assert origin[0] == pytest.approx(FAR_MM / 1000.0, abs=1.0)
    # The node matrix carries the offset, so the placement is unchanged.
    assert nodes[0].matrix[12] == pytest.approx(origin[0], abs=1.0)
