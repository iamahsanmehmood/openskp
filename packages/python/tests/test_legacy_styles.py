from __future__ import annotations

from pathlib import Path

import pytest

from openskp import SkpFile, SkpModel, Style

FIXTURES = Path(__file__).parent / "fixtures"


def _displayed(model: SkpModel) -> Style | None:
    for style in model.styles:
        if style.working_copy:
            return style
    return None


@pytest.mark.parametrize("year", ["2017", "2020"])
@pytest.mark.parametrize("on", [False, True])
def test_reads_material_transparency_of_a_classic_file(year: str, on: bool) -> None:
    name = f"style_transparency_{'on' if on else 'off'}_{year}.skp"
    model = SkpFile.open(str(FIXTURES / name)).parse()

    assert len(model.styles) == 2
    assert model.styles[0].name == "[Simple Style]"
    assert model.styles[0].active is True
    assert model.styles[0].working_copy is False
    assert model.styles[0].modified is False
    assert model.styles[1].active is False
    assert model.styles[1].working_copy is True

    style = _displayed(model)
    assert style is not None
    assert 2005 in style.items
    assert style.items[2005].type == 1
    assert style.items[2005].value == ("1" if on else "0")


def test_spells_option_values_like_a_style_xml() -> None:
    model = SkpFile.open(str(FIXTURES / "style_transparency_on_2020.skp")).parse()
    assert model.styles
    style = model.styles[0]
    assert style.description == "[Default face colors. Blue sky and gray background color.]"
    assert style.front_color == (255, 255, 255)
    assert style.back_color == (162, 183, 198)
    assert style.items[1007].type == 4
    assert style.items[1007].value == "2"
    assert style.items[2003].value == "-3754078"
    assert style.items[2008].type == 7
    assert style.items[2008].value == "0.65"
    assert 5001 not in style.items


@pytest.mark.parametrize("on", [False, True])
def test_agrees_with_the_current_format(on: bool) -> None:
    name = "style_transparency_on_2021.skp" if on else "style_transparency_off_2021.skp"
    model = SkpFile.open(str(FIXTURES / name)).parse()
    style = _displayed(model)
    assert style is not None
    assert style.items[2005].type == 1
    assert style.items[2005].value == ("1" if on else "0")


def test_finds_a_style_stored_in_a_scene() -> None:
    model = SkpFile.open(str(FIXTURES / "gondola_v20.skp")).parse()
    assert len(model.styles) == 2
    assert model.styles[0].name == "[Architectural Design Style]"
    assert model.styles[0].active is True
    assert model.styles[1].working_copy is True
    assert model.styles[1].items[2005].value == "1"


@pytest.mark.parametrize(
    "name",
    [
        "nesting_v6.skp",
        "nesting_2013.skp",
        "capilla_quiroz_v17.skp",
        "zero_material_custom_layer_v18.skp",
        "legacy_v2019_synthetic.skp",
    ],
)
def test_reads_styles_of_older_versions(name: str) -> None:
    model = SkpFile.open(str(FIXTURES / name)).parse()
    assert len(model.styles) == 2
    assert model.styles[0].active is True
    assert model.styles[1].working_copy is True
    assert 2005 in model.styles[1].items


def test_ignores_style_like_bytes_outside_a_style_object(tmp_path: Path) -> None:
    data = bytearray((FIXTURES / "style_transparency_off_2017.skp").read_bytes())
    empty_string = b"\xff\xfe\xff\x00"
    fake = bytearray(b"\x41" * 16)
    for i in range(3):
        fake.extend(empty_string)
        if i == 0:
            fake.extend(b"\x03\x00\x00\x00")
    fake.extend(b"\x08\x00\x00\x00")
    for oid in range(8):
        fake.extend(bytes([oid, 0x10, 0, 0, 0, 0, 0, 0]))
    data.extend(fake)

    out = tmp_path / "fake_tail.skp"
    out.write_bytes(bytes(data))
    model = SkpFile.open(str(out)).parse()
    assert len(model.styles) == 2
    assert model.styles[1].working_copy is True
    assert model.styles[1].items[2005].value == "0"


def test_scans_a_tail_of_oversized_string_headers_quickly(tmp_path: Path) -> None:
    data = bytearray((FIXTURES / "style_transparency_off_2017.skp").read_bytes())
    header = bytes([
        0x80, 0x00, 0x00, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41,
        0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0xFF,
        0xFE, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x10, 0x00,
    ])
    data.extend(header * 40000)

    out = tmp_path / "oversized_tail.skp"
    out.write_bytes(bytes(data))
    model = SkpFile.open(str(out)).parse()
    assert len(model.styles) == 2


def test_leaves_styles_empty_without_any() -> None:
    model = SkpFile.open(str(FIXTURES / "legacy_v5_synthetic.skp")).parse()
    assert model.styles == []
