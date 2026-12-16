"""End-to-end writer -> scene triangulation area checks for concave and
multi-hole faces (Part of #285).
"""

from __future__ import annotations

import math

import pytest

from openskp import SkpFile, _core, create

INCH_TO_M = 0.0254
SQ_IN_PER_SQ_M = 1.0 / (INCH_TO_M * INCH_TO_M)


def _tilted_pt(x: float, y: float) -> tuple[float, float, float]:
    s2 = 1.0 / math.sqrt(2.0)
    s6 = 1.0 / math.sqrt(6.0)
    return (150.0 + x * s2 + y * s6, 150.0 - x * s2 + y * s6, 30.0 - 2.0 * y * s6)


CASES = [
    (
        "L_shape",
        [(0, 0, 0), (20, 0, 0), (20, 10, 0), (10, 10, 0), (10, 20, 0), (0, 20, 0)],
        [],
        4,
        300.0,
    ),
    (
        "U_shape",
        [
            (0, 0, 0),
            (30, 0, 0),
            (30, 20, 0),
            (23, 20, 0),
            (23, 5, 0),
            (7, 5, 0),
            (7, 20, 0),
            (0, 20, 0),
        ],
        [],
        6,
        360.0,
    ),
    (
        "Comb_5tooth",
        [
            (0, 0, 0),
            (54, 0, 0),
            (54, 20, 0),
            (48, 20, 0),
            (48, 6, 0),
            (42, 6, 0),
            (42, 20, 0),
            (36, 20, 0),
            (36, 6, 0),
            (30, 6, 0),
            (30, 20, 0),
            (24, 20, 0),
            (24, 6, 0),
            (18, 6, 0),
            (18, 20, 0),
            (12, 20, 0),
            (12, 6, 0),
            (6, 6, 0),
            (6, 20, 0),
            (0, 20, 0),
        ],
        [],
        18,
        744.0,
    ),
    (
        "Rect_3holes",
        [(0, 0, 0), (100, 0, 0), (100, 60, 0), (0, 60, 0)],
        [
            [(8, 8, 0), (28, 8, 0), (28, 23, 0), (8, 23, 0)],
            [(40, 12, 0), (58, 12, 0), (58, 32, 0), (40, 32, 0)],
            [(72, 38, 0), (87, 38, 0), (87, 50, 0), (72, 50, 0)],
        ],
        20,
        5160.0,
    ),
    (
        "L_3holes",
        [(0, 0, 0), (100, 0, 0), (100, 50, 0), (50, 50, 0), (50, 100, 0), (0, 100, 0)],
        [
            [(10, 10, 0), (20, 10, 0), (20, 20, 0), (10, 20, 0)],
            [(65, 15, 0), (77, 15, 0), (77, 23, 0), (65, 23, 0)],
            [(15, 65, 0), (25, 65, 0), (25, 77, 0), (15, 77, 0)],
        ],
        22,
        7184.0,
    ),
    (
        "U_3holes",
        [
            (0, 0, 0),
            (100, 0, 0),
            (100, 80, 0),
            (70, 80, 0),
            (70, 30, 0),
            (30, 30, 0),
            (30, 80, 0),
            (0, 80, 0),
        ],
        [
            [(10, 45, 0), (20, 45, 0), (20, 65, 0), (10, 65, 0)],
            [(40, 10, 0), (60, 10, 0), (60, 20, 0), (40, 20, 0)],
            [(80, 45, 0), (90, 45, 0), (90, 65, 0), (80, 65, 0)],
        ],
        24,
        5400.0,
    ),
    (
        "Tilted_U_hole",
        [
            _tilted_pt(x, y)
            for x, y in [
                (0, 0),
                (40, 0),
                (40, 30),
                (28, 30),
                (28, 12),
                (12, 12),
                (12, 30),
                (0, 30),
            ]
        ],
        [[_tilted_pt(x, y) for x, y in [(4, 3), (10, 3), (10, 9), (4, 9)]]],
        12,
        876.0,
    ),
]


def _surface_tris_and_area_sq_in(scene) -> tuple[int, float]:
    tris = 0
    area_m2 = 0.0
    for prim in scene.surface_primitives:
        pos = prim.positions
        idx = prim.indices
        tris += len(idx) // 3
        for t in range(0, len(idx), 3):
            ia, ib, ic = idx[t] * 3, idx[t + 1] * 3, idx[t + 2] * 3
            ux, uy, uz = (
                pos[ib] - pos[ia],
                pos[ib + 1] - pos[ia + 1],
                pos[ib + 2] - pos[ia + 2],
            )
            vx, vy, vz = (
                pos[ic] - pos[ia],
                pos[ic + 1] - pos[ia + 1],
                pos[ic + 2] - pos[ia + 2],
            )
            cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            area_m2 += 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)
    return tris, area_m2 * SQ_IN_PER_SQ_M


@pytest.mark.parametrize("use_compiled_earcut", [True, False], ids=["compiled", "pure_python"])
@pytest.mark.parametrize(
    "name,outer,holes,expected_tris,expected_area", CASES, ids=[c[0] for c in CASES]
)
def test_concave_and_multi_hole_face_area(
    monkeypatch,
    use_compiled_earcut,
    name,
    outer,
    holes,
    expected_tris,
    expected_area,
    tmp_path,
):
    if use_compiled_earcut:
        pytest.importorskip("mapbox_earcut")
    else:
        monkeypatch.setattr(_core, "mapbox_earcut", None)
    builder = create()
    builder.add_face(outer, holes=holes)
    out = tmp_path / f"{name}.skp"
    builder.save(str(out))

    scene = SkpFile.open(str(out)).build_scene()
    tris, area_in2 = _surface_tris_and_area_sq_in(scene)

    assert tris == expected_tris
    assert math.isclose(area_in2, expected_area, rel_tol=1e-4, abs_tol=1e-2)
