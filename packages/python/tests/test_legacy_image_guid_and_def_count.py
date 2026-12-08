"""Regression tests for #853:
1. Pre-2014 classic CImage records carry no 16-byte GUID (and SketchUp 3/4
   CImage records carry no source path string either), matching the version
   rules already used for CComponentInstance and CGroup.
2. A classic file whose declared definition count exceeds the definitions that
   actually follow (e.g. count 4 followed by 3 definitions and then the root
   entity count) stops at the end of the definitions instead of misreading the
   root count as a back-reference.
"""
from __future__ import annotations

import pathlib
import struct

from openskp import SkpFile, create

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _patch_def_count(raw: bytes, delta: int = 1) -> bytes:
    """Increment the u32 definition count immediately before the first
    CComponentDefinition class declaration by *delta*."""
    idx = raw.find(b"CComponentDefinition")
    assert idx >= 10
    decl_pos = idx - 6
    assert raw[decl_pos:decl_pos + 2] == b"\xff\xff"
    cnt_pos = decl_pos - 4
    old_cnt = struct.unpack_from("<I", raw, cnt_pos)[0]
    patched = bytearray(raw)
    struct.pack_into("<I", patched, cnt_pos, old_cnt + delta)
    return bytes(patched)


def test_legacy_v8_image_without_guid_parses_all_trailing_root_entities():
    """SketchUp 8 CImage has no 16-byte GUID; reading one would corrupt the
    following root quad and component instance."""
    model = SkpFile.open(FIXTURES / "legacy_v8_image.skp").parse()

    assert model.unread_root_entities == 0
    assert len(model.definitions) == 2
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 2
    box = next(d for d in model.definitions.values() if d.name == "BoxA")
    assert len(box.faces) == 1
    assert len(box.edges) == 4


def test_legacy_v4_image_without_path_or_guid_parses_all_root_entities():
    """SketchUp 4 CImage omits both the source path string and the 16-byte GUID."""
    model = SkpFile.open(FIXTURES / "legacy_v4_image.skp").parse()

    assert model.unread_root_entities == 0
    assert len(model.definitions) == 2
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 2


def test_definition_count_one_too_high_still_parses_all_definitions_and_root(tmp_path):
    """Declaring 4 definitions when 3 follow must stop before the root entity count."""
    builder = create()
    defs = []
    for name in ("DefA", "DefB", "DefC"):
        with builder.add_component_definition(name) as comp:
            comp.add_face([(0, 0, 0), (5, 0, 0), (5, 5, 0), (0, 5, 0)])
            defs.append(comp)
    builder.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    for idx, comp in enumerate(defs):
        builder.add_instance(comp, translation=(idx * 20.0, 0.0, 0.0))

    patched = _patch_def_count(builder.to_bytes(), delta=1)
    path = tmp_path / "def_count_plus_one.skp"
    path.write_bytes(patched)

    model = SkpFile.open(path).parse()

    assert model.unread_root_entities == 0
    assert sorted(d.name for d in model.definitions.values()) == ["DefA", "DefB", "DefC"]
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 3


def test_v8_image_combined_with_overstated_definition_count(tmp_path):
    """Both #853 cases together on a real SketchUp 8 file."""
    raw = (FIXTURES / "legacy_v8_image.skp").read_bytes()
    path = tmp_path / "v8_both.skp"
    path.write_bytes(_patch_def_count(raw, delta=1))

    model = SkpFile.open(path).parse()

    assert model.unread_root_entities == 0
    assert len(model.definitions) == 2
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 2
