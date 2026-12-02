"""Tests and Phase 4b source-tree guard for the 2021+ VFF blank document."""
from __future__ import annotations

import base64
import hashlib
import os
import pathlib
import re
import struct
import zlib

import pytest

from openskp import SkpFile
from openskp._blank_document_vff import build_blank_vff, build_plain_png
from openskp._vff_writer.archive import read_zip, verify_integrity
from openskp.provenance import provenance_report

TESTS_DIR = pathlib.Path(__file__).resolve().parent
FIXTURES = TESTS_DIR / "fixtures"
SRC_DIR = TESTS_DIR.parent / "src"
SRC_OPENSKP = SRC_DIR / "openskp"
_SDK_DLL_PATH = os.environ.get(
    "OPENSKP_TEST_SKETCHUP_SDK_DLL",
    r"C:\Program Files\SketchUp\SketchUp 2025\SketchUp\SketchUpAPI.dll",
)

# Pinned SHA-256 digests of OpenSKP's code-built 2021+ VFF blank document:
# canonical archive digest over header + (name, flag, len, uncompressed bytes)
# for all 7 entries (identical across standard zlib and CPython 3.14 zlib-ng),
# plus each individual component's digest.
EXPECTED_BLANK_VFF_CANONICAL_SHA256 = "4b59a714e863714e5479c9d848cbfc7241f05814f5f6f20e259cfd4653393429"
EXPECTED_HEADER_SHA256 = "87cc740c7e54bb4991a97bb89c61d8454c158c5991e2e3a8e45d70cf868bcf10"
EXPECTED_META_DAT_SHA256 = "b3a7e8753545c35eaa53fd7d62f1272b41f78345bb1dcdec7eb97d6261dcb1c4"
EXPECTED_LAYER0_MATERIAL_XML_SHA256 = "cf284f189af03d937ac35d845c4e9560ccdb8417845ef70ac76f379026ad9a14"
EXPECTED_STYLE_XML_SHA256 = "c296a302f6875fcbeb360511df1e7e89ae808af7401d83c5392cc123a281ab08"
EXPECTED_THUMBNAIL_PNG_SHA256 = "482a18eb975091b28cb560e4db17862c876cc7234ae8b67d1600799b00277d97"
EXPECTED_MODEL_DAT_SHA256 = "d19d8734da4f9b8d2b40689aa1ad00b6b4d03b742926d931103628aefb291e56"

# Digests and identifiers of the removed SketchUp-saved blank_vff.skp template.
OLD_TEMPLATE_DIGESTS = {
    "795c5cb831a0474d633cf7db2022177678347e767e115bf5a4ee361167eb306c",  # old blank_vff.skp
    "e045c77085990b26630f534b4cce87720dd75b24a95f6beed7476aa485f754b4",  # old model.dat
    "07bed0ef57d1138a48c4af94a053c636a395bf1836a855bacc7c847286449bff",  # old meta/meta.dat
    "31fe57e93a665dde711f14ea338d4dec6201b6694984bb488630e7084ffed3ac",  # old model_thumbnail.png
    "278b40862cfb556a6534900f9325f5fab7bc3f0b43c711ee8c66783c42039ca5",  # old preview_thumbnail.png
}
OLD_TEMPLATE_GUIDS = (
    "ccc9e7ac-a198-46ae-b942-b609057c057e",
    "89cb0288-1dbb-432d-a638-fcd642799541",
)
_SKP_MAGIC = b"\xff\xfe\xff\x0e" + "SketchUp Model".encode("utf-16-le")
_OLD_MODEL_DAT_PREFIX = bytes.fromhex("f4019c14000063000400000000000000")


def _assert_no_skp_or_vff_template_blobs(src_root: pathlib.Path) -> None:
    # 1. Zero .skp files anywhere under src_root, and no _scaffold directory.
    skp_files = sorted(p.relative_to(src_root).as_posix() for p in src_root.rglob("*.skp"))
    assert skp_files == [], f"Unexpected .skp file(s) under src/: {skp_files}"
    assert not (src_root / "openskp" / "_scaffold").exists()

    # 2. No raw, hex, base64, 0x.. byte-array, or decimal byte-array .skp / model.dat
    #    template blobs, and no old template digests or GUIDs anywhere under src_root.
    forbidden_prefixes = {
        "VFF .skp header": _SKP_MAGIC,
        "old blank_vff model.dat": _OLD_MODEL_DAT_PREFIX,
    }
    hex_tokens = {label: pref.hex() for label, pref in forbidden_prefixes.items()}
    b64_tokens = {
        label: base64.b64encode(pref).decode("ascii").rstrip("=")
        for label, pref in forbidden_prefixes.items()
    }

    for path in sorted(src_root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        raw = path.read_bytes()
        rel = path.relative_to(src_root).as_posix()
        assert hashlib.sha256(raw).hexdigest() not in OLD_TEMPLATE_DIGESTS, (
            f"{rel} matches a removed blank_vff template digest"
        )
        for label, pref in forbidden_prefixes.items():
            assert pref not in raw, f"{rel} embeds raw {label}"

        text = raw.decode("utf-8", errors="ignore")
        compact = re.sub(r"[\s\"']+", "", text)
        lower_compact = compact.lower()
        for label, htok in hex_tokens.items():
            assert htok not in lower_compact, f"{rel} embeds hex {label}"
        for label, btok in b64_tokens.items():
            assert btok not in compact, f"{rel} embeds base64 {label}"
        assert not re.search(r"[0-9a-fA-F]{128,}", text), f"{rel} contains a long hex byte blob"
        assert not re.search(r"[A-Za-z0-9+/]{128,}={0,2}", text), f"{rel} contains a long base64 blob"

        hex_bytes = bytes(int(m, 16) for m in re.findall(r"0x([0-9a-fA-F]{2})\b", text))
        for label, pref in forbidden_prefixes.items():
            assert pref[:16] not in hex_bytes, f"{rel} embeds 0x.. byte array from {label}"

        dec_runs = [
            bytes(int(tok) & 0xFF for tok in grp.split(",") if tok.strip().isdigit())
            for grp in re.findall(r"(?:\b\d{1,3}\s*,\s*){15,}\b\d{1,3}\b", text)
        ]
        for label, pref in forbidden_prefixes.items():
            assert all(pref[:16] not in run for run in dec_runs), (
                f"{rel} embeds decimal byte array from {label}"
            )

        for guid in OLD_TEMPLATE_GUIDS:
            assert guid not in text.lower(), f"{rel} still references old template GUID {guid}"


def test_vff_blank_document_guard_and_pinned_sha256():
    """Phase 4b guard: no blank_vff.skp in fixtures or src, no template blobs
    (raw, hex, base64, or byte array) under src/, no SketchUp template defaults
    in the VFF writer modules, and pinned SHA-256 digests of build_blank_vff()."""
    assert not (FIXTURES / "blank_vff.skp").exists()
    _assert_no_skp_or_vff_template_blobs(SRC_DIR)

    vff_writer_paths = [
        SRC_OPENSKP / "_blank_document_vff.py",
        SRC_OPENSKP / "create_vff.py",
        *sorted((SRC_OPENSKP / "_vff_writer").glob("*.py")),
    ]
    for mod_path in vff_writer_paths:
        mod_text = mod_path.read_text(encoding="utf-8")
        rel = mod_path.relative_to(SRC_OPENSKP).as_posix()
        for forbidden_str in (
            "Boulder",
            "[Simple Style]",
            "C:/Temp/vff/blank.skp",
            "SketchUp Client",
        ):
            assert forbidden_str not in mod_text, f"{rel} still contains {forbidden_str!r}"

    doc = build_blank_vff()
    assert verify_integrity(doc.data)
    assert doc.zip_offset == 69
    assert doc.header_vff_offset == 56
    assert doc.integrity_word_offset == 65
    assert doc.data[:69] == doc.header

    # Standard Madler zlib (Python 3.10-3.13) compresses the 7-entry ZIP to
    # 5,269 B; CPython 3.14's bundled zlib-ng compresses the same entries to
    # 5,876 B.  Header (including the 0x96169f9d integrity word) and all 7
    # decompressed archive entries are byte-identical across every runtime.
    assert len(doc.data) in (5269, 5876)
    unzipped = read_zip(doc.data, doc.zip_offset)
    canonical = hashlib.sha256(doc.header)
    for entry in unzipped:
        canonical.update(
            entry.name.encode("utf-8")
            + b"\x00"
            + struct.pack("<HI", entry.flag, len(entry.data))
            + entry.data
        )
    assert canonical.hexdigest() == EXPECTED_BLANK_VFF_CANONICAL_SHA256

    assert len(doc.header) == 69
    assert hashlib.sha256(doc.header).hexdigest() == EXPECTED_HEADER_SHA256
    assert len(doc.meta_dat) == 311
    assert hashlib.sha256(doc.meta_dat).hexdigest() == EXPECTED_META_DAT_SHA256
    assert len(doc.layer0_material_xml) == 995
    assert hashlib.sha256(doc.layer0_material_xml).hexdigest() == EXPECTED_LAYER0_MATERIAL_XML_SHA256
    assert len(doc.style_xml) == 5217
    assert hashlib.sha256(doc.style_xml).hexdigest() == EXPECTED_STYLE_XML_SHA256
    assert len(doc.thumbnail_png) == 70
    assert hashlib.sha256(doc.thumbnail_png).hexdigest() == EXPECTED_THUMBNAIL_PNG_SHA256
    assert len(doc.model_dat) == 4721
    assert hashlib.sha256(doc.model_dat).hexdigest() == EXPECTED_MODEL_DAT_SHA256

    built_entries = {e.name: e.data for e in unzipped}
    assert list(built_entries) == [
        "meta/model_thumbnail.png",
        "meta/preview_thumbnail.png",
        "meta/meta.dat",
        "materials/Layer_Layer0/material.xml",
        "styles/OpenSKP Default/style.xml",
        "styles/OpenSKP Default_1/style.xml",
        "model.dat",
    ]
    assert built_entries["meta/meta.dat"] == doc.meta_dat
    assert built_entries["materials/Layer_Layer0/material.xml"] == doc.layer0_material_xml
    assert built_entries["styles/OpenSKP Default/style.xml"] == doc.style_xml
    assert built_entries["styles/OpenSKP Default_1/style.xml"] == doc.style_xml
    assert built_entries["model.dat"] == doc.model_dat


def test_build_blank_vff_thumbnails_are_ours_and_valid_png():
    doc = build_blank_vff()
    built_entries = {e.name: e for e in read_zip(doc.data, doc.zip_offset)}

    png = build_plain_png()
    assert doc.thumbnail_png == png

    for thumb_name in ("meta/model_thumbnail.png", "meta/preview_thumbnail.png"):
        built_thumb = built_entries[thumb_name].data
        assert built_thumb == png
        assert hashlib.sha256(built_thumb).hexdigest() not in OLD_TEMPLATE_DIGESTS
        assert len(built_thumb) == 70

        # Verify valid PNG framing + CRC + zlib IDAT decompression.
        assert built_thumb.startswith(b"\x89PNG\r\n\x1a\n")
        pos = 8
        chunks = []
        while pos < len(built_thumb):
            clen = struct.unpack_from(">I", built_thumb, pos)[0]
            ctype = built_thumb[pos + 4 : pos + 8]
            cbody = built_thumb[pos + 8 : pos + 8 + clen]
            ccrc = struct.unpack_from(">I", built_thumb, pos + 8 + clen)[0]
            assert (zlib.crc32(ctype + cbody) & 0xFFFFFFFF) == ccrc
            chunks.append((ctype, cbody))
            pos += 12 + clen
        assert [t for t, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
        w, h, depth, colortype, comp, filt, interlace = struct.unpack(">IIBBBBB", chunks[0][1])
        assert (w, h, depth, colortype, comp, filt, interlace) == (1, 1, 8, 6, 0, 0, 0)
        raw_scanline = zlib.decompress(chunks[1][1])
        assert raw_scanline == b"\x00\xff\xff\xff\x00"


def test_built_blank_vff_reads_back_in_vff_reader_and_provenance(tmp_path):
    doc = build_blank_vff()
    skp_path = tmp_path / "built_blank_vff.skp"
    skp_path.write_bytes(doc.data)

    model = SkpFile.open(str(skp_path)).parse()
    assert model.version == "{25.0.571}"
    assert model.units == "Inches"
    assert [lay.name for lay in model.layers] == ["Layer0"]
    assert model.layers[0].hidden is False
    assert (model.layers[0].color_r, model.layers[0].color_g, model.layers[0].color_b) == (120, 120, 120)
    assert len(model.materials) == 0
    assert len(model.definitions) == 0
    assert len(model.root.faces) == 0
    assert len(model.root.edges) == 0
    assert len(model.root.vertices) == 0
    assert len(model.root.instances) == 0
    assert len(model.pages) == 0
    assert model.unread_root_entities == 0
    assert model.face_front_color == (242, 242, 242)
    assert model.face_back_color == (148, 166, 184)
    assert model.color_by_tag is False
    assert len(model.styles) == 2
    assert {s.name for s in model.styles} == {"OpenSKP Default"}
    assert model.attribute_dictionaries == {}

    # Verify sequential structural IDs returned by BlankDocumentVff.
    assert doc.initial_next_id == 17
    assert doc.default_layer_id == 1
    assert doc.default_layer_material_id == 2
    assert doc.default_font_id == 3
    assert doc.default_style_id == 4
    assert [pid for _name, pid in doc.line_style_ids] == list(range(5, 17))

    # Provenance report has zero saved-path, client-app, or contributor traces.
    report = provenance_report(skp_path)
    assert report.file_guid == "47a410a7-cea2-539e-8be9-a61d34f0bda9"
    assert {item.kind for item in report.items} == {
        "format",
        "sketchup_version",
        "file_guid",
        "save_time",
    }
    assert report.derived.user_folders == ()
    assert report.derived.drive_letters == ()


def test_guard_detects_skp_and_vff_template_blobs(tmp_path):
    clean = tmp_path / "clean"
    (clean / "openskp").mkdir(parents=True)
    (clean / "openskp" / "ok.py").write_text("X = 1\n", encoding="utf-8")
    _assert_no_skp_or_vff_template_blobs(clean)

    # 1. Stray .skp file
    case_skp = tmp_path / "case_skp"
    (case_skp / "openskp").mkdir(parents=True)
    (case_skp / "openskp" / "stray.skp").write_bytes(b"dummy")
    with pytest.raises(AssertionError, match=r"Unexpected \.skp"):
        _assert_no_skp_or_vff_template_blobs(case_skp)

    # 2. Raw model.dat prefix bytes
    case_raw = tmp_path / "case_raw"
    (case_raw / "openskp").mkdir(parents=True)
    (case_raw / "openskp" / "blob.bin").write_bytes(_OLD_MODEL_DAT_PREFIX + b"\x00" * 32)
    with pytest.raises(AssertionError, match="embeds raw old blank_vff model.dat"):
        _assert_no_skp_or_vff_template_blobs(case_raw)

    # 3. Hex string of VFF .skp header
    case_hex = tmp_path / "case_hex"
    (case_hex / "openskp").mkdir(parents=True)
    (case_hex / "openskp" / "hexblob.py").write_text(
        f'DATA = "{_SKP_MAGIC.hex()}"\n', encoding="utf-8"
    )
    with pytest.raises(AssertionError, match=r"embeds hex VFF \.skp header"):
        _assert_no_skp_or_vff_template_blobs(case_hex)

    # 4. Base64 string of VFF .skp header
    case_b64 = tmp_path / "case_b64"
    (case_b64 / "openskp").mkdir(parents=True)
    b64_str = base64.b64encode(_SKP_MAGIC).decode("ascii")
    (case_b64 / "openskp" / "b64blob.py").write_text(
        f'DATA = "{b64_str}"\n', encoding="utf-8"
    )
    with pytest.raises(AssertionError, match=r"embeds base64 VFF \.skp header"):
        _assert_no_skp_or_vff_template_blobs(case_b64)

    # 5. 0x.. byte-literal array of old model.dat prefix
    case_arr = tmp_path / "case_arr"
    (case_arr / "openskp").mkdir(parents=True)
    arr_str = ", ".join(f"0x{b:02X}" for b in _OLD_MODEL_DAT_PREFIX)
    (case_arr / "openskp" / "arrblob.py").write_text(
        f"DATA = [{arr_str}]\n", encoding="utf-8"
    )
    with pytest.raises(AssertionError, match=r"embeds 0x\.\. byte array from old blank_vff model\.dat"):
        _assert_no_skp_or_vff_template_blobs(case_arr)

    # 6. Decimal byte-literal array of VFF .skp header
    case_dec = tmp_path / "case_dec"
    (case_dec / "openskp").mkdir(parents=True)
    dec_str = ", ".join(str(b) for b in _SKP_MAGIC)
    (case_dec / "openskp" / "decblob.py").write_text(
        f"DATA = [{dec_str}]\n", encoding="utf-8"
    )
    with pytest.raises(AssertionError, match=r"embeds decimal byte array from VFF \.skp header"):
        _assert_no_skp_or_vff_template_blobs(case_dec)

    # 7. Old template GUID string
    case_guid = tmp_path / "case_guid"
    (case_guid / "openskp").mkdir(parents=True)
    (case_guid / "openskp" / "guid.py").write_text(
        f'GUID = "{OLD_TEMPLATE_GUIDS[0]}"\n', encoding="utf-8"
    )
    with pytest.raises(AssertionError, match="still references old template GUID"):
        _assert_no_skp_or_vff_template_blobs(case_guid)


@pytest.mark.skipif(not os.path.exists(_SDK_DLL_PATH), reason="SketchUp SDK not present on this machine")
def test_built_blank_vff_opens_cleanly_in_sketchup_sdk(tmp_path):
    import ctypes

    class _Point3D(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("z", ctypes.c_double)]

    doc = build_blank_vff()
    skp_path = tmp_path / "sdk_blank_vff_check.skp"
    skp_path.write_bytes(doc.data)

    dll = ctypes.CDLL(_SDK_DLL_PATH)
    dll.SUInitialize()
    try:
        model = ctypes.c_void_p()
        status = ctypes.c_int(-1)
        assert (
            dll.SUModelCreateFromFileWithStatus(
                ctypes.byref(model), str(skp_path).encode("utf-8"), ctypes.byref(status)
            )
            == 0
        )
        try:
            assert status.value == 0
            assert dll.SUModelFixErrors(model) == 0

            is_geo = ctypes.c_bool(True)
            assert dll.SUModelIsGeoReferenced(model, ctypes.byref(is_geo)) == 0
            assert is_geo.value is False

            ndicts = ctypes.c_size_t(99)
            assert dll.SUModelGetNumAttributeDictionaries(model, ctypes.byref(ndicts)) == 0
            assert ndicts.value == 0

            nlayers = ctypes.c_size_t()
            nmats = ctypes.c_size_t()
            ndefs = ctypes.c_size_t()
            styles = ctypes.c_void_p()
            nstyles = ctypes.c_size_t()
            dll.SUModelGetNumLayers(model, ctypes.byref(nlayers))
            dll.SUModelGetNumMaterials(model, ctypes.byref(nmats))
            dll.SUModelGetNumComponentDefinitions(model, ctypes.byref(ndefs))
            dll.SUModelGetStyles(model, ctypes.byref(styles))
            dll.SUStylesGetNumStyles(styles, ctypes.byref(nstyles))
            assert nlayers.value == 1
            assert nmats.value == 0
            assert ndefs.value == 0
            assert nstyles.value == 1

            cam = ctypes.c_void_p()
            eye, tgt, up = _Point3D(), _Point3D(), _Point3D()
            fov = ctypes.c_double()
            dll.SUModelGetCamera(model, ctypes.byref(cam))
            dll.SUCameraGetOrientation(cam, ctypes.byref(eye), ctypes.byref(tgt), ctypes.byref(up))
            dll.SUCameraGetPerspectiveFrustumFOV(cam, ctypes.byref(fov))
            assert (eye.x, eye.y, eye.z) == pytest.approx((90.0, -120.0, 80.0))
            assert (tgt.x, tgt.y, tgt.z) == pytest.approx((0.0, 0.0, 0.0))
            assert (up.x, up.y, up.z) == pytest.approx((-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0))
            assert fov.value == pytest.approx(35.0)
        finally:
            dll.SUModelRelease(ctypes.byref(model))
    finally:
        dll.SUTerminate()
