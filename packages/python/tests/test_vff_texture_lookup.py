from __future__ import annotations

import io
import pathlib
import zipfile

import openskp

FIXTURES = pathlib.Path(__file__).parent / "fixtures"

EXPECTED_ALBEDO_PNG = bytes([
    137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 4,
    0, 0, 0, 2, 8, 6, 0, 0, 0, 127, 168, 125, 99, 0, 0, 0, 43, 73, 68, 65, 84,
    120, 156, 99, 188, 20, 239, 248, 255, 227, 183, 223, 12, 31, 127, 254, 102,
    208, 144, 22, 100, 96, 186, 251, 242, 51, 3, 23, 59, 11, 131, 178, 24, 47,
    195, 131, 151, 159, 24, 0, 29, 184, 14, 95, 70, 184, 40, 1, 0, 0, 0, 0, 73,
    69, 78, 68, 174, 66, 96, 130,
])


def _synthetic_vff(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("model.dat", b"")
        for name, data in entries.items():
            zf.writestr(name, data)
    header = bytearray(32)
    header[:4] = b"\xff\xfe\xff\x0e"
    return bytes(header) + buf.getvalue()


def test_writer_pbr_shared_image_fixture_matches_sketchup_sdk() -> None:
    skp = openskp.SkpFile.open(str(FIXTURES / "writer_pbr_shared_image_2025.skp"))
    model = skp.parse()
    by_name = {m.name: m for m in model.materials}

    assert "StoneBase" in by_name
    assert "StonePolishedPbr" in by_name
    assert by_name["StoneBase"].texture is not None
    assert by_name["StonePolishedPbr"].texture is not None
    assert by_name["StoneBase"].texture.data == EXPECTED_ALBEDO_PNG
    assert by_name["StonePolishedPbr"].texture.data == EXPECTED_ALBEDO_PNG

    scene = skp.build_scene()
    tex_by_mat = {}
    for gmat in scene.gltf_materials:
        bct = gmat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if bct is not None:
            tex_by_mat[gmat["name"]] = scene.textures[bct["index"]].data
    assert tex_by_mat["StoneBase"] == EXPECTED_ALBEDO_PNG
    assert tex_by_mat["StonePolishedPbr"] == EXPECTED_ALBEDO_PNG


def test_mat_image_path_beats_folder_sibling_with_and_without_dot_slash(tmp_path: pathlib.Path) -> None:
    same_color = b"\x89PNG_same_folder_color"
    shared_color = b"\x89PNG_other_folder_color"
    wrong_sibling = b"\x89PNG_wrong_first_sibling"

    same_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="SameFolderDotSlash" type="1" colorRed="10" colorGreen="20" colorBlue="30" hasTexture="1">
    <mat:texture textureFilename="original_name.png" xScale="10" yScale="10">
      <mat:images>
        <mat:image id="1" path="./actual_color.png" file_name="actual_color.png"/>
      </mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>"""

    other_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="OtherFolderShared" type="1" colorRed="40" colorGreen="50" colorBlue="60" hasTexture="1">
    <mat:texture textureFilename="shared.png" xScale="12" yScale="12">
      <mat:images>
        <mat:image id="1" path="materials/SourceMat/SourceMat.png" file_name="SourceMat.png"/>
      </mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>"""

    skp_bytes = _synthetic_vff({
        "materials/SameFolderDotSlash/00_wrong.png": wrong_sibling,
        "materials/SameFolderDotSlash/actual_color.png": same_color,
        "materials/SameFolderDotSlash/material.xml": same_xml,
        "materials/SourceMat/SourceMat.png": shared_color,
        "materials/OtherFolderShared/00_wrong.png": wrong_sibling,
        "materials/OtherFolderShared/material.xml": other_xml,
    })
    skp_file = tmp_path / "img_path_priority.skp"
    skp_file.write_bytes(skp_bytes)
    model = openskp.SkpFile.open(str(skp_file)).parse()
    by_name = {m.name: m for m in model.materials}

    assert by_name["SameFolderDotSlash"].texture is not None
    assert by_name["SameFolderDotSlash"].texture.data == same_color
    assert by_name["OtherFolderShared"].texture is not None
    assert by_name["OtherFolderShared"].texture.data == shared_color


def test_folder_fallback_excludes_pbr_maps_and_thumbnails(tmp_path: pathlib.Path) -> None:
    color_typo = b"\xff\xd8_real_color_sibling"
    pbr_bytes = b"\x89PNG_pbr_map_must_not_be_picked"
    thumb_bytes = b"\x89PNG_thumbnail_must_not_be_picked"

    xml_with_sibling = b"""<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="FallbackSkipsPbr" type="1" colorRed="100" colorGreen="110" colorBlue="120" hasTexture="1">
    <mat:texture textureFilename="brick_safety.jpg" xScale="20" yScale="10"/>
    <mat:pbrMR xScale="20" yScale="10">
      <mat:metallic_texture id="2" path="./01_metallic.png" file_name="01_metallic.png"/>
      <mat:roughness_texture id="3" path="./02_roughness.png" file_name="02_roughness.png"/>
      <mat:normal_texture id="4" path="./.png" file_name=".png"/>
      <mat:occlusion_texture id="5" path="./04_occlusion.png" file_name="04_occlusion.png"/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>"""

    xml_only_pbr = b"""<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="OnlyPbrAndThumb" type="1" colorRed="80" colorGreen="80" colorBlue="80" hasTexture="1">
    <mat:texture textureFilename="missing_albedo.png" xScale="8" yScale="8"/>
    <mat:pbrMR xScale="8" yScale="8">
      <mat:normal_texture id="2" path="./normal.png" file_name="normal.png"/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>"""

    skp_bytes = _synthetic_vff({
        "materials/FallbackSkipsPbr/Thumbnail.JPG": thumb_bytes,
        "materials/FallbackSkipsPbr/01_metallic.png": pbr_bytes,
        "materials/FallbackSkipsPbr/02_roughness.png": pbr_bytes,
        "materials/FallbackSkipsPbr/.png": pbr_bytes,
        "materials/FallbackSkipsPbr/04_occlusion.png": pbr_bytes,
        "materials/FallbackSkipsPbr/zz_brick_saftey.jpg": color_typo,
        "materials/FallbackSkipsPbr/material.xml": xml_with_sibling,
        "materials/OnlyPbrAndThumb/thumbnail.png": thumb_bytes,
        "materials/OnlyPbrAndThumb/normal.png": pbr_bytes,
        "materials/OnlyPbrAndThumb/material.xml": xml_only_pbr,
    })
    skp_file = tmp_path / "pbr_fallback_exclusion.skp"
    skp_file.write_bytes(skp_bytes)
    model = openskp.SkpFile.open(str(skp_file)).parse()
    by_name = {m.name: m for m in model.materials}

    assert by_name["FallbackSkipsPbr"].texture is not None
    assert by_name["FallbackSkipsPbr"].texture.data == color_typo
    assert by_name["OnlyPbrAndThumb"].texture is not None
    assert by_name["OnlyPbrAndThumb"].texture.data is None


def test_utf8_zip_entry_without_flag_bit_11_resolves_mat_image_path(tmp_path: pathlib.Path) -> None:
    """SketchUp VFF archives can store UTF-8 non-ASCII entry names with ZIP
    flag_bits == 0 (bit 11 unset), which Python's zipfile decodes as CP437."""
    utf8_shared_path = "materials/Chêne_Doré/bois.png"
    raw_utf8_name = utf8_shared_path.encode("utf-8")
    ascii_placeholder = "materials/" + ("X" * (len(raw_utf8_name) - len("materials//bois.png"))) + "/bois.png"
    assert len(ascii_placeholder.encode("ascii")) == len(raw_utf8_name)
    xml_bytes = f"""<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="BorrowedOak" type="2" colorRed="150" colorGreen="110" colorBlue="70" hasTexture="1">
    <mat:texture textureFilename="C:\\\\Wood\\\\bois.png" xScale="12" yScale="12">
      <mat:images>
        <mat:image id="1" path="{utf8_shared_path}" file_name="bois.png"/>
      </mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>""".encode("utf-8")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("model.dat", b"")
        zf.writestr(ascii_placeholder, EXPECTED_ALBEDO_PNG)
        zf.writestr("materials/BorrowedOak/material.xml", xml_bytes)

    # Patch both local and central directory headers with raw UTF-8 bytes while keeping flag_bits == 0.
    zip_raw = zbuf.getvalue().replace(ascii_placeholder.encode("ascii"), raw_utf8_name)
    header = bytearray(32)
    header[:4] = b"\xff\xfe\xff\x0e"
    skp_file = tmp_path / "utf8_no_bit11.skp"
    skp_file.write_bytes(bytes(header) + zip_raw)

    model = openskp.SkpFile.open(str(skp_file)).parse()
    by_name = {m.name: m for m in model.materials}
    assert by_name["BorrowedOak"].texture is not None
    assert by_name["BorrowedOak"].texture.data == EXPECTED_ALBEDO_PNG
