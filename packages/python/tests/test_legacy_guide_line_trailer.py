"""The length of a classic construction line's trailer is found from what
follows it, which can be a back-reference to an entity already written."""

from __future__ import annotations

import struct

from openskp import SkpFile
from openskp.create import create


def _find(data: bytes, needle: bytes) -> int:
    i = data.find(needle)
    assert i != -1, "record not found"
    return i


def _square(x: float):
    return [
        (x, 0.0, 0.0),
        (x + 10.0, 0.0, 0.0),
        (x + 10.0, 10.0, 0.0),
        (x, 10.0, 0.0),
    ]


def test_guide_line_followed_by_a_back_reference_keeps_the_rest_of_the_list(tmp_path):
    builder = create()
    builder.add_face(_square(0.0))
    builder.add_construction_line((0.0, 0.0, 0.0), point2=(12.0, 0.0, 0.0))
    builder.add_face(_square(20.0))
    raw = builder.to_bytes()
    src = tmp_path / "guide.skp"
    src.write_bytes(raw)

    base = SkpFile.open(src).parse()
    edge = next(iter(base.root.edges.keys()))

    # Point, direction, start and end: the writer's trailer follows.
    doubles = b"".join(struct.pack("<d", v) for v in [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 12.0])
    end = _find(raw, doubles) + len(doubles)
    assert raw[end : end + 4] == b"\x00\x00\x00\x00"
    # The root entity count sits just before the first edge's class record.
    count_at = _find(raw, b"\x05\x00CEdge") - 8
    count = struct.unpack_from("<I", raw, count_at)[0]
    # Two faces, their eight edges and the guide line.
    assert count == 11

    for trailer in (b"\x00\x00\x00\x00", b"\xff\xff\x00\x00"):
        # List the first edge again, right after the guide line.
        data = bytearray(raw[:end])
        data += trailer
        data += struct.pack("<H", edge)
        data += raw[end + 4 :]
        struct.pack_into("<I", data, count_at, count + 1)

        out = tmp_path / f"guide_{trailer.hex()}.skp"
        out.write_bytes(bytes(data))
        model = SkpFile.open(out).parse()
        assert model.unread_root_entities == 0
        assert len(model.root.construction_lines) == 1
        assert len(model.root.faces) == 2
        assert len(model.root.edges) == 8
