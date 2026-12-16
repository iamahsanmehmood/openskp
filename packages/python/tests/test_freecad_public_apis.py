"""Tests for the public Python APIs required by downstream B-rep / FreeCAD importers (#896).

Verifies all five items of #896:
1. Public UV basis and UV evaluation (`openskp.face_uv_basis`, `openskp.compute_face_uv`,
   and `openskp.transforms` re-exports) plus backwards-compatible private aliases.
2. Face 3D UV projection vectors (`Face.uv_projection` / `Face.uv_projection_back`) and
   projected flags on both 2021+ VFF and classic pre-2021 files, cross-checked against
   the exact extraction logic used by `freecad-openskp`.
3. Integer tag/layer lookup (`Layer.id` and `SkpModel.layers_by_id`), cross-checked
   against `SkpFile._parsed["layer_id_to_name"]`.
4. Linear-dimension axis constraint (`Dimension.axis`) and unresolved-endpoint counts
   (`Definition.unresolved_dimension_count`, `SkpModel.unresolved_dimension_count`),
   cross-checked against `freecad-openskp`'s `5BCC` raw scanner on real VFF fixtures
   and synthetic unresolved records.
5. 13-element `Instance.matrix` -> 16-element column-major 4x4 conversion
   (`openskp.instance_matrix_to_4x4`, `openskp.transforms.instance_matrix_to_4x4`,
   and `Instance.matrix4x4`), cross-checked against `_core.transform_point` and
   `_core.multiply_matrices`.
"""

from __future__ import annotations

import io
import math
import pathlib
import struct
import zipfile

import pytest

import openskp
from openskp import (
    SkpFile,
    _core,
    _face_groups,
    compute_face_uv,
    create_vff,
    face_uv_basis,
    instance_matrix_to_4x4,
    legacy,
    transforms,
)
from openskp._packed_geometry import PackedFaces
from openskp.model import Instance

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
SAMPLES = REPO_ROOT / "examples" / "web-viewer" / "samples"


# ── Helpers replicating freecad-openskp's reference extractors ────────────


def _tlv_pack(tag_hex: str, payload: bytes) -> bytes:
    return bytes.fromhex(tag_hex) + struct.pack("<I", len(payload)) + payload


def _freecad_vff_extract_projections(filepath: pathlib.Path) -> dict[int, tuple]:
    """Exact VFF logic from freecad-openskp/textures.py:782-834."""
    with zipfile.ZipFile(filepath, "r") as zf:
        md = zf.read("model.dat")
    if b"\x10\x27" not in md:
        return {}

    def _find_tlv(seq, tag_hex):
        for t, body in seq:
            if t == tag_hex:
                return body
        return None

    out = {}
    pos = 0
    n = len(md)
    while True:
        j = md.find(b"\xdc\x05", pos)
        if j < 0:
            break
        pos = j + 1
        if j + 12 > n:
            continue
        ln = struct.unpack_from("<I", md, j + 2)[0]
        if ln < 20 or j + 6 + ln > n:
            continue
        dc_body = md[j + 6 : j + 6 + ln]
        if dc_body[0:2] != b"\xde\x05" or b"\x10\x27" not in dc_body:
            continue
        de_len = struct.unpack_from("<I", dc_body, 2)[0]
        if 6 + de_len > len(dc_body):
            continue
        f_id = _core.parse_var_int(dc_body, 6, de_len)
        dd05 = _find_tlv(_core._tlv_flat(dc_body), "DD05")
        b136 = _find_tlv(_core._tlv_flat(dd05), "B136") if dd05 else None
        b236 = _find_tlv(_core._tlv_flat(b136), "B236") if b136 else None
        t1027 = _find_tlv(_core._tlv_flat(b236), "1027") if b236 else None
        if t1027 is None:
            continue
        sides = _core._tlv_flat(t1027)
        p_vecs = []
        for side_tag in ("1127", "1227"):
            sbody = _find_tlv(sides, side_tag)
            t1327 = _find_tlv(_core._tlv_flat(sbody), "1327") if sbody else None
            pvec = None
            if t1327 is not None:
                sub = _core._tlv_flat(t1327)
                t1427 = _find_tlv(sub, "1427")
                t1627 = _find_tlv(sub, "1627")
                flags = struct.unpack_from("<I", t1427, 0)[0] if t1427 and len(t1427) >= 4 else 0
                if (flags & 2) and t1627 and len(t1627) == 24:
                    cand = struct.unpack("<3d", t1627)
                    if cand[0] * cand[0] + cand[1] * cand[1] + cand[2] * cand[2] > 1e-18:
                        pvec = cand
            p_vecs.append(pvec)
        if p_vecs[0] is not None or p_vecs[1] is not None:
            out[f_id] = (p_vecs[0], p_vecs[1])
    return out


def _freecad_classic_extract_projections(filepath: pathlib.Path) -> dict[int, tuple]:
    """Exact classic logic from freecad-openskp/textures.py:845-880."""
    orig_ftc = legacy._READERS["CFaceTextureCoords"]

    def _ftc_with_proj(ar, r):
        pos0 = r.pos
        legacy._preamble(ar, r)
        r.u32()
        ks = r.f64s(24)
        r.pos = pos0
        res = orig_ftc(ar, r)
        res["_front_proj_vec"] = tuple(ks[9:12]) if res.get("front_projected") else None
        res["_back_proj_vec"] = tuple(ks[21:24]) if res.get("back_projected") else None
        return res

    raw_bytes = filepath.read_bytes()
    legacy._READERS["CFaceTextureCoords"] = _ftc_with_proj
    try:
        ar, _root, _layers, _materials = legacy._walk(raw_bytes)
    finally:
        legacy._READERS["CFaceTextureCoords"] = orig_ftc

    face_projs = {}
    for s, ent in ar.slots.items():
        if ent[0] == "obj" and ent[1] == "CFace" and isinstance(ent[2], dict):
            attrs = ent[2].get("attrs")
            if isinstance(attrs, dict):
                for _cn, cv in attrs.get("children", ()):
                    if isinstance(cv, dict) and cv.get("k") == "ftc":
                        fp = cv.get("_front_proj_vec")
                        bp = cv.get("_back_proj_vec")
                        if fp is not None or bp is not None:
                            face_projs[s] = (fp, bp)
                        # SketchUp and OpenSKP use the first CFaceTextureCoords
                        # record when a classic face carries more than one.
                        break
    return face_projs


def _freecad_vff_raw_5bcc_by_owner(filepath: pathlib.Path, skp_parsed: dict) -> dict:
    """Exact VFF 5BCC scan from freecad-openskp/importer.py:2310-2359."""
    with zipfile.ZipFile(filepath, "r") as zf:
        md = zf.read("model.dat")
    defs_dict = skp_parsed.get("defs_dict") or {}
    spans = _core._scan_definition_spans(md, defs_dict)
    view = memoryview(md)
    by_owner: dict = {}
    pos = 0
    n = len(md)
    while True:
        j = md.find(b"\xcc\x5b", pos)
        if j < 0:
            break
        pos = j + 1
        if j + 6 > n:
            continue
        ln = struct.unpack_from("<I", md, j + 2)[0]
        if ln < 40 or j + 6 + ln > n:
            continue
        body = _core._tlv_items(view[j + 6 : j + 6 + ln])
        if not body:
            continue
        tags = [t for t, _ in body]
        if 0x5BCD not in tags or 0x5BCE not in tags:
            continue
        owner = _core._owning_definition(spans, j)
        owner_key = "ROOT" if owner is None else owner
        xaxis = _core._tlv_find(body, 0x5BCF)
        normal = _core._tlv_find(body, 0x5BD0)
        axis_bytes = _core._tlv_find(body, 0x5BD1)
        off_bytes = _core._tlv_find(body, 0x5BD2)
        px_val = struct.unpack("<3d", xaxis) if xaxis and len(xaxis) == 24 else None
        nm_val = struct.unpack("<3d", normal) if normal and len(normal) == 24 else None
        off_val = struct.unpack("<d", off_bytes)[0] if off_bytes and len(off_bytes) == 8 else 0.0
        axis_val = struct.unpack("<I", axis_bytes)[0] if axis_bytes and len(axis_bytes) == 4 else 0
        by_owner.setdefault(owner_key, []).append((axis_val, (px_val, nm_val, off_val)))
    view.release()
    return by_owner


def _patch_vff_model_dat(src_bytes: bytes, patch_fn) -> bytes:
    """Replace ``model.dat`` inside a VFF ZIP archive with ``patch_fn(model_dat)``."""
    zip_start = src_bytes.index(b"PK\x03\x04")
    prefix = src_bytes[:zip_start]
    in_buf = io.BytesIO(src_bytes[zip_start:])
    out_buf = io.BytesIO()
    with zipfile.ZipFile(in_buf, "r") as zin, zipfile.ZipFile(out_buf, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "model.dat":
                data = patch_fn(data)
            zout.writestr(info, data)
    return prefix + out_buf.getvalue()


def _make_vff_5bcc_record(
    pt_a: tuple[float, float, float] | None,
    pt_b: tuple[float, float, float] | None,
    *,
    axis: int,
    plane_normal=(0.0, 0.0, 1.0),
    plane_x=(1.0, 0.0, 0.0),
    offset: float = 5.0,
    text: str = "",
) -> bytes:
    """Build a minimal valid VFF 5BCC linear-dimension TLV record.

    Passing ``None`` for an endpoint writes an unresolved vertex reference
    (missing vertex id ``999_999_999``); passing a 3-tuple writes a resolved
    free-point connection (``typ == 1``).
    """

    def _tlv_u16(tag_u16: int, payload: bytes) -> bytes:
        return struct.pack("<HI", tag_u16, len(payload)) + payload

    def _conn_block(pt: tuple[float, float, float] | None) -> bytes:
        if pt is not None:
            blk = _tlv_u16(0x5209, struct.pack("<I", 1)) + _tlv_u16(
                0x520A, struct.pack("<3d", *pt)
            )
        else:
            ref = _tlv_u16(0x53FC, _tlv_u16(0x53FD, struct.pack("<I", 999_999_999)))
            blk = _tlv_u16(0x5209, struct.pack("<I", 2)) + _tlv_u16(0x520B, ref)
        return _tlv_u16(0x5208, blk)

    base_inner = _tlv_u16(0x59D9, text.encode("utf-8"))
    inner = (
        _tlv_u16(0x59D8, base_inner)
        + _tlv_u16(0x5BCD, _conn_block(pt_a))
        + _tlv_u16(0x5BCE, _conn_block(pt_b))
        + _tlv_u16(0x5BCF, struct.pack("<3d", *plane_normal))
        + _tlv_u16(0x5BD0, struct.pack("<3d", *plane_x))
        + _tlv_u16(0x5BD1, struct.pack("<I", axis))
        + _tlv_u16(0x5BD2, struct.pack("<d", offset))
    )
    return _tlv_u16(0x5BCC, inner)


# ── Point 1: Public UV basis & UV evaluation ──────────────────────────────


def test_public_uv_basis_and_compute_face_uv_and_private_compat() -> None:
    # Public exports from top-level and transforms match _face_groups identically
    assert face_uv_basis is transforms.face_uv_basis
    assert face_uv_basis is _face_groups.face_uv_basis
    assert compute_face_uv is transforms.compute_face_uv
    assert compute_face_uv is _face_groups.compute_face_uv
    assert transforms.UV_VERTICAL_TOLERANCE == _face_groups.VERTICAL_TOLERANCE
    assert "face_uv_basis" in openskp.__all__
    assert "compute_face_uv" in openskp.__all__

    # Upward and downward horizontal faces (including tiny float noise within tolerance)
    assert face_uv_basis((0.0, 0.0, 1.0)) == ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert face_uv_basis((1e-5, 0.0, 1.0)) == ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert face_uv_basis((0.0, 0.0, -1.0)) == ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0))

    # Vertical walls: xr = normalize(Z x n), yr = n x xr
    xr, yr = face_uv_basis((1.0, 0.0, 0.0))
    assert xr == pytest.approx((0.0, 1.0, 0.0))
    assert yr == pytest.approx((0.0, 0.0, 1.0))

    # Default UV evaluation (uv_transform=None)
    u, v = compute_face_uv((12.0, 24.0, 36.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), None, 12.0, 24.0)
    assert (u, v) == pytest.approx((1.0, 1.0))

    # Positioned affine transform: 2x scale + translation (2, 4) in texture->plane matrix
    # inv maps (px, py, 1) -> ((px - 2)/2, (py - 4)/2, 1)
    xf_affine = (
        2.0, 0.0, 0.0,
        0.0, 2.0, 0.0,
        2.0, 4.0, 1.0,
    )
    u_a, v_a = compute_face_uv(
        (10.0, 12.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), xf_affine, 4.0, 4.0
    )
    assert (u_a, v_a) == pytest.approx((1.0, 1.0))


# ── Point 2: Face 3D UV projection vectors (classic + VFF) ────────────────


@pytest.mark.parametrize(
    "fixture_name",
    ["legacy_attribute_dictionaries_2017.skp", "legacy_attribute_dictionaries_2018.skp"],
)
def test_classic_face_uv_projection_matches_freecad_extractor(fixture_name: str) -> None:
    path = FIXTURES / fixture_name
    expected = _freecad_classic_extract_projections(path)
    assert len(expected) == 53

    model = SkpFile.open(path).parse()
    actual = {}
    for defn in [model.root, *model.definitions.values()]:
        for f in defn.faces.values():
            if f.uv_projection is not None or f.uv_projection_back is not None:
                actual[f.id] = (f.uv_projection, f.uv_projection_back)
                if f.uv_projection is not None:
                    assert f.uv_projected is True
                if f.uv_projection_back is not None:
                    assert f.uv_projected_back is True

    assert set(actual.keys()) == set(expected.keys())
    for fid, (exp_f, exp_b) in expected.items():
        act_f, act_b = actual[fid]
        assert act_f == exp_f
        assert act_b == exp_b


def test_vff_face_uv_projection_and_packed_faces_match_freecad_extractor(
    tmp_path: pathlib.Path,
) -> None:
    # Build a VFF file with 3 faces, then inject 1027 -> 1127/1227 -> 1327 -> (1427, 1527, 1627)
    # onto the three faces' DC05 records covering:
    # - face 1: front projected (flags=2, 1627=(0,0,1)) + back projected (flags=3, 1627=(0.6,0.8,0))
    # - face 2: non-projected (flags=1) with 1627 present -> must NOT set uv_projected/uv_projection
    # - face 3: projected (flags=2) with zero-length 1627 -> uv_projected=True, uv_projection=None
    b = create_vff()
    b.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    b.add_face([(20.0, 0.0, 0.0), (30.0, 0.0, 0.0), (30.0, 10.0, 0.0), (20.0, 10.0, 0.0)])
    b.add_face([(40.0, 0.0, 0.0), (50.0, 0.0, 0.0), (50.0, 10.0, 0.0), (40.0, 10.0, 0.0)])
    raw_vff = b.to_bytes()

    ident9 = struct.pack("<9d", 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)

    def _side_block(side_tag: str, flags: int, pvec: tuple[float, float, float]) -> bytes:
        t1327 = _tlv_pack(
            "1327",
            _tlv_pack("1427", struct.pack("<I", flags))
            + _tlv_pack("1527", ident9)
            + _tlv_pack("1627", struct.pack("<3d", *pvec)),
        )
        return _tlv_pack(side_tag, t1327)

    dd05_payloads = [
        _tlv_pack(
            "DD05",
            _tlv_pack(
                "B136",
                _tlv_pack(
                    "B236",
                    _tlv_pack(
                        "1027",
                        _side_block("1127", 2, (0.0, 0.0, 1.0))
                        + _side_block("1227", 3, (0.6, 0.8, 0.0)),
                    ),
                ),
            ),
        ),
        _tlv_pack(
            "DD05",
            _tlv_pack(
                "B136",
                _tlv_pack(
                    "B236",
                    _tlv_pack("1027", _side_block("1127", 1, (1.0, 0.0, 0.0))),
                ),
            ),
        ),
        _tlv_pack(
            "DD05",
            _tlv_pack(
                "B136",
                _tlv_pack(
                    "B236",
                    _tlv_pack("1027", _side_block("1127", 2, (0.0, 0.0, 0.0))),
                ),
            ),
        ),
    ]

    def _inject_dd05_into_faces(md: bytes) -> bytes:
        # Walk top-level AC0D face records inside model.dat and append DD05 into each face's D007/DC05.
        out = bytearray()
        pos = 0
        n = len(md)
        face_idx = 0

        def _rewrite_container(buf: bytes) -> bytes:
            nonlocal face_idx
            res = bytearray()
            p = 0
            m = len(buf)
            while p + 6 <= m:
                tag_b = buf[p : p + 2]
                tag = tag_b.hex().upper()
                sz = struct.unpack_from("<I", buf, p + 2)[0]
                if p + 6 + sz > m:
                    res.extend(buf[p:])
                    break
                payload = buf[p + 6 : p + 6 + sz]
                if tag == "AC0D" and face_idx < len(dd05_payloads):
                    extra = dd05_payloads[face_idx]
                    face_idx += 1
                    # Rewrite D007 -> DC05 inside this AC0D payload
                    new_ac = bytearray()
                    q = 0
                    while q + 6 <= len(payload):
                        ctag = payload[q : q + 2].hex().upper()
                        csz = struct.unpack_from("<I", payload, q + 2)[0]
                        cpay = payload[q + 6 : q + 6 + csz]
                        if ctag == "D007":
                            new_d0 = bytearray()
                            r = 0
                            while r + 6 <= len(cpay):
                                stag = cpay[r : r + 2].hex().upper()
                                ssz = struct.unpack_from("<I", cpay, r + 2)[0]
                                spay = cpay[r + 6 : r + 6 + ssz]
                                if stag == "DC05":
                                    spay = spay + extra
                                new_d0.extend(_tlv_pack(stag, spay))
                                r += 6 + ssz
                            cpay = bytes(new_d0)
                        new_ac.extend(_tlv_pack(ctag, cpay))
                        q += 6 + csz
                    payload = bytes(new_ac)
                elif tag in ("F401", "F601", "8813", "8B13", "F901", "7017", "7117"):
                    payload = _rewrite_container(payload)
                res.extend(_tlv_pack(tag, payload))
                p += 6 + sz
            return bytes(res)

        out.extend(_rewrite_container(md[pos:n]))
        assert face_idx == 3
        return bytes(out)

    patched_bytes = _patch_vff_model_dat(raw_vff, _inject_dd05_into_faces)
    skp_path = tmp_path / "vff_projected.skp"
    skp_path.write_bytes(patched_bytes)

    expected = _freecad_vff_extract_projections(skp_path)
    assert len(expected) == 1

    model = SkpFile.open(skp_path).parse()
    faces = sorted(model.root.faces.values(), key=lambda f: f.id)
    assert len(faces) == 3

    # Face 1: projected front + back with exact 3D projection vectors
    assert faces[0].uv_projected is True
    assert faces[0].uv_projected_back is True
    assert faces[0].uv_projection == (0.0, 0.0, 1.0)
    assert faces[0].uv_projection_back == (0.6, 0.8, 0.0)
    assert expected[faces[0].id] == ((0.0, 0.0, 1.0), (0.6, 0.8, 0.0))

    # Face 2: flags=1 (not projected) -> uv_projected False and uv_projection None
    assert faces[1].uv_projected is False
    assert faces[1].uv_projection is None
    assert faces[1].id not in expected

    # Face 3: flags=2 with zero vector -> uv_projected True, uv_projection None
    assert faces[2].uv_projected is True
    assert faces[2].uv_projection is None
    assert faces[2].id not in expected

    # PackedFaces must preserve projected/projection fields via fallback without dropping them
    raw_table = {
        i: {
            "loops": [[(1, 1), (2, 1), (3, 1)]],
            "normal": (0.0, 0.0, 1.0),
            "material_id": None,
            "back_material_id": None,
            "uv_transform": None,
            "uv_transform_back": None,
            "hidden": False,
            "layer": None,
        }
        for i in range(1, 1026)
    }
    raw_table[42]["uv_projected"] = True
    raw_table[42]["uv_projection"] = (0.0, 0.0, 1.0)
    packed = PackedFaces(raw_table)
    mat_dict = packed.materialize()
    assert mat_dict[42]["uv_projected"] is True
    assert mat_dict[42]["uv_projection"] == (0.0, 0.0, 1.0)
    assert mat_dict[1]["hidden"] is False


# ── Point 3: Layer/tag lookup by integer ID ───────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        FIXTURES / "annotation_layers_vff.skp",
        FIXTURES / "Untitled.skp",
        FIXTURES / "legacy_attribute_dictionaries_2017.skp",
        SAMPLES / "chair_and_table.skp",
    ],
)
def test_layers_by_id_and_layer_id_match_parsed_table(path: pathlib.Path) -> None:
    skp = SkpFile.open(path)
    model = skp.parse()
    raw_map = skp._parsed["layer_id_to_name"]

    assert len(raw_map) > 0
    assert set(model.layers_by_id.keys()) == set(raw_map.keys())
    for lid, expected_name in raw_map.items():
        layer = model.layers_by_id[lid]
        assert layer.name == expected_name
        assert layer.id is not None
        assert model.layers_by_id[layer.id].name == expected_name

    # Every Face.layer integer id on the model resolves cleanly via layers_by_id
    for defn in [model.root, *model.definitions.values()]:
        for f in defn.faces.values():
            if f.layer:
                assert f.layer in model.layers_by_id
                assert model.layers_by_id[f.layer].name == f.layer_name


# ── Point 4: Linear-dimension axis constraint & unresolved counts ─────────


@pytest.mark.parametrize(
    "fixture_name",
    ["annotation_colors_2027.skp", "annotation_layers_vff.skp", "Untitled.skp"],
)
def test_vff_dimension_axis_and_unresolved_match_freecad_scanner(fixture_name: str) -> None:
    path = FIXTURES / fixture_name
    skp = SkpFile.open(path)
    model = skp.parse()
    raw_by_owner = _freecad_vff_raw_5bcc_by_owner(path, skp._parsed)

    all_defs = {"ROOT": model.root, **model.definitions}
    for owner_key, defn in all_defs.items():
        raw_list = raw_by_owner.get(owner_key, [])
        assert len(defn.dimensions) + defn.unresolved_dimension_count == len(raw_list)
        if defn.unresolved_dimension_count == 0:
            expected_axes = [axis_val for axis_val, _ in raw_list]
            actual_axes = [d.axis for d in defn.dimensions]
            assert actual_axes == expected_axes

    assert model.unresolved_dimension_count == sum(
        d.unresolved_dimension_count for d in all_defs.values()
    )


def test_vff_dimension_axis_2_and_unresolved_endpoint_counts(tmp_path: pathlib.Path) -> None:
    # Build a VFF file with root geometry and a component definition, then append:
    # - In component def: 1 resolved axis=2 dimension + 1 unresolved dimension (bad vertex id)
    # - At ROOT: 1 unresolved dimension (bad vertex id)
    b = create_vff()
    with b.add_component_definition("Bracket") as c:
        c.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    b.add_instance(c)
    b.add_face([(0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (5.0, 5.0, 0.0), (0.0, 5.0, 0.0)])
    base_bytes = b.to_bytes()
    base_path = tmp_path / "base.skp"
    base_path.write_bytes(base_bytes)

    base_model = SkpFile.open(base_path).parse()
    assert len(base_model.definitions) == 1

    dim_resolved_axis2 = _make_vff_5bcc_record(
        (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), axis=2, text="Axis2"
    )
    dim_unresolved_comp = _make_vff_5bcc_record(
        (0.0, 0.0, 0.0), None, axis=1, text="MissingInComp"
    )
    dim_unresolved_root = _make_vff_5bcc_record(
        None, None, axis=0, text="MissingInRoot"
    )

    def _inject_dims(md: bytes) -> bytes:
        # Recurse through F401 -> F901 -> 7017 -> 7117 (component def) and F601 -> 8813 (root)
        injected_comp = False
        injected_root = False

        def _rewrite(buf: bytes, in_f601: bool = False) -> bytes:
            nonlocal injected_comp, injected_root
            out = bytearray()
            p = 0
            n = len(buf)
            while p + 6 <= n:
                tag = buf[p : p + 2].hex().upper()
                sz = struct.unpack_from("<I", buf, p + 2)[0]
                if p + 6 + sz > n:
                    out.extend(buf[p:])
                    break
                pay = buf[p + 6 : p + 6 + sz]
                if tag == "7C15" and not injected_comp:
                    pay = pay + dim_resolved_axis2 + dim_unresolved_comp
                    injected_comp = True
                elif tag == "8813" and in_f601 and not injected_root:
                    pay = pay + dim_unresolved_root
                    injected_root = True
                elif tag in ("F401", "F901", "7017", "7117"):
                    pay = _rewrite(pay, in_f601=False)
                elif tag == "F601":
                    pay = _rewrite(pay, in_f601=True)
                out.extend(_tlv_pack(tag, pay))
                p += 6 + sz
            return bytes(out)

        res = _rewrite(md)
        assert injected_comp and injected_root
        return res

    patched_path = tmp_path / "dims_unresolved.skp"
    patched_path.write_bytes(_patch_vff_model_dat(base_bytes, _inject_dims))

    skp = SkpFile.open(patched_path)
    model = skp.parse()
    raw_by_owner = _freecad_vff_raw_5bcc_by_owner(patched_path, skp._parsed)

    assert model.root.unresolved_dimension_count == 1
    assert len(model.root.dimensions) == 0

    comp = next(iter(model.definitions.values()))
    assert len(comp.dimensions) == 1
    assert comp.dimensions[0].axis == 2
    assert comp.dimensions[0].text == "Axis2"
    assert comp.unresolved_dimension_count == 1

    assert model.unresolved_dimension_count == 2

    # Verify exact parity with freecad-openskp's raw 5BCC scan per owner
    assert len(raw_by_owner["ROOT"]) == len(model.root.dimensions) + model.root.unresolved_dimension_count
    comp_key = next(iter(model.definitions.keys()))
    assert len(raw_by_owner[comp_key]) == len(comp.dimensions) + comp.unresolved_dimension_count


def test_classic_dimension_axis_matches_vff_and_covers_all_codes() -> None:
    m_classic = SkpFile.open(FIXTURES / "annotation_colors_2018.skp").parse()
    m_vff = SkpFile.open(FIXTURES / "annotation_colors_2027.skp").parse()
    assert [d.axis for d in m_classic.root.dimensions] == [1, 1]
    assert [d.axis for d in m_vff.root.dimensions] == [1, 1]
    assert m_classic.unresolved_dimension_count == 0

    m_capilla = SkpFile.open(FIXTURES / "capilla_quiroz_v17.skp").parse()
    axes = {d.axis for d in m_capilla.root.dimensions}
    assert axes == {0, 1, 2}
    assert m_capilla.unresolved_dimension_count == 0


# ── Point 5: 13-element Instance.matrix -> 16-element column-major 4x4 ────


def test_instance_matrix_to_4x4_and_property() -> None:
    assert instance_matrix_to_4x4 is transforms.instance_matrix_to_4x4
    assert "instance_matrix_to_4x4" in openskp.__all__

    # Empty -> identity
    assert instance_matrix_to_4x4([]) == transforms.IDENTITY_MATRIX
    assert transforms.is_identity(instance_matrix_to_4x4([]))

    # 13-element with rotation, non-uniform scale, mirror, translation, AND trailing scale s != 1
    ang = math.radians(37.0)
    ca, sa = math.cos(ang), math.sin(ang)
    m13_a = [
        2.0 * ca, -3.0 * sa, 0.25,
        2.0 * sa, 3.0 * ca, -0.5,
        0.0, 0.0, -1.5,
        10.0, -20.0, 30.0,
        0.25,  # trailing homogeneous 1/w scale
    ]
    m13_b = [
        0.0, -1.0, 0.0,
        1.0, 0.0, 0.0,
        0.0, 0.0, 2.0,
        5.0, 7.0, -3.0,
        2.0,
    ]
    m16_a = instance_matrix_to_4x4(m13_a)
    m16_b = instance_matrix_to_4x4(m13_b)
    assert len(m16_a) == 16

    # Point transform matches _core.transform_point exactly
    for pt in [(0.0, 0.0, 0.0), (1.0, 2.0, 3.0), (-7.5, 4.25, 19.0)]:
        p_pub = transforms.transform_point(m16_a, *pt)
        p_core = _core.transform_point(pt, m13_a)
        assert p_pub == pytest.approx(p_core, abs=1e-12)

    # Matrix multiplication matches _core.multiply_matrices exactly
    m16_ab = transforms.multiply_matrices(m16_a, m16_b)
    m13_ab = _core.multiply_matrices(m13_a, m13_b)
    assert m16_ab == pytest.approx(instance_matrix_to_4x4(m13_ab), abs=1e-12)
    assert transforms.decompose_translation(m16_a) == pytest.approx((2.5, -5.0, 7.5))

    # 12-element legacy matrix (implicit s=1.0)
    m12 = m13_a[:12]
    assert transforms.transform_point(instance_matrix_to_4x4(m12), 1.0, 2.0, 3.0) == pytest.approx(
        _core.transform_point((1.0, 2.0, 3.0), m12 + [1.0]), abs=1e-12
    )

    # 16-element passthrough returns a float list copy
    m16_copy = instance_matrix_to_4x4(m16_a)
    assert m16_copy == m16_a
    assert m16_copy is not m16_a

    # Instance.matrix4x4 property works on both synthetic and real parsed instances
    inst = Instance(name="Test", matrix=m13_a)
    assert inst.matrix4x4 == m16_a

    sample_model = SkpFile.open(SAMPLES / "chair_and_table.skp").parse()
    checked = 0
    for defn in [sample_model.root, *sample_model.definitions.values()]:
        for parsed_inst in defn.instances:
            p1 = transforms.transform_point(parsed_inst.matrix4x4, 3.0, -4.0, 5.0)
            p2 = _core.transform_point((3.0, -4.0, 5.0), parsed_inst.matrix)
            assert p1 == pytest.approx(p2, abs=1e-12)
            checked += 1
    assert checked > 0

    # Invalid lengths raise ValueError
    with pytest.raises(ValueError, match="expected instance matrix"):
        instance_matrix_to_4x4([1.0] * 9)
    with pytest.raises(ValueError, match="expected instance matrix"):
        instance_matrix_to_4x4([1.0] * 14)


# ── Backwards compatibility for freecad-openskp 0.7.0 private names ───────


def test_private_symbols_remain_available_for_addon_0_7_0() -> None:
    assert callable(_face_groups.face_uv_basis)
    assert callable(_face_groups.compute_face_uv)
    assert callable(_core.parse_var_int)
    assert callable(_core._tlv_flat)
    assert callable(_core._scan_definition_spans)
    assert callable(_core._tlv_items)
    assert callable(_core._owning_definition)
    assert callable(_core._tlv_find)
    assert callable(_core._extract_uv_transforms)
    assert "CFaceTextureCoords" in legacy._READERS
    assert callable(legacy._preamble)
    assert callable(legacy._walk)
