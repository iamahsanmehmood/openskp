"""A classic text label anchored to an entity nothing has referenced yet carries
that entity inside its own record."""

from __future__ import annotations

import struct

from openskp import SkpFile
from openskp.create import create


def _find(data: bytes, needle: bytes) -> int:
    i = data.find(needle)
    assert i != -1, "record not found"
    return i


def test_text_reads_an_anchor_face_written_inside_the_label(tmp_path):
    builder = create()
    builder.add_face(
        [
            (0.0, 0.0, 0.0),
            (10.0, 0.0, 0.0),
            (10.0, 10.0, 0.0),
            (0.0, 10.0, 0.0),
        ],
    )
    builder.add_text("Anchored", (7.0, 8.0, 9.0), (1.0, 2.0, 3.0))
    raw = builder.to_bytes()
    path = tmp_path / "inline_anchor.skp"
    path.write_bytes(raw)

    face_slot = next(iter(SkpFile.open(path).parse().root.faces.keys()))

    # The face's record, from its class declaration to the label's.
    start = _find(raw, b"\x05\x00CFace") - 4
    face = bytearray(raw[start:_find(raw, b"\x05\x00CText") - 4])
    # Each edge use names its loop, two slots after the face. In the copy the
    # loop is 13 slots later: the first face's three class declarations, face,
    # loop and four edge uses, then the text's and font's declarations and
    # objects. Every edge use has a zero sense byte before the loop.
    old = struct.pack("<H", face_slot + 2)
    new = struct.pack("<H", face_slot + 2 + 13)
    uses = [i for i in range(len(face) - 2) if face[i : i + 3] == b"\x00" + old]
    assert len(uses) == 4
    for i in uses:
        face[i + 1 : i + 3] = new

    # The writer's free connection block: kind 1, 4, the point, then a null
    # entity ref and two empty paths. Make it a face anchor (kind 7) at the
    # middle of the face, with the face written in place of the null ref.
    block = struct.pack("<II", 1, 4) + struct.pack("<3d", 7.0, 8.0, 9.0)
    at = _find(raw, block)
    connect = at + len(block)

    data = bytearray(raw[:at])
    data += struct.pack("<II", 7, 4)
    data += struct.pack("<3d", 0.5, 0.5, 0.0)
    data += face
    data += raw[connect + 2 :]

    out = tmp_path / "inline_anchor_patched.skp"
    out.write_bytes(bytes(data))
    model = SkpFile.open(out).parse()
    assert model.unread_root_entities == 0
    assert len(model.root.faces) == 1
    assert len(model.root.texts) == 1
    assert model.root.texts[0].text == "Anchored"
    assert model.root.texts[0].point == (5.0, 5.0, 0.0)
