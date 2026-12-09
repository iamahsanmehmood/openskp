"""Regression tests for #831:
1. SketchUp 3, 4 and 5 component definitions with rendered CDib thumbnail
   images (and non-zero SketchUp 3 inline thumbnail camera coordinates) must
   consume the thumbnail completely and read all trailing root geometry.
2. When a classic file declares root entities (root_count > 0) and zero of
   them can be parsed, raise SkpParseError instead of silently returning an
   empty model.
"""
from __future__ import annotations

import pathlib

import pytest

from openskp import SkpFile, SkpParseError, create

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("filename", "expected_version"),
    [
        ("legacy_v3_def_thumbnail.skp", "{3.0.1}"),
        ("legacy_v4_def_thumbnail.skp", "{4.0.1}"),
        ("legacy_v5_def_thumbnail.skp", "{5.0.1}"),
    ],
)
def test_legacy_v345_definition_thumbnail_reads_root_geometry(
    filename: str, expected_version: str
) -> None:
    skp = SkpFile.open(FIXTURES / filename)
    model = skp.parse()

    assert model.version == expected_version
    assert model.unread_root_entities == 0
    assert len(model.definitions) == 1
    tile = next(iter(model.definitions.values()))
    assert tile.name == "Tile"
    assert len(tile.faces) == 1
    assert len(tile.edges) == 4
    assert len(model.root.faces) == 6
    assert len(model.root.edges) == 24
    assert len(model.root.vertices) == 24
    assert len(model.root.instances) == 1

    scene = skp.build_scene()
    assert scene.unread_root_entities == 0
    assert len(scene.surface_primitives) > 0
    instanced = skp.build_instanced_scene()
    assert instanced.unread_root_entities == 0
    assert len(instanced.mesh_resources) > 0


def test_unreadable_first_root_entity_raises_instead_of_empty_model(
    tmp_path: pathlib.Path,
) -> None:
    builder = create()
    builder.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    raw = bytearray(builder.to_bytes())

    idx = raw.find(b"CEdge")
    assert idx >= 6 and raw[idx - 6 : idx - 4] == b"\xff\xff"
    raw[idx - 6 : idx - 4] = b"\xfe\x7e"

    broken = tmp_path / "broken_root.skp"
    broken.write_bytes(raw)
    skp = SkpFile.open(broken)

    with pytest.raises(SkpParseError, match="root entity list unreadable"):
        skp.parse()
    with pytest.raises(SkpParseError, match="root entity list unreadable"):
        skp.build_scene()
    with pytest.raises(SkpParseError, match="root entity list unreadable"):
        skp.build_instanced_scene()
