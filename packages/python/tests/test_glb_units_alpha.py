"""GLB units, alphaMode, textures and instancing (openskp#817).

``openskp convert model.skp model.glb`` used to write millimetres (so a glTF
reader showed the model 1000 times too large), dropped ``alphaMode`` (so glass
came out opaque), could not embed textures and always baked every component
placement. The model here is built with the writer, so its size is known
exactly: a 100 inch glass square, a 100 inch textured square, and a 10 inch
component placed twice, reaching x = 310 inches.
"""

from __future__ import annotations

import json
import pathlib
import struct
import zlib

import pytest

import openskp
from openskp import SkpFile
from openskp.export import glb, instanced_glb

INCH = 0.0254
# The model reaches from x = 0 to x = 310 inches and y = 0 to y = 100 inches.
EXPECTED_X_M = 310 * INCH
EXPECTED_DEPTH_M = 100 * INCH


def _png_2x2(path: pathlib.Path) -> None:
    """Write a 2x2 RGB PNG without Pillow."""
    raw = b"".join(b"\x00" + bytes([200, 40, 40, 40, 40, 200]) for _ in range(2))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def model_path(tmp_path: pathlib.Path) -> pathlib.Path:
    png = tmp_path / "boards.png"
    _png_2x2(png)

    builder = openskp.create()
    glass = builder.add_material("Glass", (100, 150, 190, 255), opacity=0.35)
    boards = builder.add_texture_material("Boards", str(png), filename="boards.png")
    paint = builder.add_material("Paint", (200, 200, 200, 255))

    with builder.add_component_definition("Post") as post:
        post.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], material=paint)
    builder.add_face([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], material=glass)
    builder.add_face([(100, 0, 0), (200, 0, 0), (200, 100, 0), (100, 100, 0)], material=boards)
    builder.add_instance(post, translation=(200.0, 0.0, 0.0))
    builder.add_instance(post, translation=(300.0, 0.0, 0.0))

    path = tmp_path / "units_alpha.skp"
    path.write_bytes(builder.to_bytes())
    return path


def _read_gltf(path: pathlib.Path) -> dict:
    data = path.read_bytes()
    assert data[:4] == b"glTF"
    (json_len,) = struct.unpack_from("<I", data, 12)
    return json.loads(data[20 : 20 + json_len])


def _extent(path: pathlib.Path):
    """World-space size of the file's geometry, node transforms applied."""
    import trimesh

    return trimesh.load(str(path), file_type="glb").extents


def _alpha_modes(tree: dict) -> dict:
    return {m.get("name"): m.get("alphaMode") for m in tree.get("materials", [])}


def _export(exporter, model_path, out, **kwargs):
    skp = SkpFile.open(str(model_path))
    skp.parse()
    exporter.export(skp, str(out), **kwargs)
    return out


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_units_m_writes_metres(tmp_path, model_path, exporter):
    out = _export(exporter, model_path, tmp_path / "m.glb", units="m")
    # The model is flat, so its extents are 0, its depth and its length.
    flat, depth, length = sorted(_extent(out))
    assert flat == pytest.approx(0.0, abs=1e-9)
    assert depth == pytest.approx(EXPECTED_DEPTH_M, rel=1e-6)
    assert length == pytest.approx(EXPECTED_X_M, rel=1e-6)


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_default_units_are_still_millimetres(tmp_path, model_path, exporter):
    out = _export(exporter, model_path, tmp_path / "mm.glb")
    assert max(_extent(out)) == pytest.approx(EXPECTED_X_M * 1000.0, rel=1e-6)


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_unknown_units_are_refused(tmp_path, model_path, exporter):
    skp = SkpFile.open(str(model_path))
    skp.parse()
    with pytest.raises(NotImplementedError, match="units"):
        exporter.export(skp, str(tmp_path / "x.glb"), units="inches")


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_alpha_mode_without_textures(tmp_path, model_path, exporter):
    tree = _read_gltf(_export(exporter, model_path, tmp_path / "a.glb", units="m"))
    modes = _alpha_modes(tree)
    assert modes["Glass"] == "BLEND"
    # No image in the file, so the textured material is a flat colour: OPAQUE.
    assert modes["Boards"] is None
    assert modes["Paint"] is None
    assert not tree.get("images")


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_alpha_mode_with_textures(tmp_path, model_path, exporter):
    tree = _read_gltf(
        _export(exporter, model_path, tmp_path / "t.glb", units="m", textures=True)
    )
    modes = _alpha_modes(tree)
    assert modes["Glass"] == "BLEND"
    assert modes["Boards"] == "MASK"
    assert modes["Paint"] is None
    assert len(tree["images"]) == 1


def test_cli_convert_glb_writes_metres_and_alpha_mode(tmp_path, model_path):
    out = tmp_path / "cli.glb"
    assert openskp.main(["convert", str(model_path), str(out)]) == 0
    assert max(_extent(out)) == pytest.approx(EXPECTED_X_M, rel=1e-6)
    tree = _read_gltf(out)
    assert _alpha_modes(tree)["Glass"] == "BLEND"
    assert not tree.get("images")
    # Baked: each placement of the component is its own mesh.
    assert len(tree["meshes"]) == len(tree["nodes"])


def test_cli_convert_glb_textures_and_instanced(tmp_path, model_path):
    out = tmp_path / "cli_full.glb"
    rc = openskp.main(["convert", str(model_path), str(out), "--textures", "--instanced"])
    assert rc == 0
    assert max(_extent(out)) == pytest.approx(EXPECTED_X_M, rel=1e-6)
    tree = _read_gltf(out)
    assert len(tree["images"]) == 1
    assert _alpha_modes(tree)["Boards"] == "MASK"
    # The component's mesh is stored once and placed twice.
    post_meshes = [i for i, n in enumerate(tree["nodes"]) if "mesh" in n]
    assert len({tree["nodes"][i]["mesh"] for i in post_meshes}) < len(post_meshes)


@pytest.mark.parametrize("flag", ["--textures", "--instanced"])
def test_cli_glb_options_refused_for_other_formats(tmp_path, model_path, capsys, flag):
    out = tmp_path / "model.stl"
    assert openskp.main(["convert", str(model_path), str(out), flag]) == 1
    _, err = capsys.readouterr()
    assert "only apply to .glb" in err
    assert not out.exists()
