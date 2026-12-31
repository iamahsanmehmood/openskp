"""Tests for openskp.edit - loading an existing legacy .skp file and
rebuilding it as a new SkpBuilder (see that module's own docstring for the
exact scope and known fidelity gaps this suite exercises).
"""
from __future__ import annotations

import pathlib

import pytest

from openskp import SkpFile, edit
from openskp.create import SkpWriteError, create

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CPP_FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "cpp" / "tests" / "fixtures"
SQUARE = [(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)]


def _make_test_png(size: int = 4, rgb=(200, 50, 50)) -> bytes:
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))
    idat = chunk(b"IDAT", zlib.compress(raw))
    iend = chunk(b"IEND", b"")
    return sig + ihdr + idat + iend


class TestOpenExisting:
    def test_rejects_vff_source(self):
        with pytest.raises(SkpWriteError, match="not a legacy-format"):
            edit.open_existing(FIXTURES / "SU_File.skp")

    def test_rejects_nonexistent_file(self):
        with pytest.raises(FileNotFoundError):
            edit.open_existing(FIXTURES / "does_not_exist.skp")

    def test_round_trips_simple_file(self, tmp_path):
        builder = create()
        red = builder.add_material("Red", (255, 0, 0))
        roof = builder.add_layer("Roof")
        with builder.add_component_definition("Chair") as chair:
            chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)], material=red)
        builder.add_instance(chair, translation=(0, 0, 0))
        builder.add_instance(chair, translation=(50, 0, 0))
        builder.add_face(SQUARE, material=red, layer=roof)
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        data = new_builder.to_bytes()
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(data)
        rebuilt = SkpFile.open(str(out)).parse()

        assert len(rebuilt.root.faces) == 1
        assert len(rebuilt.root.instances) == 2
        assert len(rebuilt.definitions) == 1
        chair_defn = next(iter(rebuilt.definitions.values()))
        assert chair_defn.name == "Chair"
        assert len(chair_defn.faces) == 1
        assert [m.name for m in rebuilt.materials] == ["Red"]
        assert "Roof" in [layer.name for layer in rebuilt.layers]

    def test_preserves_instance_translation(self, tmp_path):
        builder = create()
        with builder.add_component_definition("Post") as post:
            post.add_face([(0, 0, 0), (5, 0, 0), (5, 5, 0), (0, 5, 0)])
        builder.add_instance(post, translation=(37.5, -12.25, 8.0))
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        inst = rebuilt.root.instances[0]
        assert (inst.matrix[9], inst.matrix[10], inst.matrix[11]) == pytest.approx((37.5, -12.25, 8.0))

    def test_preserves_instance_hidden_and_layer_color(self, tmp_path):
        builder = create()
        roof = builder.add_layer("Roof", color=(150, 75, 30), hidden=True)
        with builder.add_component_definition("Post") as post:
            post.add_face([(0, 0, 0), (5, 0, 0), (5, 5, 0), (0, 5, 0)])
        builder.add_instance(post, hidden=True, layer=roof)
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        assert rebuilt.root.instances[0].hidden is True
        roof_layer = next(layer for layer in rebuilt.layers if layer.name == "Roof")
        assert (roof_layer.color_r, roof_layer.color_g, roof_layer.color_b) == (150, 75, 30)
        assert roof_layer.hidden is True

    def test_nested_definition_dependency_order(self, tmp_path):
        # Car nests 2 instances of Wheel - Wheel must be fully built and
        # closed before Car opens (write order matters for this format).
        builder = create()
        with builder.add_component_definition("Wheel") as wheel:
            wheel.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
        with builder.add_component_definition("Car") as car:
            car.add_face([(0, 0, 0), (100, 0, 0), (100, 50, 0), (0, 50, 0)])
            car.add_instance(wheel, translation=(10, 10, 0))
            car.add_instance(wheel, translation=(80, 10, 0))
        builder.add_instance(car)
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        by_name = {d.name: d for d in rebuilt.definitions.values()}
        assert set(by_name) == {"Wheel", "Car"}
        assert len(by_name["Car"].instances) == 2

    def test_materials_and_layers_reusable_after_replay(self, tmp_path):
        # The practical gap independent testing surfaced: after
        # open_existing(), a caller needs a way to reuse the source
        # file's own materials/layers on new geometry without reaching
        # into a private attribute.
        builder = create()
        red = builder.add_material("Red", (255, 0, 0))
        roof = builder.add_layer("Roof")
        builder.add_face(SQUARE, material=red, layer=roof)
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        assert "Red" in new_builder.materials_by_name
        assert "Roof" in new_builder.layers_by_name
        # The reused handle actually works on new geometry, not just present.
        new_builder.add_face(
            [(300, 0, 0), (310, 0, 0), (310, 10, 0), (300, 10, 0)],
            material=new_builder.materials_by_name["Red"],
            layer=new_builder.layers_by_name["Roof"],
        )
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()
        assert len(rebuilt.materials) == 1  # still just "Red" - reused, not duplicated
        assert len(rebuilt.root.faces) == 2

    def test_definitions_returned_by_name(self, tmp_path):
        builder = create()
        with builder.add_component_definition("Wheel") as wheel:
            wheel.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
        builder.add_instance(wheel, translation=(0, 0, 0))
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        assert "Wheel" in definitions
        # The returned definition is directly usable for a NEW placement.
        new_builder.add_instance(definitions["Wheel"], translation=(100, 0, 0))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()
        assert len(rebuilt.definitions) == 1  # still just one Wheel definition
        assert len(rebuilt.root.instances) == 2  # but now placed twice

    def test_new_material_layer_definition_group_all_rejected_after_replay(self, tmp_path):
        # Documented, tested constraint (not a bug): replaying a source
        # file's own root-level geometry already finalizes the writer's
        # materials/layers/definitions sections, per the same file-format
        # ordering requirement every create() builder has always had.
        builder = create()
        builder.add_face(SQUARE)
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        with pytest.raises(SkpWriteError, match="before any add_face"):
            new_builder.add_material("Chrome", (180, 180, 185))
        with pytest.raises(SkpWriteError, match="before any add_face"):
            new_builder.add_layer("Extra")
        with pytest.raises(SkpWriteError, match="before any add_face/add_instance"):
            new_builder.add_component_definition("New")
        with pytest.raises(SkpWriteError, match="before any add_face/add_instance"):
            new_builder.add_group("NewGroup")

    def test_positioned_texture_round_trips(self, tmp_path):
        png_path = tmp_path / "tex.png"
        png_path.write_bytes(_make_test_png())
        builder = create()
        brick = builder.add_texture_material("Brick", str(png_path))
        builder.add_face(
            SQUARE, material=brick,
            front_uv=[((0.0, 0.0, 0.0), (0.0, 0.0)), ((50.0, 0.0, 0.0), (1.0, 0.0)), ((0.0, 50.0, 0.0), (0.0, 1.0))],
        )
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        face = next(iter(rebuilt.root.faces.values()))
        assert face.uv_transform is not None
        assert rebuilt.materials[0].texture is not None
        assert rebuilt.materials[0].texture.data == _make_test_png()

    def test_default_projected_texture_uv_matches_source(self, tmp_path):
        # Found via cross-language analysis (2026-08-28, alongside
        # TypeScript's toTypeScriptCode): _replay_materials wrote every
        # rebuilt texture material with the library's default applied
        # height (a corrupted sentinel), and _replay_uv only replayed a
        # face's UV when it already had an explicit uv_transform - leaving
        # a DEFAULT-projected textured face's material (and thus its real
        # SketchUp rendering) corrupted end to end. Both are fixed; this
        # checks the actual rendered UV at every vertex matches, not just
        # "some texture data round-tripped".
        png_path = tmp_path / "tex.png"
        png_path.write_bytes(_make_test_png())
        builder = create()
        # applied_height=1.0 so the SOURCE file itself isn't corrupted -
        # a fair, apples-to-apples fixture (see create.py's own note on
        # the sentinel).
        brick = builder.add_texture_material("Brick", str(png_path), applied_height=1.0)
        builder.add_face(SQUARE, material=brick)  # no front_uv - default projection
        src = tmp_path / "source.skp"
        builder.save(str(src))

        source = SkpFile.open(str(src)).parse()
        new_builder, warnings, definitions = edit.open_existing(str(src))
        assert not any("tile size" in w for w in warnings)
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        from openskp._face_groups import compute_face_uv, face_uv_basis, reconstruct_loop_vertices

        def face_uvs(model):
            mat = model.materials[0]
            face = next(iter(model.root.faces.values()))
            edges = {e.id: (e.v1_id, e.v2_id) for e in model.root.edges.values()}
            vids = reconstruct_loop_vertices(face.loops[0], edges)
            pts = [(model.root.vertices[v].x, model.root.vertices[v].y, model.root.vertices[v].z) for v in vids]
            xr, yr = face_uv_basis(face.normal)
            tile_w = mat.texture.width or 1.0
            tile_h = mat.texture.height or 1.0
            return [compute_face_uv(p, xr, yr, face.uv_transform, tile_w, tile_h) for p in pts]

        source_uvs = face_uvs(source)
        rebuilt_uvs = face_uvs(rebuilt)
        assert len(source_uvs) == len(rebuilt_uvs)
        for (su, sv), (ru, rv) in zip(source_uvs, rebuilt_uvs):
            assert su == pytest.approx(ru, abs=1e-6)
            assert sv == pytest.approx(rv, abs=1e-6)

    def test_empty_instance_name_is_preserved_not_replaced(self, tmp_path):
        # Found via cross-language analysis (2026-08-28): add_instance's
        # own `name or definition.name` fallback (now `name if name is not
        # None else ...`) and _replay_instance's `inst.name or None` both
        # silently replaced a genuinely empty instance name with its
        # definition's name - a real difference, not cosmetic (a later
        # rename of the definition would no longer show through).
        builder = create()
        with builder.add_component_definition("Box") as box:
            box.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
        builder.add_instance(box, name="", translation=(0.0, 0.0, 0.0))
        src = tmp_path / "source.skp"
        builder.save(str(src))

        source = SkpFile.open(str(src)).parse()
        assert source.root.instances[0].name == ""

        new_builder, warnings, definitions = edit.open_existing(str(src))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()
        assert rebuilt.root.instances[0].name == ""

    def test_empty_definition_name_is_preserved_not_replaced(self, tmp_path):
        # Found via cross-language analysis (2026-08-28), same bug class as
        # the empty INSTANCE name case just above: `defn.name or
        # f"Definition{def_id}"` silently replaced a genuinely empty
        # definition name with a fabricated one. SketchUp Groups are
        # internally just unnamed component definitions (unlike
        # Components, which SketchUp auto-names), so an empty name is
        # common in real files, not an edge case.
        builder = create()
        with builder.add_component_definition("") as box:
            box.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
        builder.add_instance(box, translation=(0.0, 0.0, 0.0))
        src = tmp_path / "source.skp"
        builder.save(str(src))

        source = SkpFile.open(str(src)).parse()
        assert next(iter(source.definitions.values())).name == ""

        new_builder, warnings, definitions = edit.open_existing(str(src))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()
        assert next(iter(rebuilt.definitions.values())).name == ""

    def test_face_with_hole_round_trips(self, tmp_path):
        # add_face's holes= support (added alongside this module) means a
        # multi-loop face is now faithfully replayed, not skipped.
        wall = [(0.0, 0.0, 0.0), (200.0, 0.0, 0.0), (200.0, 100.0, 0.0), (0.0, 100.0, 0.0)]
        window = [(80.0, 30.0, 0.0), (120.0, 30.0, 0.0), (120.0, 70.0, 0.0), (80.0, 70.0, 0.0)]
        builder = create()
        builder.add_face(wall, holes=[window])
        src = tmp_path / "source.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        assert not any("hole" in w for w in warnings)
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()
        face = next(iter(rebuilt.root.faces.values()))
        assert len(face.loops) == 2

    def test_face_with_invalid_hole_is_skipped_not_corrupting(self, tmp_path):
        # A hole loop that isn't on the face's own plane is something
        # write_face itself rejects (upfront-validated, before writing
        # any bytes) - simulate the reader seeing one anyway by
        # monkeypatching a parsed definition's faces, confirming the
        # skip-this-face path doesn't corrupt geometry written afterward.
        from openskp.model import Edge, Face, Vertex

        builder = create()
        builder.add_face(SQUARE)
        builder.add_face([(200, 0, 0), (300, 0, 0), (300, 100, 0), (200, 100, 0)])
        src = tmp_path / "source.skp"
        builder.save(str(src))

        model = SkpFile.open(str(src)).parse()
        first_id = next(iter(model.root.faces))
        original = model.root.faces[first_id]

        # Fabricate an off-plane "hole" loop using fresh vertex/edge ids.
        off_plane_pts = [(20.0, 20.0, 5.0), (40.0, 20.0, 5.0), (40.0, 40.0, 5.0), (20.0, 40.0, 5.0)]
        base_vid = max(model.root.vertices) + 1
        base_eid = max(model.root.edges) + 1
        hole_loop = []
        for i, p in enumerate(off_plane_pts):
            vid = base_vid + i
            model.root.vertices[vid] = Vertex(id=vid, x=p[0], y=p[1], z=p[2])
        for i in range(4):
            eid = base_eid + i
            v1 = base_vid + i
            v2 = base_vid + (i + 1) % 4
            model.root.edges[eid] = Edge(id=eid, v1_id=v1, v2_id=v2)
            hole_loop.append((eid, 1))

        model.root.faces[first_id] = Face(id=original.id, loops=[original.loops[0], hole_loop])

        new_builder = create()
        warnings = []
        material_slots = edit._replay_materials(new_builder, model, warnings)
        layer_slots = {}
        edit._replay_body(new_builder, model.root, model, material_slots, layer_slots, warnings, "root", {})
        assert any("skipped" in w for w in warnings)
        data = new_builder.to_bytes()
        # self-parses cleanly and the second (valid) face survived
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(data)
        rebuilt = SkpFile.open(str(out)).parse()
        assert len(rebuilt.root.faces) == 1

    def test_empty_source_can_still_be_saved_after_adding_geometry(self, tmp_path):
        from openskp._blank_document import build_blank_v17

        empty_path = tmp_path / "empty_v17.skp"
        empty_path.write_bytes(build_blank_v17().data)
        new_builder, warnings, definitions = edit.open_existing(empty_path)
        with pytest.raises(SkpWriteError, match="no geometry"):
            new_builder.to_bytes()
        new_builder.add_face(SQUARE)
        data = new_builder.to_bytes()
        assert len(data) > 0

    def test_open_existing_preserves_opened_file_defaults(self, tmp_path):
        from openskp._blank_document import (
            ClassicDefaults,
            _pack_abgr,
            build_blank_v17,
            extract_classic_defaults,
        )

        # 1. Real-world SketchUp 2017 file ("Barcelona", "[Urban Planning Style]", Layer0 (255, 84, 84)).
        capilla = FIXTURES / "capilla_quiroz_v17.skp"
        if capilla.exists():
            orig_raw = capilla.read_bytes()
            orig_model = SkpFile.open(str(capilla)).parse()
            orig_def = extract_classic_defaults(orig_raw, orig_model)
            rebuilt_builder, _, _ = edit.open_existing(str(capilla))
            rebuilt_bytes = rebuilt_builder.to_bytes()
            rebuilt_path = tmp_path / "capilla_defaults_rebuilt.skp"
            rebuilt_path.write_bytes(rebuilt_bytes)
            rebuilt_model = SkpFile.open(str(rebuilt_path)).parse()
            rebuilt_def = extract_classic_defaults(rebuilt_bytes, rebuilt_model)

            assert rebuilt_model.face_front_color == orig_model.face_front_color
            assert rebuilt_model.face_back_color == orig_model.face_back_color
            assert rebuilt_model.color_by_tag == orig_model.color_by_tag
            assert (
                rebuilt_model.layers[0].color_r,
                rebuilt_model.layers[0].color_g,
                rebuilt_model.layers[0].color_b,
            ) == (orig_model.layers[0].color_r, orig_model.layers[0].color_g, orig_model.layers[0].color_b)
            assert rebuilt_def.city == "Barcelona"
            assert rebuilt_def.country == orig_def.country
            assert rebuilt_def.latitude == pytest.approx(orig_def.latitude)
            assert rebuilt_def.longitude == pytest.approx(orig_def.longitude)
            assert rebuilt_def.tz_offset == pytest.approx(orig_def.tz_offset)
            assert rebuilt_def.saved_style_name == orig_def.saved_style_name
            assert rebuilt_def.camera_eye == pytest.approx(orig_def.camera_eye)
            assert rebuilt_def.camera_target == pytest.approx(orig_def.camera_target)
            assert rebuilt_def.camera_perspective == orig_def.camera_perspective
            assert rebuilt_def.length_unit == orig_def.length_unit
            assert rebuilt_def.length_format == orig_def.length_format
            assert rebuilt_def.dim_font_name == orig_def.dim_font_name
            assert rebuilt_def.text_font_name == orig_def.text_font_name

        # 2. Custom non-OpenSKP defaults (metric mm, custom style, custom fonts, color_by_tag=True).
        custom = ClassicDefaults(
            model_guid="11223344-5566-4777-8899-aabbccddeeff",
            has_model_guid=True,
            length_unit=2,
            length_precision=1,
            length_format=0,
            camera_eye=(12.0, -34.0, 56.0),
            camera_target=(1.0, 2.0, 3.0),
            camera_up=(0.0, 0.0, 1.0),
            camera_perspective=False,
            camera_fov=42.0,
            camera_ortho_height=222.0,
            layer0_color=(10, 20, 30, 255),
            layer0_hidden=True,
            city="Zurich",
            country="Switzerland",
            longitude=8.5417,
            latitude=47.3769,
            tz_offset=1.0,
            shadow_time=1700000000,
            shadow_light=62,
            shadow_dark=28,
            dim_font_name="Georgia",
            dim_font_point_size=14,
            text_font_name="Courier New",
            text_font_point_size=11,
            saved_style_guid="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            saved_style_name="Custom Studio",
            saved_style_description="Opened file style.",
            saved_style_items={
                2002: float(_pack_abgr(210, 200, 190, 255)),
                2003: float(_pack_abgr(90, 100, 110, 255)),
                4000: float(_pack_abgr(240, 240, 235, 255)),
                4002: 1.0,
                4004: 1.0,
                7011: 1.0,
            },
            working_style_guid="bbbbbbbb-cccc-4ddd-8eee-ffffffffffff",
            working_style_name="Custom Studio",
            working_style_description="Opened file style.",
            working_style_items={
                2002: float(_pack_abgr(210, 200, 190, 255)),
                2003: float(_pack_abgr(90, 100, 110, 255)),
                4000: float(_pack_abgr(240, 240, 235, 255)),
                4002: 1.0,
                4004: 1.0,
                7011: 1.0,
            },
        )
        src_b = edit.SkpBuilder(_doc=build_blank_v17(custom))
        src_b.add_face(SQUARE)
        src_custom = tmp_path / "custom_defaults.skp"
        src_b.save(str(src_custom))

        reopened_b, _, _ = edit.open_existing(str(src_custom))
        out_custom = tmp_path / "custom_defaults_reopened.skp"
        reopened_b.save(str(out_custom))
        parsed_custom = SkpFile.open(str(out_custom)).parse()
        got = extract_classic_defaults(out_custom.read_bytes(), parsed_custom)

        assert got.model_guid == "11223344-5566-4777-8899-aabbccddeeff"
        assert got.length_unit == 2 and got.length_precision == 1
        assert got.camera_eye == pytest.approx((12.0, -34.0, 56.0))
        assert got.camera_perspective is False
        assert got.camera_ortho_height == pytest.approx(222.0)
        assert parsed_custom.face_front_color == (210, 200, 190)
        assert parsed_custom.face_back_color == (90, 100, 110)
        assert parsed_custom.color_by_tag is True
        assert (
            parsed_custom.layers[0].color_r,
            parsed_custom.layers[0].color_g,
            parsed_custom.layers[0].color_b,
        ) == (10, 20, 30)
        assert parsed_custom.layers[0].hidden is True
        assert got.city == "Zurich" and got.country == "Switzerland"
        assert got.dim_font_name == "Georgia" and got.dim_font_point_size == 14
        assert got.text_font_name == "Courier New" and got.text_font_point_size == 11
        assert got.saved_style_name == "Custom Studio"
        assert got.saved_style_description == "Opened file style."

    def test_open_existing_preserves_classic_settings_and_tiff_textures(self, tmp_path):
        import struct

        from openskp._blank_document import (
            ClassicDefaults,
            _pack_abgr,
            build_blank_v17,
            extract_classic_defaults,
        )

        # 1 & 3. Pre-2020 Area/Volume derivation + DisplayShadows on capilla_quiroz_v17.skp.
        capilla = FIXTURES / "capilla_quiroz_v17.skp"
        cap_b, _, _ = edit.open_existing(str(capilla))
        cap_bytes = cap_b.to_bytes()
        cap_out = tmp_path / "capilla_settings.skp"
        cap_out.write_bytes(cap_bytes)
        cap_model = SkpFile.open(str(cap_out)).parse()
        cap_def = extract_classic_defaults(cap_bytes, cap_model)
        assert cap_def.length_unit == 4
        assert cap_def.area_unit == 4
        assert cap_def.volume_unit == 4
        assert cap_def.area_precision == 2
        assert cap_def.volume_precision == 2
        assert cap_def.display_shadows is True

        # 2a. SketchUp 3 inline camera, CShadowInfo, pre-style name ("Style" / ""), and CRenderingOptions.
        v3_path = FIXTURES / "legacy_v3_synthetic.skp"
        v3_b, _, _ = edit.open_existing(str(v3_path))
        v3_bytes = v3_b.to_bytes()
        v3_out = tmp_path / "v3_rebuilt.skp"
        v3_out.write_bytes(v3_bytes)
        v3_model = SkpFile.open(str(v3_out)).parse()
        v3_def = extract_classic_defaults(v3_bytes, v3_model)
        assert v3_def.camera_eye == pytest.approx((100.0, -100.0, 100.0))
        assert v3_def.camera_perspective is False
        assert v3_def.saved_style_name == "Style"
        assert v3_def.saved_style_description == ""
        assert v3_def.city == "Boulder (CO)" and v3_def.country == "USA"
        assert v3_def.shadow_time == 1782048600
        assert v3_def.saved_style_items[1009] == pytest.approx(4.0)
        assert v3_def.saved_style_items[1011] == pytest.approx(5.0)
        assert v3_def.length_format == 1 and v3_def.length_precision == 4
        assert v3_def.area_precision == 2 and v3_def.volume_precision == 2

        # 2b. SketchUp 4 & 6 tail OptionsProviders (Units/Page/Slideshow), style, and rendering options.
        for fname in ("color_by_tag_v4.skp", "color_by_tag_v6.skp"):
            old_b, _, _ = edit.open_existing(str(FIXTURES / fname))
            old_bytes = old_b.to_bytes()
            old_out = tmp_path / f"rebuilt_{fname}"
            old_out.write_bytes(old_bytes)
            old_model = SkpFile.open(str(old_out)).parse()
            old_def = extract_classic_defaults(old_bytes, old_model)
            assert old_model.color_by_tag is True
            assert old_def.saved_style_name == "Style"
            assert old_def.saved_style_description == ""
            assert old_def.length_format == 1 and old_def.length_precision == 4
            assert old_def.area_precision == 2 and old_def.volume_precision == 2
            assert old_def.transition_time == pytest.approx(1.5)
            assert old_def.loop_slideshow is True
            assert old_def.slide_time == pytest.approx(1.0)
            assert old_def.saved_style_items[1009] == pytest.approx(4.0)
            assert old_def.saved_style_items[1011] == pytest.approx(5.0)

        # 2c. SketchUp 8 CSkpStyle (fmt_ver=1, kind=5 STYLE_COLOR, kind=3 STYLE_INT32) + non-style CRenderingOptions.
        saved_front = float(_pack_abgr(212, 188, 140, 255))
        work_front = float(_pack_abgr(195, 175, 130, 255))
        saved_bg = float(_pack_abgr(235, 240, 245, 255))
        su8_custom = ClassicDefaults(
            saved_style_name="SU8 Architectural",
            saved_style_description="SketchUp 8 style with kind=5 colours.",
            working_style_name="SU8 Working",
            working_style_description="Modified SU8 working style.",
            saved_style_items={1002: 1.0, 2001: 2.0, 2002: saved_front, 4000: saved_bg},
            working_style_items={1002: 1.0, 2001: 2.0, 2002: work_front, 4000: saved_bg},
            display_shadows=True,
            display_fog=True,
            fog_color=(180, 190, 200, 255),
            fog_use_bk_color=False,
            fog_start_dist=25.0,
            fog_end_dist=250.0,
            inactive_fade=0.4,
            instance_fade=0.6,
            inactive_hidden=True,
            display_dims=False,
            show_view_name=False,
        )
        su8_src_b = edit.SkpBuilder(_doc=build_blank_v17(su8_custom))
        su8_src_b.add_face(SQUARE)
        raw_su8 = bytearray(su8_src_b.to_bytes())
        marker = b"\xff\xfe\xff\x00\x03\x00\x00\x00\xff\xfe\xff"
        color_pids = {1014, 2002, 2003, 4000, 4001, 4003, 7000, 7001, 7002, 7003, 7004, 7005}
        s_pos = 0
        patched = 0
        while True:
            idx = raw_su8.find(marker, s_pos)
            if idx < 0:
                break
            raw_su8[idx + 4] = 1  # fmt_ver = 1 (SketchUp 8)
            p = idx + 8
            for _ in range(2):
                p += 4 + raw_su8[p + 3] * 2
            cnt = struct.unpack_from("<I", raw_su8, p)[0]
            p += 4
            for _ in range(cnt):
                pid, valid = struct.unpack_from("<II", raw_su8, p)
                p += 8
                if valid == 0:
                    continue
                kind = struct.unpack_from("<I", raw_su8, p)[0]
                if pid in color_pids and kind == 4:
                    struct.pack_into("<I", raw_su8, p, 5)
                elif pid in {1002, 2001} and kind == 4:
                    struct.pack_into("<I", raw_su8, p, 3)
                p += 4 + (1 if kind == 1 else (8 if kind == 7 else 4))
            patched += 1
            s_pos = p
        assert patched == 2
        su8_in = tmp_path / "su8_in.skp"
        su8_in.write_bytes(bytes(raw_su8))
        su8_re_b, _, _ = edit.open_existing(str(su8_in))
        su8_re_bytes = su8_re_b.to_bytes()
        su8_out = tmp_path / "su8_out.skp"
        su8_out.write_bytes(su8_re_bytes)
        su8_model = SkpFile.open(str(su8_out)).parse()
        su8_def = extract_classic_defaults(su8_re_bytes, su8_model)
        assert su8_def.saved_style_name == "SU8 Architectural"
        assert su8_def.working_style_name == "SU8 Working"
        assert int(su8_def.saved_style_items[2002]) == int(saved_front)
        assert int(su8_def.working_style_items[2002]) == int(work_front)
        assert int(su8_def.saved_style_items[4000]) == int(saved_bg)
        assert su8_model.face_front_color == (195, 175, 130)
        assert su8_def.display_shadows is True
        assert su8_def.display_fog is True
        assert su8_def.fog_color == (180, 190, 200, 255)
        assert su8_def.fog_use_bk_color is False
        assert su8_def.fog_start_dist == pytest.approx(25.0)
        assert su8_def.fog_end_dist == pytest.approx(250.0)
        assert su8_def.inactive_fade == pytest.approx(0.4)
        assert su8_def.instance_fade == pytest.approx(0.6)
        assert su8_def.inactive_hidden is True
        assert su8_def.display_dims is False
        assert su8_def.show_view_name is False

        # 4. GeoReference model attribute dictionary on provenance_traces_2017.skp.
        prov_path = FIXTURES / "provenance_traces_2017.skp"
        prov_b, _, _ = edit.open_existing(str(prov_path))
        prov_bytes = prov_b.to_bytes()
        prov_out = tmp_path / "prov_rebuilt.skp"
        prov_out.write_bytes(prov_bytes)
        prov_model = SkpFile.open(str(prov_out)).parse()
        prov_def = extract_classic_defaults(prov_bytes, prov_model)
        geo_dict = {k: v for k, _, v in prov_def.geo_reference_entries}
        assert geo_dict["UsesGeoReferencing"] is True
        assert geo_dict["Latitude"] == pytest.approx(37.7749)
        assert geo_dict["Longitude"] == pytest.approx(-122.4194)
        assert geo_dict["LocationSource"] == "Google Earth"

        # 5. TIFF texture carry-through on texture_tiff_2017.skp + LE/BE TIFF add_texture_material.
        tif_fixture = FIXTURES / "texture_tiff_2017.skp"
        tif_orig = SkpFile.open(str(tif_fixture)).parse()
        tif_b, _, _ = edit.open_existing(str(tif_fixture))
        tif_bytes = tif_b.to_bytes()
        tif_out = tmp_path / "tif_rebuilt.skp"
        tif_out.write_bytes(tif_bytes)
        tif_rebuilt = SkpFile.open(str(tif_out)).parse()
        assert len(tif_rebuilt.materials) == 1
        assert tif_rebuilt.materials[0].name == "Tex_TIF"
        assert tif_rebuilt.materials[0].texture.filename == "C:/tx/tex.tif"
        assert tif_rebuilt.materials[0].texture.data == tif_orig.materials[0].texture.data
        assert tif_rebuilt.materials[0].texture.width == pytest.approx(100.0)
        assert tif_rebuilt.materials[0].texture.height == pytest.approx(100.0)

        le_tif = tmp_path / "le.tif"
        be_tif = tmp_path / "be.tif"
        le_tif.write_bytes(b"II*\x00" + b"\x08\x00\x00\x00" + b"\x00" * 16)
        be_tif.write_bytes(b"MM\x00*" + b"\x00\x00\x00\x08" + b"\x00" * 16)
        tb = create()
        m_le = tb.add_texture_material("TiffLE", str(le_tif), filename="")
        m_be = tb.add_texture_material("TiffBE", str(be_tif), filename="custom_be.tiff")
        tb.add_face(SQUARE, material=m_le)
        tb.add_face([(200.0, 0.0, 0.0), (300.0, 0.0, 0.0), (300.0, 100.0, 0.0)], material=m_be)
        tb_out = tmp_path / "tiff_pair.skp"
        tb_out.write_bytes(tb.to_bytes())
        tb_parsed = SkpFile.open(str(tb_out)).parse()
        by_mat = {m.name: m.texture for m in tb_parsed.materials}
        assert by_mat["TiffLE"].filename == "TiffLE.tif"
        assert by_mat["TiffLE"].data[:4] == b"II*\x00"
        assert by_mat["TiffBE"].filename == "custom_be.tiff"
        assert by_mat["TiffBE"].data[:4] == b"MM\x00*"

    @pytest.mark.parametrize("version", ["v6", "2017", "2020"])
    def test_open_existing_preserves_shadow_settings_when_north_is_turned(self, version, tmp_path):
        import math

        from openskp._blank_document import extract_classic_defaults

        # Values as in packages/cpp/tests/shadow_info_test.cpp.
        builder, _, _ = edit.open_existing(str(CPP_FIXTURES / f"sdk_shadow_info_{version}.skp"))
        builder.add_face(SQUARE)
        got = extract_classic_defaults(builder.to_bytes())
        assert (got.city, got.country) == ("\u5317\u4eac", "\u4e2d\u56fd")
        assert (got.latitude, got.longitude, got.tz_offset) == (39.9289, 116.3883, 8.0)
        assert got.shadow_time == 1794134999
        assert (got.shadow_light, got.shadow_dark) == (61, 23)
        assert got.daylight_savings and got.display_north and got.edges_cast_shadows
        angle = math.radians(30.0)
        assert got.north == pytest.approx((math.sin(angle), math.cos(angle), 0.0))


class TestRealWorldFixtures:
    """Round-trip real, non-writer-authored files - the true stress test
    for this module, since every other test above only exercises content
    this project's own writer already produces (a much narrower subset of
    what real SketchUp files contain)."""

    @pytest.mark.parametrize("fixture_name", ["capilla_quiroz_v17.skp", "gondola_v20.skp"])
    def test_round_trips_without_crashing(self, fixture_name, tmp_path):
        path = FIXTURES / fixture_name
        if not path.exists():
            pytest.skip(f"fixture {fixture_name} not present")
        new_builder, warnings, definitions = edit.open_existing(str(path))
        data = new_builder.to_bytes()
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(data)
        # self-parses without raising - the authoritative "is this
        # structurally valid" check for a file this large/real
        SkpFile.open(str(out)).parse()

    def test_capilla_preserves_almost_all_geometry(self, tmp_path):
        path = FIXTURES / "capilla_quiroz_v17.skp"
        if not path.exists():
            pytest.skip("fixture not present")
        orig = SkpFile.open(str(path)).parse()
        new_builder, warnings, definitions = edit.open_existing(str(path))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        orig_total = sum(len(d.faces) for d in orig.definitions.values()) + len(orig.root.faces)
        rebuilt_total = sum(len(d.faces) for d in rebuilt.definitions.values()) + len(rebuilt.root.faces)
        # At most a handful of faces (e.g. a degenerate UV correspondence)
        # are expected to be skipped, never a large fraction - a big drop
        # would indicate silent corruption, not a legitimately-scoped gap.
        assert rebuilt_total >= orig_total - 5
        assert len(rebuilt.root.instances) == len(orig.root.instances)
        assert len(rebuilt.definitions) == len(orig.definitions)

    def test_replays_nested_and_root_construction_guides(self, tmp_path):
        builder = create()
        with builder.add_component_definition("GuideOnly") as nested:
            nested.add_construction_point((4.0, 5.0, 6.0))
            nested.add_construction_line((0.0, 0.0, 2.0), direction=(0.0, 1.0, 0.0))
            nested.add_construction_line((1.0, 1.0, 1.0), point2=(2.0, 2.0, 2.0))
        builder.add_instance(nested)
        builder.add_construction_point((7.0, 8.0, 9.0))
        builder.add_construction_line((0.0, 0.0, 0.0), point2=(10.0, 0.0, 0.0))
        src = tmp_path / "guides.skp"
        builder.save(str(src))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        assert warnings == []
        assert "GuideOnly" in definitions
        out = tmp_path / "guides_rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        assert len(rebuilt.root.construction_points) == 1
        assert rebuilt.root.construction_points[0].position == pytest.approx((7.0, 8.0, 9.0))
        assert len(rebuilt.root.construction_lines) == 1
        assert rebuilt.root.construction_lines[0].end == pytest.approx((10.0, 0.0, 0.0))

        group = next(d for d in rebuilt.definitions.values() if d.name == "GuideOnly")
        assert len(group.construction_points) == 1
        assert group.construction_points[0].position == pytest.approx((4.0, 5.0, 6.0))
        assert len(group.construction_lines) == 2
        assert group.construction_lines[0].start is None
        assert group.construction_lines[0].end is None
        assert group.construction_lines[1].start == pytest.approx((1.0, 1.0, 1.0))
        assert group.construction_lines[1].end == pytest.approx((2.0, 2.0, 2.0))

    def test_skips_definition_whose_only_guides_cannot_be_replayed(self, tmp_path):
        import struct

        builder = create()
        with builder.add_component_definition("Half") as half:
            half.add_construction_line((0.0, 0.0, 0.0), point2=(12345.0, 0.0, 0.0))
        with builder.add_component_definition("Zero") as zero:
            zero.add_construction_line((0.0, 0.0, 0.0), point2=(54321.0, 0.0, 0.0))
        builder.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)])
        builder.add_instance(half)
        builder.add_instance(zero)

        raw = bytearray(builder.to_bytes())
        needle_half = struct.pack("<d", 12345.0)
        needle_zero = struct.pack("<d", 54321.0)
        idx_half = raw.index(needle_half)
        raw[idx_half:idx_half + 8] = struct.pack("<d", 1e30)
        idx_zero = raw.index(needle_zero)
        raw[idx_zero:idx_zero + 8] = struct.pack("<d", 0.0)

        src = tmp_path / "half_zero_guides.skp"
        src.write_bytes(bytes(raw))

        new_builder, warnings, definitions = edit.open_existing(str(src))
        assert "Half" not in definitions
        assert "Zero" not in definitions
        assert any("definition 'Half': skipped" in w for w in warnings)
        assert any("definition 'Zero': skipped" in w for w in warnings)
        rebuilt_path = tmp_path / "half_zero_rebuilt.skp"
        rebuilt_path.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(rebuilt_path)).parse()
        assert len(rebuilt.root.faces) == 1
        assert len(rebuilt.definitions) == 0

    def test_replays_guide_hidden_flag_and_layer(self, tmp_path):
        builder = create()
        guides = builder.add_layer("Guides")
        with builder.add_component_definition("NestedGuides") as nested:
            nested.add_construction_point((2.0, 3.0, 4.0), layer=guides, hidden=True)
            nested.add_construction_line((0.0, 0.0, 0.0), point2=(5.0, 0.0, 0.0), layer=guides, hidden=False)
        builder.add_instance(nested)
        builder.add_construction_point((1.0, 2.0, 3.0), hidden=True)
        builder.add_construction_line((0.0, 0.0, 0.0), point2=(12.0, 0.0, 0.0), layer=guides, hidden=True)
        src = tmp_path / "guide_hidden_layer.skp"
        builder.save(str(src))

        new_builder, warnings, _ = edit.open_existing(str(src))
        assert warnings == []
        out = tmp_path / "guide_hidden_layer_rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())
        rebuilt = SkpFile.open(str(out)).parse()

        assert rebuilt.root.construction_points[0].hidden is True
        assert rebuilt.root.construction_points[0].layer == ""
        assert rebuilt.root.construction_lines[0].hidden is True
        assert rebuilt.root.construction_lines[0].layer == "Guides"
        defn = next(d for d in rebuilt.definitions.values() if d.name == "NestedGuides")
        assert defn.construction_points[0].layer == "Guides"
        assert defn.construction_points[0].hidden is True
        assert defn.construction_lines[0].layer == "Guides"
        assert defn.construction_lines[0].hidden is False


class TestRealSketchUpOracle:
    _SDK_DLL_PATH = pathlib.Path(
        __import__("os").environ.get(
            "OPENSKP_TEST_SKETCHUP_SDK_DLL",
            r"C:\Program Files\SketchUp\SketchUp 2025\SketchUp\SketchUpAPI.dll",
        )
    )

    def test_rebuilt_real_world_file_opens_in_real_sketchup(self, tmp_path):
        import ctypes

        if not self._SDK_DLL_PATH.exists():
            pytest.skip("SketchUp SDK not present on this machine")
        path = FIXTURES / "capilla_quiroz_v17.skp"
        if not path.exists():
            pytest.skip("fixture not present")

        orig = SkpFile.open(str(path)).parse()
        new_builder, warnings, definitions = edit.open_existing(str(path))
        out = tmp_path / "rebuilt.skp"
        out.write_bytes(new_builder.to_bytes())

        dll = ctypes.CDLL(str(self._SDK_DLL_PATH))
        dll.SUModelCreateFromFile.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p]
        dll.SUModelGetEntities.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        dll.SUEntitiesGetNumFaces.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
        dll.SUEntitiesGetNumInstances.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
        dll.SUInitialize()
        try:
            model = ctypes.c_void_p()
            err = dll.SUModelCreateFromFile(ctypes.byref(model), str(out).encode())
            assert err == 0, f"SketchUp SDK rejected the rebuilt file (error {err})"
            entities = ctypes.c_void_p()
            dll.SUModelGetEntities(model, ctypes.byref(entities))
            nf = ctypes.c_size_t()
            dll.SUEntitiesGetNumFaces(entities, ctypes.byref(nf))
            ni = ctypes.c_size_t()
            dll.SUEntitiesGetNumInstances(entities, ctypes.byref(ni))
            assert nf.value >= len(orig.root.faces) - 5
            assert ni.value == len(orig.root.instances)
            dll.SUModelRelease(ctypes.byref(model))
        finally:
            dll.SUTerminate()

    def test_rebuilt_classic_settings_match_sketchup_sdk(self, tmp_path):
        import ctypes

        if not self._SDK_DLL_PATH.exists():
            pytest.skip("SketchUp SDK not present on this machine")

        dll = ctypes.CDLL(str(self._SDK_DLL_PATH))
        dll.SUModelCreateFromFile.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p]
        dll.SUModelRelease.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        dll.SUModelFixErrors.argtypes = [ctypes.c_void_p]
        dll.SUModelIsGeoReferenced.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_bool)]
        dll.SUModelGetShadowInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        dll.SUShadowInfoGetValue.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
        dll.SUModelGetOptionsManager.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        dll.SUOptionsManagerGetOptionsProviderByName.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        dll.SUOptionsProviderGetValue.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
        dll.SUTypedValueCreate.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        dll.SUTypedValueRelease.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        dll.SUTypedValueGetBool.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_bool)]
        dll.SUTypedValueGetInt32.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int32)]

        dll.SUInitialize()
        try:
            # 1. capilla_quiroz_v17.skp: DisplayShadows=True and Area/Volume derived from LengthUnit=4.
            cap_b, _, _ = edit.open_existing(str(FIXTURES / "capilla_quiroz_v17.skp"))
            cap_out = tmp_path / "cap_sdk.skp"
            cap_out.write_bytes(cap_b.to_bytes())
            m = ctypes.c_void_p()
            assert dll.SUModelCreateFromFile(ctypes.byref(m), str(cap_out).encode()) == 0
            si = ctypes.c_void_p()
            dll.SUModelGetShadowInfo(m, ctypes.byref(si))
            tv = ctypes.c_void_p()
            dll.SUTypedValueCreate(ctypes.byref(tv))
            assert dll.SUShadowInfoGetValue(si, b"DisplayShadows", ctypes.byref(tv)) == 0
            ds = ctypes.c_bool()
            dll.SUTypedValueGetBool(tv, ctypes.byref(ds))
            assert ds.value is True

            om = ctypes.c_void_p()
            up = ctypes.c_void_p()
            dll.SUModelGetOptionsManager(m, ctypes.byref(om))
            dll.SUOptionsManagerGetOptionsProviderByName(om, b"UnitsOptions", ctypes.byref(up))
            for key, expected in ((b"AreaUnit", 4), (b"VolumeUnit", 4), (b"AreaPrecision", 2), (b"VolumePrecision", 2)):
                dll.SUOptionsProviderGetValue(up, key, ctypes.byref(tv))
                iv = ctypes.c_int32()
                dll.SUTypedValueGetInt32(tv, ctypes.byref(iv))
                assert iv.value == expected
            dll.SUTypedValueRelease(ctypes.byref(tv))
            dll.SUModelRelease(ctypes.byref(m))

            # 2. provenance_traces_2017.skp: SUModelIsGeoReferenced == True and SUModelFixErrors == 0.
            prov_b, _, _ = edit.open_existing(str(FIXTURES / "provenance_traces_2017.skp"))
            prov_out = tmp_path / "prov_sdk.skp"
            prov_out.write_bytes(prov_b.to_bytes())
            m2 = ctypes.c_void_p()
            assert dll.SUModelCreateFromFile(ctypes.byref(m2), str(prov_out).encode()) == 0
            is_geo = ctypes.c_bool()
            assert dll.SUModelIsGeoReferenced(m2, ctypes.byref(is_geo)) == 0
            assert is_geo.value is True
            assert dll.SUModelFixErrors(m2) == 0
            dll.SUModelRelease(ctypes.byref(m2))

            # 3. texture_tiff_2017.skp: rebuilt TIFF CDib (subtype=3) loads cleanly with SUModelFixErrors == 0.
            tif_b, _, _ = edit.open_existing(str(FIXTURES / "texture_tiff_2017.skp"))
            tif_out = tmp_path / "tif_sdk.skp"
            tif_out.write_bytes(tif_b.to_bytes())
            m3 = ctypes.c_void_p()
            assert dll.SUModelCreateFromFile(ctypes.byref(m3), str(tif_out).encode()) == 0
            assert dll.SUModelFixErrors(m3) == 0
            dll.SUModelRelease(ctypes.byref(m3))
        finally:
            dll.SUTerminate()


class TestTextureFilenamePreservation:
    @staticmethod
    def _assert_no_temp_dir(data: bytes) -> None:
        import tempfile

        temp_dir = tempfile.gettempdir().rstrip("/\\")
        assert temp_dir.encode("utf-8") not in data
        assert temp_dir.encode("utf-16-le") not in data

    @staticmethod
    def _parse_bytes(tmp_path: pathlib.Path, name: str, data: bytes):
        out = tmp_path / name
        out.write_bytes(data)
        return SkpFile.open(str(out)).parse()

    def test_add_texture_material_and_add_image_filename_option(self, tmp_path):
        png_path = tmp_path / "staged.png"
        png_path.write_bytes(_make_test_png())

        default_b = create()
        m_default = default_b.add_texture_material("DefaultName", str(png_path))
        default_b.add_face(SQUARE, material=m_default)
        default_model = self._parse_bytes(tmp_path, "default.skp", default_b.to_bytes())
        assert default_model.materials[0].texture.filename == "staged.png"

        custom_b = create()
        m_named = custom_b.add_texture_material(
            "Concrete", str(png_path), filename="Polished Concrete Old.jpg"
        )
        m_nameless = custom_b.add_texture_material("Nameless", str(png_path), filename="")
        custom_b.add_image(str(png_path), 20.0, 10.0, filename="Poster.png")
        custom_b.add_face(SQUARE, material=m_named)
        custom_b.add_face([(200.0, 0.0, 0.0), (300.0, 0.0, 0.0), (300.0, 100.0, 0.0)], material=m_nameless)
        custom_bytes = custom_b.to_bytes()
        self._assert_no_temp_dir(custom_bytes)
        custom_model = self._parse_bytes(tmp_path, "custom.skp", custom_bytes)
        by_name = {m.name: m.texture.filename for m in custom_model.materials}
        assert by_name["Concrete"] == "Polished Concrete Old.jpg"
        assert by_name["Nameless"] == "Nameless.png"
        assert by_name["__openskp_image_2"] == "Poster.png"

    def test_open_existing_and_codegen_preserve_texture_filenames_without_temp_path(self, tmp_path):
        from openskp import to_python_code

        png_path = tmp_path / "staged_input.png"
        png_path.write_bytes(_make_test_png())

        src_builder = create()
        m1 = src_builder.add_texture_material(
            "Concrete", str(png_path), filename="Polished Concrete Old.jpg"
        )
        m2 = src_builder.add_texture_material("UntitledTex", str(png_path), filename="")
        src_builder.add_face(SQUARE, material=m1)
        src_builder.add_face(
            [(200.0, 0.0, 0.0), (300.0, 0.0, 0.0), (300.0, 100.0, 0.0), (200.0, 100.0, 0.0)],
            material=m2,
        )
        src_path = tmp_path / "source_textures.skp"
        src_builder.save(str(src_path))
        orig = SkpFile.open(str(src_path)).parse()
        orig_names = {m.name: m.texture.filename for m in orig.materials}
        assert orig_names == {
            "Concrete": "Polished Concrete Old.jpg",
            "UntitledTex": "UntitledTex.png",
        }

        edited_builder, _, _ = edit.open_existing(str(src_path))
        saved_path = tmp_path / "edited_saved.skp"
        edited_builder.save(str(saved_path))
        saved_bytes = saved_path.read_bytes()
        self._assert_no_temp_dir(saved_bytes)
        rebuilt = SkpFile.open(str(saved_path)).parse()
        assert {m.name: m.texture.filename for m in rebuilt.materials} == orig_names

        # Also exercise codegen when a parsed/in-memory material has no filename at all ("").
        for m in orig.materials:
            if m.name == "UntitledTex":
                m.texture.filename = ""
        code = to_python_code(orig)
        assert "filename=''" in code
        ns: dict = {}
        exec(code, ns)
        regen_bytes = ns["build"]()
        self._assert_no_temp_dir(regen_bytes)
        regen = self._parse_bytes(tmp_path, "regen.skp", regen_bytes)
        assert {m.name: m.texture.filename for m in regen.materials} == orig_names

        capilla = FIXTURES / "capilla_quiroz_v17.skp"
        if capilla.exists():
            cap_orig = SkpFile.open(str(capilla)).parse()
            cap_builder, _, _ = edit.open_existing(str(capilla))
            cap_bytes = cap_builder.to_bytes()
            self._assert_no_temp_dir(cap_bytes)
            cap_rebuilt = self._parse_bytes(tmp_path, "cap_rebuilt.skp", cap_bytes)
            assert {
                m.name: m.texture.filename for m in cap_rebuilt.materials if m.texture is not None
            } == {
                m.name: m.texture.filename for m in cap_orig.materials if m.texture is not None
            }


class TestAttributeDictionaryPreservation:
    """Verify open_existing() preserves every custom attribute dictionary, key,
    value, and typed-value tag across model, definitions, instances, groups,
    faces, materials, and layers (including Layer0) on a writer-built fixture
    using made-up dictionaries only."""

    def test_open_existing_preserves_all_owners_and_typed_values(self, tmp_path):
        from openskp._blank_document import (
            ClassicDefaults,
            build_blank_v17,
            encode_classic_attr_dicts,
        )
        from openskp.create import (
            AttrByte,
            AttrColor,
            AttrFloat,
            AttrShort,
            Length,
            Point3d,
            SkpBuilder,
            Timestamp,
            Vector3d,
        )

        png_path = tmp_path / "swatch.png"
        png_path.write_bytes(_make_test_png())

        studio_dict = {
            "null_v": None,
            "byte_v": AttrByte(42),
            "short_v": AttrShort(-1234),
            "int_v": -123456789,
            "float_v": AttrFloat(3.25),
            "double_v": -42.125,
            "whole_double": 25.0,
            "bool_t": True,
            "bool_f": False,
            "color_v": AttrColor(12, 34, 56, 200),
            "time_v": Timestamp(1700000123),
            "str_v": "made-up-text",
            "empty_str": "",
            "len_v": Length(18.5),
            "pt_v": Point3d(1.0, 2.0, 3.0),
            "vec_v": Vector3d(0.0, -1.0, 0.5),
            "nested_arr": [1, "two", [True, AttrColor(1, 2, 3, 255)]],
            "empty_arr": [],
        }
        model_dicts = [
            ("StudioConfig", studio_dict),
            ("RenderPreset", {"quality": "draft", "samples": 16}),
            ("", {"unnamed_dict_key": "present"}),
            ("EmptyBag", {}),
        ]
        layer0_dicts = [("BaseTagInfo", {"default_zone": "core", "locked_flag": False})]

        doc = build_blank_v17(
            ClassicDefaults(
                model_attribute_dicts=encode_classic_attr_dicts(model_dicts),
                layer0_attribute_dicts=encode_classic_attr_dicts(layer0_dicts),
            )
        )
        src_b = SkpBuilder(_doc=doc)
        mat_solid = src_b.add_material(
            "PaintA",
            (180, 90, 40),
            attribute_dicts=[("FinishSpec", {"coat": "matte", "layers": 2, "tint": AttrColor(180, 90, 40, 255)})],
        )
        mat_tex = src_b.add_texture_material(
            "TileB",
            str(png_path),
            filename="tile_b.png",
            attribute_dicts=[("TileSpec", {"grout_mm": AttrFloat(2.5), "sealed": True})],
        )
        tag_zone = src_b.add_layer(
            "ZoneNorth",
            color=(30, 120, 200),
            attribute_dicts=[("ZoneMeta", {"code": AttrShort(7), "label": "north"})],
        )
        with src_b.add_component_definition(
            "WidgetDef",
            attribute_dicts=[
                ("PartCatalog", {"sku": "WDG-01", "mass_kg": 4.0, "origin": Point3d(0.0, 0.0, 1.0)}),
                ("PartAudit", {"checked": True, "stamp": Timestamp(1710000000)}),
            ],
        ) as comp_def:
            comp_def.add_face(
                SQUARE,
                material=mat_solid,
                attribute_dicts=[("CompFaceMeta", {"panel_index": AttrByte(3)})],
            )
        with src_b.add_group(
            "CrateGroup",
            translation=(0.0, 150.0, 0.0),
            attribute_dicts=[
                ("GroupNote", {"role": "crate", "axis": Vector3d(1.0, 0.0, 0.0)}),
                ("GroupExtra", {"tags": ["fragile", "top"]}),
            ],
        ) as grp:
            grp.add_face(SQUARE, material=mat_tex)
        src_b.add_instance(
            comp_def,
            name="WidgetPlacement",
            translation=(120.0, 0.0, 0.0),
            layer=tag_zone,
            attribute_dicts=[("InstanceNote", {"bay": "B2", "active": True, "offset": Length(6.0)})],
        )
        src_b.add_face(
            [(0.0, -120.0, 0.0), (80.0, -120.0, 0.0), (80.0, -40.0, 0.0), (0.0, -40.0, 0.0)],
            material=mat_tex,
            front_uv=[
                ((0.0, -120.0, 0.0), (0.0, 0.0)),
                ((80.0, -120.0, 0.0), (2.0, 0.0)),
                ((0.0, -40.0, 0.0), (0.0, 2.0)),
            ],
            attribute_dicts=[("RootFaceMeta", {"uv_pinned": True, "area_hint": 6400.0})],
        )

        src_path = tmp_path / "made_up_attrs_src.skp"
        src_b.save(str(src_path))

        re_b, warnings, _ = edit.open_existing(str(src_path))
        assert warnings == []
        re_b.add_face([(300.0, 0.0, 0.0), (320.0, 0.0, 0.0), (320.0, 20.0, 0.0), (300.0, 20.0, 0.0)])
        out_path = tmp_path / "made_up_attrs_rebuilt.skp"
        re_b.save(str(out_path))

        rebuilt = SkpFile.open(str(out_path)).parse()

        # 1. Model attribute dictionaries (all 4 dicts + exact types).
        assert set(rebuilt.attribute_dictionaries.keys()) == {
            "StudioConfig",
            "RenderPreset",
            "",
            "EmptyBag",
        }
        sc = rebuilt.attribute_dictionaries["StudioConfig"]
        assert sc["null_v"] is None
        assert isinstance(sc["byte_v"], AttrByte) and int(sc["byte_v"]) == 42
        assert isinstance(sc["short_v"], AttrShort) and int(sc["short_v"]) == -1234
        assert type(sc["int_v"]) is int and sc["int_v"] == -123456789
        assert isinstance(sc["float_v"], AttrFloat) and float(sc["float_v"]) == pytest.approx(3.25)
        assert type(sc["double_v"]) is float and sc["double_v"] == pytest.approx(-42.125)
        assert type(sc["whole_double"]) is float and sc["whole_double"] == 25.0
        assert sc["bool_t"] is True
        assert sc["bool_f"] is False
        assert sc["color_v"] == AttrColor(12, 34, 56, 200)
        assert isinstance(sc["time_v"], Timestamp) and int(sc["time_v"]) == 1700000123
        assert sc["str_v"] == "made-up-text"
        assert sc["empty_str"] == ""
        assert isinstance(sc["len_v"], Length) and float(sc["len_v"]) == pytest.approx(18.5)
        assert sc["pt_v"] == Point3d(1.0, 2.0, 3.0)
        assert sc["vec_v"] == Vector3d(0.0, -1.0, 0.5)
        assert sc["nested_arr"] == [1, "two", [True, AttrColor(1, 2, 3, 255)]]
        assert sc["empty_arr"] == []
        assert rebuilt.attribute_dictionaries["RenderPreset"] == {"quality": "draft", "samples": 16}
        assert rebuilt.attribute_dictionaries[""] == {"unnamed_dict_key": "present"}
        assert rebuilt.attribute_dictionaries["EmptyBag"] == {}

        # 2. Layers (no duplicate Layer0, both Layer0 and ZoneNorth dictionaries preserved).
        assert [lay.name for lay in rebuilt.layers] == ["Layer0", "ZoneNorth"]
        layers_by_name = {lay.name: lay for lay in rebuilt.layers}
        assert layers_by_name["Layer0"].attribute_dictionaries == {
            "BaseTagInfo": {"default_zone": "core", "locked_flag": False}
        }
        assert layers_by_name["ZoneNorth"].attribute_dictionaries == {
            "ZoneMeta": {"code": AttrShort(7), "label": "north"}
        }

        # 3. Materials (solid and textured).
        mats_by_name = {m.name: m for m in rebuilt.materials}
        assert mats_by_name["PaintA"].attribute_dictionaries == {
            "FinishSpec": {"coat": "matte", "layers": 2, "tint": AttrColor(180, 90, 40, 255)}
        }
        assert mats_by_name["TileB"].attribute_dictionaries == {
            "TileSpec": {"grout_mm": AttrFloat(2.5), "sealed": True}
        }

        # 4. Component definition + nested face.
        wdef = next(d for d in rebuilt.definitions.values() if d.name == "WidgetDef")
        assert wdef.is_group is False
        assert wdef.attribute_dictionaries == {
            "PartCatalog": {"sku": "WDG-01", "mass_kg": 4.0, "origin": Point3d(0.0, 0.0, 1.0)},
            "PartAudit": {"checked": True, "stamp": Timestamp(1710000000)},
        }
        assert type(wdef.attribute_dictionaries["PartCatalog"]["mass_kg"]) is float
        comp_face = next(iter(wdef.faces.values()))
        assert comp_face.attribute_dictionaries == {"CompFaceMeta": {"panel_index": AttrByte(3)}}

        # 5. Component instance vs group instance.
        inst_by_name = {i.name: i for i in rebuilt.root.instances}
        assert inst_by_name["WidgetPlacement"].is_group is False
        assert inst_by_name["WidgetPlacement"].attribute_dictionaries == {
            "InstanceNote": {"bay": "B2", "active": True, "offset": Length(6.0)}
        }
        assert inst_by_name["CrateGroup"].is_group is True
        assert rebuilt.definitions[inst_by_name["CrateGroup"].ref_idx].is_group is True
        assert inst_by_name["CrateGroup"].attribute_dictionaries == {
            "GroupNote": {"role": "crate", "axis": Vector3d(1.0, 0.0, 0.0)},
            "GroupExtra": {"tags": ["fragile", "top"]},
        }

        # 6. Root textured face with front_uv + attributes (and added face without attributes).
        root_face_dicts = [f.attribute_dictionaries for f in rebuilt.root.faces.values() if f.attribute_dictionaries]
        assert root_face_dicts == [{"RootFaceMeta": {"uv_pinned": True, "area_hint": 6400.0}}]


