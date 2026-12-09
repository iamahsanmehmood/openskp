"""Classic CMaterial colour alpha byte ignored when opacity flag is off (#837).

SketchUp always writes 255 into CMaterial's 4th RGBA byte and determines
material opacity exclusively from the stored transparency double gated by the
trailing use_opacity byte. Files written by other tools with a colour alpha
below 255 and use_opacity == 0 show opaque in SketchUp, and files with both
colour alpha < 255 and use_opacity == 1 use only the opacity value (never
double-multiplied by colour alpha).
"""

from __future__ import annotations

import pathlib

import pytest

from openskp import SkpFile, legacy

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "material_color_alpha_without_opacity_flag.skp"


def test_fixture_stores_raw_color_alpha_below_255_on_disk() -> None:
    """Guard against accidentally testing a file whose raw alpha is already 255."""
    _, _, _, raw_mats = legacy._walk(FIXTURE.read_bytes())
    by_name = {v["name"]: v for _, v in raw_mats}

    assert by_name["AlphaNoFlag"]["rgba"] == (170, 205, 225, 90)
    assert by_name["AlphaNoFlag"]["use_opacity"] == 0
    assert by_name["AlphaFlagOffWithTrans"]["rgba"] == (220, 140, 80, 90)
    assert by_name["AlphaFlagOffWithTrans"]["opacity"] == pytest.approx(0.5)
    assert by_name["AlphaFlagOffWithTrans"]["use_opacity"] == 0
    assert by_name["AlphaWithFlag"]["rgba"] == (60, 160, 120, 90)
    assert by_name["AlphaWithFlag"]["opacity"] == pytest.approx(0.5)
    assert by_name["AlphaWithFlag"]["use_opacity"] == 1
    assert by_name["NormalTranslucent"]["rgba"] == (40, 80, 200, 255)
    assert by_name["NormalTranslucent"]["use_opacity"] == 1


def test_parse_ignores_classic_color_alpha_byte() -> None:
    model = SkpFile.open(str(FIXTURE)).parse()
    by_name = {m.name: m for m in model.materials}

    assert by_name["AlphaNoFlag"].color == (170, 205, 225, 255)
    assert by_name["AlphaNoFlag"].transparency == pytest.approx(1.0)

    assert by_name["AlphaFlagOffWithTrans"].color == (220, 140, 80, 255)
    assert by_name["AlphaFlagOffWithTrans"].transparency == pytest.approx(1.0)

    assert by_name["AlphaWithFlag"].color == (60, 160, 120, 255)
    assert by_name["AlphaWithFlag"].transparency == pytest.approx(0.5)

    assert by_name["NormalTranslucent"].color == (40, 80, 200, 255)
    assert by_name["NormalTranslucent"].transparency == pytest.approx(0.4)


def test_scenes_match_sketchup_opacity_and_alpha_mode() -> None:
    skp = SkpFile.open(str(FIXTURE))
    for scene in (skp.build_scene(), skp.build_instanced_scene()):
        by_name = {m["name"]: m for m in scene.gltf_materials if m.get("name")}

        for opaque_name in ("AlphaNoFlag", "AlphaFlagOffWithTrans"):
            mat = by_name[opaque_name]
            assert mat["pbrMetallicRoughness"]["baseColorFactor"][3] == pytest.approx(1.0)
            assert "alphaMode" not in mat

        alpha_with_flag = by_name["AlphaWithFlag"]
        assert alpha_with_flag["pbrMetallicRoughness"]["baseColorFactor"][3] == pytest.approx(0.5)
        assert alpha_with_flag["alphaMode"] == "BLEND"

        normal = by_name["NormalTranslucent"]
        assert normal["pbrMetallicRoughness"]["baseColorFactor"][3] == pytest.approx(0.4)
        assert normal["alphaMode"] == "BLEND"
