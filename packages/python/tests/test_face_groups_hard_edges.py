"""Regression test (#850): a vertex shared by two faces across a hard edge
must not average their normals when both faces project the same UV at that
corner (e.g. a corner at the definition's origin, where every face projects
to (0, 0)).
"""

from openskp._face_groups import FaceGroupContext, build_local_face_groups


class _FakeBuilder:
    def __init__(self, vertices, edges, faces):
        self.vertices = vertices
        self.edges = edges
        self.faces = faces


def _triangle_face(edge_loop, normal):
    return {
        "loops": [[(e, 1) for e in edge_loop]],
        "normal": normal,
        "material_id": None,
        "back_material_id": None,
        "uv_transform": None,
        "uv_transform_back": None,
    }


def test_hard_edge_corner_at_origin_does_not_average_normals():
    # Two right triangles meeting at a 90 degree hard edge along the origin.
    # Face A lies in the XY plane (normal +Z), face B in the XZ plane (normal -Y).
    # Both project the origin to UV (0, 0), so the shared corner must split
    # into one output vertex per face, each carrying only that face's normal.
    vertices = {
        0: (0.0, 0.0, 0.0),
        1: (10.0, 0.0, 0.0),
        2: (0.0, 10.0, 0.0),
        3: (0.0, 0.0, 10.0),
    }
    edges = {
        10: (0, 1), 11: (1, 2), 12: (2, 0),  # face A: 0 -> 1 -> 2 -> 0
        20: (0, 1), 21: (1, 3), 22: (3, 0),  # face B: 0 -> 1 -> 3 -> 0
    }
    faces = {
        1: _triangle_face((10, 11, 12), (0.0, 0.0, 1.0)),
        2: _triangle_face((20, 21, 22), (0.0, -1.0, 0.0)),
    }

    ctx = FaceGroupContext(
        material_id_to_name={},
        materials={},
        materials_by_folder={},
        texture_index_for=lambda tex, name: None,
        fallback_color=(200, 200, 200),
        definition_id=0,
    )
    groups = build_local_face_groups(_FakeBuilder(vertices, edges, faces), ctx)
    assert len(groups) == 1
    group = next(iter(groups.values()))

    n_verts = len(group["local_verts"])
    assert n_verts == 6, f"expected 6 vertices (origin split per face), got {n_verts}"

    origin_normals = [
        tuple(accum)
        for pos, accum in zip(group["local_verts"], group["normals_accum"])
        if pos == (0.0, 0.0, 0.0)
    ]
    assert len(origin_normals) == 2
    for accum in origin_normals:
        assert accum in ((0.0, 0.0, 1.0), (0.0, -1.0, 0.0)), (
            f"origin normal averaged across a hard edge: {accum}"
        )


def _box_faces():
    # A 10-unit cube at the origin: eight corners, six quad faces. Each
    # corner is shared by three faces that meet at hard edges.
    vertices = {
        0: (0.0, 0.0, 0.0), 1: (10.0, 0.0, 0.0), 2: (10.0, 10.0, 0.0), 3: (0.0, 10.0, 0.0),
        4: (0.0, 0.0, 10.0), 5: (10.0, 0.0, 10.0), 6: (10.0, 10.0, 10.0), 7: (0.0, 10.0, 10.0),
    }
    quads = [
        ((0, 3, 2, 1), (0.0, 0.0, -1.0)),  # bottom
        ((4, 5, 6, 7), (0.0, 0.0, 1.0)),   # top
        ((0, 1, 5, 4), (0.0, -1.0, 0.0)),  # front
        ((3, 7, 6, 2), (0.0, 1.0, 0.0)),   # back
        ((0, 4, 7, 3), (-1.0, 0.0, 0.0)),  # left
        ((1, 2, 6, 5), (1.0, 0.0, 0.0)),   # right
    ]
    edges = {}
    faces = {}
    for f_idx, (cycle, normal) in enumerate(quads):
        loop = []
        for i in range(4):
            eid = 100 * f_idx + i
            edges[eid] = (cycle[i], cycle[(i + 1) % 4])
            loop.append((eid, 1))
        faces[f_idx + 1] = {
            "loops": [loop],
            "normal": normal,
            "material_id": None,
            "back_material_id": None,
            "uv_transform": None,
            "uv_transform_back": None,
        }
    return vertices, edges, faces


def test_plain_box_has_24_vertices_with_face_normals():
    vertices, edges, faces = _box_faces()
    ctx = FaceGroupContext(
        material_id_to_name={},
        materials={},
        materials_by_folder={},
        texture_index_for=lambda tex, name: None,
        fallback_color=(200, 200, 200),
        definition_id=0,
    )
    groups = build_local_face_groups(_FakeBuilder(vertices, edges, faces), ctx)
    group = next(iter(groups.values()))

    n_verts = len(group["local_verts"])
    assert n_verts == 24, f"expected 24 vertices for a plain box, got {n_verts}"
    for accum in group["normals_accum"]:
        assert any(
            all(abs(a - b) < 1e-9 for a, b in zip(accum, f["normal"]))
            for f in faces.values()
        ), f"vertex normal is not a single face normal: {tuple(accum)}"
