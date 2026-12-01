from pathlib import Path
import pytest

from openskp import SkpFile, create, create_vff, open_existing, to_python_code

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("fixture_name,is_vff", [
    ("sdk_text_leaders_2017.skp", False),
    ("sdk_text_leaders_2021.skp", True),
])
def test_sdk_text_leader_fixtures_match_sketchup_api(fixture_name: str, is_vff: bool):
    model = SkpFile.open(FIXTURES / fixture_name).parse()
    by_text = {t.text: t for t in model.root.texts}
    assert list(by_text) == [
        "Free pushpin",
        "Free view",
        "Vertex pushpin",
        "Vertex view",
        "Hidden leader",
        "Screen note",
    ]

    fp = by_text["Free pushpin"]
    assert fp.point == pytest.approx((100.0, 50.0, 20.0))
    assert fp.leader == pytest.approx((130.0, 60.0, 45.0))
    assert fp.label_point == pytest.approx((130.0, 60.0, 45.0))
    assert (fp.leader_type, fp.arrow_type) == (2, 3)

    fv = by_text["Free view"]
    assert fv.point == pytest.approx((30.0, -10.0, 5.0))
    assert fv.leader == pytest.approx((25.0, 18.0, 0.0))
    assert fv.label_point == pytest.approx((25.0, 18.0, 0.0))
    assert (fv.leader_type, fv.arrow_type) == (1, 1)

    vp = by_text["Vertex pushpin"]
    assert vp.point == pytest.approx((20.0, 30.0, 0.0))
    assert vp.leader == pytest.approx((-12.0, 15.0, 22.0))
    assert vp.label_point == pytest.approx((-12.0, 15.0, 22.0))
    assert (vp.leader_type, vp.arrow_type) == (2, 4)

    vv = by_text["Vertex view"]
    assert vv.point == pytest.approx((20.0, 0.0, 0.0))
    assert vv.leader == pytest.approx((16.0, -9.0, 0.0))
    assert vv.label_point == pytest.approx((16.0, -9.0, 0.0))
    assert (vv.leader_type, vv.arrow_type) == (1, 2)

    hid = by_text["Hidden leader"]
    assert hid.point == pytest.approx((40.0, 15.0, 8.0))
    assert hid.leader == pytest.approx((10.0, 20.0, 30.0))
    assert hid.label_point == pytest.approx((10.0, 20.0, 30.0))
    assert (hid.leader_type, hid.arrow_type) == (0, 3)

    scr = by_text["Screen note"]
    if is_vff:
        assert scr.point is None
    else:
        assert scr.point == pytest.approx((0.0, 0.0, 0.0))
    assert scr.leader == pytest.approx((0.0, 0.0, 0.0))
    assert scr.label_point == pytest.approx((0.0, 0.0, 0.0))
    assert scr.screen_position == pytest.approx((0.25, 0.75))
    assert (scr.leader_type, scr.arrow_type) == (0, 0)


@pytest.mark.parametrize("factory", [create, create_vff])
def test_writers_store_leader_vector_directly(tmp_path: Path, factory):
    builder = factory()
    with builder.add_component_definition("Sub") as sub:
        sub.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
        sub.add_text("comp_pin", (5.0, 6.0, 7.0), (-3.0, 4.0, 9.0))
    builder.add_instance(sub, translation=(50.0, 0.0, 0.0))
    builder.add_text("pin", (100.0, 50.0, 20.0), (130.0, 60.0, 45.0))
    builder.add_text("view", (30.0, -10.0, 5.0), (25.0, 18.0, 0.0), leader_type=1, arrow_type=1)
    builder.add_text("hidden_disp", (40.0, 15.0, 8.0), (10.0, 20.0, 30.0), display_leader=False)
    builder.add_text("screen", (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), screen_position=(0.25, 0.75))

    out = tmp_path / "written.skp"
    builder.save(str(out))
    model = SkpFile.open(out).parse()

    by_text = {t.text: t for t in model.root.texts}
    assert by_text["pin"].point == pytest.approx((100.0, 50.0, 20.0))
    assert by_text["pin"].leader == pytest.approx((130.0, 60.0, 45.0))
    assert by_text["pin"].label_point == pytest.approx((130.0, 60.0, 45.0))
    assert by_text["pin"].leader_type == 2

    assert by_text["view"].point == pytest.approx((30.0, -10.0, 5.0))
    assert by_text["view"].leader == pytest.approx((25.0, 18.0, 0.0))
    assert by_text["view"].leader_type == 1

    assert by_text["hidden_disp"].point == pytest.approx((40.0, 15.0, 8.0))
    assert by_text["hidden_disp"].leader == pytest.approx((10.0, 20.0, 30.0))
    assert by_text["hidden_disp"].display_leader is False

    assert by_text["screen"].screen_position == pytest.approx((0.25, 0.75))
    assert by_text["screen"].leader_type == 0

    sub_def = next(d for d in model.definitions.values() if d.name == "Sub")
    assert len(sub_def.texts) == 1
    assert sub_def.texts[0].point == pytest.approx((5.0, 6.0, 7.0))
    assert sub_def.texts[0].leader == pytest.approx((-3.0, 4.0, 9.0))
    assert sub_def.texts[0].label_point == pytest.approx((-3.0, 4.0, 9.0))


def test_open_existing_and_to_python_code_with_text_leaders(tmp_path: Path):
    src = create()
    src.add_face([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)])
    src.add_text("orig", (10.0, 20.0, 30.0), (4.0, 5.0, 6.0))
    src_path = tmp_path / "src.skp"
    src.save(str(src_path))

    rebuilt, _, _ = open_existing(src_path)
    rebuilt.add_text("pin", (100.0, 50.0, 20.0), (130.0, 60.0, 45.0))
    edited_path = tmp_path / "edited.skp"
    rebuilt.save(str(edited_path))

    edited_model = SkpFile.open(edited_path).parse()
    assert [t.text for t in edited_model.root.texts] == ["pin"]
    assert edited_model.root.texts[0].point == pytest.approx((100.0, 50.0, 20.0))
    assert edited_model.root.texts[0].leader == pytest.approx((130.0, 60.0, 45.0))
    assert edited_model.root.texts[0].label_point == pytest.approx((130.0, 60.0, 45.0))

    code = to_python_code(edited_model)
    ns = {}
    exec(code, ns)
    regen_path = tmp_path / "regen.skp"
    regen_path.write_bytes(ns["build"]())
    regen_model = SkpFile.open(regen_path).parse()
    assert len(regen_model.root.faces) == 1
    assert regen_model.root.texts == []


def _on_saved_view(model, leader):
    import math

    cam = model.camera
    assert cam is not None
    sx, sy, sz = (cam.target[i] - cam.eye[i] for i in range(3))
    sl = math.sqrt(sx * sx + sy * sy + sz * sz)
    sight = (sx / sl, sy / sl, sz / sl)
    rx = sight[1] * cam.up[2] - sight[2] * cam.up[1]
    ry = sight[2] * cam.up[0] - sight[0] * cam.up[2]
    rz = sight[0] * cam.up[1] - sight[1] * cam.up[0]
    rl = math.sqrt(rx * rx + ry * ry + rz * rz)
    right = (rx / rl, ry / rl, rz / rl)
    up = (
        right[1] * sight[2] - right[2] * sight[1],
        right[2] * sight[0] - right[0] * sight[2],
        right[0] * sight[1] - right[1] * sight[0],
    )
    return tuple(leader[0] * right[i] + leader[1] * up[i] for i in range(3))


@pytest.mark.parametrize("name", ["text_labels_2018.skp", "text_labels_2027.skp"])
def test_attached_labels_and_leaders_match_sketchup(name: str):
    model = SkpFile.open(FIXTURES / name).parse()
    assert len(model.root.texts) == 4
    assert model.camera is not None
    assert model.camera.eye == pytest.approx((189.1816, -240.1043, 74.0176), abs=1e-3)
    assert model.camera.parallel is False
    assert model.camera.fov == pytest.approx(35.0)

    by_text = {t.text: t for t in model.root.texts}
    assert by_text["Free view"].point == pytest.approx((30.0, 0.0, 0.0), abs=1e-3)
    assert by_text["Free pin"].point == pytest.approx((40.0, -20.0, 5.0), abs=1e-3)
    assert by_text["Attached view"].point == pytest.approx((110.0, 66.3205, 21.7321), abs=1e-3)
    assert by_text["Attached pin"].point == pytest.approx((110.0, 66.3205, 21.7321), abs=1e-3)

    assert by_text["Free pin"].leader_type == 2
    assert by_text["Free pin"].leader == pytest.approx((-10.0, -5.0, 30.0), abs=1e-3)
    assert by_text["Attached pin"].leader == pytest.approx((12.0, -8.0, 18.0), abs=1e-3)

    assert by_text["Free view"].leader_type == 1
    assert _on_saved_view(model, by_text["Free view"].leader) == pytest.approx(
        (5.4023, 5.5902, 14.9105), abs=1e-3
    )
    assert _on_saved_view(model, by_text["Attached view"].leader) == pytest.approx(
        (6.476, 8.0151, 27.257), abs=1e-3
    )


def test_classic_parallel_and_vff_saved_cameras():
    classic = SkpFile.open(FIXTURES / "classic_scenes_2018.skp").parse()
    assert classic.camera is not None
    assert classic.camera.eye == pytest.approx((50.0, 30.0, 400.0))
    assert classic.camera.target == pytest.approx((50.0, 30.0, 0.0))
    assert classic.camera.parallel is True
    assert classic.camera.ortho_height == pytest.approx(150.0)

    vff = SkpFile.open(FIXTURES / "Untitled.skp").parse()
    assert vff.camera is not None
    assert vff.camera.eye == pytest.approx((452.09, -974.12, 367.93), abs=0.01)
    assert vff.camera.target[0] == pytest.approx(226.24, abs=0.01)
    assert vff.camera.parallel is False
    assert vff.camera.fov == pytest.approx(35.0)
