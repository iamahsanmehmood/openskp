"""Regression tests for hosts without ``mapbox_earcut`` (FreeCAD's bundled
Python, reported on freecad-openskp#3, and any environment where the compiled
``mapbox_earcut`` wheel is not installed).

``mapbox_earcut`` is a compiled dependency, and ``_core`` used to import it
at the top of the module - so ``import openskp`` itself raised
``ModuleNotFoundError`` in an interpreter that couldn't install it, even for
callers that only parse and never triangulate. It is optional: parsing and
everything else works, and when ``mapbox_earcut`` is absent,
``_core.triangulate_face_3d`` uses the bundled dependency-free pure-Python
Mapbox Earcut port (``openskp._earcut``) instead of a convex-only triangle
fan, so concave and multi-hole faces still triangulate to their exact area.
"""
from __future__ import annotations

import math
import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

import openskp
from openskp import _core
from openskp.quantities import quantities
from openskp.scene import INCHES_TO_M, world_positions

# A U-shaped (concave) outline, counter-clockwise, in the z=0 plane: a 6x4
# block with a 2x2 notch cut from the top, area 20. No single vertex sees the
# whole outline, so a fan over it overlaps itself (absolute areas sum to 28).
U_VERTICES = {
    1: (0.0, 0.0, 0.0),
    2: (6.0, 0.0, 0.0),
    3: (6.0, 4.0, 0.0),
    4: (4.0, 4.0, 0.0),
    5: (4.0, 2.0, 0.0),
    6: (2.0, 2.0, 0.0),
    7: (2.0, 4.0, 0.0),
    8: (0.0, 4.0, 0.0),
}
U_LOOP = [1, 2, 3, 4, 5, 6, 7, 8]
U_AREA = 20.0

FIXTURES_DIR = pathlib.Path(__file__).parent / "fixtures"


def _abs_area_sum(triangles, vertices=U_VERTICES):
    total = 0.0
    for tri in triangles:
        (x1, y1, _), (x2, y2, _), (x3, y3, _) = (vertices[v] for v in tri)
        total += abs((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)) / 2
    return total


def _signed_area_sum(triangles, vertices=U_VERTICES):
    total = 0.0
    for tri in triangles:
        (x1, y1, _), (x2, y2, _), (x3, y3, _) = (vertices[v] for v in tri)
        total += ((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)) / 2
    return total


def _scene_front_area_m2(scene) -> float:
    total = 0.0
    for prim in scene.surface_primitives:
        pos = world_positions(prim)
        idx = prim.indices
        back = set(prim.back_triangles)
        for t in range(len(idx) // 3):
            if t in back:
                continue
            ia, ib, ic = idx[3 * t] * 3, idx[3 * t + 1] * 3, idx[3 * t + 2] * 3
            ux, uy, uz = pos[ib] - pos[ia], pos[ib + 1] - pos[ia + 1], pos[ib + 2] - pos[ia + 2]
            vx, vy, vz = pos[ic] - pos[ia], pos[ic + 1] - pos[ia + 1], pos[ic + 2] - pos[ia + 2]
            cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            total += 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)
    return total


def test_import_and_parse_work_without_mapbox_earcut(tmp_path):
    # A real import failure, not a patched attribute: block the module in a
    # fresh interpreter and exercise both parsing and scene building.
    src = pathlib.Path(openskp.__file__).resolve().parent.parent
    script = textwrap.dedent(
        f"""
        import math, sys
        sys.modules["mapbox_earcut"] = None  # makes `import mapbox_earcut` raise ImportError
        import openskp
        from openskp import create, SkpFile
        from openskp.scene import INCHES_TO_M

        b = create()
        b.add_face([(0, 0, 0), (6, 0, 0), (6, 4, 0), (4, 4, 0), (4, 2, 0), (2, 2, 0), (2, 4, 0), (0, 4, 0)])
        path = {str(tmp_path / "concave.skp")!r}
        b.save(path)

        model = SkpFile.open(path).parse()
        assert len(model.root.faces) >= 1
        assert openskp._core.mapbox_earcut is None

        # The mesh path triangulates the concave face accurately via openskp._earcut.
        scene = SkpFile.open(path).build_scene()
        assert scene.surface_primitives
        area_m2 = 0.0
        tris = 0
        for prim in scene.surface_primitives:
            pos, idx = prim.positions, prim.indices
            tris += len(idx) // 3
            for t in range(0, len(idx), 3):
                ia, ib, ic = idx[t] * 3, idx[t + 1] * 3, idx[t + 2] * 3
                ux, uy, uz = pos[ib] - pos[ia], pos[ib + 1] - pos[ia + 1], pos[ib + 2] - pos[ia + 2]
                vx, vy, vz = pos[ic] - pos[ia], pos[ic + 1] - pos[ia + 1], pos[ic + 2] - pos[ia + 2]
                cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                area_m2 += 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)
        area_in2 = area_m2 / (INCHES_TO_M * INCHES_TO_M)
        assert tris == 6
        assert math.isclose(area_in2, 20.0, rel_tol=1e-4), area_in2
        print("OK")
        """
    )
    env = dict(os.environ, PYTHONPATH=str(src))
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_missing_earcut_triangulates_concave_outline_accurately(monkeypatch):
    monkeypatch.setattr(_core, "mapbox_earcut", None)

    triangles = _core.triangulate_face_3d(U_VERTICES, [U_LOOP], (0, 0, 1))

    assert len(triangles) == 6
    assert _abs_area_sum(triangles) == pytest.approx(U_AREA)
    assert _signed_area_sum(triangles) == pytest.approx(U_AREA)


def test_missing_earcut_cuts_multiple_holes_and_exercises_z_order_hash(monkeypatch):
    monkeypatch.setattr(_core, "mapbox_earcut", None)

    # 120-vertex concave star with 3 20-vertex circular holes (180 vertices
    # total, >80 threshold so the Morton z-order spatial index runs).
    verts = {}
    vid = 1
    outer_loop = []
    n_pts = 120
    for k in range(n_pts):
        ang = 2.0 * math.pi * k / n_pts
        r = 100.0 if (k % 2 == 0) else 70.0
        verts[vid] = (r * math.cos(ang), r * math.sin(ang), 0.0)
        outer_loop.append(vid)
        vid += 1

    hole_loops = []
    for cx, cy in [(-25.0, 0.0), (25.0, 0.0), (0.0, 25.0)]:
        hloop = []
        for k in range(20):
            ang = 2.0 * math.pi * k / 20
            verts[vid] = (cx + 8.0 * math.cos(ang), cy + 8.0 * math.sin(ang), 0.0)
            hloop.append(vid)
            vid += 1
        hole_loops.append(hloop)

    def ring_area(loop):
        s = 0.0
        for i in range(len(loop)):
            x1, y1, _ = verts[loop[i]]
            x2, y2, _ = verts[loop[(i + 1) % len(loop)]]
            s += x1 * y2 - x2 * y1
        return abs(s) * 0.5

    expected_area = ring_area(outer_loop) - sum(ring_area(h) for h in hole_loops)
    triangles = _core.triangulate_face_3d(verts, [outer_loop, *hole_loops], (0.0, 0.0, 1.0))

    assert len(triangles) == 180 - 2 + 2 * 3
    assert _abs_area_sum(triangles, verts) == pytest.approx(expected_area, rel=1e-9)
    assert _signed_area_sum(triangles, verts) == pytest.approx(expected_area, rel=1e-9)


@pytest.mark.parametrize(
    "fixture_name",
    ["gondola_v20.skp", "capilla_quiroz_v17.skp", "Untitled.skp"],
)
def test_missing_earcut_matches_quantities_on_real_fixtures(monkeypatch, fixture_name):
    monkeypatch.setattr(_core, "mapbox_earcut", None)
    path = FIXTURES_DIR / fixture_name
    skp = openskp.SkpFile.open(str(path))
    model = skp.parse()
    qty_area = sum(r.face_area_sq_m for r in quantities(model, by="component").rows)
    scene_area = _scene_front_area_m2(skp.build_scene())

    assert scene_area == pytest.approx(qty_area, rel=1e-4)
    # Sanity check: inches-to-metres constant matches what quantities uses.
    assert INCHES_TO_M == 0.0254


def test_installed_earcut_still_triangulates_the_concave_outline_correctly():
    # With the dependency present the result must be a true triangulation of
    # the U, not an overlapping fan.
    pytest.importorskip("mapbox_earcut")
    triangles = _core.triangulate_face_3d(U_VERTICES, [U_LOOP], (0, 0, 1))
    assert len(triangles) == 6
    assert _abs_area_sum(triangles) == U_AREA
