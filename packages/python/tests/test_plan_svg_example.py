"""Regression tests for examples/python/plan_svg.py on far-from-origin models."""

from __future__ import annotations

import importlib.util
import pathlib
import re
import xml.etree.ElementTree as ET

from openskp import SkpFile, create

ROOT = pathlib.Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("plan_svg", ROOT / "examples/python/plan_svg.py")
assert SPEC is not None and SPEC.loader is not None
plan_svg_mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan_svg_mod)

MM_TO_IN = 1.0 / 25.4
M_TO_IN = 1000.0 * MM_TO_IN


def _add_box(def_builder, size_m: float) -> None:
    s = size_m * M_TO_IN
    def_builder.add_face([(0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0)])
    def_builder.add_face([(0, 0, s), (s, 0, s), (s, s, s), (0, s, s)])
    def_builder.add_face([(0, 0, 0), (s, 0, 0), (s, 0, s), (0, 0, s)])
    def_builder.add_face([(0, s, 0), (0, s, s), (s, s, s), (s, s, 0)])
    def_builder.add_face([(0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0)])
    def_builder.add_face([(s, 0, 0), (s, s, 0), (s, s, s), (s, 0, s)])


def _two_box_scene(tmp_path: pathlib.Path, name: str, x1_m: float, x2_m: float, size_m: float = 10.0):
    b = create()
    tag_a = b.add_layer("BoxA")
    tag_b = b.add_layer("BoxB")
    with b.add_component_definition("UnitBox") as box_def:
        _add_box(box_def, size_m)
    b.add_instance(box_def, name="First", layer=tag_a, translation=(x1_m * M_TO_IN, 0.0, 0.0))
    b.add_instance(box_def, name="Second", layer=tag_b, translation=(x2_m * M_TO_IN, 0.0, 0.0))
    out = tmp_path / f"{name}.skp"
    b.save(str(out))
    return SkpFile.open(str(out)).build_scene()


def _fill_path_xs(svg_text: str) -> list[list[float]]:
    root = ET.fromstring(svg_text)
    ns = {"svg": "http://www.w3.org/2000/svg"}
    groups: list[list[float]] = []
    for path in root.findall("svg:path", ns):
        if path.attrib.get("fill") == "none":
            continue
        xs = [float(x) for x, _ in re.findall(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", path.attrib["d"])]
        if xs:
            groups.append(xs)
    return groups


def test_plan_svg_separates_two_far_boxes_by_origin(tmp_path: pathlib.Path):
    """Two boxes at x = 150 m and x = 400 m must render on opposite sides of the SVG,
    not on top of each other at the origin."""
    scene = _two_box_scene(tmp_path, "two_far", 150.0, 400.0, size_m=10.0)
    origins = {p.origin for p in scene.glb_primitives}
    assert any(o[0] >= 150.0 for o in origins)
    assert any(o[0] >= 400.0 for o in origins)

    svg = plan_svg_mod.plan_svg(scene)
    groups = _fill_path_xs(svg)
    assert len(groups) >= 2
    min_center = min(sum(xs) / len(xs) for xs in groups)
    max_center = max(sum(xs) / len(xs) for xs in groups)
    # Page width is 800 with 20px margin; the two 10 m boxes 250 m apart must
    # sit near the left and right edges, separated by > 650 px.
    assert max_center - min_center > 650.0


def test_plan_svg_is_translation_invariant_for_far_models(tmp_path: pathlib.Path):
    """Shifting a two-box model past the 100 m per-mesh origin threshold produces
    the exact same top-down SVG plan."""
    near_svg = plan_svg_mod.plan_svg(_two_box_scene(tmp_path, "near", 0.0, 25.0, size_m=5.0))
    far_svg = plan_svg_mod.plan_svg(_two_box_scene(tmp_path, "far", 150.0, 175.0, size_m=5.0))
    very_far_svg = plan_svg_mod.plan_svg(
        _two_box_scene(tmp_path, "very_far", 3_000_000.0, 3_000_025.0, size_m=5.0)
    )
    assert far_svg == near_svg
    assert very_far_svg == near_svg
