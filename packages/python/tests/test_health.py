"""Tests for :mod:`openskp.health` and ``openskp info --health`` (#731).

All test ``.skp`` models are built on the fly with OpenSKP's own writers
(:func:`openskp.create` and :func:`openskp.create_vff`) using made-up names only.
"""

from __future__ import annotations

import io
import json
import pathlib
import struct
import zipfile
import zlib

import pytest

import openskp
from openskp import SkpFile, SkpModel, create, create_vff, health_report
from openskp.model import Definition, Edge, Layer, Material, Texture, Vertex


def _minimal_png(rgb_a: tuple[int, int, int], rgb_b: tuple[int, int, int]) -> bytes:
    """Build a valid 2x1 8-bit RGB PNG in memory with no external dependencies."""

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
    scanline = bytes([0, *rgb_a, *rgb_b])
    idat = zlib.compress(scanline, level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _add_box_faces(owner, size: float = 10.0, *, include_top: bool = True) -> None:
    """Add the 6 (or 5 when ``include_top=False``) quad faces of an axis-aligned box."""
    s = float(size)
    p000 = (0.0, 0.0, 0.0)
    p100 = (s, 0.0, 0.0)
    p110 = (s, s, 0.0)
    p010 = (0.0, s, 0.0)
    p001 = (0.0, 0.0, s)
    p101 = (s, 0.0, s)
    p111 = (s, s, s)
    p011 = (0.0, s, s)

    # Bottom (-Z), Front (-Y), Right (+X), Back (+Y), Left (-X)
    owner.add_face([p000, p010, p110, p100])
    owner.add_face([p000, p100, p101, p001])
    owner.add_face([p100, p110, p111, p101])
    owner.add_face([p110, p010, p011, p111])
    owner.add_face([p010, p000, p001, p011])
    if include_top:
        owner.add_face([p001, p101, p111, p011])


@pytest.mark.parametrize("writer_kind", ["classic", "vff"])
def test_solids_open_stray_and_nonmanifold_edges_per_definition(
    tmp_path: pathlib.Path, writer_kind: str
) -> None:
    builder = create() if writer_kind == "classic" else create_vff()

    # 1. ClosedBox: 6 faces, 12 edges, every edge used by 2 faces, 0 child instances -> solid & manifold
    with builder.add_component_definition("ClosedBox") as closed_box:
        _add_box_faces(closed_box, 12.0, include_top=True)

    # 2. OpenTray: 5 faces (missing top), 12 edges -> 8 manifold + 4 open edges
    with builder.add_component_definition("OpenTray") as open_tray:
        _add_box_faces(open_tray, 12.0, include_top=False)

    # 3. FinBlock: closed 12x12x12 box + internal diagonal partition sharing 2 vertical edges (3 faces each)
    #    and 2 top/bottom diagonal edges (1 face each -> open, unless capped; let's connect 4 existing corners
    #    from (0,0,0)-(12,0,0)-(12,0,12)-(0,0,12)? No, diagonal (0,0,0)-(12,12,0)-(12,12,12)-(0,0,12) shares
    #    the two vertical edges at (0,0,z) and (12,12,z) with 3 faces and adds 2 new diagonal edges with 1 face).
    with builder.add_component_definition("FinBlock") as fin_block:
        _add_box_faces(fin_block, 12.0, include_top=True)
        fin_block.add_face([(0.0, 0.0, 0.0), (12.0, 12.0, 0.0), (12.0, 12.0, 12.0), (0.0, 0.0, 12.0)])

    # 4. WireGuide: 3-segment polyline, 0 faces -> 3 stray edges
    with builder.add_component_definition("WireGuide") as wire_guide:
        wire_guide.add_polyline([(0.0, 0.0, 0.0), (6.0, 0.0, 0.0), (6.0, 6.0, 0.0), (0.0, 6.0, 0.0)])

    # 5. NestedHousing: closed 20x20x20 shell + 1 child instance of ClosedBox -> is_solid=True, is_manifold=False
    with builder.add_component_definition("NestedHousing") as nested_housing:
        _add_box_faces(nested_housing, 20.0, include_top=True)
        nested_housing.add_instance(closed_box, translation=(2.0, 2.0, 2.0))

    # Place them in ROOT and also add 1 loose stray edge at ROOT
    builder.add_instance(closed_box, translation=(0.0, 0.0, 0.0))
    builder.add_instance(open_tray, translation=(30.0, 0.0, 0.0))
    builder.add_instance(fin_block, translation=(60.0, 0.0, 0.0))
    builder.add_instance(wire_guide, translation=(90.0, 0.0, 0.0))
    builder.add_instance(nested_housing, translation=(120.0, 0.0, 0.0))
    builder.add_polyline([(0.0, -10.0, 0.0), (15.0, -10.0, 0.0)])

    skp_path = tmp_path / f"mesh_health_{writer_kind}.skp"
    builder.save(str(skp_path))

    report = health_report(skp_path)
    assert report.format == writer_kind
    assert report.partial_read is False
    assert report.unread_root_entities == 0

    by_name = {d.name: d for d in report.definitions}
    assert set(by_name) == {"ClosedBox", "OpenTray", "FinBlock", "WireGuide", "NestedHousing"}

    cb = by_name["ClosedBox"]
    assert cb.face_count == 6
    assert cb.edge_count == 12
    assert cb.manifold_edge_count == 12
    assert cb.open_edge_count == 0
    assert cb.stray_edge_count == 0
    assert cb.non_manifold_edge_count == 0
    assert cb.is_solid is True
    assert cb.is_manifold is True
    assert cb.instance_count == 2  # 1 in NestedHousing + 1 in ROOT
    if writer_kind == "vff":
        assert "7C15" in cb.source.record
    else:
        assert cb.source.record.startswith("CComponentDefinition#")

    ot = by_name["OpenTray"]
    assert ot.face_count == 5
    assert ot.edge_count == 12
    assert ot.manifold_edge_count == 8
    assert ot.open_edge_count == 4
    assert len(ot.open_edge_ids) == 4
    assert ot.stray_edge_count == 0
    assert ot.is_solid is False
    assert ot.is_manifold is False

    fb = by_name["FinBlock"]
    assert fb.face_count == 7
    assert fb.edge_count == 14
    assert fb.non_manifold_edge_count == 2
    assert len(fb.non_manifold_edge_ids) == 2
    assert fb.open_edge_count == 2
    assert fb.manifold_edge_count == 10
    assert fb.is_solid is False

    wg = by_name["WireGuide"]
    assert wg.face_count == 0
    assert wg.edge_count == 3
    assert wg.stray_edge_count == 3
    assert len(wg.stray_edge_ids) == 3
    assert wg.open_edge_count == 0
    assert wg.is_solid is False

    nh = by_name["NestedHousing"]
    assert nh.face_count == 6
    assert nh.edge_count == 12
    assert nh.manifold_edge_count == 12
    assert nh.child_instance_count == 1
    assert nh.is_solid is True
    assert nh.is_manifold is False

    # ROOT has 1 loose edge and 0 faces
    assert report.root.face_count == 0
    assert report.root.edge_count == 1
    assert report.root.stray_edge_count == 1
    assert report.root.is_solid is False
    if writer_kind == "vff":
        assert report.root.source.record == "model.dat > F601"
    else:
        assert report.root.source.record == "classic root entity list"

    # Whole-model rollups
    assert report.solid_definition_count == 2  # ClosedBox + NestedHousing
    assert report.manifold_definition_count == 1  # ClosedBox only
    assert report.solid_count == 2
    assert report.open_edge_count == 6  # 4 in OpenTray + 2 in FinBlock
    assert report.stray_edge_count == 4  # 3 in WireGuide + 1 in ROOT
    assert report.non_manifold_edge_count == 2  # 2 in FinBlock
    assert report.unused_definition_count == 0


@pytest.mark.parametrize("writer_kind", ["classic", "vff"])
def test_unused_unreachable_and_empty_definitions(
    tmp_path: pathlib.Path, writer_kind: str
) -> None:
    builder = create() if writer_kind == "classic" else create_vff()

    with builder.add_component_definition("UsedBracket") as used_bracket:
        _add_box_faces(used_bracket, 6.0)

    with builder.add_component_definition("UnusedShelf") as _unused_shelf:
        _add_box_faces(_unused_shelf, 8.0)

    with builder.add_component_definition("SubPartInUnplaced") as sub_in_unplaced:
        _add_box_faces(sub_in_unplaced, 4.0)

    with builder.add_component_definition("UnplacedAssembly") as unplaced_assembly:
        unplaced_assembly.add_instance(sub_in_unplaced, translation=(1.0, 1.0, 1.0))

    if writer_kind == "vff":
        # create_vff() permits writing an empty 7C15 definition; classic create() forbids it.
        with builder.add_component_definition("EmptyPlaceholder"):
            pass

    builder.add_instance(used_bracket, translation=(0.0, 0.0, 0.0))
    builder.add_instance(used_bracket, translation=(20.0, 0.0, 0.0))

    skp_path = tmp_path / f"defs_health_{writer_kind}.skp"
    builder.save(str(skp_path))

    report = health_report(skp_path)
    expected_unused = (
        ["EmptyPlaceholder", "UnplacedAssembly", "UnusedShelf"]
        if writer_kind == "vff"
        else ["UnplacedAssembly", "UnusedShelf"]
    )
    assert [d.name for d in report.unused_definitions] == expected_unused
    assert [d.name for d in report.unreachable_definitions] == ["SubPartInUnplaced"]
    assert [d.name for d in report.empty_definitions] == (
        ["EmptyPlaceholder"] if writer_kind == "vff" else []
    )

    by_name = {d.name: d for d in report.definitions}
    assert by_name["UsedBracket"].instance_count == 2
    assert by_name["UsedBracket"].reachable_from_root is True
    assert by_name["SubPartInUnplaced"].instance_count == 1
    assert by_name["SubPartInUnplaced"].unused is False
    assert by_name["SubPartInUnplaced"].reachable_from_root is False


@pytest.mark.parametrize("writer_kind", ["classic", "vff"])
def test_duplicate_unused_materials_and_unused_tags(
    tmp_path: pathlib.Path, writer_kind: str
) -> None:
    builder = create() if writer_kind == "classic" else create_vff()

    png_red_blue = _minimal_png((220, 40, 40), (40, 80, 220))
    png_green = _minimal_png((40, 200, 80), (40, 200, 80))

    # Solid colour duplicate pair (identical RGB and opacity)
    coat_a = builder.add_material("PrimerCoatA", (170, 175, 180))
    _coat_b = builder.add_material("PrimerCoatB", (170, 175, 180))

    # Same RGB, different opacity -> must NOT be grouped as duplicates
    glass_50 = builder.add_material("GlassPane50", (190, 215, 235), opacity=0.5)
    _glass_85 = builder.add_material("GlassPane85", (190, 215, 235), opacity=0.85)

    # Textured duplicate pair (identical PNG bytes + opacity) vs distinct PNG bytes
    tex_a = builder.add_texture_material_bytes("CheckerA", png_red_blue, filename="checker_a.png")
    _tex_b = builder.add_texture_material_bytes("CheckerB", png_red_blue, filename="checker_b.png")
    _tex_other = builder.add_texture_material_bytes("LawnTex", png_green, filename="lawn.png")

    tag_wall = builder.add_layer("Walls", color=(200, 100, 80))
    tag_glazing = builder.add_layer("Glazing", color=(80, 160, 220))
    _tag_unused = builder.add_layer("ArchiveUnused", color=(120, 120, 120), hidden=True)

    with builder.add_component_definition("GlazedPanel") as panel:
        panel.add_face(
            [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            material=glass_50,
        )

    builder.add_face(
        [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)],
        material=coat_a,
        back_material=tex_a,
        layer=tag_wall,
    )
    builder.add_instance(panel, translation=(30.0, 0.0, 0.0), layer=tag_glazing)

    skp_path = tmp_path / f"mats_tags_{writer_kind}.skp"
    builder.save(str(skp_path))

    report = health_report(skp_path)
    assert report.material_count == 7
    assert report.duplicate_material_group_count == 2
    assert report.duplicate_material_count == 2

    dup_names = [list(g.names) for g in report.duplicate_materials]
    assert dup_names == [
        ["CheckerA", "CheckerB"],
        ["PrimerCoatA", "PrimerCoatB"],
    ]
    checker_grp = report.duplicate_materials[0]
    assert checker_grp.has_texture is True
    assert checker_grp.texture_byte_length == len(png_red_blue)
    assert checker_grp.texture_sha256 is not None
    assert all(
        ("material.xml" in s.record if writer_kind == "vff" else s.record.startswith("CMaterial#"))
        for s in checker_grp.sources
    )

    assert [m.name for m in report.unused_materials] == [
        "CheckerB",
        "GlassPane85",
        "LawnTex",
        "PrimerCoatB",
    ]
    assert [t.name for t in report.unused_tags] == ["ArchiveUnused"]
    assert report.unused_tags[0].hidden is True
    if writer_kind == "vff":
        assert "8C3C" in report.unused_tags[0].source.record
    else:
        assert report.unused_tags[0].source.record.startswith("CLayer#")


def test_health_report_skpfile_skpmodel_zero_length_missing_texture_and_partial_read(
    tmp_path: pathlib.Path,
) -> None:
    b = create_vff()
    with b.add_component_definition("UnitCube") as cube:
        _add_box_faces(cube, 5.0)
    b.add_instance(cube, translation=(0.0, 0.0, 0.0))
    skp_path = tmp_path / "unit_cube.skp"
    b.save(str(skp_path))

    r_from_path = health_report(skp_path)
    r_from_skpfile = health_report(SkpFile.open(skp_path))
    r_from_model = health_report(SkpFile.open(skp_path).parse())
    assert r_from_path.to_dict(include_edge_ids=True) == r_from_skpfile.to_dict(include_edge_ids=True)
    assert r_from_path.to_dict(include_edge_ids=True) == r_from_model.to_dict(include_edge_ids=True)

    # Synthetic in-memory SkpModel exercising zero-length edges, missing texture bytes, and partial_read
    root_def = Definition(
        id=0,
        name="ROOT",
        vertices={
            1: Vertex(1, 0.0, 0.0, 0.0),
            2: Vertex(2, 0.0, 0.0, 0.0),  # coincident with vertex 1 -> zero-length edge
            3: Vertex(3, 5.0, 0.0, 0.0),
        },
        edges={
            10: Edge(10, 1, 2),
            11: Edge(11, 2, 3),
        },
        faces={},
    )
    broken_a = Material(
        name="MissingTexA",
        color=(120, 120, 120, 255),
        transparency=1.0,
        texture=Texture(filename="missing_a.png", width=10.0, height=10.0, data=None),
    )
    broken_b = Material(
        name="MissingTexB",
        color=(120, 120, 120, 255),
        transparency=1.0,
        texture=Texture(filename="missing_b.png", width=10.0, height=10.0, data=None),
    )
    mem_model = SkpModel(
        version="{17.0.1}",
        root=root_def,
        materials=[broken_a, broken_b],
        unread_root_entities=4,
    )
    mem_rep = health_report(mem_model)
    assert mem_rep.partial_read is True
    assert mem_rep.unread_root_entities == 4
    assert mem_rep.unread_root_source is not None
    assert mem_rep.zero_length_edge_count == 1
    assert mem_rep.root.zero_length_edge_ids == (10,)
    # Missing-byte textures must NOT be merged as duplicates, and both must appear in missing_texture_materials
    assert mem_rep.duplicate_material_group_count == 0
    assert [m.name for m in mem_rep.missing_texture_materials] == ["MissingTexA", "MissingTexB"]

    with pytest.raises(TypeError, match="Expected a .skp path"):
        health_report(12345)  # type: ignore[arg-type]


def test_cli_info_health_text_json_and_errors(tmp_path: pathlib.Path, capsys) -> None:
    b = create()
    m1 = b.add_material("DupRed1", (210, 50, 50))
    _m2 = b.add_material("DupRed2", (210, 50, 50))
    _unused_tag = b.add_layer("TempTag", color=(90, 90, 90))
    with b.add_component_definition("ClosedPrism") as prism:
        _add_box_faces(prism, 8.0)
    with b.add_component_definition("UnusedPart") as unused_p:
        unused_p.add_face([(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 4.0, 0.0)], material=m1)
    b.add_instance(prism, translation=(0.0, 0.0, 0.0))

    skp_path = tmp_path / "cli_health.skp"
    b.save(str(skp_path))

    rc_txt = openskp.main(["info", "--health", str(skp_path)])
    assert rc_txt == 0
    txt_out = capsys.readouterr().out
    assert txt_out.isascii()
    assert "Solids (2 faces/edge):" in txt_out
    assert "ClosedPrism" in txt_out
    assert "UnusedPart" in txt_out
    assert "DupRed1" in txt_out and "DupRed2" in txt_out
    assert "TempTag" in txt_out

    rc_json = openskp.main(["info", "--health", "--json", str(skp_path)])
    assert rc_json == 0
    parsed_json = json.loads(capsys.readouterr().out)
    assert parsed_json == health_report(skp_path).to_dict()
    assert parsed_json["summary"]["solid_definition_count"] == 1
    assert parsed_json["summary"]["unused_definition_count"] == 1
    assert parsed_json["summary"]["duplicate_material_group_count"] == 1
    assert parsed_json["summary"]["unused_tag_count"] == 1

    # --health and --provenance are mutually exclusive
    with pytest.raises(SystemExit) as exc_info:
        openskp.main(["info", "--health", "--provenance", str(skp_path)])
    assert exc_info.value.code != 0
    capsys.readouterr()

    # Non-existent input path returns exit code 1
    rc_missing = openskp.main(["info", "--health", str(tmp_path / "missing.skp")])
    assert rc_missing == 1
    assert "Error:" in capsys.readouterr().err


def test_vff_multi_image_material_folder_prefers_xml_image_path(tmp_path: pathlib.Path) -> None:
    """When a VFF material folder holds an extra sibling image (e.g. secondary map
    or thumbnail), _extract_texture resolves <mat:images><mat:image path="..."/>
    so duplicate textured materials compare the diffuse image bytes."""
    png_diffuse = _minimal_png((180, 120, 60), (140, 90, 40))
    png_secondary = _minimal_png((10, 20, 30), (40, 50, 60))

    b = create_vff()
    m1 = b.add_texture_material_bytes("TimberAlpha", png_diffuse, filename="timber_a.png", applied_width=12.0, applied_height=12.0)
    m2 = b.add_texture_material_bytes("TimberBeta", png_diffuse, filename="timber_b.png", applied_width=12.0, applied_height=12.0)
    b.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)], material=m1)
    b.add_face([(12.0, 0.0, 0.0), (22.0, 0.0, 0.0), (22.0, 10.0, 0.0), (12.0, 10.0, 0.0)], material=m2)

    raw_bytes = b.to_bytes()
    zip_off = raw_bytes.index(b"PK\x03\x04")
    prefix = raw_bytes[:zip_off]

    # Inject a secondary sibling image BEFORE TimberBeta's own entry in the ZIP
    # so naive first-sibling lookup would grab png_secondary instead of the XML's <mat:image>.
    out_buf = io.BytesIO()
    injected = False
    with zipfile.ZipFile(io.BytesIO(raw_bytes[zip_off:]), "r") as zin:
        with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if not injected and item.filename.startswith("materials/") and item.filename.endswith("material.xml"):
                    if b'name="TimberBeta"' in data:
                        folder = item.filename.rsplit("/", 1)[0]
                        zout.writestr(f"{folder}/00_secondary_map.png", png_secondary)
                        injected = True
                zout.writestr(item, data)
    assert injected

    skp_path = tmp_path / "vff_multi_img.skp"
    skp_path.write_bytes(prefix + out_buf.getvalue())

    rep = health_report(skp_path)
    assert rep.duplicate_material_group_count == 1
    assert rep.duplicate_materials[0].names == ("TimberAlpha", "TimberBeta")
    assert rep.duplicate_materials[0].texture_byte_length == len(png_diffuse)


def test_in_memory_model_edge_layer_name_marks_tag_used() -> None:
    root_def = Definition(
        name="ROOT_MODEL",
        vertices={1: Vertex(1, 0.0, 0.0, 0.0), 2: Vertex(2, 5.0, 0.0, 0.0)},
        edges={10: Edge(10, 1, 2, layer_name="FramingLine")},
        faces={},
    )
    mem_model = SkpModel(
        version="{25.0.571}",
        root=root_def,
        layers=[Layer(name="Layer0"), Layer(name="FramingLine"), Layer(name="IdleTag")],
    )
    rep = health_report(mem_model)
    assert [t.name for t in rep.unused_tags] == ["IdleTag"]
