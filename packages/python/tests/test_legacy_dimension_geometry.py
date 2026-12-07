"""Legacy CDimensionLinear endpoints, inline/forward vertices, plane offsets, and writer offset_vector (#481)."""
from __future__ import annotations

import math
import struct
import pytest

from openskp import SkpFile, SkpWriteError, create

KA = (1.0, 2.0, 3.0)
KB = (4.0, 6.0, 3.0)
KC = (11.0, 12.0, 13.0)
KD = (14.0, 16.0, 13.0)

VERTEX_CLASS = b"\xff\xff\x00\x00\x07\x00CVertex"


def _u32(n: int) -> bytes:
    return struct.pack("<I", n)


def _ref(slot: int, large: bool = False) -> bytes:
    if large:
        return b"\xff\x7f" + _u32(slot)
    return struct.pack("<H", slot)


def _point_bytes(p: tuple[float, float, float]) -> bytes:
    return struct.pack("<3d", p[0], p[1], p[2])


def _connection(p: tuple[float, float, float]) -> bytes:
    return _u32(1) + _u32(4) + _point_bytes(p)


def _locate(buf: bytes | bytearray, needle: bytes) -> int:
    at = buf.find(needle)
    if at < 0:
        raise AssertionError("dimension test record not found")
    return at


def _fixture() -> bytearray:
    builder = create()
    builder.add_dimension(KA, KB, -2.0)
    builder.add_dimension(KC, KD, 3.0)
    builder.add_construction_point((101.0, 102.0, 103.0))
    return bytearray(builder.to_bytes())


def _font_slot(buf: bytes | bytearray) -> int:
    return struct.unpack_from("<H", buf, _locate(buf, _connection(KC)) - 7)[0]


def _vertex(p: tuple[float, float, float], tag: bytes) -> bytes:
    return tag + b"\x00\x00\x00" + _point_bytes(p)


def _attach(buf: bytearray, original: tuple[float, float, float], obj: bytes) -> None:
    at = _locate(buf, _connection(original))
    buf[at] = 2
    buf[at + 8 : at + 32] = bytes(24)
    buf[at + 32 : at + 34] = obj


def _parse_bytes(tmp_path, buf: bytes | bytearray, name: str):
    p = tmp_path / name
    p.write_bytes(bytes(buf))
    return SkpFile.open(str(p)).parse()


def _expect_tail(model) -> None:
    assert len(model.root.construction_points) == 1
    assert model.root.construction_points[0].position == (101.0, 102.0, 103.0)


def test_free_endpoints_and_frame_survive_parsing(tmp_path):
    model = _parse_bytes(tmp_path, _fixture(), "free.skp")
    assert len(model.root.dimensions) == 2
    first = model.root.dimensions[0]
    assert first.a == pytest.approx(KA, abs=1e-9)
    assert first.b == pytest.approx(KB, abs=1e-9)
    assert first.offset == -2.0
    assert first.plane_x == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)
    assert first.normal == pytest.approx((0.0, 0.0, 1.0), abs=1e-9)
    assert first.offset_vector is None
    assert model.root.dimensions[1].a == pytest.approx(KC, abs=1e-9)
    assert model.root.dimensions[1].b == pytest.approx(KD, abs=1e-9)
    _expect_tail(model)


@pytest.mark.parametrize("large", [False, True])
def test_inline_vertices_and_later_backrefs_keep_archive_aligned(tmp_path, large: bool):
    buf = _fixture()
    font = _font_slot(buf)
    _attach(buf, KD, _ref(font + 3, large))
    _attach(buf, KC, _ref(font + 2, large))
    _attach(buf, KB, _vertex(KB, _ref((0x80000000 if large else 0x8000) | (font + 1), large)))
    _attach(buf, KA, _vertex(KA, VERTEX_CLASS))
    model = _parse_bytes(tmp_path, buf, f"inline_{int(large)}.skp")
    assert len(model.root.dimensions) == 2
    for dim in model.root.dimensions:
        assert dim.a == pytest.approx(KA, abs=1e-9)
        assert dim.b == pytest.approx(KB, abs=1e-9)
    _expect_tail(model)


def test_forward_vertex_references_resolve_after_archive_walk(tmp_path):
    buf = _fixture()
    font = _font_slot(buf)
    _attach(buf, KC, _vertex(KC, _ref(0x8000 | (font + 1))))
    _attach(buf, KB, _vertex(KB, VERTEX_CLASS))
    _attach(buf, KA, _ref(font + 4, True))
    model = _parse_bytes(tmp_path, buf, "forward.skp")
    assert len(model.root.dimensions) == 2
    assert model.root.dimensions[0].a == pytest.approx(KC, abs=1e-9)
    assert model.root.dimensions[0].b == pytest.approx(KB, abs=1e-9)
    assert model.root.dimensions[1].a == pytest.approx(KC, abs=1e-9)
    _expect_tail(model)


@pytest.mark.parametrize("axis", [1, 2, 3])
@pytest.mark.parametrize("reversed_pts", [False, True])
def test_plane_axes_preserve_signed_offset_with_reversed_endpoints(tmp_path, axis: int, reversed_pts: bool):
    builder = create()
    p1, p2 = (KB, KA) if reversed_pts else (KA, KB)
    builder.add_dimension(p1, p2, -2.0)
    buf = bytearray(builder.to_bytes())
    at = _locate(buf, _connection(p2)) + 32 + 2 + 10
    frame = struct.pack("<6dI", 0.0, -1.0, 0.0, 1.0, 0.0, 0.0, axis)
    buf[at : at + len(frame)] = frame
    model = _parse_bytes(tmp_path, buf, f"axis_{axis}_{int(reversed_pts)}.skp")
    assert len(model.root.dimensions) == 1
    dim = model.root.dimensions[0]
    assert dim.normal == pytest.approx((0.0, -1.0, 0.0), abs=1e-9)
    assert dim.plane_x == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)
    if axis == 1:
        assert dim.offset_vector == pytest.approx((0.0, 0.0, -2.0), abs=1e-9)
    elif axis == 2:
        assert dim.offset_vector == pytest.approx((2.0, 0.0, 0.0), abs=1e-9)
    else:
        assert dim.offset_vector is None


def test_nested_paths_are_consumed_without_publishing_local_coordinates(tmp_path):
    buf = _fixture()
    at = _locate(buf, _connection(KA)) + 32 + 2 + 2
    buf[at] = 1
    buf[at + 4 : at + 4] = _ref(1234, True)
    model = _parse_bytes(tmp_path, buf, "nested_path.skp")
    assert len(model.root.dimensions) == 2
    assert model.root.dimensions[0].a is None
    assert model.root.dimensions[0].b == pytest.approx(KB, abs=1e-9)
    assert model.root.dimensions[1].a == pytest.approx(KC, abs=1e-9)
    _expect_tail(model)


def test_vector_offsets_survive_root_and_nested_round_trips(tmp_path):
    samples = [
        ((1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (0.0, 0.0, 4.0), (0.0, 0.0, 4.0)),
        ((11.0, 2.0, 3.0), (1.0, 2.0, 3.0), (0.0, 0.0, -4.0), (0.0, 0.0, -4.0)),
        ((1.0, 2.0, 3.0), (1.0, 2.0, 13.0), (-4.0, 0.0, 0.0), (-4.0, 0.0, 0.0)),
        ((1.0, 2.0, 3.0), (4.0, 6.0, 8.0), (-4.0, 3.0, 0.0), (-4.0, 3.0, 0.0)),
        ((1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (7.0, -4.0, 0.0), (0.0, -4.0, 0.0)),
        ((1.0, 2.0, 3.0), (1.0, 2.0, 13.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        ((1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (7.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        ((1.0, 2.0, 3.0), (4.0, 6.0, 8.0), (3.0, 4.0, 5.0), (0.0, 0.0, 0.0)),
        ((1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (0.0, 0.0, 1e-12), (0.0, 0.0, 1e-12)),
    ]
    builder = create()
    with builder.add_component_definition("Dimensions") as defn:
        for a, b, off, _ in samples:
            defn.add_dimension(a, b, off)
    builder.add_instance(defn)
    for a, b, off, _ in samples:
        builder.add_dimension(a, b, offset_vector=off)

    model = _parse_bytes(tmp_path, builder.to_bytes(), "vector_offsets.skp")
    assert len(model.root.dimensions) == len(samples)
    assert len(model.definitions) == 1
    def_dims = next(iter(model.definitions.values())).dimensions
    assert len(def_dims) == len(samples)
    for dims in (model.root.dimensions, def_dims):
        for dim, (a, b, _, expected) in zip(dims, samples):
            assert dim.a == pytest.approx(a, abs=1e-9)
            assert dim.b == pytest.approx(b, abs=1e-9)
            assert dim.offset_vector == pytest.approx(expected, abs=1e-9)


def test_invalid_vector_dimension_does_not_corrupt_following_records(tmp_path):
    builder = create()
    with pytest.raises(SkpWriteError):
        builder.add_dimension(KA, KA)
    with pytest.raises(SkpWriteError):
        builder.add_dimension(KA, KB, 5.0, offset_vector=(0.0, 0.0, 2.0))
    with pytest.raises(SkpWriteError):
        builder.add_dimension(KA, KB, 10.0, offset_vector=(0.0, 0.0, 2.0))
    builder.add_layer("AfterRejected")
    with builder.add_component_definition("Dimensions") as defn:
        for bad in (math.inf, math.nan):
            with pytest.raises(SkpWriteError):
                defn.add_dimension(KA, KB, (bad, 0.0, 0.0))
        with pytest.raises(SkpWriteError):
            defn.add_dimension(KA, KA, (0.0, 0.0, 1.0))
        with pytest.raises(SkpWriteError):
            defn.add_dimension(KA, KB, 5.0, offset_vector=(0.0, 0.0, 2.0))
        defn.add_dimension(KA, KB, (0.0, 0.0, 2.0))
    builder.add_instance(defn)
    for bad in (math.inf, math.nan):
        with pytest.raises(SkpWriteError):
            builder.add_dimension((bad, 0.0, 0.0), KB, (0.0, 0.0, 1.0))
    for bad_vec in ((1.0, 2.0), (1.0, 2.0, 3.0, 4.0), ()):
        with pytest.raises(SkpWriteError):
            builder.add_dimension(KA, KB, bad_vec)  # type: ignore[arg-type]
        with pytest.raises(SkpWriteError):
            builder.add_dimension(KA, KB, offset_vector=bad_vec)  # type: ignore[arg-type]
        with pytest.raises(SkpWriteError):
            builder.add_dimension(bad_vec, KB, 5.0)  # type: ignore[arg-type]
    builder.add_dimension(KA, KB, (0.0, 0.0, 3.0))

    model = _parse_bytes(tmp_path, builder.to_bytes(), "valid_after_invalid.skp")
    assert any(lay.name == "AfterRejected" for lay in model.layers)
    assert len(model.root.dimensions) == 1
    assert len(model.definitions) == 1
    def_dims = next(iter(model.definitions.values())).dimensions
    assert len(def_dims) == 1
    assert model.root.dimensions[0].offset_vector == pytest.approx((0.0, 0.0, 3.0), abs=1e-9)
    assert def_dims[0].offset_vector == pytest.approx((0.0, 0.0, 2.0), abs=1e-9)


def test_scalar_offset_accepts_decimal_and_float_like_numbers(tmp_path):
    from decimal import Decimal

    class FloatLike:
        def __init__(self, v: float) -> None:
            self._v = v

        def __float__(self) -> float:
            return self._v

    builder = create()
    builder.add_dimension((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), Decimal("3.5"))
    builder.add_dimension((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), FloatLike(4.25))
    try:
        import numpy as np  # type: ignore[import-not-found]
    except ImportError:
        np = None
    if np is not None:
        builder.add_dimension((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), np.float32(6.0))

    model = _parse_bytes(tmp_path, builder.to_bytes(), "decimal_offsets.skp")
    expected = [3.5, 4.25] + ([6.0] if np is not None else [])
    assert [d.offset for d in model.root.dimensions] == pytest.approx(expected, abs=1e-6)


def _patch_attached_connection(
    buf: bytearray,
    marker_x: float,
    conn_kind: int,
    params: tuple[float, float, float],
    target_ref: bytes,
    path_refs: list[bytes],
    *,
    extra: bytes = b"\x00\x00",
    second_refs: list[bytes] | None = None,
) -> None:
    needle = (
        _connection((marker_x, 0.0, 0.0))
        + b"\x00\x00"
        + b"\x00\x00"
        + _u32(0)
        + _u32(0)
    )
    at = _locate(buf, needle)
    second = second_refs or []
    repl = (
        _u32(conn_kind)
        + _u32(4)
        + _point_bytes(params)
        + target_ref
        + extra
        + _u32(len(path_refs))
        + b"".join(path_refs)
        + _u32(len(second))
        + b"".join(second)
    )
    buf[at : at + len(needle)] = repl


def _build_component_attached_dimensions_fixture() -> bytearray:
    """Build a classic SKP via openskp.create() and attach dimensions into
    components, nested components, groups, mirrored/scaled placements, and
    child components owned by a parent component (#840)."""
    from openskp import legacy

    b = create()
    with b.add_component_definition("LeftPost") as d_left:
        d_left.add_polyline([(1.0, 2.0, 3.0), (11.0, 22.0, 33.0)])
    with b.add_component_definition("RightPost") as d_right:
        d_right.add_polyline([(2.0, 4.0, 6.0), (7.0, 9.0, 11.0)])
    with b.add_component_definition("InnerBlock") as d_inner:
        d_inner.add_polyline([(1.0, 1.0, 1.0), (5.0, 7.0, 9.0)])
    with b.add_component_definition("OuterFrame") as d_outer:
        d_outer.add_polyline([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)])
        d_outer.add_instance(
            d_inner,
            name="inner_inst",
            translation=(10.0, 20.0, 5.0),
            matrix3x3=(2.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0),
        )
        d_outer.add_dimension((1001.0, 0.0, 0.0), (1002.0, 0.0, 0.0), 5.0, text="outer_to_inner")
        d_outer.add_dimension((1003.0, 0.0, 0.0), (1004.0, 0.0, 0.0), 5.0, text="outer_own_to_inner")
    with b.add_component_definition("MirrorPlate") as d_mir:
        d_mir.add_face([(1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (11.0, 12.0, 3.0), (1.0, 12.0, 3.0)])
        d_mir.add_construction_point((4.0, 5.0, 6.0))
        d_mir.add_construction_line((1.0, 2.0, 3.0), (11.0, 2.0, 3.0))

    c30 = math.cos(math.pi / 6.0)
    s30 = math.sin(math.pi / 6.0)
    with b.add_group(
        "PanelGroup",
        translation=(20.0, -30.0, 10.0),
        matrix3x3=(c30, 0.0, s30, 0.0, 1.0, 0.0, -s30, 0.0, c30),
    ) as d_grp:
        d_grp.add_polyline([(3.0, 4.0, 5.0), (13.0, 14.0, 15.0)])

    b.add_instance(
        d_left,
        name="left_inst",
        translation=(100.0, 200.0, 30.0),
        matrix3x3=(0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0),
    )
    b.add_instance(
        d_right,
        name="right_inst",
        translation=(300.0, -100.0, 40.0),
        matrix3x3=(-1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0),
    )
    c45 = math.cos(math.pi / 4.0)
    s45 = math.sin(math.pi / 4.0)
    b.add_instance(
        d_outer,
        name="outer_inst",
        translation=(-50.0, 40.0, 15.0),
        matrix3x3=(c45, -s45, 0.0, s45, c45, 0.0, 0.0, 0.0, 1.0),
    )
    b.add_instance(
        d_mir,
        name="mirror_inst",
        translation=(50.0, -20.0, 5.0),
        matrix3x3=(-2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.5),
    )
    b.add_instance(
        d_mir,
        name="uscale_inst",
        translation=(10.0, 20.0, 30.0),
    )

    for label, x1, x2 in [
        ("root_component", 2001.0, 2002.0),
        ("root_nested_2lvl", 2003.0, 2004.0),
        ("root_group", 2005.0, 2006.0),
        ("root_mirrored_scaled", 2007.0, 2008.0),
        ("root_uniform_scale", 2009.0, 2010.0),
        ("root_two_components", 2011.0, 2012.0),
        ("root_mixed_free_comp", 2013.0, 2014.0),
        ("root_edge_mid_and_param", 2015.0, 2016.0),
        ("root_guide_and_face", 2017.0, 2018.0),
        ("root_bad_path", 2019.0, 2020.0),
    ]:
        b.add_dimension((x1, 0.0, 0.0), (x2, 0.0, 0.0), 5.0, text=label)
    b.add_construction_point((101.0, 102.0, 103.0))

    raw = bytearray(b.to_bytes())
    # Give uscale_inst a homogeneous uniform scale factor xf[12] = 2.5.
    xf_needle = struct.pack("<4d", 10.0, 20.0, 30.0, 1.0)
    xf_at = _locate(raw, xf_needle)
    raw[xf_at + 24 : xf_at + 32] = struct.pack("<d", 2.5)

    # Walk once to map every created entity's store-map slot.
    ar = legacy._walk(bytes(raw))[0]
    verts: dict[int, tuple[float, float, float]] = {}
    edges: dict[int, tuple[int, int]] = {}
    faces: list[int] = []
    cpoints: list[int] = []
    clines: list[int] = []
    insts: dict[str, int] = {}
    for slot, ent in ar.slots.items():
        if ent[0] != "obj" or not isinstance(ent[2], dict):
            continue
        val = ent[2]
        if ent[1] == "CVertex":
            verts[slot] = tuple(val["xyz"])
        elif val.get("k") == "edge":
            edges[slot] = (val["v1"], val["v2"])
        elif val.get("k") == "face":
            faces.append(slot)
        elif val.get("k") == "cpoint" and val["pos"] != (101.0, 102.0, 103.0):
            cpoints.append(slot)
        elif val.get("k") == "cline":
            clines.append(slot)
        elif val.get("k") == "instance":
            insts[val["name"]] = slot

    def edge_by_pts(p1, p2):
        for es, (v1, v2) in edges.items():
            if verts[v1] == p1 and verts[v2] == p2:
                return es, v1, v2
        raise AssertionError((p1, p2))

    e_left, v_left1, v_left2 = edge_by_pts((1.0, 2.0, 3.0), (11.0, 22.0, 33.0))
    _, v_right1, v_right2 = edge_by_pts((2.0, 4.0, 6.0), (7.0, 9.0, 11.0))
    _, v_in1, v_in2 = edge_by_pts((1.0, 1.0, 1.0), (5.0, 7.0, 9.0))
    _, _v_out1, v_out2 = edge_by_pts((0.0, 0.0, 0.0), (20.0, 0.0, 0.0))
    _, v_mir1, v_mir2 = edge_by_pts((1.0, 2.0, 3.0), (11.0, 2.0, 3.0))
    _, v_mir3, _ = edge_by_pts((11.0, 12.0, 3.0), (1.0, 12.0, 3.0))
    _, v_grp1, v_grp2 = edge_by_pts((3.0, 4.0, 5.0), (13.0, 14.0, 15.0))

    # OuterFrame-owned dimensions into child InnerBlock
    _patch_attached_connection(raw, 1001.0, 2, (0.0, 0.0, 0.0), _ref(v_in1), [_ref(insts["inner_inst"])])
    _patch_attached_connection(raw, 1002.0, 2, (0.0, 0.0, 0.0), _ref(v_in2), [_ref(insts["inner_inst"])])
    _patch_attached_connection(raw, 1003.0, 2, (0.0, 0.0, 0.0), _ref(v_out2), [])
    _patch_attached_connection(raw, 1004.0, 2, (0.0, 0.0, 0.0), _ref(v_in2), [_ref(insts["inner_inst"])])

    # Root dimensions
    _patch_attached_connection(raw, 2001.0, 2, (0.0, 0.0, 0.0), _ref(v_left1), [_ref(insts["left_inst"])])
    _patch_attached_connection(raw, 2002.0, 2, (0.0, 0.0, 0.0), _ref(v_left2), [_ref(insts["left_inst"])])
    _patch_attached_connection(
        raw, 2003.0, 2, (0.0, 0.0, 0.0), _ref(v_in1), [_ref(insts["outer_inst"]), _ref(insts["inner_inst"])]
    )
    _patch_attached_connection(
        raw, 2004.0, 2, (0.0, 0.0, 0.0), _ref(v_in2), [_ref(insts["outer_inst"]), _ref(insts["inner_inst"])]
    )
    _patch_attached_connection(raw, 2005.0, 2, (0.0, 0.0, 0.0), _ref(v_grp1), [_ref(insts["PanelGroup"])])
    _patch_attached_connection(raw, 2006.0, 2, (0.0, 0.0, 0.0), _ref(v_grp2), [_ref(insts["PanelGroup"])])
    _patch_attached_connection(raw, 2007.0, 2, (0.0, 0.0, 0.0), _ref(v_mir1), [_ref(insts["mirror_inst"])])
    _patch_attached_connection(raw, 2008.0, 2, (0.0, 0.0, 0.0), _ref(v_mir3), [_ref(insts["mirror_inst"])])
    _patch_attached_connection(raw, 2009.0, 2, (0.0, 0.0, 0.0), _ref(v_mir1), [_ref(insts["uscale_inst"])])
    _patch_attached_connection(raw, 2010.0, 2, (0.0, 0.0, 0.0), _ref(v_mir3), [_ref(insts["uscale_inst"])])
    _patch_attached_connection(raw, 2011.0, 2, (0.0, 0.0, 0.0), _ref(v_left1), [_ref(insts["left_inst"])])
    _patch_attached_connection(raw, 2012.0, 2, (0.0, 0.0, 0.0), _ref(v_right2), [_ref(insts["right_inst"])])
    _patch_attached_connection(raw, 2013.0, 1, (7.0, 8.0, 9.0), b"\x00\x00", [])
    _patch_attached_connection(raw, 2014.0, 2, (0.0, 0.0, 0.0), _ref(v_left2), [_ref(insts["left_inst"])])
    _patch_attached_connection(raw, 2015.0, 4, (0.0, 0.0, 0.0), _ref(e_left), [_ref(insts["left_inst"])])
    _patch_attached_connection(raw, 2016.0, 5, (0.25, 0.0, 0.0), _ref(e_left), [_ref(insts["left_inst"])])
    _patch_attached_connection(raw, 2017.0, 3, (0.0, 0.0, 0.0), _ref(cpoints[0]), [_ref(insts["uscale_inst"])])
    _patch_attached_connection(raw, 2018.0, 7, (0.2, 0.7, 0.0), _ref(faces[0]), [_ref(insts["uscale_inst"])])
    # Unresolvable path (bogus instance slot) and extra-ref path must stay None
    _patch_attached_connection(raw, 2019.0, 2, (0.0, 0.0, 0.0), _ref(v_mir2), [_ref(9999, True)])
    _patch_attached_connection(
        raw, 2020.0, 6, (3.0, 0.0, 0.0), _ref(clines[0]), [_ref(insts["uscale_inst"])]
    )
    return raw


def test_component_attached_dimension_paths_resolve_in_owner_space(tmp_path):
    model = _parse_bytes(tmp_path, _build_component_attached_dimensions_fixture(), "comp_dims.skp")
    _expect_tail(model)

    by_text = {d.text: d for d in model.root.dimensions}
    assert by_text["root_component"].a == pytest.approx((98.0, 201.0, 33.0), abs=1e-9)
    assert by_text["root_component"].b == pytest.approx((78.0, 211.0, 63.0), abs=1e-9)

    s2 = math.sqrt(2.0) / 2.0
    assert by_text["root_nested_2lvl"].a == pytest.approx((-50.0 - 7.0 * s2, 40.0 + 31.0 * s2, 21.0), abs=1e-9)
    assert by_text["root_nested_2lvl"].b == pytest.approx((-50.0 + 9.0 * s2, 40.0 + 31.0 * s2, 27.0), abs=1e-9)

    c30 = math.cos(math.pi / 6.0)
    s30 = math.sin(math.pi / 6.0)
    assert by_text["root_group"].a == pytest.approx(
        (20.0 + 3.0 * c30 + 5.0 * s30, -26.0, 10.0 - 3.0 * s30 + 5.0 * c30), abs=1e-9
    )
    assert by_text["root_group"].b == pytest.approx(
        (20.0 + 13.0 * c30 + 15.0 * s30, -16.0, 10.0 - 13.0 * s30 + 15.0 * c30), abs=1e-9
    )

    assert by_text["root_mirrored_scaled"].a == pytest.approx((48.0, -14.0, 6.5), abs=1e-9)
    assert by_text["root_mirrored_scaled"].b == pytest.approx((28.0, 16.0, 6.5), abs=1e-9)

    assert by_text["root_uniform_scale"].a == pytest.approx((27.5, 55.0, 82.5), abs=1e-9)
    assert by_text["root_uniform_scale"].b == pytest.approx((52.5, 80.0, 82.5), abs=1e-9)

    assert by_text["root_two_components"].a == pytest.approx((98.0, 201.0, 33.0), abs=1e-9)
    assert by_text["root_two_components"].b == pytest.approx((293.0, -109.0, 51.0), abs=1e-9)

    assert by_text["root_mixed_free_comp"].a == pytest.approx((7.0, 8.0, 9.0), abs=1e-9)
    assert by_text["root_mixed_free_comp"].b == pytest.approx((78.0, 211.0, 63.0), abs=1e-9)

    assert by_text["root_edge_mid_and_param"].a == pytest.approx((88.0, 206.0, 48.0), abs=1e-9)
    assert by_text["root_edge_mid_and_param"].b == pytest.approx((93.0, 203.5, 40.5), abs=1e-9)

    assert by_text["root_guide_and_face"].a == pytest.approx((35.0, 62.5, 90.0), abs=1e-9)
    assert by_text["root_guide_and_face"].b == pytest.approx((32.5, 72.5, 82.5), abs=1e-9)

    assert by_text["root_bad_path"].a is None
    assert by_text["root_bad_path"].b == pytest.approx((35.0, 55.0, 82.5), abs=1e-9)

    outer_defs = [d for d in model.definitions.values() if d.name == "OuterFrame"]
    assert len(outer_defs) == 1
    outer_by_text = {d.text: d for d in outer_defs[0].dimensions}
    assert outer_by_text["outer_to_inner"].a == pytest.approx((12.0, 19.0, 6.0), abs=1e-9)
    assert outer_by_text["outer_to_inner"].b == pytest.approx((20.0, 11.0, 12.0), abs=1e-9)
    assert outer_by_text["outer_own_to_inner"].a == pytest.approx((20.0, 0.0, 0.0), abs=1e-9)
    assert outer_by_text["outer_own_to_inner"].b == pytest.approx((20.0, 11.0, 12.0), abs=1e-9)


def test_capilla_quiroz_classic_dimensions_all_resolve():
    import pathlib

    fixture = pathlib.Path(__file__).parent / "fixtures" / "capilla_quiroz_v17.skp"
    model = SkpFile.open(str(fixture)).parse()
    assert len(model.root.dimensions) == 28
    assert sum(1 for d in model.root.dimensions if d.a is None or d.b is None) == 0
    expected_mid = (-312.4080734876256, 19.749055477327147, 39.179562728371565)
    assert model.root.dimensions[12].b == pytest.approx(expected_mid, abs=1e-9)
    assert model.root.dimensions[13].a == pytest.approx(expected_mid, abs=1e-9)


def test_dimension_with_inline_instance_in_path_resolves_and_keeps_instance(tmp_path):
    """When MFC serializes a path instance inline inside a dimension written
    before that instance, the instance stays in the entity list and the
    dimension resolves through its walker slot."""
    from openskp import legacy

    b = create()
    with b.add_component_definition("UnitBox") as d:
        d.add_polyline([(1.0, 2.0, 3.0), (5.0, 6.0, 7.0)])
    b.add_dimension((4001.0, 0.0, 0.0), (4002.0, 0.0, 0.0), 5.0, text="inline_inst_dim")
    b.add_instance(
        d,
        name="box_inst",
        translation=(100.0, 200.0, 300.0),
        matrix3x3=(2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 4.0),
    )
    b.add_construction_point((101.0, 102.0, 103.0))
    raw = bytearray(b.to_bytes())

    ar = legacy._walk(bytes(raw))[0]
    verts = {
        s: tuple(ent[2]["xyz"])
        for s, ent in ar.slots.items()
        if ent[0] == "obj" and ent[1] == "CVertex"
    }
    v1 = next(s for s, p in verts.items() if p == (1.0, 2.0, 3.0))
    v2 = next(s for s, p in verts.items() if p == (5.0, 6.0, 7.0))

    # Locate the serialized CComponentInstance record in the root entity list
    # (from its class declaration FF FF ... CComponentInstance up to the next
    # record's FF FF ... CConstructionPoint) and move it inline into end[0]'s
    # path, leaving a back-ref to its new slot in end[1]'s path and in the root
    # entity list.
    inst_marker = b"\xff\xff"
    inst_cls_pos = raw.find(b"CComponentInstance")
    assert inst_cls_pos > 6
    inst_start = inst_cls_pos - 6
    assert raw[inst_start : inst_start + 2] == inst_marker
    cp_cls_pos = raw.find(b"CConstructionPoint")
    assert cp_cls_pos > inst_start
    inst_end = cp_cls_pos - 6
    inst_bytes = bytes(raw[inst_start:inst_end])
    inst_slot = next(
        s for s, ent in ar.slots.items()
        if ent[0] == "obj" and isinstance(ent[2], dict) and ent[2].get("k") == "instance"
    )
    # Moving the instance into the dimension's first path (before CConstructionPoint
    # and before any later object) gives it the exact same slot number because
    # nothing else was allocated between the dimension and the instance!
    raw[inst_start:inst_end] = _ref(inst_slot)
    _patch_attached_connection(raw, 4001.0, 2, (0.0, 0.0, 0.0), _ref(v1), [inst_bytes])
    _patch_attached_connection(raw, 4002.0, 2, (0.0, 0.0, 0.0), _ref(v2), [_ref(inst_slot)])

    model = _parse_bytes(tmp_path, raw, "inline_inst_dim.skp")
    _expect_tail(model)
    assert len(model.root.instances) == 1
    assert model.root.instances[0].name == "box_inst"
    assert len(model.root.dimensions) == 1
    dim = model.root.dimensions[0]
    assert dim.a == pytest.approx((102.0, 206.0, 312.0), abs=1e-9)
    assert dim.b == pytest.approx((110.0, 218.0, 328.0), abs=1e-9)
