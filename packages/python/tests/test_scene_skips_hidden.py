"""``build_scene`` leaves out what SketchUp itself does not draw.

A face or a group/component placement with SketchUp's own *Hide* flag is not
shown in SketchUp, so it should not appear in a baked scene (and so in any
GLB/OBJ/STL/... export) either - a hidden reference plane used to line up a
photo texture is the common real-world case. ``include_hidden=True`` keeps
the previous behaviour.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openskp import SkpFile
from openskp.create import create
from openskp.create_vff import create as create_vff

FIXTURES = Path(__file__).parent / "fixtures"

QUAD = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]


def _lifted(z: float):
    return [(x, y, z) for x, y, _ in QUAD]


def _write(tmp_path: Path, factory) -> Path:
    builder = factory()
    # Groups first: the classic writer needs every definition declared
    # before the first root face.
    with builder.add_group("Visible group", translation=(0.0, 0.0, 0.0)) as group:
        group.add_face(_lifted(20.0))
    with builder.add_group("Hidden group", translation=(0.0, 0.0, 0.0), hidden=True) as group:
        group.add_face(_lifted(30.0))
    builder.add_face(_lifted(0.0))
    builder.add_face(_lifted(10.0), hidden=True)
    path = tmp_path / f"hidden_{factory.__module__.rsplit('.', 1)[-1]}.skp"
    path.write_bytes(builder.to_bytes())
    return path


def _heights_in_inches(scene) -> set[float]:
    # glb_primitives are Y-up metres; the quads above sit at whole inches.
    return {
        round(prim.positions[i + 1] / 0.0254, 3)
        for prim in scene.glb_primitives
        for i in range(0, len(prim.positions), 3)
    }


@pytest.mark.parametrize("factory", [create, create_vff], ids=["classic", "vff"])
def test_hidden_faces_and_groups_are_not_baked(tmp_path: Path, factory) -> None:
    skp = SkpFile.open(str(_write(tmp_path, factory)))
    model = skp.parse()
    assert sum(face.hidden for face in model.root.faces.values()) == 1

    assert _heights_in_inches(skp.build_scene()) == {0.0, 20.0}
    assert _heights_in_inches(skp.build_scene(include_hidden=True)) == {0.0, 10.0, 20.0, 30.0}


@pytest.mark.parametrize("name", ["instanced_hidden_classic.skp", "instanced_hidden_vff.skp"])
def test_hidden_placements_are_not_baked(name: str) -> None:
    skp = SkpFile.open(str(FIXTURES / name))
    shown = skp.build_scene()
    everything = skp.build_scene(include_hidden=True)

    def triangles(scene) -> int:
        return sum(len(prim.indices) for prim in scene.glb_primitives) // 3

    def placements(node) -> int:
        return len(node.children) + sum(placements(child) for child in node.children)

    assert placements(shown.scene_hierarchy) < placements(everything.scene_hierarchy)
    assert triangles(shown) < triangles(everything)
