"""Tests for single-surface GLB export (``single_surface=True`` and ``--single-surface``)."""

from __future__ import annotations

import json
import pathlib
import struct
import zlib
from collections import Counter
from typing import Any, Dict, List, Tuple

import pytest

import openskp
from openskp import SkpFile
from openskp.export import glb, instanced_glb

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAIR_AND_TABLE = REPO_ROOT / "examples" / "web-viewer" / "samples" / "chair_and_table.skp"
SU_FILE = FIXTURES / "SU_File.skp"
UNTITLED = FIXTURES / "Untitled.skp"
GONDOLA = FIXTURES / "gondola_v20.skp"

INCH_M = 0.0254

_IDENTITY_4X4: Tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

_COMPONENT_FMT = {
    5121: ("B", 1),  # UNSIGNED_BYTE
    5123: ("H", 2),  # UNSIGNED_SHORT
    5125: ("I", 4),  # UNSIGNED_INT
    5126: ("f", 4),  # FLOAT
}

_TYPE_COUNT = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
}


def _make_png(path: pathlib.Path, rgb: Tuple[int, int, int]) -> None:
    """Write a minimal 2x2 solid RGB PNG without requiring Pillow."""
    r, g, b = rgb
    raw = b"".join(b"\x00" + bytes([r, g, b, r, g, b]) for _ in range(2))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _read_glb(path: pathlib.Path) -> Tuple[Dict[str, Any], bytes]:
    """Parse a GLB file's JSON tree and BIN chunk directly."""
    data = path.read_bytes()
    assert data[:4] == b"glTF"
    (json_len,) = struct.unpack_from("<I", data, 12)
    assert data[16:20] == b"JSON"
    tree = json.loads(data[20 : 20 + json_len])
    bin_off = 20 + json_len
    if bin_off + 8 <= len(data):
        (bin_len,) = struct.unpack_from("<I", data, bin_off)
        assert data[bin_off + 4 : bin_off + 8] == b"BIN\x00"
        bin_data = data[bin_off + 8 : bin_off + 8 + bin_len]
    else:
        bin_data = b""
    return tree, bin_data


def _read_accessor(tree: Dict[str, Any], bin_data: bytes, idx: int) -> List[Any]:
    acc = tree["accessors"][idx]
    bv = tree["bufferViews"][acc["bufferView"]]
    fmt_char, comp_size = _COMPONENT_FMT[acc["componentType"]]
    n_comp = _TYPE_COUNT[acc["type"]]
    count = acc["count"]
    base_offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or (comp_size * n_comp)
    unpack_fmt = f"<{n_comp}{fmt_char}"
    out: List[Any] = []
    for i in range(count):
        vals = struct.unpack_from(unpack_fmt, bin_data, base_offset + i * stride)
        out.append(vals[0] if n_comp == 1 else vals)
    return out


def _mul4_col(a: Tuple[float, ...], b: Tuple[float, ...]) -> Tuple[float, ...]:
    """Multiply two 16-element column-major 4x4 glTF matrices (out = a * b)."""
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + row] * b[col * 4 + k]
            out[col * 4 + row] = s
    return tuple(out)


def _node_local_matrix(node: Dict[str, Any]) -> Tuple[float, ...]:
    if "matrix" in node:
        return tuple(float(v) for v in node["matrix"])
    tx, ty, tz = node.get("translation", (0.0, 0.0, 0.0))
    sx, sy, sz = node.get("scale", (1.0, 1.0, 1.0))
    qx, qy, qz, qw = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    # Rotation matrix from unit quaternion (x, y, z, w)
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    r00, r01, r02 = 1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)
    r10, r11, r12 = 2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)
    r20, r21, r22 = 2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)
    # Column-major T * R * S
    return (
        r00 * sx, r10 * sx, r20 * sx, 0.0,
        r01 * sy, r11 * sy, r21 * sy, 0.0,
        r02 * sz, r12 * sz, r22 * sz, 0.0,
        float(tx), float(ty), float(tz), 1.0,
    )


def _transform_pt(m: Tuple[float, ...], p: Tuple[float, float, float]) -> Tuple[float, float, float]:
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def _extract_placed_triangles(
    path: pathlib.Path,
) -> Tuple[Dict[str, Any], List[Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float], int, Any]]]:
    """Return ``(gltf_json, placed_triangles)`` from a GLB without trimesh post-processing.

    Each triangle entry is ``(v0, v1, v2, material_index, uv_triple_or_none)`` in
    world coordinates after composing every glTF node transform.
    """
    tree, bin_data = _read_glb(path)
    nodes = tree.get("nodes", [])
    meshes = tree.get("meshes", [])
    scenes = tree.get("scenes", [])
    scene_idx = tree.get("scene", 0)
    if scenes and 0 <= scene_idx < len(scenes):
        root_indices = list(scenes[scene_idx].get("nodes", []))
    else:
        children_set = {c for n in nodes for c in n.get("children", [])}
        root_indices = [i for i in range(len(nodes)) if i not in children_set]

    mesh_cache: Dict[int, List[Tuple[List[Any], List[int], int, Any]]] = {}

    def load_mesh(m_idx: int) -> List[Tuple[List[Any], List[int], int, Any]]:
        if m_idx in mesh_cache:
            return mesh_cache[m_idx]
        prims = []
        for prim in meshes[m_idx].get("primitives", []):
            attrs = prim["attributes"]
            positions = _read_accessor(tree, bin_data, attrs["POSITION"])
            if "indices" in prim:
                indices = _read_accessor(tree, bin_data, prim["indices"])
            else:
                indices = list(range(len(positions)))
            uvs = (
                _read_accessor(tree, bin_data, attrs["TEXCOORD_0"])
                if "TEXCOORD_0" in attrs
                else None
            )
            prims.append((positions, indices, prim.get("material", -1), uvs))
        mesh_cache[m_idx] = prims
        return prims

    tris: List[Any] = []

    def walk(node_idx: int, parent_m: Tuple[float, ...]) -> None:
        node = nodes[node_idx]
        world_m = _mul4_col(parent_m, _node_local_matrix(node))
        if "mesh" in node:
            for positions, indices, mat_idx, uvs in load_mesh(node["mesh"]):
                for i in range(0, len(indices), 3):
                    i0, i1, i2 = indices[i], indices[i + 1], indices[i + 2]
                    uv_tri = (uvs[i0], uvs[i1], uvs[i2]) if uvs is not None else None
                    tris.append(
                        (
                            _transform_pt(world_m, positions[i0]),
                            _transform_pt(world_m, positions[i1]),
                            _transform_pt(world_m, positions[i2]),
                            mat_idx,
                            uv_tri,
                        )
                    )
        for child_idx in node.get("children", []):
            walk(child_idx, world_m)

    for r_idx in root_indices:
        walk(r_idx, _IDENTITY_4X4)

    return tree, tris


def _coincident_triangle_count(tris: List[Any], digits: int = 4) -> int:
    """Count extra triangles that share the exact same 3 world-space vertices."""
    keys = [
        tuple(sorted((round(v[0], digits), round(v[1], digits), round(v[2], digits)) for v in (t[0], t[1], t[2])))
        for t in tris
    ]
    counts = Counter(keys)
    return sum(c - 1 for c in counts.values() if c > 1)


def _add_box(builder, x0: float, y0: float, z0: float, dx: float, dy: float, dz: float, **face_kwargs) -> None:
    """Add an outward-oriented axis-aligned box (6 quad faces = 12 triangles)."""
    x1, y1, z1 = x0 + dx, y0 + dy, z0 + dz
    faces = [
        [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)],  # -Z
        [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],  # +Z
        [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],  # -Y
        [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)],  # +Y
        [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)],  # -X
        [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],  # +X
    ]
    for pts in faces:
        builder.add_face(pts, **face_kwargs)


def _export(exporter, skp_path: pathlib.Path, out_path: pathlib.Path, **kwargs) -> pathlib.Path:
    skp = SkpFile.open(str(skp_path))
    skp.parse()
    exporter.export(skp, str(out_path), **kwargs)
    return out_path


def _expected_real_triangle_count(skp_path: pathlib.Path) -> int:
    """Exact number of real triangles in the placed scene (front side once per face)."""
    scene = SkpFile.open(str(skp_path)).build_scene()
    return sum(len(p.indices) // 3 - len(p.back_triangles) for p in scene.surface_primitives)


@pytest.fixture
def paint_cases_model(tmp_path: pathlib.Path) -> pathlib.Path:
    """Model exercising every front/back painting combination, 8 quads = 16 real triangles."""
    front_png = tmp_path / "front_tex.png"
    back_png = tmp_path / "back_tex.png"
    _make_png(front_png, (210, 80, 40))
    _make_png(back_png, (40, 80, 210))

    b = openskp.create()
    red = b.add_material("Red", (220, 40, 40, 255))
    blue = b.add_material("Blue", (40, 60, 220, 255))
    green = b.add_material("Green", (40, 180, 60, 255))
    glass = b.add_material("Glass", (110, 170, 210, 255), opacity=0.35)
    front_tex = b.add_texture_material(
        "FrontTex",
        str(front_png),
        applied_width=10.0,
        applied_height=10.0,
        filename="front_tex.png",
    )
    back_tex = b.add_texture_material(
        "BackOnlyTex",
        str(back_png),
        applied_width=10.0,
        applied_height=10.0,
        filename="back_tex.png",
    )
    tag_wall = b.add_layer("Walls", (180, 120, 60))

    # Define Panel before root add_face calls (classic writer requirement).
    with b.add_component_definition("Panel") as panel:
        panel.add_face(
            [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            back_material=blue,
        )

    def quad(ix: int) -> List[Tuple[float, float, float]]:
        x = ix * 20.0
        return [(x, 0.0, 0.0), (x + 10.0, 0.0, 0.0), (x + 10.0, 10.0, 0.0), (x, 10.0, 0.0)]

    # 0: completely unpainted (both sides default style)
    b.add_face(quad(0), layer=tag_wall)
    # 1: front painted Red, back unpainted
    b.add_face(quad(1), material=red)
    # 2: front unpainted, back painted Blue (front must win -> unpainted front color)
    b.add_face(quad(2), back_material=blue)
    # 3: front painted Red, back painted BackOnlyTex (front Red wins; BackOnlyTex absent)
    b.add_face(quad(3), material=red, back_material=back_tex)
    # 4: front & back same texture, different UV placements (front UV wins, emitted once)
    q4 = quad(4)
    b.add_face(
        q4,
        material=front_tex,
        back_material=front_tex,
        front_uv=[(q4[0], (0.0, 0.0)), (q4[1], (1.0, 0.0)), (q4[2], (1.0, 1.0))],
        back_uv=[(q4[0], (0.0, 0.0)), (q4[1], (4.0, 0.0)), (q4[2], (4.0, 4.0))],
    )
    # 5: front & back both painted Red (already double-sided)
    b.add_face(quad(5), material=red, back_material=red)
    # 6: front transparent Glass, back unpainted
    b.add_face(quad(6), material=glass)

    # 7: painted component instance (Green) holding a face unpainted on front, Blue on back
    b.add_instance(panel, translation=(140.0, 0.0, 0.0), material=green)

    path = tmp_path / "paint_cases.skp"
    path.write_bytes(b.to_bytes())
    return path


@pytest.fixture
def mirrored_boxes_model(tmp_path: pathlib.Path) -> pathlib.Path:
    """5 placed boxes (60 real triangles): plain, X-mirrored, Z-mirrored, stretched+mirrored, nested double-mirrored."""
    b = openskp.create()
    red = b.add_material("Red", (220, 40, 40, 255))

    # One-side-painted box (front Red, back unpainted) — the exact case that doubles in default GLB.
    with b.add_component_definition("RedBox") as box_def:
        _add_box(box_def, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0, material=red)

    # Nested wrapper with a mirror inside it.
    with b.add_component_definition("MirroredWrap") as wrap_def:
        wrap_def.add_instance(
            box_def,
            translation=(0.0, 0.0, 0.0),
            matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
        )

    # 1. Plain
    b.add_instance(box_def, translation=(0.0, 0.0, 0.0))
    # 2. Mirrored on X
    b.add_instance(
        box_def,
        translation=(40.0, 0.0, 0.0),
        matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    )
    # 3. Mirrored on Z
    b.add_instance(
        box_def,
        translation=(60.0, 0.0, 0.0),
        matrix3x3=(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0),
    )
    # 4. Mirrored and stretched
    b.add_instance(
        box_def,
        translation=(100.0, 0.0, 0.0),
        matrix3x3=(-2.0, 0.0, 0.0, 0.0, 1.5, 0.0, 0.0, 0.0, 1.0),
    )
    # 5. Double-mirrored through parent wrapper (det > 0 overall)
    b.add_instance(
        wrap_def,
        translation=(140.0, 0.0, 0.0),
        matrix3x3=(-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
    )

    path = tmp_path / "mirrored_boxes.skp"
    path.write_bytes(b.to_bytes())
    return path


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_default_is_byte_for_byte_unchanged(tmp_path, paint_cases_model, exporter):
    out_default = _export(exporter, paint_cases_model, tmp_path / "default.glb", units="m", textures=True)
    out_false = _export(
        exporter,
        paint_cases_model,
        tmp_path / "false.glb",
        units="m",
        textures=True,
        single_surface=False,
    )
    assert out_default.read_bytes() == out_false.read_bytes()

    # Confirm the default really does emit doubled front+back copies on these faces.
    _, default_tris = _extract_placed_triangles(out_default)
    assert len(default_tris) == 30  # 7 two-sided quads * 4 + 1 same-side Red/Red quad * 2
    assert _coincident_triangle_count(default_tris) == 14


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_single_surface_all_paint_cases_front_wins(tmp_path, paint_cases_model, exporter):
    out = _export(
        exporter,
        paint_cases_model,
        tmp_path / "single.glb",
        units="m",
        textures=True,
        single_surface=True,
    )
    tree, tris = _extract_placed_triangles(out)

    # 8 quads = 16 real triangles, zero coplanar back copies.
    assert len(tris) == 16
    assert _coincident_triangle_count(tris) == 0

    mats = tree["materials"]
    assert mats
    assert all(m.get("doubleSided") is True for m in mats)

    mat_names = {m.get("name") for m in mats}
    assert {"Red", "Green", "Glass", "FrontTex"}.issubset(mat_names)
    # Back-only materials must never appear when front wins.
    assert "Blue" not in mat_names
    assert "BackOnlyTex" not in mat_names
    # Only FrontTex's PNG should be embedded (BackOnlyTex was back-only).
    assert len(tree.get("images", [])) == 1

    # Glass stays translucent (BLEND) with doubleSided=True.
    glass_mat = next(m for m in mats if m.get("name") == "Glass")
    assert glass_mat.get("alphaMode") == "BLEND"
    assert glass_mat.get("doubleSided") is True

    # Quad 4 (x = 80..90 in = 2.032..2.286 m) kept front UVs in [0, 1], not back's [0, 4].
    front_tex_idx = next(i for i, m in enumerate(mats) if m.get("name") == "FrontTex")
    q4_tris = [t for t in tris if t[3] == front_tex_idx]
    assert len(q4_tris) == 2
    for t in q4_tris:
        for u, v in t[4]:
            assert -1e-4 <= u <= 1.0 + 1e-4
            assert -1e-4 <= v <= 1.0 + 1e-4


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_single_surface_with_unpainted_tag_mode(tmp_path, paint_cases_model, exporter):
    out = _export(
        exporter,
        paint_cases_model,
        tmp_path / "single_tag.glb",
        units="m",
        unpainted_faces="tag",
        single_surface=True,
    )
    tree, tris = _extract_placed_triangles(out)
    assert len(tris) == 16
    assert _coincident_triangle_count(tris) == 0
    assert all(m.get("doubleSided") is True for m in tree["materials"])


@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_single_surface_mirrored_flat_and_instanced(tmp_path, mirrored_boxes_model, exporter):
    out_default = _export(exporter, mirrored_boxes_model, tmp_path / "def.glb", units="m")
    _, def_tris = _extract_placed_triangles(out_default)
    assert len(def_tris) == 120  # 5 boxes * 12 real tris * 2 sides
    assert _coincident_triangle_count(def_tris) == 60

    out_single = _export(
        exporter, mirrored_boxes_model, tmp_path / "single.glb", units="m", single_surface=True
    )
    tree, tris = _extract_placed_triangles(out_single)

    # Exact real triangle count across all 5 boxes (plain, X-mirror, Z-mirror, stretched+mirror, double-mirror).
    assert len(tris) == 60
    assert _coincident_triangle_count(tris) == 0
    assert len(tree["materials"]) == 1
    assert tree["materials"][0]["name"] == "Red"
    assert tree["materials"][0]["doubleSided"] is True

    # Instanced mode still shares one 12-triangle mesh across all 5 placements.
    if exporter is instanced_glb:
        assert len(tree["meshes"]) == 1
        prim0 = tree["meshes"][0]["primitives"][0]
        assert tree["accessors"][prim0["indices"]]["count"] == 12 * 3
    else:
        # Flat baked GLB preserves outward winding on mirrored boxes (positive signed volume:
        # 4 unit 10^3 boxes + 1 stretched 20*15*10 box = 7000 in^3).
        signed_vol = 0.0
        for v0, v1, v2, _, _ in tris:
            signed_vol += (
                v0[0] * (v1[1] * v2[2] - v1[2] * v2[1])
                + v0[1] * (v1[2] * v2[0] - v1[0] * v2[2])
                + v0[2] * (v1[0] * v2[1] - v1[1] * v2[0])
            ) / 6.0
        assert signed_vol == pytest.approx(7000.0 * (INCH_M**3), rel=1e-4)

    # World bounds cover all 5 mirrored/stretched boxes:
    # X spans 0..150 in (plain 0..10, X-mirror 30..40, Z-mirror 60..70, stretched+mirror 80..100, double-mirror 140..150)
    # Y (glTF up = SketchUp Z) spans -10..10 in (Z-mirror puts box at z=-10..0)
    # Z (glTF = -SketchUp Y) spans -15..0 in (stretched y=1.5*10=15)
    xs = [v[0] for t in tris for v in t[:3]]
    ys = [v[1] for t in tris for v in t[:3]]
    zs = [v[2] for t in tris for v in t[:3]]
    assert min(xs) == pytest.approx(0.0, abs=1e-5)
    assert max(xs) == pytest.approx(150.0 * INCH_M, abs=1e-4)
    assert min(ys) == pytest.approx(-10.0 * INCH_M, abs=1e-4)
    assert max(ys) == pytest.approx(10.0 * INCH_M, abs=1e-4)
    assert min(zs) == pytest.approx(-15.0 * INCH_M, abs=1e-4)
    assert max(zs) == pytest.approx(0.0, abs=1e-5)


@pytest.mark.parametrize(
    ("fixture_path", "check_zero_coincident"),
    [
        (CHAIR_AND_TABLE, True),
        (SU_FILE, True),
        (UNTITLED, False),
        (GONDOLA, False),
    ],
)
@pytest.mark.parametrize("exporter", [glb, instanced_glb])
def test_single_surface_real_fixtures(tmp_path, fixture_path, check_zero_coincident, exporter):
    expected_real = _expected_real_triangle_count(fixture_path)
    out_def = _export(exporter, fixture_path, tmp_path / "def.glb", units="m")
    out_single = _export(
        exporter, fixture_path, tmp_path / "single.glb", units="m", single_surface=True
    )

    _, def_tris = _extract_placed_triangles(out_def)
    tree, single_tris = _extract_placed_triangles(out_single)

    assert len(single_tris) == expected_real
    assert len(single_tris) < len(def_tris)
    assert all(m.get("doubleSided") is True for m in tree["materials"])
    if check_zero_coincident:
        assert _coincident_triangle_count(single_tris) == 0


def test_cli_convert_single_surface_flat_and_instanced(tmp_path, paint_cases_model):
    out_def = tmp_path / "cli_def.glb"
    out_flat = tmp_path / "cli_flat.glb"
    out_inst = tmp_path / "cli_inst.glb"

    assert openskp.main(["convert", str(paint_cases_model), str(out_def)]) == 0
    assert (
        openskp.main(["convert", str(paint_cases_model), str(out_flat), "--single-surface"]) == 0
    )
    assert (
        openskp.main(
            [
                "convert",
                str(paint_cases_model),
                str(out_inst),
                "--single-surface",
                "--instanced",
                "--textures",
            ]
        )
        == 0
    )

    _, def_tris = _extract_placed_triangles(out_def)
    assert len(def_tris) == 30

    for out_path, expect_images in ((out_flat, 0), (out_inst, 1)):
        tree, tris = _extract_placed_triangles(out_path)
        assert len(tris) == 16
        assert _coincident_triangle_count(tris) == 0
        assert all(m.get("doubleSided") is True for m in tree["materials"])
        assert len(tree.get("images", [])) == expect_images
        # CLI writes metres: X spans 0..150 in = 3.81 m.
        xs = [v[0] for t in tris for v in t[:3]]
        assert max(xs) == pytest.approx(150.0 * INCH_M, abs=1e-4)


@pytest.mark.parametrize("ext", [".stl", ".obj"])
def test_cli_single_surface_refused_for_other_formats(tmp_path, paint_cases_model, capsys, ext):
    out = tmp_path / f"model{ext}"
    assert openskp.main(["convert", str(paint_cases_model), str(out), "--single-surface"]) == 1
    _, err = capsys.readouterr()
    assert "only apply to .glb" in err
    assert not out.exists()


def test_cli_convert_help_mentions_single_surface(capsys):
    with pytest.raises(SystemExit) as exc:
        openskp.main(["convert", "--help"])
    assert exc.value.code == 0
    out, _ = capsys.readouterr()
    assert "--single-surface" in out
