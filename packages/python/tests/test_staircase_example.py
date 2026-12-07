"""The staircase example must place one step definition once per step."""

import importlib.util
import pathlib

import pytest

from openskp import SkpFile

root = pathlib.Path(__file__).resolve().parents[3]
path = root / "examples/python/staircase.py"
spec = importlib.util.spec_from_file_location("staircase", path)
staircase = importlib.util.module_from_spec(spec)
spec.loader.exec_module(staircase)


def read_back(tmp_path, **options):
    defaults = {"rise": 108.0, "steps": 15, "run": 10.0, "width": 36.0, "thickness": 1.5}
    target = tmp_path / "stairs.skp"
    staircase.build_staircase(**{**defaults, **options}).save(str(target))
    model = SkpFile.open(str(target)).parse()
    names = {definition.name: key for key, definition in model.definitions.items()}
    return model, names


@pytest.mark.parametrize("steps", [1, 2, 15])
def test_step_definition_is_placed_once_per_step(tmp_path, steps):
    model, names = read_back(tmp_path, steps=steps)

    placed = [instance for instance in model.root.instances if instance.ref_idx == names["Step"]]
    assert len(placed) == steps
    assert len(model.definitions[names["Step"]].faces) == 6
    assert not model.root.faces

    riser = 108.0 / steps
    tops = sorted(instance.matrix[11] + 1.5 for instance in placed)
    assert tops == pytest.approx([riser * (index + 1) for index in range(steps)])


def test_stringers_are_tagged_and_steps_are_not(tmp_path):
    model, names = read_back(tmp_path)

    assert [material.name for material in model.materials] == ["Wood"]
    tags = {layer.name for layer in model.layers}
    assert "Stringers" in tags

    stringers = [instance for instance in model.root.instances if instance.ref_idx == names["Stringer"]]
    steps = [instance for instance in model.root.instances if instance.ref_idx == names["Step"]]
    assert len(stringers) == 2
    assert len({instance.layer for instance in stringers}) == 1
    assert {instance.layer for instance in stringers}.isdisjoint({instance.layer for instance in steps})


@pytest.mark.parametrize(
    "options",
    [{"steps": 0}, {"rise": 0.0}, {"run": float("inf")}, {"width": 3.0}, {"rise": 15.0}],
)
def test_impossible_dimensions_are_rejected(options):
    defaults = {"rise": 108.0, "steps": 15, "run": 10.0, "width": 36.0, "thickness": 1.5}
    with pytest.raises(ValueError):
        staircase.build_staircase(**{**defaults, **options})
