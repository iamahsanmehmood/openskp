"""COLLADA (.dae) and Google Earth (.kmz) export."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

import openskp
from openskp import SkpFile
from openskp.export import dae, kmz
from openskp.scene import MeshMetadata, Scene

FIXTURES = Path(__file__).parent / "fixtures"
TEXTURED = FIXTURES / "instance_textured_paint_2021.skp"
NOT_GEOLOCATED = FIXTURES / "SU_File.skp"
C = "{http://www.collada.org/2005/11/COLLADASchema}"
K = "{http://www.opengis.net/kml/2.2}"


def _triangles(scene: Scene) -> int:
    return sum(len(prim.indices) for prim in scene.glb_primitives) // 3


# ── COLLADA ─────────────────────────────────────────────────────────────


def test_dae_is_well_formed_and_complete() -> None:
    scene = SkpFile.open(str(TEXTURED)).build_scene()
    doc = dae.to_dae(scene)
    root = ElementTree.fromstring(doc.xml)

    assert root.get("version") == "1.4.1"
    assert root.find(f"{C}asset/{C}up_axis").text == "Z_UP"
    assert root.find(f"{C}asset/{C}unit").get("meter") == "1"

    written = sum(int(t.get("count")) for t in root.iter(f"{C}triangles"))
    assert written == doc.triangle_count == _triangles(scene)

    # Every <p> index points inside its own vertex arrays.
    for geometry in root.iter(f"{C}geometry"):
        count = int(geometry.find(f".//{C}accessor").get("count"))
        indices = [int(i) for i in geometry.find(f".//{C}p").text.split()]
        assert indices and max(indices) < count

    # Every image is shipped, and only those.
    referenced = {img.find(f"{C}init_from").text for img in root.iter(f"{C}image")}
    assert referenced == set(doc.textures)
    assert referenced, "fixture is textured"
    assert all(data[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1") or data[:3] == b"\xff\xd8\xff"
               for data in doc.textures.values())


def test_dae_converts_y_up_to_z_up() -> None:
    scene = SkpFile.open(str(TEXTURED)).build_scene()
    doc = dae.to_dae(scene)
    ys = [p.positions[i] for p in scene.glb_primitives for i in range(1, len(p.positions), 3)]
    zs = [p.positions[i] for p in scene.glb_primitives for i in range(2, len(p.positions), 3)]
    (lo_x, lo_y, lo_z), (hi_x, hi_y, hi_z) = doc.bounds
    # COLLADA z is glTF y (height); COLLADA y is -glTF z.
    assert lo_z == pytest.approx(min(ys), abs=1e-5) and hi_z == pytest.approx(max(ys), abs=1e-5)
    assert lo_y == pytest.approx(-max(zs), abs=1e-5) and hi_y == pytest.approx(-min(zs), abs=1e-5)


def test_dae_include_filter_and_export_writes_textures(tmp_path: Path) -> None:
    scene = SkpFile.open(str(TEXTURED)).build_scene()
    first = scene.glb_primitives[0].geom_name
    doc = dae.export(scene, tmp_path / "out" / "model.dae", include=lambda prim, meta: prim.geom_name != first)
    assert doc.triangle_count == _triangles(scene) - len(scene.glb_primitives[0].indices) // 3
    assert (tmp_path / "out" / "model.dae").read_text(encoding="utf-8") == doc.xml
    for rel in doc.textures:
        assert (tmp_path / "out" / rel).is_file()


def test_dae_escapes_names() -> None:
    assert dae._xml_attr('a<b>&"c"\n\x01') == "a&lt;b&gt;&amp;&quot;c&quot;&#10;"
    assert dae._ncname("[0037_SandyBrown]") == "_0037_SandyBrown_"
    assert dae._ncname("01 Wall\x01") == "_01_Wall"
    assert dae._ncname("SketchUp model") == "SketchUp_model"


def test_dae_omits_empty_libraries_and_sets_asset_timestamps() -> None:
    untextured = SkpFile.open(str(NOT_GEOLOCATED)).build_scene()
    doc = dae.to_dae(untextured)
    root = ElementTree.fromstring(doc.xml)
    assert root.find(f"{C}asset/{C}created").text == "1970-01-01T00:00:00Z"
    assert root.find(f"{C}asset/{C}modified").text == "1970-01-01T00:00:00Z"
    assert root.find(f"{C}library_images") is None

    empty_doc = dae.to_dae(Scene())
    empty_root = ElementTree.fromstring(empty_doc.xml)
    assert empty_doc.triangle_count == 0
    assert empty_doc.bounds is None
    assert empty_root.find(f"{C}library_geometries") is None
    assert empty_root.find(f"{C}scene") is None


# ── Geo-location ────────────────────────────────────────────────────────


def test_location_requires_uses_georeferencing() -> None:
    model = SkpFile.open(str(NOT_GEOLOCATED)).parse()
    assert model.attribute_dictionaries["GeoReference"]["Latitude"]  # template default
    assert kmz.location_from_model(model) is None


@pytest.mark.parametrize("flag", [True, 1, "true", "1"])
def test_location_heading_from_north_angle(flag) -> None:
    location = kmz.location_from_attributes({"GeoReference": {
        "UsesGeoReferencing": flag, "Latitude": 39.62, "Longitude": 118.17,
        "GeoReferenceNorthAngle": 359.25,
    }})
    assert location == kmz.GeoLocation(39.62, 118.17, pytest.approx(0.75))


def test_geolocation_validates_range() -> None:
    with pytest.raises(ValueError):
        kmz.GeoLocation(91.0, 0.0)
    with pytest.raises(ValueError):
        kmz.GeoLocation(0.0, 181.0)


def test_default_include_skips_location_ground_and_hidden_tags() -> None:
    scene = Scene(layer_hidden={"Layer0": False, "Hidden tag": True})
    include = kmz.default_include(scene)
    assert include(None, MeshMetadata(layer="Layer0"))
    assert include(None, None)
    for layer in ("Location Terrain", "Location Snapshot", "Google Earth Terrain",
                  "Google Earth Snapshot", "Hidden tag"):
        assert not include(None, MeshMetadata(layer=layer))


# ── KMZ ─────────────────────────────────────────────────────────────────


def test_kmz_needs_a_location() -> None:
    with pytest.raises(ValueError, match="not geo-located"):
        kmz.to_kmz_bytes(SkpFile.open(str(NOT_GEOLOCATED)))


def test_kmz_archive_places_the_model(tmp_path: Path) -> None:
    location = kmz.GeoLocation(39.6243, 118.1117, heading=0.75)
    out = tmp_path / "model.kmz"
    kmz.export(SkpFile.open(str(TEXTURED)), out, location=location)

    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()
        assert names[0] == "doc.kml"
        kml = ElementTree.fromstring(archive.read("doc.kml"))
        model = kml.find(f".//{K}Model")
        assert model.find(f"{K}Link/{K}href").text == "models/model.dae"
        assert model.find(f"{K}altitudeMode").text == "relativeToGround"
        assert float(model.find(f"{K}Location/{K}latitude").text) == pytest.approx(39.6243)
        assert float(model.find(f"{K}Location/{K}longitude").text) == pytest.approx(118.1117)
        assert float(model.find(f"{K}Orientation/{K}heading").text) == pytest.approx(0.75)

        collada = ElementTree.fromstring(archive.read("models/model.dae"))
        for image in collada.iter(f"{C}image"):
            assert f"models/{image.find(f'{C}init_from').text}" in names


def test_kmz_rejects_unknown_altitude_mode() -> None:
    with pytest.raises(ValueError):
        kmz.to_kml("x", kmz.GeoLocation(0, 0), "models/model.dae", altitude_mode="onTheMoon")


# ── CLI ─────────────────────────────────────────────────────────────────


def test_cli_converts_to_dae(tmp_path: Path) -> None:
    out = tmp_path / "model.dae"
    assert openskp.main(["convert", str(TEXTURED), str(out)]) == 0
    ElementTree.parse(out)


def test_cli_converts_to_kmz_with_explicit_location(tmp_path: Path, capsys) -> None:
    out = tmp_path / "model.kmz"
    assert openskp.main(["convert", str(NOT_GEOLOCATED), str(out)]) == 1
    assert "not geo-located" in capsys.readouterr().err
    assert openskp.main([
        "convert", str(NOT_GEOLOCATED), str(out), "--latitude", "40.0", "--longitude", "-105.2",
    ]) == 0
    with zipfile.ZipFile(io.BytesIO(out.read_bytes())) as archive:
        assert {"doc.kml", "models/model.dae"} <= set(archive.namelist())


def test_cli_rejects_location_for_other_formats(tmp_path: Path, capsys) -> None:
    assert openskp.main([
        "convert", str(TEXTURED), str(tmp_path / "x.obj"), "--latitude", "1", "--longitude", "2",
    ]) == 1
    assert "only apply to .kmz" in capsys.readouterr().err
