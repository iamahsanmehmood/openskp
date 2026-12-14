"""Tests for :mod:`openskp.health` and ``openskp info --health`` (#731, #826).

All test ``.skp`` models are built on the fly with OpenSKP's own writers
(:func:`openskp.create` and :func:`openskp.create_vff`) using made-up names
only, or use damaged copies of those models and ``garden_studio_su2017.skp``.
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
from openskp import SkpFile, SkpModel, SkpParseError, _core, create, create_vff, health, health_report
from openskp._vff_writer import archive as _vff_archive
from openskp.model import Definition, Edge, Face, Instance, Layer, Material, Texture, Vertex

CPP_FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "cpp" / "tests" / "fixtures"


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


# ── Helpers for #826 size-breakdown, damage, broken-ref, and verdict tests ──


def _pseudo_photo_png(seed: int, width: int = 96, height: int = 96) -> bytes:
    """Build a deterministic non-trivially compressible valid RGB PNG."""

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = bytearray()
    x = seed & 0xFFFFFFFF
    for _y in range(height):
        raw.append(0)
        for _x in range(width * 3):
            x = (1664525 * x + 1013904223) & 0xFFFFFFFF
            raw.append((x >> 24) & 0xFF)
    idat = zlib.compress(bytes(raw), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _add_quad_grid(owner, nx: int, ny: int, *, z: float = 0.0, material=None) -> None:
    for i in range(nx):
        for j in range(ny):
            owner.add_face(
                [
                    (i * 2.0, j * 2.0, z),
                    ((i + 1) * 2.0, j * 2.0, z),
                    ((i + 1) * 2.0, (j + 1) * 2.0, z),
                    (i * 2.0, (j + 1) * 2.0, z),
                ],
                material=material,
            )


def _repack_vff_with_valid_integrity(raw: bytes, transform) -> bytes:
    """Repack a VFF .skp with ``transform(name, data) -> (name, data) | None``
    and recompute the VFF header integrity word so only the intended edit fires."""
    pk = raw.index(b"PK\x03\x04")
    header = bytearray(raw[:pk])
    entries = _vff_archive.read_zip(raw, pk)
    out = []
    for entry in entries:
        res = transform(entry.name, entry.data)
        if res is None:
            continue
        new_name, new_data = res
        out.append(_vff_archive.ZipEntry(new_name, new_data, entry.flag, entry.internal_attr))
    crcs = [zlib.crc32(e.data) & 0xFFFFFFFF for e in out]
    word = health._vff_integrity_word_from_crcs(crcs)
    word_off = _vff_archive._header_word_offset(bytes(header))
    struct.pack_into("<I", header, word_off, word)
    return bytes(header) + _vff_archive.build_zip(out)


def _find_tlv_varint_hits(md: bytes, target_id: int, top_tag: str) -> list[tuple[str, int, bytes]]:
    top = _core._flat_headers(md, 6, len(md))
    section = next(h for h in top if h[0] == top_tag)
    nodes = _core.parse_tlv_recursive(md, section[1], section[1] + 6 + section[2])
    hits: list[tuple[str, int, bytes]] = []

    def _walk(ns, path: str) -> None:
        for n in ns:
            p = f"{path}>{n.tag}"
            if not n.children and 1 <= len(n.payload) <= 8:
                val = _core.parse_var_int(n.payload, 0, len(n.payload))
                if val == target_id:
                    hits.append((p, n.offset, n.payload))
            if n.children:
                _walk(n.children, p)

    _walk(nodes, "")
    return hits


@pytest.mark.parametrize("writer_kind", ["classic", "vff"])
def test_size_breakdown_attribute_dicts_and_purge_verdict(
    tmp_path: pathlib.Path, writer_kind: str
) -> None:
    builder = create() if writer_kind == "classic" else create_vff()

    png_small_used = _pseudo_photo_png(11, 32, 32)
    png_large_unused = _pseudo_photo_png(22, 112, 112)
    png_only_in_unused_def = _pseudo_photo_png(33, 80, 80)

    m_used = builder.add_texture_material_bytes(
        "UsedTile",
        png_small_used,
        filename="used_tile.png",
        attributes={"sku": "TILE-001"},
        attribute_dict_name="MatMetaDict",
    )
    _m_unused = builder.add_texture_material_bytes(
        "UnusedBanner", png_large_unused, filename="unused_banner.png"
    )
    m_unreach = builder.add_texture_material_bytes(
        "UnreachTex", png_only_in_unused_def, filename="unreach_tex.png"
    )

    if writer_kind == "vff":
        builder.set_model_attributes(
            attributes={"notes": "M" * 220},
            attribute_dict_name="ModelMetaDict",
        )

    with builder.add_component_definition(
        "UsedPin",
        attributes={"spec": "P" * 160},
        attribute_dict_name="PartMetaDict",
    ) as used_pin:
        _add_quad_grid(used_pin, 2, 2, material=m_used)

    with builder.add_component_definition("HiddenSubPart") as sub_part:
        _add_quad_grid(sub_part, 6, 6, material=m_unreach)

    with builder.add_component_definition("HeavyUnusedGrid") as heavy_unused:
        _add_quad_grid(heavy_unused, 12, 12, material=m_unreach)
        heavy_unused.add_instance(sub_part, translation=(0.0, 0.0, 5.0))

    builder.add_instance(
        used_pin,
        translation=(0.0, 0.0, 0.0),
        attributes={"tag_id": "I" * 120},
        attribute_dict_name="InstMetaDict",
    )
    builder.add_face(
        [(40.0, 0.0, 0.0), (50.0, 0.0, 0.0), (50.0, 10.0, 0.0), (40.0, 10.0, 0.0)],
        material=m_used,
        attributes={"finish": "F" * 140},
        attribute_dict_name="FaceMetaDict",
    )

    skp_path = tmp_path / f"size_purge_{writer_kind}.skp"
    builder.save(str(skp_path))

    rep = health_report(skp_path)
    sb = rep.size_breakdown

    assert rep.verdict == "purge"
    assert rep.verdict_text.startswith("purge would save ")
    assert rep.damage.has_damage is False
    assert rep.broken_reference_count == 0
    assert rep.format_text().isascii()
    assert f"Verdict:                {rep.verdict_text}" in rep.format_text()

    assert sb.file_bytes == skp_path.stat().st_size
    assert sb.heaviest_definitions[0].name == "HeavyUnusedGrid"
    assert [d.name for d in sb.unused_definition_sizes] == [
        "HeavyUnusedGrid",
        "HiddenSubPart",
    ]
    assert sb.unused_definitions_raw_bytes > 0
    assert sb.unused_definitions_disk_bytes > 0

    # Textures: largest is UnusedBanner, and UnreachTex is only used by unreachable defs -> purgeable
    assert sb.heaviest_textures[0].material_name == "UnusedBanner"
    tex_by_mat = {t.material_name: t for t in sb.heaviest_textures}
    assert tex_by_mat["UsedTile"].used_by_reachable is True
    assert tex_by_mat["UnusedBanner"].used_by_reachable is False
    assert tex_by_mat["UnreachTex"].used_by_reachable is False
    assert sb.unused_textures_disk_bytes >= (
        tex_by_mat["UnusedBanner"].compressed_bytes + tex_by_mat["UnreachTex"].compressed_bytes
    )

    # Attribute dictionaries from model.dat / material.xml / classic CAttributeNamed
    dict_names = {a.name for a in sb.attribute_dictionaries}
    for expected_dict in ("MatMetaDict", "PartMetaDict", "FaceMetaDict", "InstMetaDict"):
        assert expected_dict in dict_names
    if writer_kind == "vff":
        assert "ModelMetaDict" in dict_names
    assert sb.attribute_dictionaries_raw_bytes > 0
    assert sb.attribute_dictionaries == tuple(
        sorted(sb.attribute_dictionaries, key=lambda a: (-a.raw_bytes, a.name))
    )

    assert sb.purge_savings_bytes > sb.unused_textures_disk_bytes
    assert sb.purge_savings_bytes < sb.file_bytes

    # Path, SkpFile, and parsed SkpModel must produce identical reports
    assert rep.to_dict() == health_report(SkpFile.open(skp_path)).to_dict()
    assert rep.to_dict() == health_report(SkpFile.open(skp_path).parse()).to_dict()

    # A clean model with no unused items and no damage yields verdict == "fine"
    clean_b = create() if writer_kind == "classic" else create_vff()
    m_clean = clean_b.add_material("CleanGrey", (140, 140, 140))
    with clean_b.add_component_definition("CleanBox") as clean_box:
        _add_box_faces(clean_box, 6.0)
    clean_b.add_instance(clean_box, translation=(0.0, 0.0, 0.0), material=m_clean)
    clean_path = tmp_path / f"clean_{writer_kind}.skp"
    clean_b.save(str(clean_path))

    clean_rep = health_report(clean_path)
    assert clean_rep.verdict == "fine"
    assert clean_rep.verdict_text == "fine"
    assert clean_rep.size_breakdown.purge_savings_bytes == 0
    assert clean_rep.damage.has_damage is False
    assert clean_rep.format_text().isascii()


def test_vff_damage_integrity_word_bad_zip_crc_and_truncated_zip(
    tmp_path: pathlib.Path,
) -> None:
    b = create_vff()
    png = _pseudo_photo_png(77, 48, 48)
    m = b.add_texture_material_bytes("WallTex", png, filename="wall.png")
    b.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)], material=m)
    raw = b.to_bytes()

    clean_path = tmp_path / "clean_vff.skp"
    clean_path.write_bytes(raw)
    clean_rep = health_report(clean_path)
    assert clean_rep.damage.integrity_word_checked is True
    assert clean_rep.damage.integrity_word_valid is True
    assert clean_rep.damage.stored_integrity_word == clean_rep.damage.expected_integrity_word
    assert clean_rep.damage.bad_crc_entries == ()
    assert clean_rep.verdict == "fine"

    # 1. Wrong VFF header integrity word
    bad_integ = bytearray(raw)
    word_off = _vff_archive._header_word_offset(raw)
    bad_integ[word_off] ^= 0x01
    p_integ = tmp_path / "bad_integrity.skp"
    p_integ.write_bytes(bytes(bad_integ))
    r_integ = health_report(p_integ)
    assert r_integ.damage.integrity_word_checked is True
    assert r_integ.damage.integrity_word_valid is False
    assert r_integ.damage.stored_integrity_word != r_integ.damage.expected_integrity_word
    assert r_integ.verdict == "needs_repair"
    assert "wrong integrity word" in r_integ.verdict_text
    assert r_integ.format_text().isascii()

    # 2. Bad ZIP CRC on texture payload (flip a compressed byte after local header)
    pk = raw.index(b"PK\x03\x04")
    with zipfile.ZipFile(io.BytesIO(raw[pk:]), "r") as zf:
        tex_info = next(
            i
            for i in zf.infolist()
            if i.filename.startswith("materials/WallTex/") and i.filename.endswith(".png")
        )
        md_info = zf.getinfo("model.dat")
        style_info = next(i for i in zf.infolist() if i.filename.endswith("style.xml"))

    def _corrupt_entry_payload(src_raw: bytes, info: zipfile.ZipInfo) -> bytes:
        ba = bytearray(src_raw)
        lh = pk + info.header_offset
        nlen, elen = struct.unpack_from("<HH", ba, lh + 26)
        payload_start = lh + 30 + nlen + elen
        # Flip a byte near the middle of the compressed payload
        ba[payload_start + max(0, info.compress_size // 2)] ^= 0xFF
        return bytes(ba)

    p_tex_crc = tmp_path / "bad_crc_texture.skp"
    p_tex_crc.write_bytes(_corrupt_entry_payload(raw, tex_info))
    r_tex_crc = health_report(p_tex_crc)
    assert r_tex_crc.damage.parse_error is None
    assert any(e.entry_name == tex_info.filename for e in r_tex_crc.damage.bad_crc_entries)
    assert r_tex_crc.verdict == "needs_repair"
    assert "bad ZIP CRC" in r_tex_crc.verdict_text
    assert r_tex_crc.format_text().isascii()

    # 2b. Exact CRC-32 mismatch with intact deflate stream (flip stored CRC in local + central headers)
    ba_hdr_crc = bytearray(raw)
    lh_tex = pk + tex_info.header_offset
    ba_hdr_crc[lh_tex + 14] ^= 0x01
    cd_pos = ba_hdr_crc.find(b"PK\x01\x02", pk)
    while cd_pos != -1 and cd_pos < len(ba_hdr_crc) and ba_hdr_crc[cd_pos : cd_pos + 4] == b"PK\x01\x02":
        nlen, elen, clen = struct.unpack_from("<HHH", ba_hdr_crc, cd_pos + 28)
        if ba_hdr_crc[cd_pos + 46 : cd_pos + 46 + nlen] == tex_info.filename.encode("utf-8"):
            ba_hdr_crc[cd_pos + 16] ^= 0x01
            break
        cd_pos += 46 + nlen + elen + clen
    p_tex_crc_exact = tmp_path / "bad_crc_exact.skp"
    p_tex_crc_exact.write_bytes(bytes(ba_hdr_crc))
    r_tex_crc_exact = health_report(p_tex_crc_exact)
    matched_crc = [e for e in r_tex_crc_exact.damage.bad_crc_entries if e.entry_name == tex_info.filename]
    assert len(matched_crc) == 1
    assert matched_crc[0].error == "CRC-32 mismatch"
    assert matched_crc[0].actual_crc is not None
    assert matched_crc[0].actual_crc != matched_crc[0].stored_crc
    assert r_tex_crc_exact.verdict == "needs_repair"

    # 3. Bad ZIP CRC on model.dat -> graceful ModelHealthReport with parse_error & bad_crc_entries
    p_md_crc = tmp_path / "bad_crc_model_dat.skp"
    p_md_crc.write_bytes(_corrupt_entry_payload(raw, md_info))
    r_md_crc = health_report(p_md_crc)
    assert any(e.entry_name == "model.dat" for e in r_md_crc.damage.bad_crc_entries)
    assert r_md_crc.damage.parse_error is not None
    assert r_md_crc.verdict == "needs_repair"
    assert r_md_crc.format_text().isascii()

    # 4. Bad ZIP CRC on style.xml
    p_st_crc = tmp_path / "bad_crc_style.skp"
    p_st_crc.write_bytes(_corrupt_entry_payload(raw, style_info))
    r_st_crc = health_report(p_st_crc)
    assert any(e.entry_name.endswith("style.xml") for e in r_st_crc.damage.bad_crc_entries)
    assert r_st_crc.verdict == "needs_repair"
    assert r_st_crc.format_text().isascii()

    # 5. Truncated VFF ZIP -> ZIP:truncated wrong size word, no bogus missing-style ref
    p_trunc = tmp_path / "truncated_zip.skp"
    p_trunc.write_bytes(raw[:-200])
    r_trunc = health_report(p_trunc)
    assert any(w.tag == "ZIP" and w.kind == "truncated" for w in r_trunc.damage.wrong_size_words)
    assert r_trunc.broken_references == ()
    assert r_trunc.damage.parse_error is not None
    assert r_trunc.verdict == "needs_repair"
    assert r_trunc.format_text().isascii()


def test_vff_damage_wrong_size_words_and_4gib_wrap(tmp_path: pathlib.Path) -> None:
    b = create_vff()
    with b.add_component_definition("SimpleCube") as cube:
        _add_box_faces(cube, 6.0)
    b.add_instance(cube, translation=(0.0, 0.0, 0.0))
    raw = b.to_bytes()

    # 1. Oversize top-level F401 TLV size word (+100 B)
    def _oversize_f401(name: str, data: bytes):
        if name != "model.dat":
            return name, data
        ba = bytearray(data)
        sz = struct.unpack_from("<I", ba, 2)[0]
        struct.pack_into("<I", ba, 2, sz + 100)
        return name, bytes(ba)

    p_over = tmp_path / "wrong_top_oversize.skp"
    p_over.write_bytes(_repack_vff_with_valid_integrity(raw, _oversize_f401))
    r_over = health_report(p_over)
    assert any(w.tag == "F401" and w.kind == "overflow" for w in r_over.damage.wrong_size_words)
    assert r_over.verdict == "needs_repair"
    assert r_over.format_text().isascii()

    # 2. Trailing bytes after valid F401 (undersize top-level declaration)
    def _trailing_f401(name: str, data: bytes):
        if name != "model.dat":
            return name, data
        return name, data + b"\x01\x02\x03"

    p_trail = tmp_path / "wrong_top_trailing.skp"
    p_trail.write_bytes(_repack_vff_with_valid_integrity(raw, _trailing_f401))
    r_trail = health_report(p_trail)
    assert any(w.kind == "trailing_bytes" for w in r_trail.damage.wrong_size_words)
    assert r_trail.verdict == "needs_repair"
    assert r_trail.format_text().isascii()

    # 3. Wrong nested container size word inside F901
    def _corrupt_f901_nested(name: str, data: bytes):
        if name != "model.dat":
            return name, data
        ba = bytearray(data)
        top = _core._flat_headers(data, 6, len(data))
        f9 = next(h for h in top if h[0] == "F901")
        # Inflate first child header inside F901 beyond F901's end
        child_off = f9[1] + 6
        child_sz = struct.unpack_from("<I", ba, child_off + 2)[0]
        struct.pack_into("<I", ba, child_off + 2, child_sz + 5000)
        return name, bytes(ba)

    p_nested = tmp_path / "wrong_nested_f901.skp"
    p_nested.write_bytes(_repack_vff_with_valid_integrity(raw, _corrupt_f901_nested))
    r_nested = health_report(p_nested)
    assert any(w.kind == "overflow" for w in r_nested.damage.wrong_size_words)
    assert r_nested.verdict == "needs_repair"
    assert r_nested.format_text().isascii()

    # 4. Wrong ZIP local header size word (disagrees with central directory)
    pk = raw.index(b"PK\x03\x04")
    with zipfile.ZipFile(io.BytesIO(raw[pk:]), "r") as zf:
        lh_off = pk + zf.getinfo("model.dat").header_offset
    ba_zsz = bytearray(raw)
    l_usz = struct.unpack_from("<I", ba_zsz, lh_off + 22)[0]
    struct.pack_into("<I", ba_zsz, lh_off + 22, l_usz + 8)
    p_zsz = tmp_path / "wrong_zip_local_size.skp"
    p_zsz.write_bytes(bytes(ba_zsz))
    r_zsz = health_report(p_zsz)
    assert any(
        w.tag == "ZIP" and w.kind == "zip_size_mismatch" for w in r_zsz.damage.wrong_size_words
    )
    assert r_zsz.verdict == "needs_repair"
    assert r_zsz.format_text().isascii()

    # 5. Synthetic ZIP64 central-directory model.dat >= 4 GiB header
    zraw = bytearray(raw[pk:])
    pos = zraw.find(b"PK\x01\x02")
    patched = False
    while pos < len(zraw) and zraw[pos : pos + 4] == b"PK\x01\x02":
        nlen, elen, clen = struct.unpack_from("<HHH", zraw, pos + 28)
        if zraw[pos + 46 : pos + 46 + nlen] == b"model.dat":
            struct.pack_into("<I", zraw, pos + 24, 0xFFFFFFFF)
            z64_extra = struct.pack("<HHQ", 0x0001, 8, (1 << 32) + 64)
            struct.pack_into("<H", zraw, pos + 30, elen + len(z64_extra))
            ins = pos + 46 + nlen + elen
            zraw[ins:ins] = z64_extra
            eocd = zraw.rfind(b"PK\x05\x06")
            cd_sz = struct.unpack_from("<I", zraw, eocd + 12)[0]
            struct.pack_into("<I", zraw, eocd + 12, cd_sz + len(z64_extra))
            patched = True
            break
        pos += 46 + nlen + elen + clen
    assert patched
    p_4gib = tmp_path / "model_over_4gib.skp"
    p_4gib.write_bytes(raw[:pk] + bytes(zraw))
    r_4gib = health_report(p_4gib)
    assert r_4gib.damage.model_data_over_4gib is True
    assert r_4gib.damage.model_data_size_bytes == (1 << 32) + 64
    assert r_4gib.verdict == "needs_repair"
    assert "model data over 4 GiB" in r_4gib.verdict_text
    assert r_4gib.format_text().isascii()

    # 6. Direct check of 32-bit wrapped container length detection on >= 4 GiB sparse TLV map
    wrap = 1 << 32
    entities = wrap + 48
    end = entities + 6
    tags = {
        0: 0x01F4,
        6: 0x01F9,
        12: 0x1770,
        18: 0x1771,
        24: 0x157C,
        wrap + 29: 0x157C,
        entities: 0x01F6,
    }
    lengths = {
        0: (end - 6) & 0xFFFFFFFF,
        6: (entities - 12) & 0xFFFFFFFF,
        12: (entities - 18) & 0xFFFFFFFF,
        18: (entities - 24) & 0xFFFFFFFF,
        24: 0xFFFFFFFF,
        wrap + 29: 13,
        entities: 0,
    }
    wrapped = health._detect_wrapped_tlv_containers(
        end,
        lambda off: tags[off],
        lambda off: lengths[off],
    )
    assert [w.tag for w in wrapped] == ["F401", "F901", "7017", "7117"]
    assert all(w.kind == "wrapped_4gib" for w in wrapped)


def test_broken_references_vff_classic_and_in_memory(tmp_path: pathlib.Path) -> None:
    b = create_vff()
    m_red = b.add_material("CrimsonPaint", (200, 40, 40))
    with b.add_component_definition("BracketDef") as bracket:
        _add_box_faces(bracket, 4.0)
    b.add_instance(bracket, translation=(0.0, 0.0, 0.0))
    b.add_face(
        [(10.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 10.0, 0.0), (10.0, 10.0, 0.0)],
        material=m_red,
    )
    b.add_scene("ViewA", eye=(20.0, 20.0, 20.0), target=(5.0, 5.0, 0.0))
    raw = b.to_bytes()

    base_path = tmp_path / "refs_base.skp"
    base_path.write_bytes(raw)
    base_model = SkpFile.open(base_path).parse()
    face_mid = next(iter(base_model.root.faces.values())).material_id
    inst_did = base_model.root.instances[0].ref_idx
    assert face_mid is not None and inst_did is not None

    # 1. Missing active style.xml in VFF ZIP
    p_no_style = tmp_path / "vff_missing_style.skp"
    p_no_style.write_bytes(
        _repack_vff_with_valid_integrity(
            raw,
            lambda n, d: None if n.startswith("styles/") and n.endswith("style.xml") else (n, d),
        )
    )
    r_no_style = health_report(p_no_style)
    assert any(r.kind == "style" for r in r_no_style.broken_references)
    assert r_no_style.verdict == "needs_repair"
    assert "broken style reference" in r_no_style.verdict_text
    assert r_no_style.format_text().isascii()

    # 2. VFF scene 4C71 (0x714C) referencing unknown style ID
    def _bad_scene_style(name: str, data: bytes):
        if name != "model.dat":
            return name, data
        pos, end = 6, len(data)
        for want in ("0702", "606D", "616D", "4871", "4C71"):
            hdr = next(h for h in _core._flat_headers(data, pos, end) if h[0] == want)
            pos, end = hdr[1] + 6, hdr[1] + 6 + hdr[2]
        ba = bytearray(data)
        ba[pos:end] = bytes([0xFE] * (end - pos))
        return name, bytes(ba)

    p_scene_style = tmp_path / "vff_scene_bad_style.skp"
    p_scene_style.write_bytes(_repack_vff_with_valid_integrity(raw, _bad_scene_style))
    r_scene_style = health_report(p_scene_style)
    assert any(
        r.kind == "style" and "0702 > 7148" in r.source.record
        for r in r_scene_style.broken_references
    )
    assert r_scene_style.verdict == "needs_repair"
    assert r_scene_style.format_text().isascii()

    # 3. VFF missing material.xml referenced by model.dat C832
    p_no_mat_xml = tmp_path / "vff_missing_mat_xml.skp"
    p_no_mat_xml.write_bytes(
        _repack_vff_with_valid_integrity(
            raw,
            lambda n, d: None if n.startswith("materials/CrimsonPaint/") else (n, d),
        )
    )
    r_no_mat_xml = health_report(p_no_mat_xml)
    assert any(
        r.kind == "material" and "CrimsonPaint/material.xml" in r.target
        for r in r_no_mat_xml.broken_references
    )
    assert r_no_mat_xml.verdict == "needs_repair"
    assert r_no_mat_xml.format_text().isascii()

    # 4. VFF dangling face material_id and dangling instance definition id
    pk = raw.index(b"PK\x03\x04")
    md_orig = next(e.data for e in _vff_archive.read_zip(raw, pk) if e.name == "model.dat")
    f_hits = _find_tlv_varint_hits(md_orig, face_mid, "F601")
    i_hits = _find_tlv_varint_hits(md_orig, inst_did, "F601")
    assert f_hits and i_hits

    def _patch_hit(md: bytes, hits: list[tuple[str, int, bytes]], new_id: int) -> bytes:
        ba = bytearray(md)
        _path, off, pl = hits[0]
        ba[off + 6 : off + 6 + len(pl)] = new_id.to_bytes(len(pl), "little")
        return bytes(ba)

    p_bad_fmat = tmp_path / "vff_dangling_face_mat.skp"
    p_bad_fmat.write_bytes(
        _repack_vff_with_valid_integrity(
            raw, lambda n, d: (n, _patch_hit(d, f_hits, 250)) if n == "model.dat" else (n, d)
        )
    )
    r_bad_fmat = health_report(p_bad_fmat)
    assert any(r.kind == "material" and "250" in r.target for r in r_bad_fmat.broken_references)
    assert r_bad_fmat.verdict == "needs_repair"

    p_bad_idef = tmp_path / "vff_dangling_inst_def.skp"
    p_bad_idef.write_bytes(
        _repack_vff_with_valid_integrity(
            raw, lambda n, d: (n, _patch_hit(d, i_hits, 250)) if n == "model.dat" else (n, d)
        )
    )
    r_bad_idef = health_report(p_bad_idef)
    assert any(r.kind == "definition" and "250" in r.target for r in r_bad_idef.broken_references)
    assert r_bad_idef.verdict == "needs_repair"

    # 5. Classic fixture (garden_studio_su2017.skp): clean, truncated, and style-stripped
    gs_fixture = CPP_FIXTURES / "garden_studio_su2017.skp"
    if gs_fixture.is_file():
        gs_bytes = gs_fixture.read_bytes()
        r_gs = health_report(gs_fixture)
        assert r_gs.damage.has_damage is False
        assert r_gs.broken_reference_count == 0
        assert r_gs.verdict == "purge"
        assert r_gs.format_text().isascii()

        p_gs_trunc = tmp_path / "garden_studio_truncated.skp"
        p_gs_trunc.write_bytes(gs_bytes[: int(len(gs_bytes) * 0.6)])
        r_gs_trunc = health_report(p_gs_trunc)
        assert r_gs_trunc.verdict == "needs_repair"
        assert r_gs_trunc.damage.parse_error is not None
        assert any(
            w.tag == "MFC" and w.kind == "truncated"
            for w in r_gs_trunc.damage.wrong_size_words
        )
        assert r_gs_trunc.format_text().isascii()

        style_pos = gs_bytes.find(b"CSkpStyle")
        assert style_pos > 16
        p_gs_nostyle = tmp_path / "garden_studio_no_styles.skp"
        p_gs_nostyle.write_bytes(gs_bytes[: style_pos - 6])
        r_gs_nostyle = health_report(p_gs_nostyle)
        assert any(r.kind == "style" for r in r_gs_nostyle.broken_references)
        assert r_gs_nostyle.verdict == "needs_repair"
        assert r_gs_nostyle.format_text().isascii()

    # 6. In-memory SkpModel dangling definition & material references
    mem_root = Definition(
        id=0,
        name="ROOT",
        vertices={
            1: Vertex(1, 0.0, 0.0, 0.0),
            2: Vertex(2, 5.0, 0.0, 0.0),
            3: Vertex(3, 5.0, 5.0, 0.0),
        },
        edges={10: Edge(10, 1, 2), 11: Edge(11, 2, 3), 12: Edge(12, 3, 1)},
        faces={100: Face(100, loops=[[(10, True), (11, True), (12, True)]], material_id=8888)},
        instances=[Instance(id=200, ref_idx=9999)],
    )
    mem_rep = health_report(SkpModel(version="{25.0.571}", root=mem_root))
    assert {(r.kind, r.target) for r in mem_rep.broken_references} == {
        ("definition", "definition id=9999"),
        ("material", "material id=8888"),
    }
    assert mem_rep.verdict == "needs_repair"
    assert mem_rep.format_text().isascii()


def test_health_report_non_skp_file_and_missing_file_raise(tmp_path: pathlib.Path) -> None:
    bogus = tmp_path / "not_a_model.skp"
    bogus.write_bytes(b"plain text, definitely not a SketchUp header")
    with pytest.raises(SkpParseError):
        health_report(bogus)
    with pytest.raises(FileNotFoundError):
        health_report(tmp_path / "does_not_exist.skp")
