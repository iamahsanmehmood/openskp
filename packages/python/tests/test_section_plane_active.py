"""Which section plane cuts: ``SectionPlane.id``,
``Definition.active_section_plane_id`` and ``Page.active_section_plane_id``.

A 2021+ file keeps each plane's entity id in its ``5C44`` record
(``D007 > DC05 > DE05``, as other entities do), the plane that cuts a set of
entities as tag ``1394`` next to the ``1393`` plane pool, and the plane a
scene makes the active cut as tag ``7151`` of the scene's ``7148`` record,
in the same (u8 length, var-int id) runs as ``714B``. A scene that turns on a
plane for each floor hides the others, so ``7151`` holds the one plane
``714B`` leaves out.
"""

import struct
from pathlib import Path

import pytest

from openskp import SkpFile, create_vff
from openskp._core import _parse_pages
from openskp.create import SkpWriteError

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CPP_FIXTURES = Path(__file__).resolve().parents[2] / "cpp" / "tests" / "fixtures"


def _tlv(tag: int, payload: bytes) -> bytes:
    return struct.pack("<HI", tag, len(payload)) + payload


def _run(entity_id: int) -> bytes:
    raw = entity_id.to_bytes((entity_id.bit_length() + 7) // 8, "little")
    return bytes([len(raw)]) + raw


def _page(name: str, hidden: list, active) -> bytes:
    items = [
        _tlv(0x6F54, _tlv(0x6F55, name.encode("utf-8"))),
        _tlv(0x7149, struct.pack("<I", 0x7FF)),
        _tlv(0x714B, b"".join(_run(i) for i in hidden)),
        _tlv(0x7150, b""),
        _tlv(0x7151, _run(active) if active is not None else b""),
    ]
    return _tlv(0x7148, b"".join(items))


def _pages_node(*pages: bytes) -> dict:
    return {"payload": _tlv(0x6D60, _tlv(0x6D61, b"".join(pages)))}


def test_a_genuine_file_names_its_planes_and_the_one_that_cuts() -> None:
    # Saved by SketchUp 2025 with "Section A" active.
    model = SkpFile.open(FIXTURES / "vff_writer" / "genuine_annotations_2025.skp").parse()
    planes = {sp.name: sp.id for sp in model.root.section_planes}
    assert planes == {"Section A": 41473, "Section B": 41474}
    assert model.root.active_section_plane_id == planes["Section A"]


def test_scenes_that_turn_on_no_plane_have_none() -> None:
    # Every scene saves its section planes, but the model has none: 7151 is
    # empty.
    model = SkpFile.open(FIXTURES / "vff_writer" / "genuine_scenes_2025.skp").parse()
    assert model.pages
    for page in model.pages:
        assert page.use_section_planes is True
        assert page.active_section_plane_id is None
    assert model.root.active_section_plane_id is None


def test_each_scene_reads_the_plane_it_turns_on() -> None:
    # One plan per floor: each scene turns on one plane and hides the rest
    # (ids and layout from a user's SketchUp 2027 file).
    plan_0, ground, level_1, level_2 = 3313705, 5155762, 5297928, 5297929
    node = _pages_node(
        _page("Szene 1", [plan_0, level_1, level_2], ground),
        _page("Szene 2", [ground, level_1, level_2], plan_0),
        _page("Szene 3", [ground, level_1], level_2),
        _page("No cut", [], None),
    )
    pages = {p["name"]: p for p in _parse_pages(node)}
    assert pages["Szene 1"]["active_section_plane_id"] == ground
    assert pages["Szene 2"]["active_section_plane_id"] == plan_0
    assert pages["Szene 3"]["active_section_plane_id"] == level_2
    assert pages["No cut"]["active_section_plane_id"] is None
    # The other fields still read as before.
    assert pages["Szene 3"]["hidden_entity_ids"] == [ground, level_1]


def test_a_classic_plane_has_its_id_too() -> None:
    model = SkpFile.open(CPP_FIXTURES / "legacy_annotations.skp").parse()
    planes = model.root.section_planes
    assert planes
    assert all(sp.id is not None for sp in planes)
    # Classic files don't give the active plane yet.
    assert model.root.active_section_plane_id is None


def _cut_model() -> tuple:
    builder = create_vff()
    builder.add_face([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)])
    plan = builder.add_section_plane((0, 0, 48), (0, 0, -1), name="Plan", hidden=True)
    side = builder.add_section_plane((50, 0, 0), (0, 1, 0), name="Side")
    return builder, plan, side


def test_a_written_scene_keeps_its_cut(tmp_path) -> None:
    builder, plan, side = _cut_model()
    builder.add_scene("Whole", (300, -300, 300), (50, 50, 0))
    builder.add_scene("Ground", (50, 50, 400), (50, 50, 0), section_plane=plan)
    builder.add_scene("Across", (50, -400, 50), (50, 0, 50), section_plane=side)
    path = tmp_path / "cuts.skp"
    builder.save(path)

    model = SkpFile.open(path).parse()
    names = {sp.id: sp.name for sp in model.root.section_planes}
    cuts = {p.name: names.get(p.active_section_plane_id) for p in model.pages}
    assert cuts == {"Whole": None, "Ground": "Plan", "Across": "Side"}
    # "Whole" saves that nothing cuts; otherwise the last cut would stay on.
    assert all(page.use_section_planes for page in model.pages)
    assert model.root.active_section_plane_id is None


def test_scenes_without_a_cut_are_written_as_before(tmp_path) -> None:
    builder, _plan, _side = _cut_model()
    builder.add_scene("Whole", (300, -300, 300), (50, 50, 0))
    path = tmp_path / "none.skp"
    builder.save(path)
    (page,) = SkpFile.open(path).parse().pages
    assert page.use_section_planes is False
    assert page.active_section_plane_id is None


def test_a_scene_takes_only_planes_of_its_own_model() -> None:
    builder, plan, _side = _cut_model()
    with pytest.raises(SkpWriteError, match="add_section_plane"):
        builder.add_scene("Bad", (0, 0, 400), (0, 0, 0), section_plane=plan + 999)
    builder.add_scene("Bad", (0, 0, 400), (0, 0, 0), section_plane=plan)  # name still free
