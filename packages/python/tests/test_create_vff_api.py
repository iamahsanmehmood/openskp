"""API-parity tests: the same model-building code through both writers.

These check that :mod:`openskp.create_vff` follows :mod:`openskp.create`'s
public names, argument order, defaults and ``SkpWriteError`` cases, and that
one model-building function can target either factory and produce the same
faces, materials, tags, definitions, instances and groups.
"""

from __future__ import annotations

import inspect
import math
from pathlib import Path

import pytest

from openskp import SkpFile
from openskp.create import SkpWriteError, create
from openskp.create_vff import create as create_vff

FIXTURES = Path(__file__).parent / "fixtures"

BOX_POINTS = [
    (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0),
    (0.0, 0.0, 10.0), (10.0, 0.0, 10.0), (10.0, 10.0, 10.0), (0.0, 10.0, 10.0),
]
BOX_FACES = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def parse_bytes(tmp_path: Path, data: bytes):
    path = tmp_path / "written.skp"
    path.write_bytes(data)
    return SkpFile.open(str(path)).parse()


# ── API parity and same model code ─────────────────────────────────────


def test_shared_method_signatures_match_create():
    from openskp.create import create as classic_create

    skip = set()
    classic = classic_create()
    vff = create_vff()

    def compare(left, right, label):
        left_params = [p for p in inspect.signature(left).parameters.values() if p.name != "self"]
        right_params = [p for p in inspect.signature(right).parameters.values() if p.name != "self"]
        want = [p.name for p in left_params if p.name not in skip]
        got = [p.name for p in right_params if p.kind != p.KEYWORD_ONLY or p.name in want]
        assert got == want, (label, want, got)
        defaults = {p.name: p.default for p in left_params}
        for param in right_params:
            if param.name in defaults:
                assert repr(param.default) == repr(defaults[param.name]), (label, param.name)

    for name in (
        "to_bytes", "save", "add_material", "add_texture_material",
        "add_texture_material_bytes", "add_layer",
        "add_face", "add_component_definition", "add_group", "add_instance",
        "add_group_instance",
        "add_circle", "add_arc", "add_polyline", "add_text", "add_dimension",
        "add_construction_line", "add_construction_point", "add_section_plane",
        "add_scene", "set_guid", "set_document_options",
    ):
        compare(getattr(classic, name), getattr(vff, name), name)
    classic_definition = classic.add_component_definition("D")
    vff_definition = vff.add_component_definition("D")
    for name in (
        "add_face", "add_instance", "add_group_instance",
        "add_circle", "add_arc", "add_polyline", "add_text", "add_dimension",
        "add_construction_line", "add_construction_point", "add_section_plane",
    ):
        compare(
            getattr(classic_definition, name),
            getattr(vff_definition, name),
            "definition." + name,
        )


def test_the_same_model_code_writes_both_formats(tmp_path):
    def build(builder):
        red = builder.add_material("Red", (220, 30, 40))
        texture = builder.add_texture_material(
            "Texture", str(Path(__file__).parent / "fixtures" / "vff_writer" / "tex.png"),
            10.0, 5.0,
        )
        tag = builder.add_layer("Tag", (0, 153, 135))
        # create.py requires every definition/group to be declared before the
        # first root face; both writers accept this same sequence.
        with builder.add_component_definition(
            "Box", attributes={"kind": "component", "n": 3}
        ) as definition:
            for quad in BOX_FACES:
                definition.add_face([BOX_POINTS[i] for i in quad], layer=tag)
            definition.add_circle((5, 5, 20), (0, 0, 1), 2, 8)
            definition.add_arc((5, 5, 30), (0, 0, 1), 2, 0.0, 1.0, 6)
            definition.add_polyline([(0, 0, 40), (5, 0, 40), (5, 5, 40)])
        with builder.add_group(
            "Group", translation=(0.0, 20.0, 0.0), layer=tag,
            attributes={"kind": "group"},
        ) as group:
            group.add_face([BOX_POINTS[i] for i in BOX_FACES[0]])
        for index, quad in enumerate(BOX_FACES):
            builder.add_face(
                [BOX_POINTS[i] for i in quad],
                material=texture if index == 0 else (red if index < 4 else None),
                layer=tag,
                front_uv=(
                    [(0, 0, 0), (0.0, 0.0)],
                    [(10, 0, 0), (1.0, 0.0)],
                    [(0, 10, 0), (0.0, 1.0)],
                ) if index == 0 else None,
                attributes={"face": index},
            )
        builder.add_circle((40, 0, 0), (0, 0, 1), 5, 12)
        builder.add_arc((60, 0, 0), (0, 0, 1), 5, 0.0, math.pi / 2, 8)
        builder.add_polyline([(70, 0, 0), (75, 0, 0), (75, 5, 0)])
        builder.add_instance(
            definition, translation=(20.0, 0.0, 0.0), layer=tag,
            attributes={"kind": "instance"},
        )
        return builder.to_bytes()

    classic_model = parse_bytes(tmp_path, build(create()))
    vff_model = parse_bytes(tmp_path, build(create_vff()))

    def summary(model):
        return {
            "root_faces": len(model.root.faces),
            "root_edges": len(model.root.edges),
            "materials": sorted(
                (m.name, tuple(m.color[:3]))
                for m in model.materials
                if m.texture is None
            ),
            "layers": sorted(
                (layer.name, (layer.color_r, layer.color_g, layer.color_b))
                for layer in model.layers
                if layer.name != "Layer0"
            ),
            "definitions": sorted(
                (d.name, d.is_group, len(d.faces), len(d.instances))
                for d in model.definitions.values()
            ),
            "root_instances": sorted(
                (i.name, model.definitions[i.ref_idx].name, i.layer) for i in model.root.instances
            ),
            "face_vertex_counts": sorted(len(f.loops[0]) for f in model.root.faces.values()),
            "arcs": sorted(
                (round(a.center[0], 6), round(a.center[1], 6), round(a.start_angle, 6), round(a.end_angle, 6))
                for a in model.root.arcs.values()
            ),
            "textures": sorted(
                (m.name, m.texture.filename, round(m.texture.width, 6), round(m.texture.height, 6))
                for m in model.materials if m.texture is not None
            ),
            "definition_attributes": sorted(
                (d.name, sorted(d.attribute_dictionaries.items()))
                for d in model.definitions.values() if d.attribute_dictionaries
            ),
            "instance_attributes": sorted(
                (i.name, tuple(sorted(i.attribute_dictionaries.items())))
                for i in model.root.instances if i.attribute_dictionaries
            ),
        }

    assert summary(classic_model) == summary(vff_model)




def test_set_guid_and_document_options():
    builder = create_vff()
    builder.set_guid("0123456789ABCDEF0123456789ABCDEF")
    builder.set_document_options()
    builder.set_document_options(length_unit=0, length_precision=3)
    with pytest.raises(SkpWriteError):
        builder.set_guid("not-a-guid")
    with pytest.raises(SkpWriteError):
        builder.set_document_options(length_unit=1)


def test_same_annotation_and_scene_code_writes_both_formats(tmp_path):
    def build(builder):
        tag = builder.add_layer("Tag")
        builder.add_text("label", (0, 0, 0), (1, 2, 3), layer=tag, hidden=True)
        builder.add_dimension((0, 0, 0), (10, 0, 0), offset_vector=(0, 5, 0), layer=tag)
        builder.add_construction_line((0, 0, 0), point2=(4, 0, 0), layer=tag)
        builder.add_construction_line((0, 0, 0), direction=(0, 0, 1))
        builder.add_construction_point((1, 2, 3), layer=tag)
        builder.add_section_plane((0, 0, 5), (0, 0, 1))
        builder.add_scene("Scene A", (40, -40, 30), (0, 0, 0), fov=45.0)
        return parse_bytes(tmp_path, builder.to_bytes())

    classic = build(create())
    vff = build(create_vff())

    def annotations(model):
        root = model.root
        return {
            "texts": [(t.text, t.layer, t.hidden, t.point, t.label_point, t.leader) for t in root.texts],
            "dimensions": [(d.a, d.b, round(d.offset, 6), d.layer) for d in root.dimensions],
            "lines": [
                (line.start, line.end, line.direction, line.layer, line.hidden)
                for line in root.construction_lines
            ],
            "points": [(p.position, p.layer, p.hidden) for p in root.construction_points],
            "sections": [(s.plane, s.name, s.label, s.hidden) for s in root.section_planes],
            "pages": [
                (p.name, p.eye, p.target, p.parallel, p.fov, p.ortho_height, p.hidden_layers)
                for p in model.pages
            ],
        }

    assert annotations(classic) == annotations(vff)


def test_annotation_and_scene_errors_match_create(tmp_path):
    cases = [
        ("bad text type", lambda b: b.add_text(42, (0, 0, 0))),
        ("bad leader type", lambda b: b.add_text("x", (0, 0, 0), leader_type=9)),
        ("bad screen position", lambda b: b.add_text("x", (0, 0, 0), screen_position=(2, 0))),
        ("dimension both offsets", lambda b: b.add_dimension((0, 0, 0), (1, 0, 0), 1.0, offset_vector=(0, 1, 0))),
        ("dimension same points", lambda b: b.add_dimension((0, 0, 0), (0, 0, 0))),
        ("line both forms", lambda b: b.add_construction_line((0, 0, 0), point2=(1, 0, 0), direction=(0, 0, 1))),
        ("line neither form", lambda b: b.add_construction_line((0, 0, 0))),
        ("line zero direction", lambda b: b.add_construction_line((0, 0, 0), direction=(0, 0, 0))),
        ("point non-finite", lambda b: b.add_construction_point((float("nan"), 0, 0))),
        ("section zero normal", lambda b: b.add_section_plane((0, 0, 0), (0, 0, 0))),
        ("scene empty name", lambda b: b.add_scene("", (1, 0, 0), (0, 0, 0))),
        ("scene duplicate", lambda b: (b.add_scene("S", (1, 0, 0), (0, 0, 0)), b.add_scene("S", (1, 0, 0), (0, 0, 0)))),
        ("scene eye target", lambda b: b.add_scene("S", (1, 0, 0), (1, 0, 0))),
        ("scene bad up", lambda b: b.add_scene("S", (1, 0, 0), (0, 0, 0), up=(1, 0, 0))),
        ("scene bad fov", lambda b: b.add_scene("S", (1, 0, 0), (0, 0, 0), fov=0)),
        ("scene bad height", lambda b: b.add_scene("S", (1, 0, 0), (0, 0, 0), perspective=False, ortho_height=0)),
        ("scene unknown layer", lambda b: b.add_scene("S", (1, 0, 0), (0, 0, 0), hidden_layers=(999,))),
    ]
    for label, call in cases:
        classic_error = None
        vff_error = None
        try:
            call(create())
        except Exception as exc:
            classic_error = exc
        try:
            call(create_vff())
        except Exception as exc:
            vff_error = exc
        assert classic_error is not None and vff_error is not None, (label, classic_error, vff_error)
        assert type(vff_error) is type(classic_error), (label, vff_error, classic_error)
        assert str(vff_error) == str(classic_error), (label, str(vff_error), str(classic_error))


@pytest.mark.parametrize("factory", [create, create_vff], ids=["create", "create_vff"])
@pytest.mark.parametrize("radius", [-5, -0.001, 0, -0.0])
def test_circle_and_arc_reject_a_non_positive_radius(factory, radius):
    builder = factory()
    definition = builder.add_component_definition("Wheel")
    for target in (builder, definition):
        with pytest.raises(SkpWriteError, match="a curve radius must be positive"):
            target.add_circle((0, 0, 0), (0, 0, 1), radius)
        with pytest.raises(SkpWriteError, match="a curve radius must be positive"):
            target.add_arc((0, 0, 0), (0, 0, 1), radius, 0.0, 1.0)


def test_circle_curve_rejects_a_non_positive_radius():
    builder = create_vff()
    with pytest.raises(SkpWriteError, match="a curve radius must be positive"):
        builder.add_circle_curve((0, 0, 0), (0, 0, 1), -5)


@pytest.mark.parametrize("factory", [create, create_vff], ids=["create", "create_vff"])
def test_a_rejected_radius_leaves_the_builder_usable(tmp_path, factory):
    builder = factory()
    with pytest.raises(SkpWriteError):
        builder.add_circle((0, 0, 0), (0, 0, 1), -5)
    with pytest.raises(SkpWriteError):
        builder.add_arc((0, 0, 0), (0, 0, 1), -5, 0.0, 1.0)
    builder.add_circle((0, 0, 0), (0, 0, 1), 5)
    model = parse_bytes(tmp_path, builder.to_bytes())
    arcs = list(model.root.arcs.values())
    assert len(arcs) == 1
    assert arcs[0].x_axis == pytest.approx((5.0, 0.0, 0.0))


@pytest.mark.parametrize("factory", [create, create_vff], ids=["create", "create_vff"])
def test_root_add_group_instance_round_trips_and_validates(tmp_path, factory):
    builder = factory()
    red = builder.add_material("Red", (200, 40, 40))
    tag = builder.add_layer("Placed")
    with builder.add_component_definition("Block", is_group=True) as defn:
        defn.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])

    builder.add_group_instance(
        defn,
        name="RootGroup",
        translation=(25.0, 5.0, 0.0),
        material=red,
        layer=tag,
        attributes={"slot": "A1"},
        hidden=True,
    )
    model = parse_bytes(tmp_path, builder.to_bytes())
    assert len(model.root.instances) == 1
    inst = model.root.instances[0]
    assert inst.name == "RootGroup"
    assert inst.layer == "Placed"
    assert inst.hidden is True
    assert inst.attribute_dictionaries.get("attributes") == {"slot": "A1"}
    assert model.definitions[inst.ref_idx].name == "Block"
    assert model.definitions[inst.ref_idx].is_group is True

    # Open definition and foreign definition are both rejected.
    b2 = factory()
    open_def = b2.add_component_definition("Open")
    with pytest.raises(SkpWriteError):
        b2.add_group_instance(open_def)
    with pytest.raises(SkpWriteError):
        b2.add_group_instance(defn)


@pytest.mark.parametrize("factory", [create, create_vff], ids=["create", "create_vff"])
def test_huge_coordinates_and_overflows_raise_skp_write_error(tmp_path, factory):
    from openskp.create import AttrFloat

    builder = factory()
    mat = builder.add_material("Red", (200, 0, 0))
    with builder.add_component_definition("Unit") as unit:
        unit.add_face([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)])

    overflow_faces = [
        [(0.0, 0.0, 0.0), (1e300, 0.0, 0.0), (0.0, 1.0, 0.0)],
        [(1e300, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)],
        [(0.0, 0.0, 0.0), (1e300, 0.0, 0.0), (1e300, 1e300, 0.0), (0.0, 1e300, 0.0)],
        [(-1e308, 0.0, 0.0), (1e308, 0.0, 0.0), (1e308, 1e308, 0.0), (-1e308, 1e308, 0.0)],
        [(0.0, 0.0, 0.0), (1e155, 0.0, 0.0), (0.0, 1.0, 0.0)],
        [(0, 0, 0), (10**400, 0, 0), (0, 1, 0)],
    ]
    for pts in overflow_faces:
        with pytest.raises(SkpWriteError):
            builder.add_face(pts)

    with pytest.raises(SkpWriteError):
        builder.add_face(
            [(0.0, 0.0, 0.0), (1e300, 0.0, 0.0), (1e300, 1.0, 0.0), (0.0, 1.0, 1.0)],
            auto_triangulate=True,
        )

    with pytest.raises(SkpWriteError):
        builder.add_circle((1e308, 0.0, 0.0), (0.0, 0.0, 1.0), 1e308, 8)

    with pytest.raises(SkpWriteError):
        builder.add_scene("Huge", (-1e308, 0.0, 0.0), (1e308, 0.0, 0.0))

    with pytest.raises(SkpWriteError):
        builder.add_face(
            [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)],
            material=mat,
            front_uv=[
                ((0.0, 0.0, 0.0), (0.0, 0.0)),
                ((10.0, 0.0, 0.0), (1e300, 0.0)),
                ((0.0, 10.0, 0.0), (0.0, 1e300)),
            ],
        )

    if factory is create_vff:
        with pytest.raises(SkpWriteError):
            builder.add_face(
                [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)],
                material=mat,
                front_uv=[
                    ((0.0, 0.0, 0.0), (0.0, 0.0)),
                    ((1e300, 0.0, 0.0), (1.0, 0.0)),
                    ((0.0, 1e300, 0.0), (0.0, 1.0)),
                ],
            )

    with pytest.raises(SkpWriteError):
        builder.add_instance(unit, rotation=((1e300, 0.0, 0.0), 1.0))

    if factory is create:
        with pytest.raises(SkpWriteError):
            builder.add_face(
                [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
                attributes={"big": AttrFloat(1e300)},
            )

    # All rejected calls leave the builder usable.
    builder.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    model = parse_bytes(tmp_path, builder.to_bytes())
    assert len(model.root.faces) == 1


def test_dimension_with_a_scalar_offset_is_not_constrained_to_an_axis(tmp_path):
    # Constrained to its frame's X axis (axis 1), the second one would measure 0.
    spans = [((0, 0, 0), (10, 0, 0)), ((0, 0, 0), (0, 10, 0)), ((0, 0, 0), (3, 4, 0))]

    def build(builder):
        with builder.add_component_definition("Unit") as unit:
            for a, b in spans:
                unit.add_dimension(a, b, 5.0)
        builder.add_instance(unit)
        for a, b in spans:
            builder.add_dimension(a, b, -2.0)
        builder.add_dimension((0, 0, 0), (10, 0, 0), offset_vector=(0, 5, 0))
        return parse_bytes(tmp_path, builder.to_bytes())

    classic, vff = build(create()), build(create_vff())
    for model in (classic, vff):
        (unit,) = model.definitions.values()
        assert [d.axis for d in unit.dimensions] == [0, 0, 0]
        assert [d.axis for d in model.root.dimensions] == [0, 0, 0, 1]
        assert [d.offset for d in model.root.dimensions] == [-2.0, -2.0, -2.0, 5.0]
        assert [d.offset_vector for d in model.root.dimensions[:3]] == [None] * 3

    # The same frame as SketchUp's library saves for an unconstrained dimension.
    saved = SkpFile.open(str(FIXTURES / "annotation_layers_vff.skp")).parse().root.dimensions[0]
    ours = vff.root.dimensions[0]
    assert saved.axis == 0
    assert (ours.plane_x, ours.normal) == (saved.plane_x, saved.normal)
