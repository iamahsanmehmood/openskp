"""The material painted on a text label or a dimension, which gives it its color in SketchUp.

Fixtures annotation_colors_2018.skp and annotation_colors_2027.skp: one model built in SketchUp
2027 through its Ruby API and saved in the SketchUp 2018 (classic) and the current format. At
the root: a rectangle, the labels "red label" (material "Label Red", 218, 0, 0) and "plain
label", and two dimensions, the first with the material "Dimension Green" (14, 137, 30).
SketchUp gives the label and the dimension that were not painted a material of their own,
named "*", with its default annotation color (63, 63, 63). No private content.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from openskp import SkpFile, create
from openskp.model import Material, SkpModel

FIXTURES = Path(__file__).parent / "fixtures"


def _material(model: SkpModel, mat_id: int | None) -> Material | None:
    if mat_id is None:
        return None
    for candidate in model.materials:
        if candidate.id == mat_id:
            return candidate
    return None


@pytest.mark.parametrize("name", ["annotation_colors_2018.skp", "annotation_colors_2027.skp"])
def test_reads_the_material_of_labels_and_dimensions_in_both_formats(name: str) -> None:
    model = SkpFile.open(str(FIXTURES / name)).parse()
    root = model.root

    assert len(root.texts) == 2
    assert root.texts[0].text == "red label"
    red = _material(model, root.texts[0].material_id)
    assert red is not None
    assert model.materials_by_id.get(root.texts[0].material_id) is red  # type: ignore[arg-type]
    assert red.name == "Label Red"
    assert red.color == (218, 0, 0, 255)
    assert root.texts[1].text == "plain label"
    plain = _material(model, root.texts[1].material_id)
    assert plain is not None
    assert model.materials_by_id.get(root.texts[1].material_id) is plain  # type: ignore[arg-type]
    assert plain.name == "*"
    assert plain.color == (63, 63, 63, 255)

    assert len(root.dimensions) == 2
    green = _material(model, root.dimensions[0].material_id)
    assert green is not None
    assert model.materials_by_id.get(root.dimensions[0].material_id) is green  # type: ignore[arg-type]
    assert green.name == "Dimension Green"
    assert green.color == (14, 137, 30, 255)
    unpainted = _material(model, root.dimensions[1].material_id)
    assert unpainted is not None
    assert model.materials_by_id.get(root.dimensions[1].material_id) is unpainted  # type: ignore[arg-type]
    assert unpainted.name == "*"
    assert unpainted.color == (63, 63, 63, 255)

    if model.dimensions:
        assert len(model.dimensions) == 2
        assert model.dimensions[0].material_id == root.dimensions[0].material_id
        assert model.dimensions[1].material_id == root.dimensions[1].material_id


def test_leaves_material_id_unset_when_unpainted(tmp_path: Path) -> None:
    builder = create()
    builder.add_text("Note", (0.0, 0.0, 0.0), (5.0, 5.0, 0.0))
    builder.add_dimension((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 3.0, 0.0))
    out = tmp_path / "unpainted_annotations.skp"
    builder.save(str(out))
    model = SkpFile.open(str(out)).parse()
    assert len(model.root.texts) == 1
    assert model.root.texts[0].material_id is None
    assert len(model.root.dimensions) == 1
    assert model.root.dimensions[0].material_id is None
