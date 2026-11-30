"""A texture painted on both sides of a face keeps each side's placement.

SketchUp positions a texture separately on the front and the back of a face.
When both sides carry the same textured material but the back was
positioned differently, ``build_scene`` used to emit the face once as a
double-sided set with the front UVs only, so the back showed the front's
placement (e.g. a sign mirrored, or a photo shifted). The back must use its
own placement, exactly as pinned.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openskp import SkpFile
from openskp.create import create
from openskp.create_vff import create as create_vff

TEXTURE = Path(__file__).parent / "fixtures" / "vff_writer" / "tex.png"

# A vertical 10" x 10" quad in the XZ plane.
QUAD = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 0.0, 10.0), (0.0, 0.0, 10.0)]
FRONT_PINS = [(QUAD[0], (0.0, 0.0)), (QUAD[1], (1.0, 0.0)), (QUAD[3], (0.0, 1.0))]
# The back is placed to read correctly from behind: u runs the other way.
BACK_PINS = [(QUAD[1], (0.0, 0.0)), (QUAD[0], (1.0, 0.0)), (QUAD[2], (0.0, 1.0))]
EXPECTED_FRONT = {(0, 0): (0.0, 0.0), (10, 0): (1.0, 0.0), (10, 10): (1.0, 1.0), (0, 10): (0.0, 1.0)}
EXPECTED_BACK = {(0, 0): (1.0, 0.0), (10, 0): (0.0, 0.0), (10, 10): (0.0, 1.0), (0, 10): (1.0, 1.0)}


def _uvs_by_side(scene) -> dict[str, dict[tuple[int, int], tuple[float, float]]]:
    """(x, z) in inches -> (u, v) for each emitted side of the quad."""
    sides: dict[str, dict[tuple[int, int], tuple[float, float]]] = {"front": {}, "back": {}}
    for prim in scene.glb_primitives:
        back = set(prim.back_triangles)
        for tri in range(len(prim.indices) // 3):
            side = sides["back" if tri in back else "front"]
            for k in range(3):
                i = prim.indices[3 * tri + k]
                # glb_primitives are Y-up metres: (x, z_skp, -y_skp).
                x = round(prim.positions[3 * i] / 0.0254)
                z = round(prim.positions[3 * i + 1] / 0.0254)
                side[(x, z)] = (round(prim.uvs[2 * i], 6), round(prim.uvs[2 * i + 1], 6))
    return sides


@pytest.mark.parametrize("factory", [create, create_vff], ids=["classic", "vff"])
def test_back_side_keeps_its_own_texture_placement(tmp_path: Path, factory) -> None:
    builder = factory()
    texture = builder.add_texture_material("Sign", str(TEXTURE), 10.0, 10.0)
    builder.add_face(
        QUAD, material=texture, back_material=texture,
        front_uv=FRONT_PINS, back_uv=BACK_PINS,
    )
    path = tmp_path / "sign.skp"
    path.write_bytes(builder.to_bytes())

    sides = _uvs_by_side(SkpFile.open(str(path)).build_scene())

    assert sides["front"] == EXPECTED_FRONT
    assert sides["back"] == EXPECTED_BACK


@pytest.mark.parametrize("factory", [create, create_vff], ids=["classic", "vff"])
def test_same_placement_on_both_sides_stays_one_double_sided_set(tmp_path: Path, factory) -> None:
    builder = factory()
    texture = builder.add_texture_material("Sign", str(TEXTURE), 10.0, 10.0)
    builder.add_face(
        QUAD, material=texture, back_material=texture,
        front_uv=FRONT_PINS, back_uv=FRONT_PINS,
    )
    path = tmp_path / "same.skp"
    path.write_bytes(builder.to_bytes())

    scene = SkpFile.open(str(path)).build_scene()
    assert len(scene.glb_primitives) == 1
    assert all(len(prim.back_triangles) == 0 for prim in scene.glb_primitives)
    assert scene.gltf_materials[scene.glb_primitives[0].material_index].get("doubleSided")
