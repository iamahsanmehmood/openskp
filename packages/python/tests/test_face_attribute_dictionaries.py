"""Face attribute dictionaries in 2021+ (VFF) and classic (MFC) files (openskp#285).

Covers:
1. Genuine SketchUp 2025 VFF fixture (`attribute_bool_time_2025.skp`): root face
   carries both `stage3` (all VFF value types) and `stage3_other`; component and
   group faces without dictionaries return `{}`.
2. Writer-authored 2021+ VFF fixture (`face_attribute_dictionaries_vff.skp`):
   UV-positioned face with multiple dictionaries including an empty dictionary
   (`empty_bag`), plain unmarked root face, and a face inside a component
   definition carrying its own dictionary.
3. Classic MFC fixture (`legacy_attribute_dictionaries_2017.skp`): regression
   check that classic face attribute dictionaries remain unchanged.
4. Direct `create_vff()` round-trip and `PackedFaces` compaction fallback.
"""
from __future__ import annotations

import pathlib

from openskp import SkpFile, create_vff
from openskp._packed_geometry import PackedFaces
from openskp.create import Length, Point3d, Timestamp, Vector3d

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def test_vff_2025_face_attribute_dictionaries():
    model = SkpFile.open(str(FIXTURES / "attribute_bool_time_2025.skp")).parse()

    assert len(model.root.faces) == 1
    face = next(iter(model.root.faces.values()))
    assert set(face.attribute_dictionaries.keys()) == {"stage3", "stage3_other"}

    stage3 = face.attribute_dictionaries["stage3"]
    assert stage3["string"] == "hello"
    assert stage3["int"] == 42
    assert stage3["float"] == 1.5
    assert stage3["bool_true"] is True
    assert stage3["bool_false"] is False
    assert stage3["nothing"] is None
    assert stage3["length"] == 60.0
    assert stage3["point"] == (1.0, 2.0, 3.0)
    assert stage3["vector"] == (4.0, 5.0, 6.0)
    assert stage3["timestamp"] == 1700000000
    assert stage3["array"] == [1, "two", 3.5, True]
    assert stage3["nested"] == [1, [2, [3, 4]]]
    assert face.attribute_dictionaries["stage3_other"] == {"key": "value"}

    for defn in model.definitions.values():
        assert len(defn.faces) >= 1
        for def_face in defn.faces.values():
            assert def_face.attribute_dictionaries == {}


def test_vff_face_uv_multiple_dicts_empty_dict_and_component_face():
    model = SkpFile.open(str(FIXTURES / "face_attribute_dictionaries_vff.skp")).parse()

    assert len(model.root.faces) == 2
    attributed = [f for f in model.root.faces.values() if f.attribute_dictionaries]
    plain = [f for f in model.root.faces.values() if not f.attribute_dictionaries]
    assert len(attributed) == 1
    assert len(plain) == 1

    uv_face = attributed[0]
    assert uv_face.uv_transform is not None
    assert set(uv_face.attribute_dictionaries.keys()) == {
        "panel_info",
        "qa_notes",
        "empty_bag",
    }
    panel_info = uv_face.attribute_dictionaries["panel_info"]
    assert panel_info["code"] == "P-101"
    assert panel_info["count"] == 7
    assert panel_info["ratio"] == 0.75
    assert panel_info["flag"] is True
    assert panel_info["span"] == 12.5
    assert panel_info["origin"] == (1.0, 2.0, 3.0)
    assert panel_info["axis"] == (0.0, 0.0, 1.0)
    assert panel_info["stamp"] == 1700000100
    assert panel_info["tags"] == ["a", 2, False]
    assert panel_info["empty_val"] is None
    assert uv_face.attribute_dictionaries["qa_notes"] == {"grade": "A"}
    assert uv_face.attribute_dictionaries["empty_bag"] == {}

    (panel_def,) = [d for d in model.definitions.values() if d.name == "PanelDef"]
    assert len(panel_def.faces) == 1
    comp_face = next(iter(panel_def.faces.values()))
    assert comp_face.attribute_dictionaries == {"comp_face": {"side": "front", "index": 3}}


def test_classic_face_attribute_dictionaries_regression():
    model = SkpFile.open(str(FIXTURES / "legacy_attribute_dictionaries_2017.skp")).parse()

    (sree,) = [d for d in model.definitions.values() if d.name == "Sree"]
    assert len(sree.faces) == 110
    marked = [f for f in sree.faces.values() if f.attribute_dictionaries]
    assert len(marked) == 76
    for face in marked:
        assert list(face.attribute_dictionaries.keys()) == ["TT_Vertex2"]
        assert list(face.attribute_dictionaries["TT_Vertex2"].keys()) == ["uv_marker"]

    (box,) = [d for d in model.definitions.values() if d.name == "dc_fixture_box"]
    assert len(box.faces) == 6
    assert all(f.attribute_dictionaries == {} for f in box.faces.values())


def test_create_vff_roundtrip_and_packed_faces_preservation(tmp_path):
    builder = create_vff()
    builder.add_face(
        [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
        attribute_dicts=[
            (
                "custom",
                {
                    "text": "abc",
                    "num": -5,
                    "len": Length(3.5),
                    "pt": Point3d(1, 2, 3),
                    "vec": Vector3d(0, 1, 0),
                    "ts": Timestamp(1700000200),
                    "flag": False,
                    "none": None,
                },
            ),
            ("empty", {}),
        ],
    )
    builder.add_face([(20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0)])

    out = tmp_path / "roundtrip_face_attrs.skp"
    builder.save(str(out))
    model = SkpFile.open(str(out)).parse()
    assert len(model.root.faces) == 2
    marked = [f for f in model.root.faces.values() if f.attribute_dictionaries]
    assert len(marked) == 1
    assert marked[0].attribute_dictionaries == {
        "custom": {
            "text": "abc",
            "num": -5,
            "len": 3.5,
            "pt": (1.0, 2.0, 3.0),
            "vec": (0.0, 1.0, 0.0),
            "ts": 1700000200,
            "flag": False,
            "none": None,
        },
        "empty": {},
    }

    plain_raw = {
        "loops": [[(1, 1), (2, 1), (3, 1)]],
        "normal": (0.0, 0.0, 1.0),
        "material_id": None,
        "back_material_id": None,
        "uv_transform": None,
        "uv_transform_back": None,
        "hidden": False,
        "layer": None,
    }
    attr_raw = {**plain_raw, "attribute_dictionaries": {"tag": {"k": "v"}}}
    packed = PackedFaces({1: plain_raw, 2: attr_raw})
    assert 0 not in packed.fallback
    assert 1 in packed.fallback
    restored = packed.materialize()
    assert "attribute_dictionaries" not in restored[1]
    assert restored[2]["attribute_dictionaries"] == {"tag": {"k": "v"}}
