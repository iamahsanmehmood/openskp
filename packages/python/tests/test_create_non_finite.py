"""`create()` rejects NaN and infinite numbers in geometry and placements,
and both writers reject a non-finite material opacity (issue #844)."""
from __future__ import annotations

import pytest

from openskp.create import SkpWriteError, create
from openskp.create_vff import create_vff

SQUARE = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]
GUID = "00000000-0000-4000-8000-000000000844"
BAD = [float("nan"), float("inf"), float("-inf")]
# 1x1 PNG, enough for the writer's own magic-byte check
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02"
    b"\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01"
    b"\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _geometry_calls(bad):
    """(label, call) pairs taking the root builder or an open definition."""
    return [
        ("face point", lambda t: t.add_face([(0, 0, 0), (bad, 0, 0), (1, 1, 0)])),
        ("face point, 4 points", lambda t: t.add_face([(0, 0, 0), (10, 0, 0), (10, bad, 0), (0, 10, 0)])),
        ("face point, auto_triangulate",
         lambda t: t.add_face([(0, 0, 0), (bad, 0, 0), (1, 1, 0)], auto_triangulate=True)),
        ("hole point", lambda t: t.add_face(SQUARE, holes=[[(2, 2, 0), (4, 2, bad), (4, 4, 0)]])),
        ("polyline point", lambda t: t.add_polyline([(0, 0, 0), (0, bad, 0)])),
        ("circle center", lambda t: t.add_circle((bad, 0, 0), (0, 0, 1), 5)),
        ("circle normal", lambda t: t.add_circle((0, 0, 0), (0, bad, 1), 5)),
        ("circle radius", lambda t: t.add_circle((0, 0, 0), (0, 0, 1), bad)),
        ("arc center", lambda t: t.add_arc((0, 0, bad), (0, 0, 1), 5, 0, 1)),
        ("arc normal", lambda t: t.add_arc((0, 0, 0), (bad, 0, 1), 5, 0, 1)),
        ("arc radius", lambda t: t.add_arc((0, 0, 0), (0, 0, 1), bad, 0, 1)),
        ("arc start_angle", lambda t: t.add_arc((0, 0, 0), (0, 0, 1), 5, bad, 1)),
        ("arc end_angle", lambda t: t.add_arc((0, 0, 0), (0, 0, 1), 5, 0, bad)),
    ]


def _placements(bad):
    return [
        ("translation", {"translation": (bad, 0, 0)}),
        ("matrix3x3", {"matrix3x3": (1, 0, 0, 0, bad, 0, 0, 0, 1)}),
        ("rotation axis", {"rotation": ((0, bad, 1), 0.5)}),
        ("rotation angle", {"rotation": ((0, 0, 1), bad)}),
    ]


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("index", range(len(_geometry_calls(0.0))))
def test_create_rejects_non_finite_geometry(bad, index):
    label, call = _geometry_calls(bad)[index]
    # -inf is caught first by the positive radius check
    expected = "positive" if label.endswith("radius") and bad < 0 else "finite"

    with pytest.raises(SkpWriteError, match=expected):
        call(create())

    builder = create()
    with pytest.raises(SkpWriteError, match=expected):
        with builder.add_component_definition("Part") as part:
            call(part)


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("index", range(len(_placements(0.0))))
def test_create_rejects_non_finite_placement(bad, index, tmp_path):
    label, kwargs = _placements(bad)[index]

    def builder_with_part():
        builder = create()
        with builder.add_component_definition("Part") as part:
            part.add_face(SQUARE)
        return builder, part

    builder, part = builder_with_part()
    with pytest.raises(SkpWriteError, match="finite"):
        builder.add_instance(part, **kwargs)

    builder, part = builder_with_part()
    with pytest.raises(SkpWriteError, match="finite"):
        builder.add_group_instance(part, **kwargs)

    builder, part = builder_with_part()
    with pytest.raises(SkpWriteError, match="finite"):
        with builder.add_component_definition("Assembly") as assembly:
            assembly.add_instance(part, **kwargs)

    builder, part = builder_with_part()
    with pytest.raises(SkpWriteError, match="finite"):
        with builder.add_component_definition("Assembly") as assembly:
            assembly.add_group_instance(part, **kwargs)

    with pytest.raises(SkpWriteError, match="finite"):
        create().add_group("Table", **kwargs)

    image = tmp_path / "image.png"
    image.write_bytes(PNG)
    with pytest.raises(SkpWriteError, match="finite"):
        create().add_image(str(image), 10.0, 10.0, **kwargs)


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("factory", [create, create_vff])
def test_writers_reject_non_finite_material_opacity(bad, factory):
    with pytest.raises(SkpWriteError, match="opacity must be finite"):
        factory().add_material("Red", (255, 0, 0), opacity=bad)
    with pytest.raises(SkpWriteError, match="opacity must be finite"):
        factory().add_texture_material_bytes("Tex", PNG, opacity=bad)


def test_rejected_calls_leave_the_builder_usable():
    """A rejected call writes nothing: the model saves as if it was never made."""
    nan = float("nan")
    builder = create()
    builder.set_guid(GUID)
    red = builder.add_material("Red", (255, 0, 0), opacity=0.5)
    with pytest.raises(SkpWriteError):
        builder.add_material("Bad", (0, 255, 0), opacity=nan)
    builder.add_face(SQUARE, material=red)
    for _label, call in _geometry_calls(nan):
        with pytest.raises(SkpWriteError):
            call(builder)
    reference = create()
    reference.set_guid(GUID)
    red = reference.add_material("Red", (255, 0, 0), opacity=0.5)
    reference.add_face(SQUARE, material=red)
    assert builder.to_bytes() == reference.to_bytes()
