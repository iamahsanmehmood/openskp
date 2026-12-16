"""Meshes far from the origin keep their millimetres (openskp#834).

Scene positions are float32 metres. At 3,000 km the spacing between
representable float32 values is about 0.25 m, so a 254 mm edge used to come
back as 250 mm. Meshes out there are stored relative to a per-mesh origin
instead, and the origin rides on the node so the file still opens in the
right place.
"""

from __future__ import annotations

import json
import math
import pathlib
import struct

import pytest

from openskp import SkpFile, create
from openskp.export import fragments, glb, instanced_glb
from openskp.instanced_scene import IDENTITY_GLTF, _mul4
from openskp.scene import MESH_ORIGIN_THRESHOLD_M, world_positions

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


# ── Regression tests for openskp#903 (nested components under far defs) ──────


def _transform_point_col_major(m, x: float, y: float, z: float):
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def _instanced_world_points_by_name(scene):
    """Walk an InstancedScene through node.matrix and collect world points per node name."""
    res_map = {r.id: r for r in scene.mesh_resources}
    out: dict[str, list[tuple[float, float, float]]] = {}

    def walk(node, parent_m):
        world = _mul4(parent_m, node.matrix)
        if node.mesh_resource_id is not None:
            pts = out.setdefault(node.name, [])
            for prim in res_map[node.mesh_resource_id].primitives:
                pos = prim.positions
                for i in range(0, len(pos), 3):
                    pts.append(_transform_point_col_major(world, pos[i], pos[i + 1], pos[i + 2]))
        for child in node.children:
            walk(child, world)

    walk(scene.scene_hierarchy, IDENTITY_GLTF)
    return out


def _baked_world_points_by_def_name(scene):
    """Collect world points from a baked Scene keyed by MeshMetadata.definition_name."""
    out: dict[str, list[tuple[float, float, float]]] = {}
    for prim in scene.glb_primitives:
        if prim.unpainted_back:
            continue
        meta = scene.mesh_index[prim.geom_name]
        pts = out.setdefault(meta.definition_name or meta.name, [])
        pos = world_positions(prim)
        for i in range(0, len(pos), 3):
            pts.append((pos[i], pos[i + 1], pos[i + 2]))
    return out


def _glb_node_local_matrix(node_dict) -> tuple[float, ...]:
    if "matrix" in node_dict:
        return tuple(float(v) for v in node_dict["matrix"])
    tx, ty, tz = node_dict.get("translation", [0.0, 0.0, 0.0])
    qx, qy, qz, qw = node_dict.get("rotation", [0.0, 0.0, 0.0, 1.0])
    sx, sy, sz = node_dict.get("scale", [1.0, 1.0, 1.0])
    # Column-major T * R * S
    r00 = 1.0 - 2.0 * (qy * qy + qz * qz)
    r01 = 2.0 * (qx * qy - qz * qw)
    r02 = 2.0 * (qx * qz + qy * qw)
    r10 = 2.0 * (qx * qy + qz * qw)
    r11 = 1.0 - 2.0 * (qx * qx + qz * qz)
    r12 = 2.0 * (qy * qz - qx * qw)
    r20 = 2.0 * (qx * qz - qy * qw)
    r21 = 2.0 * (qy * qz + qx * qw)
    r22 = 1.0 - 2.0 * (qx * qx + qy * qy)
    return (
        r00 * sx, r10 * sx, r20 * sx, 0.0,
        r01 * sy, r11 * sy, r21 * sy, 0.0,
        r02 * sz, r12 * sz, r22 * sz, 0.0,
        float(tx), float(ty), float(tz), 1.0,
    )


def _read_glb_world_points_per_mesh(glb_path: pathlib.Path):
    """Read a GLB binary directly and walk its glTF node transforms in float64."""
    data = glb_path.read_bytes()
    magic, version, _ = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2
    offset = 12
    json_chunk = None
    bin_chunk = b""
    while offset < len(data):
        chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
        payload = data[offset + 8 : offset + 8 + chunk_len]
        if chunk_type == 0x4E4F534A:  # JSON
            json_chunk = json.loads(payload.decode("utf-8"))
        elif chunk_type == 0x004E4942:  # BIN
            bin_chunk = payload
        offset += 8 + chunk_len
    assert json_chunk is not None

    nodes = json_chunk.get("nodes", [])
    meshes = json_chunk.get("meshes", [])
    accessors = json_chunk.get("accessors", [])
    buffer_views = json_chunk.get("bufferViews", [])

    def read_positions(accessor_idx: int):
        acc = accessors[accessor_idx]
        bv = buffer_views[acc["bufferView"]]
        base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = bv.get("byteStride", 12)
        pts = []
        for i in range(acc["count"]):
            pts.append(struct.unpack_from("<fff", bin_chunk, base + i * stride))
        return pts

    mesh_world_pts: list[tuple[str, list[tuple[float, float, float]]]] = []

    def walk_node(idx: int, parent_m):
        nd = nodes[idx]
        world = _mul4(parent_m, _glb_node_local_matrix(nd))
        if "mesh" in nd:
            mesh = meshes[nd["mesh"]]
            pts = []
            for prim in mesh["primitives"]:
                for x, y, z in read_positions(prim["attributes"]["POSITION"]):
                    pts.append(_transform_point_col_major(world, x, y, z))
            mesh_world_pts.append((mesh.get("name") or nd.get("name") or f"mesh_{nd['mesh']}", pts))
        for child_idx in nd.get("children", []):
            walk_node(child_idx, world)

    scene_idx = json_chunk.get("scene", 0)
    for root_idx in json_chunk["scenes"][scene_idx].get("nodes", []):
        walk_node(root_idx, IDENTITY_GLTF)
    return mesh_world_pts


def _build_nested_903_repro(path: pathlib.Path) -> str:
    """Exact repro from openskp#903: Outer geometry at X = 1 km, Inner at X = 0."""
    b = create()
    with b.add_component_definition("Inner") as inner:
        inner.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    with b.add_component_definition("Outer") as outer:
        ox = 1_000_000 * MM  # 1 km
        outer.add_face([(ox, 0, 0), (ox + 10, 0, 0), (ox + 10, 10, 0), (ox, 10, 0)])
        outer.add_instance(inner, translation=(0, 0, 0))
    b.add_instance(outer, translation=(0, 0, 0))
    out = str(path / "nested.skp")
    b.save(out)
    return out


def test_nested_component_under_far_definition_stays_in_place_instanced(
    tmp_path: pathlib.Path,
) -> None:
    """openskp#903 repro: Inner stays at world X = 0 while Outer sits at 1 km."""
    skp_path = _build_nested_903_repro(tmp_path)
    scene = SkpFile.open(skp_path).build_instanced_scene()
    pts = _instanced_world_points_by_name(scene)

    inner_xs = [p[0] for p in pts["Inner"]]
    outer_xs = [p[0] for p in pts["Outer"]]
    assert min(inner_xs) == pytest.approx(0.0, abs=1e-6)
    assert max(inner_xs) == pytest.approx(10 * 0.0254, abs=1e-6)
    assert min(outer_xs) == pytest.approx(1000.0, abs=1e-6)
    assert max(outer_xs) == pytest.approx(1000.0 + 10 * 0.0254, abs=1e-6)

    # Scene bounds also reflect real world coordinates rather than double-adding origin.
    assert scene.bounds is not None
    assert scene.bounds.min[0] == pytest.approx(0.0, abs=1e-6)
    assert scene.bounds.max[0] == pytest.approx(1000.0 + 10 * 0.0254, abs=1e-4)


def test_nested_component_under_far_definition_instanced_glb(tmp_path: pathlib.Path) -> None:
    """Reading back an instanced GLB and walking its glTF node transforms keeps Inner at X = 0."""
    pytest.importorskip("trimesh")
    skp_path = _build_nested_903_repro(tmp_path)
    skp = SkpFile.open(skp_path)
    skp.parse()
    glb_path = tmp_path / "nested_instanced.glb"
    instanced_glb.export(skp, str(glb_path), units="m")

    meshes_pts = _read_glb_world_points_per_mesh(glb_path)
    min_xs = sorted(min(p[0] for p in pts) for _, pts in meshes_pts)
    assert len(min_xs) >= 2
    # Inner's mesh sits at X = 0, Outer's mesh sits at X = 1000 m.
    assert min_xs[0] == pytest.approx(0.0, abs=1e-6)
    assert min_xs[-1] == pytest.approx(1000.0, abs=1e-3)


def test_nested_component_under_far_definition_fragments(tmp_path: pathlib.Path) -> None:
    """Exporting to Fragments and reading back keeps Inner at world X = 0."""
    pytest.importorskip("flatbuffers")
    skp_path = _build_nested_903_repro(tmp_path)
    scene = SkpFile.open(skp_path).build_instanced_scene()
    frag_bytes = fragments.to_fragments(scene)
    roundtripped = fragments.from_fragments(frag_bytes)

    res_map = {r.id: r for r in roundtripped.mesh_resources}
    world_min_x: dict[str, float] = {}

    def walk(node):
        # from_fragments stores each item's GlobalTransform directly on node.matrix.
        if node.mesh_resource_id is not None:
            xs = [
                _transform_point_col_major(
                    node.matrix, prim.positions[i], prim.positions[i + 1], prim.positions[i + 2]
                )[0]
                for prim in res_map[node.mesh_resource_id].primitives
                for i in range(0, len(prim.positions), 3)
            ]
            world_min_x[node.name] = min(xs)
        for child in node.children:
            walk(child)

    walk(roundtripped.scene_hierarchy)
    assert world_min_x["Inner"] == pytest.approx(0.0, abs=1e-6)
    assert world_min_x["Outer"] == pytest.approx(1000.0, abs=1e-3)


def test_root_far_loose_geometry_keeps_top_level_children_in_place(tmp_path: pathlib.Path) -> None:
    """Root loose geometry far from origin must not shift top-level components."""
    b = create()
    with b.add_component_definition("Inner") as inner:
        inner.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    ox = 1_000_000 * MM  # 1 km
    b.add_face([(ox, 0, 0), (ox + 10, 0, 0), (ox + 10, 10, 0), (ox, 10, 0)])
    b.add_instance(inner, translation=(0, 0, 0))
    out = str(tmp_path / "root_far.skp")
    b.save(out)

    skp = SkpFile.open(out)
    scene = skp.build_instanced_scene()
    pts = _instanced_world_points_by_name(scene)
    assert min(p[0] for p in pts["Inner"]) == pytest.approx(0.0, abs=1e-6)
    assert min(p[0] for p in pts["ROOT"]) == pytest.approx(1000.0, abs=1e-6)
    assert scene.bounds is not None
    assert scene.bounds.min[0] == pytest.approx(0.0, abs=1e-6)
    assert scene.bounds.max[0] == pytest.approx(1000.0 + 10 * 0.0254, abs=1e-4)


def test_two_levels_deep_both_far_keep_leaf_in_place(tmp_path: pathlib.Path) -> None:
    """Two nested far definitions (1 km and 2 km) both cancel cleanly before Leaf."""
    b = create()
    with b.add_component_definition("Leaf") as leaf:
        leaf.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    with b.add_component_definition("Mid") as mid:
        mx = 2_000_000 * MM  # 2 km
        mid.add_face([(mx, 0, 0), (mx + 10, 0, 0), (mx + 10, 10, 0), (mx, 10, 0)])
        mid.add_instance(leaf, translation=(0, 0, 0))
    with b.add_component_definition("Outer") as outer:
        ox = 1_000_000 * MM  # 1 km
        outer.add_face([(ox, 0, 0), (ox + 10, 0, 0), (ox + 10, 10, 0), (ox, 10, 0)])
        outer.add_instance(mid, translation=(0, 0, 0))
    b.add_instance(outer, translation=(0, 0, 0))
    out = str(tmp_path / "two_levels_far.skp")
    b.save(out)

    skp = SkpFile.open(out)
    inst_pts = _instanced_world_points_by_name(skp.build_instanced_scene())
    baked_pts = _baked_world_points_by_def_name(skp.build_scene())

    assert min(p[0] for p in inst_pts["Leaf"]) == pytest.approx(0.0, abs=1e-6)
    assert min(p[0] for p in inst_pts["Mid"]) == pytest.approx(2000.0, abs=1e-6)
    assert min(p[0] for p in inst_pts["Outer"]) == pytest.approx(1000.0, abs=1e-6)
    for name in ("Leaf", "Mid", "Outer"):
        assert min(p[0] for p in inst_pts[name]) == pytest.approx(
            min(p[0] for p in baked_pts[name]), abs=1e-4
        )


def test_far_definition_with_rotation_and_scale_keeps_child_matching_baked(
    tmp_path: pathlib.Path,
) -> None:
    """A rotated and non-uniformly scaled far definition still places Inner identically to build_scene."""
    b = create()
    with b.add_component_definition("Inner") as inner:
        inner.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    with b.add_component_definition("Outer") as outer:
        ox = 1_000_000 * MM  # 1 km
        outer.add_face([(ox, 0, 0), (ox + 10, 0, 0), (ox + 10, 10, 0), (ox, 10, 0)])
        outer.add_instance(inner, translation=(5.0, 2.0, 0.0))
    # Rotate 90 degrees about SketchUp Z and scale (2, 3, 1), plus a translation.
    angle = math.pi / 2.0
    c, s = math.cos(angle), math.sin(angle)
    sx, sy, sz = 2.0, 3.0, 1.0
    rot_scale = (
        c * sx, -s * sy, 0.0,
        s * sx, c * sy, 0.0,
        0.0, 0.0, sz,
    )
    b.add_instance(outer, translation=(10.0, -4.0, 3.0), matrix3x3=rot_scale)
    out = str(tmp_path / "far_rot_scale.skp")
    b.save(out)

    skp = SkpFile.open(out)
    inst_pts = _instanced_world_points_by_name(skp.build_instanced_scene())
    baked_pts = _baked_world_points_by_def_name(skp.build_scene())

    for name in ("Inner", "Outer"):
        for axis in range(3):
            inst_vals = [p[axis] for p in inst_pts[name]]
            baked_vals = [p[axis] for p in baked_pts[name]]
            assert min(inst_vals) == pytest.approx(min(baked_vals), abs=1e-4)
            assert max(inst_vals) == pytest.approx(max(baked_vals), abs=1e-4)

    # Exact expected position for Inner's (0, 0, 0) corner:
    # Inner local (5, 2, 0) in -> rotated+scaled: (-2*3, 5*2, 0) = (-6, 10, 0)
    # + translation (10, -4, 3) = (4, 6, 3) in -> glTF Y-up metres: (4, 3, -6) * 0.0254
    expected_x = (10.0 - 2.0 * 3.0) * 0.0254
    expected_y = 3.0 * 0.0254
    expected_z = -(5.0 * 2.0 - 4.0) * 0.0254
    assert any(
        abs(p[0] - expected_x) < 1e-6
        and abs(p[1] - expected_y) < 1e-6
        and abs(p[2] - expected_z) < 1e-6
        for p in inst_pts["Inner"]
    )


def test_near_origin_instanced_glb_bytes_are_unchanged(tmp_path: pathlib.Path) -> None:
    """Near-origin nested definitions keep zero mesh_origin and identical GLB bytes."""
    pytest.importorskip("trimesh")
    b = create()
    with b.add_component_definition("Inner") as inner:
        inner.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    with b.add_component_definition("Outer") as outer:
        outer.add_face([(0, 0, 5), (10, 0, 5), (10, 10, 5), (0, 10, 5)])
        outer.add_instance(inner, translation=(2, 0, 0))
    b.add_instance(outer, translation=(0, 0, 0))
    skp_path = str(tmp_path / "near_nested.skp")
    b.save(skp_path)

    scene = SkpFile.open(skp_path).build_instanced_scene()
    assert scene.scene_hierarchy.mesh_origin == (0.0, 0.0, 0.0)
    assert all(n.mesh_origin == (0.0, 0.0, 0.0) for n in scene.scene_hierarchy.children)

    first = tmp_path / "near_a.glb"
    second = tmp_path / "near_b.glb"
    for out in (first, second):
        skp = SkpFile.open(skp_path)
        skp.parse()
        instanced_glb.export(skp, str(out), units="m")
    assert first.read_bytes() == second.read_bytes()


# ── Loose edges of far definitions ───────────────────────────────────────────

FAR_LOOSE_EDGES = pathlib.Path(__file__).parent / "fixtures" / "far_loose_edges_2017.skp"


def _instanced_loose_edges(scene):
    """World points of every placed loose-edge run and of its arc, as the
    node matrices place them."""
    resources = {r.id: r for r in scene.curve_resources}
    runs, arcs = [], []

    def place(world, points):
        return [
            tuple(
                world[i] * p[0] + world[4 + i] * p[1] + world[8 + i] * p[2] + world[12 + i]
                for i in range(3)
            )
            for p in points
        ]

    def walk(node, parent):
        world = _mul4(parent, node.matrix)
        if node.curve_resource_id is not None:
            resource = resources[node.curve_resource_id]
            assert resource.origin == node.mesh_origin
            for curve in resource.curves:
                runs.append(place(world, curve.points_m))
                if curve.arc is not None:
                    arcs.append(place(world, curve.arc["points"]))
        for child in node.children:
            walk(child, world)

    walk(scene.scene_hierarchy, IDENTITY_GLTF)
    return sorted(runs), sorted(arcs)


def test_loose_edges_of_far_definitions_are_where_the_baked_scene_puts_them() -> None:
    """far_loose_edges_2017.skp holds the same face, polyline and arc 1 km
    from the origin of a turned component and 2 km out in the model itself,
    plus a component with loose edges only. Mesh positions are stored relative
    to an origin that is in the node matrix, so the loose edges must be too."""
    baked = SkpFile.open(str(FAR_LOOSE_EDGES)).build_scene()
    scene = SkpFile.open(str(FAR_LOOSE_EDGES)).build_instanced_scene()

    runs, arcs = _instanced_loose_edges(scene)
    expected_runs = sorted([tuple(p) for p in c.points_m] for c in baked.curve_sets)
    expected_arcs = sorted([tuple(p) for p in c.arc["points"]] for c in baked.curve_sets if c.arc)

    assert (len(runs), len(arcs)) == (5, 2)
    for got, want in ((runs, expected_runs), (arcs, expected_arcs)):
        assert [len(points) for points in got] == [len(points) for points in want]
        for got_points, want_points in zip(got, want):
            for p, q in zip(got_points, want_points):
                assert p == pytest.approx(q, abs=2e-6)

    origins = {r.definition_name: r.origin for r in scene.curve_resources}
    assert origins["Lines only"] == (0.0, 0.0, 0.0)
    assert origins["Far part"][0] == pytest.approx(1000.0, abs=1.0)
    assert origins["ROOT_MODEL"][0] == pytest.approx(2000.0, abs=1.0)
