"""The UVs of a projected texture run in the plane it is projected from (#954).

``build_scene`` used to lay every texture out on the face's own plane, so a
texture projected onto a sloped or curved surface came out stretched, and no
longer met at the edges between faces.
"""

from __future__ import annotations

import struct
from dataclasses import replace
from pathlib import Path

import pytest

from openskp import SkpFile
from openskp._vff_writer.archive import build_skp, entries_of
from openskp.create import create
from openskp.create_vff import create as create_vff

TEXTURE = Path(__file__).parent / "fixtures" / "vff_writer" / "tex.png"
IDENTITY = struct.pack("<9d", 1, 0, 0, 0, 1, 0, 0, 0, 1)

# A roof of two slopes that share the ridge y = 5, z = 5.
SOUTH = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 5.0, 5.0), (0.0, 5.0, 5.0)]
NORTH = [(0.0, 5.0, 5.0), (10.0, 5.0, 5.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]


def _pins(quad):
    return [(quad[0], (0.0, 0.0)), (quad[1], (1.0, 0.0)), (quad[3], (0.0, 1.0))]


def _project_front(data: bytes, matrix: bytes, direction) -> bytes:
    """Turn the front texture stored with *matrix* into one projected along
    *direction*. The writers cannot make one, so the record is patched."""
    at = data.index(matrix)
    vector = struct.pack("<3d", *direction)
    out = bytearray(data)
    out[at:at + 72] = IDENTITY
    if data[at - 6:at - 4] == bytes.fromhex("1527"):  # 2021+: 1427 flags, 1527 matrix, 1627 vector
        assert data[at - 16:at - 14] == bytes.fromhex("1427")
        assert data[at + 72:at + 74] == bytes.fromhex("1627")
        out[at - 10] |= 2
        out[at + 78:at + 102] = vector
    else:  # classic CFaceTextureCoords: 24 floats, front pins, back pins, both flags
        out[at + 72:at + 96] = vector
        pos = at + 192
        for _ in range(2):
            pos += 4 + 32 * struct.unpack_from("<I", data, pos)[0]
        out[pos] |= 2
    return bytes(out)


def _roof(tmp_path: Path, factory, direction, back=False) -> SkpFile:
    builder = factory()
    texture = builder.add_texture_material("Map", str(TEXTURE), 10.0, 10.0)
    for quad in (SOUTH, NORTH):
        sides = {"back_material": texture, "back_uv": _pins(quad)} if back else {}
        builder.add_face(quad, material=texture, front_uv=_pins(quad), **sides)
    path = tmp_path / "roof.skp"
    path.write_bytes(builder.to_bytes())
    matrices = [
        struct.pack("<9d", *face.uv_transform)
        for face in SkpFile.open(path).parse().root.faces.values()
    ]
    data = path.read_bytes()
    for matrix in matrices:
        if factory is create_vff:
            entries = entries_of(data)
            model = entries[-1]
            entries[-1] = replace(model, data=_project_front(model.data, matrix, direction))
            data = build_skp(data[: data.index(b"PK\x03\x04")], entries)
        else:
            data = _project_front(data, matrix, direction)
    path.write_bytes(data)
    return SkpFile.open(path)


def _uvs(scene, back=False):
    """(x, y) in inches -> the UVs emitted there."""
    out: dict = {}
    for prim in scene.glb_primitives:
        for tri in range(len(prim.indices) // 3):
            if (tri in set(prim.back_triangles)) != back:
                continue
            for i in prim.indices[3 * tri:3 * tri + 3]:
                # glb_primitives are Y-up metres: (x, z_skp, -y_skp).
                key = (round(prim.positions[3 * i] / 0.0254), round(-prim.positions[3 * i + 2] / 0.0254))
                out.setdefault(key, set()).add((round(prim.uvs[2 * i], 6), round(prim.uvs[2 * i + 1], 6)))
    return out


FROM_ABOVE = {(x, y): {(x / 10, y / 10)} for x in (0, 10) for y in (0, 5, 10)}


@pytest.mark.parametrize("direction", [(0.0, 0.0, 1.0), (0.0, 0.0, 2.0)], ids=["unit", "longer"])
@pytest.mark.parametrize("factory", [create, create_vff], ids=["classic", "vff"])
def test_projected_texture_runs_on_across_the_ridge(tmp_path: Path, factory, direction) -> None:
    assert _uvs(_roof(tmp_path, factory, direction).build_scene()) == FROM_ABOVE


@pytest.mark.parametrize("factory", [create, create_vff], ids=["classic", "vff"])
def test_back_that_is_not_projected_keeps_the_face_plane(tmp_path: Path, factory) -> None:
    skp = _roof(tmp_path, factory, (0.0, 0.0, 1.0), back=True)
    scene = skp.build_scene()
    assert _uvs(scene) == FROM_ABOVE
    back = _uvs(scene, back=True)
    # Each slope is pinned from its lower-left to its upper-right corner.
    assert back[(0, 0)] == {(0.0, 0.0)}
    assert back[(10, 5)] == {(1.0, 1.0), (1.0, 0.0)}
