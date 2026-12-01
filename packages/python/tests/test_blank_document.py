"""Tests and Phase 4a source-tree guard for the classic v17 blank document."""
from __future__ import annotations

import base64
import hashlib
import importlib
import os
import pathlib
import re

import pytest

from openskp import SkpFile, legacy
from openskp._blank_document import _VERSION_MAP_V17, build_blank_v17

create_mod = importlib.import_module("openskp.create")

TESTS_DIR = pathlib.Path(__file__).resolve().parent
SRC_OPENSKP = TESTS_DIR.parent / "src" / "openskp"
EXPECTED_BLANK_V17_SHA256 = "2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5"
OLD_TEMPLATE_SHA256 = "809a1ab73a20a192ab13aaff197afb1c67d0e9352f6a353a9cd8030919f8a6c3"
_SDK_DLL_PATH = os.environ.get(
    "OPENSKP_TEST_SKETCHUP_SDK_DLL",
    r"C:\Program Files\SketchUp\SketchUp 2025\SketchUp\SketchUpAPI.dll",
)


def test_classic_blank_document_guard_and_pinned_sha256():
    """Phase 4a guard: no .skp under package source, no template bytes (raw,
    hex, base64, or byte array) anywhere under package source, and the SHA-256
    of the OpenSKP classic v17 blank document pinned."""
    # 1. Pinned SHA-256 and byte length (identical across all six languages).
    doc = build_blank_v17()
    digest = hashlib.sha256(doc.data).hexdigest()
    assert create_mod._SCAFFOLD_SHA256 == EXPECTED_BLANK_V17_SHA256
    assert digest == EXPECTED_BLANK_V17_SHA256
    assert len(doc.data) == 6068

    # 2. No .skp files or _scaffold directory anywhere under src/openskp/.
    skp_files = sorted(p.relative_to(SRC_OPENSKP).as_posix() for p in SRC_OPENSKP.rglob("*.skp"))
    assert skp_files == [], f"Unexpected .skp file(s) under src/openskp/: {skp_files}"
    assert not (SRC_OPENSKP / "_scaffold").exists()
    assert not (TESTS_DIR / "fixtures" / "blank_v17.skp").exists()

    # 3. No classic .skp binary header or template bytes in raw, hex, base64,
    #    or byte-array form anywhere under src/openskp/.
    classic_magic = b"\xff\xfe\xff\x0e" + "SketchUp Model".encode("utf-16-le")
    magic_hex = classic_magic.hex()
    magic_b64 = base64.b64encode(classic_magic).decode("ascii").rstrip("=")
    old_guids = (
        "3093d39a-aa69-4e29-8d53-15cbfe3d94b0",
        "94fee66b-2dce-4b79-ada7-4be56f9266a2",
        "667aac7a-d15a-409d-9d21-24ffa8045e61",
        "6169a8d0-443c-472d-99a4-667d1adfa836",
        "44c8534e-0277-4692-bba9-5827bba7e261",
    )

    for path in sorted(SRC_OPENSKP.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        raw = path.read_bytes()
        rel = path.relative_to(SRC_OPENSKP).as_posix()
        assert hashlib.sha256(raw).hexdigest() != OLD_TEMPLATE_SHA256, rel
        assert classic_magic not in raw, f"{rel} embeds raw classic .skp header bytes"

        text = raw.decode("utf-8", errors="ignore")
        compact = re.sub(r"[\s\"']+", "", text)
        lower_compact = compact.lower()
        assert magic_hex not in lower_compact, f"{rel} embeds hex-encoded classic .skp bytes"
        assert magic_b64 not in compact, f"{rel} embeds base64-encoded classic .skp bytes"
        assert not re.search(r"[0-9a-fA-F]{128,}", text), f"{rel} contains a long hex byte blob"
        assert not re.search(r"[A-Za-z0-9+/]{128,}={0,2}", text), f"{rel} contains a long base64 blob"

        hex_bytes = bytes(int(m, 16) for m in re.findall(r"0x([0-9a-fA-F]{2})\b", text))
        assert classic_magic[:16] not in hex_bytes, f"{rel} embeds 0x.. byte array of .skp header"
        dec_runs = [
            bytes(int(tok) & 0xFF for tok in grp.split(",") if tok.strip().isdigit())
            for grp in re.findall(r"(?:\b\d{1,3}\s*,\s*){16,}\b\d{1,3}\b", text)
        ]
        assert all(classic_magic[:16] not in run for run in dec_runs), (
            f"{rel} embeds decimal byte array of .skp header"
        )

        for g in old_guids:
            assert g not in text.lower(), f"{rel} still references template GUID {g}"

    for classic_mod in ("_blank_document.py", "create.py", "edit.py"):
        mod_text = (SRC_OPENSKP / classic_mod).read_text(encoding="utf-8")
        assert "Boulder" not in mod_text, f"{classic_mod} still contains template city"


def test_built_blank_document_reads_back_in_classic_reader(tmp_path):
    doc = build_blank_v17()
    skp_path = tmp_path / "built_blank_v17.skp"
    skp_path.write_bytes(doc.data)

    # 1. Verify header and CVersionMap class-schema table with legacy._R.
    r = legacy._R(doc.data, 0)
    assert r.utf16() == "SketchUp Model"
    assert r.utf16() == "{17.0.1}"
    r.raw(16)  # model GUID
    assert r.utf16() == ""
    assert r.u32() == 946684800
    assert r.u16() == 0xFFFF
    assert r.u16() == 0
    vmap_name_len = r.u16()
    assert r.raw(vmap_name_len) == b"CVersionMap"
    parsed_vmap = []
    while True:
        cls_name = r.utf16()
        if cls_name == "End-Of-Version-Map":
            break
        parsed_vmap.append((cls_name, r.u32()))
    assert tuple(parsed_vmap) == _VERSION_MAP_V17
    assert len(parsed_vmap) == 58

    # 2. Verify full classic reader parse (Layer0, zero entities/materials/defs/scenes, OpenSKP colours).
    model = SkpFile.open(str(skp_path)).parse()
    assert model.version == "{17.0.1}"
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
    assert model.attribute_dictionaries == {}

    # 3. Verify CSkpStyleManager in the tail holds OpenSKP Default + working copy.
    style_mgr_pos = doc.tail_pos + doc.style_object_tail_rel - 7
    sr = legacy._R(doc.data, style_mgr_pos)
    assert sr.u16() == 0  # null CAttributeContainer
    assert sr.u8() == 0   # pid_mask = 0
    assert sr.u32() == 1  # 1 saved style
    kind, _ = legacy._read_tag(sr)
    assert kind == "decl"
    assert sr.u16() == 2  # CSkpStyle schema 2
    sname_len = sr.u16()
    assert sr.raw(sname_len) == b"CSkpStyle"
    saved_probe = legacy._R(doc.data, sr.pos)
    assert saved_probe.u16() == 0
    legacy._skip_pid(saved_probe)
    saved_probe.raw(16)
    assert saved_probe.utf16() == ""
    assert saved_probe.u32() == 3
    assert saved_probe.utf16() == "OpenSKP Default"
    assert saved_probe.utf16() == "Plain white background with neutral front and back face shading."
    legacy._skip_style(sr, schema=2, has_pid=True)
    sel_kind, sel_slot = legacy._read_tag(sr)
    assert (sel_kind, sel_slot) == ("obj", 15)
    work_kind, work_cslot = legacy._read_tag(sr)
    assert (work_kind, work_cslot) == ("class", 14)
    legacy._skip_style(sr, schema=2, has_pid=True)
    assert sr.u8() == 0   # active_style_changed == False


def test_every_data_file_under_src_openskp_is_packaged():
    # A data file the code reads at run time must be listed in package-data,
    # or an installed wheel fails where a source checkout works.
    import fnmatch

    pyproject = (SRC_OPENSKP.parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    section = pyproject.split("[tool.setuptools.package-data]", 1)[1]
    patterns = re.findall(r'"([^"]+)"', section.split("=", 1)[1].split("]", 1)[0])
    data_files = sorted(
        p.relative_to(SRC_OPENSKP).as_posix()
        for p in SRC_OPENSKP.rglob("*")
        if p.is_file() and p.suffix not in {".py", ".pyc"} and "__pycache__" not in p.parts
    )
    assert not any(f.endswith(".skp") for f in data_files), data_files
    missing = [f for f in data_files if not any(fnmatch.fnmatch(f, pat) for pat in patterns)]
    assert not missing, f"not in [tool.setuptools.package-data]: {missing}"


@pytest.mark.skipif(not os.path.exists(_SDK_DLL_PATH), reason="SketchUp SDK not present on this machine")
def test_built_blank_document_opens_cleanly_in_sketchup_sdk(tmp_path):
    import ctypes

    doc = build_blank_v17()
    skp_path = tmp_path / "sdk_blank_check.skp"
    skp_path.write_bytes(doc.data)

    dll = ctypes.CDLL(_SDK_DLL_PATH)
    dll.SUInitialize.argtypes = []
    dll.SUTerminate.argtypes = []
    dll.SUModelCreateFromFile.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p]
    dll.SUModelFixErrors.argtypes = [ctypes.c_void_p]
    dll.SUModelIsGeoReferenced.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_bool)]
    dll.SUModelGetNumLayers.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
    dll.SUModelGetNumMaterials.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
    dll.SUModelGetNumComponentDefinitions.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
    dll.SUModelGetStyles.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    dll.SUStylesGetNumStyles.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
    dll.SUModelRelease.argtypes = [ctypes.POINTER(ctypes.c_void_p)]

    dll.SUInitialize()
    try:
        model = ctypes.c_void_p()
        assert dll.SUModelCreateFromFile(ctypes.byref(model), str(skp_path).encode("utf-8")) == 0
        assert dll.SUModelFixErrors(model) == 0
        is_geo = ctypes.c_bool(True)
        assert dll.SUModelIsGeoReferenced(model, ctypes.byref(is_geo)) == 0
        assert is_geo.value is False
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
        dll.SUModelRelease(ctypes.byref(model))
    finally:
        dll.SUTerminate()
