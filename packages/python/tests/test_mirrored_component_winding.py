"""Regression tests for mirrored and non-uniformly scaled winding and normals in build_scene().

Covers plain, mirrored-X, mirrored-Z, stretched, mirrored+stretched, double-mirrored
through a parent, and single-mirrored through a parent placements, verifies loose edges,
UVs, and build_instanced_scene() stay unchanged, and verifies every baked exporter
(STL, OBJ, PLY, GLB, DAE, KMZ, IFC, DXF, USD) emits outward faces for a mirrored box.
"""

from __future__ import annotations

import io
import json
import math
import pathlib
import re
import struct
import xml.etree.ElementTree as ET
import zipfile

import pytest

from openskp import SkpFile, create
from openskp.export import dae, dxf, glb, ifc, kmz, obj, ply, stl, usd
from openskp.scene import world_positions

INCHES_PER_M = 1.0 / 0.0254
FIXTURES_DIR = pathlib.Path(__file__).parent / "fixtures"

# Minimal 2x2 red PNG (valid RGBA PNG bytes) for testing UV invariance.
_PNG_2X2 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02"
    b"\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x14IDATx\x9cc\xf8\xcf"
    b"\xc0\xc0\xc0\xc4\xc0\xc0\x00\x00\x00\x04\x1e\x00\x1d\x98\x01\x9e\xbe"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _signed_volume(triangles):
    """Signed volume of a closed triangle soup: (1/6) * sum(v0 . (v1 x v2))."""
    total = 0.0
    for v0, v1, v2 in triangles:
        cx = v1[1] * v2[2] - v1[2] * v2[1]
        cy = v1[2] * v2[0] - v1[0] * v2[2]
        cz = v1[0] * v2[1] - v1[1] * v2[0]
        total += v0[0] * cx + v0[1] * cy + v0[2] * cz
    return total / 6.0


def _geom_normal(v0, v1, v2):
    e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
    e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
    nx = e1[1] * e2[2] - e1[2] * e2[1]
    ny = e1[2] * e2[0] - e1[0] * e2[2]
    nz = e1[0] * e2[1] - e1[1] * e2[0]
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    assert length > 1e-12
    return (nx / length, ny / length, nz / length)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _add_box_faces(defn, size_in, material=None, back_material=None):
    """Add an outward-wound cube [0, size_in]^3 in SketchUp Z-up coordinates."""
    s = size_in
    faces = [
        [(0, 0, s), (s, 0, s), (s, s, s), (0, s, s)],  # +Z top
        [(0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0)],  # -Z bottom
        [(s, 0, 0), (s, s, 0), (s, s, s), (s, 0, s)],  # +X right
        [(0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0)],  # -X left
        [(0, s, 0), (0, s, s), (s, s, s), (s, s, 0)],  # +Y back
        [(0, 0, 0), (s, 0, 0), (s, 0, s), (0, 0, s)],  # -Y front
    ]
    for pts in faces:
        defn.add_face(pts, material=material, back_material=back_material)


def _add_sloped_wedge_faces(defn, size_in, material=None, back_material=None):
    """Add a closed right-triangular prism with a 45-degree sloped face (normal (1, 0, 1)/sqrt(2))."""
    s = size_in
    # Vertices:
    # bottom: (0,0,0), (s,0,0), (s,s,0), (0,s,0)
    # top edge at x=0: (0,0,s), (0,s,s)
    # Sloped face connects (s,0,0)-(s,s,0)-(0,s,s)-(0,0,s) with outward normal (+1, 0, +1)/sqrt(2).
    faces = [
        [(0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0)],  # -Z bottom
        [(0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0)],  # -X vertical back
        [(0, 0, 0), (s, 0, 0), (0, 0, s)],  # -Y triangle side
        [(0, s, 0), (0, s, s), (s, s, 0)],  # +Y triangle side
        [(s, 0, 0), (s, s, 0), (0, s, s), (0, 0, s)],  # sloped face (+X, +Z)
    ]
    for pts in faces:
        defn.add_face(pts, material=material, back_material=back_material)


def _prim_triangles_and_normals(prim):
    pos = world_positions(prim)
    tris = []
    vnorms = []
    for t in range(0, len(prim.indices), 3):
        i0, i1, i2 = prim.indices[t], prim.indices[t + 1], prim.indices[t + 2]
        v0 = (pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2])
        v1 = (pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2])
        v2 = (pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2])
        tris.append((v0, v1, v2))
        n0 = (prim.normals[i0 * 3], prim.normals[i0 * 3 + 1], prim.normals[i0 * 3 + 2])
        n1 = (prim.normals[i1 * 3], prim.normals[i1 * 3 + 1], prim.normals[i1 * 3 + 2])
        n2 = (prim.normals[i2 * 3], prim.normals[i2 * 3 + 1], prim.normals[i2 * 3 + 2])
        vnorms.append((n0, n1, n2))
    return tris, vnorms


def _build_single_box_skp(
    matrix3x3=None,
    parent_matrix3x3=None,
    *,
    front_only_paint=False,
    wedge=False,
) -> bytes:
    """Create a 2 m box (or sloped wedge) placed with optional parent and child matrices."""
    b = create()
    red = b.add_material("Red", (220, 45, 45))
    back_mat = None if front_only_paint else red
    with b.add_component_definition("Shape") as shape:
        if wedge:
            _add_sloped_wedge_faces(shape, 2.0 * INCHES_PER_M, material=red, back_material=back_mat)
        else:
            _add_box_faces(shape, 2.0 * INCHES_PER_M, material=red, back_material=back_mat)

    if parent_matrix3x3 is not None:
        with b.add_component_definition("Parent") as parent:
            parent.add_instance(shape, name="Child", matrix3x3=matrix3x3)
        b.add_instance(parent, name="Outer", matrix3x3=parent_matrix3x3)
    else:
        b.add_instance(shape, name="Item", matrix3x3=matrix3x3)
    return b.to_bytes()


def _front_red_prim(scene):
    matches = [
        p
        for p in scene.glb_primitives
        if scene.gltf_materials[p.material_index]["pbrMetallicRoughness"]["baseColorFactor"][0] > 0.8
        and scene.gltf_materials[p.material_index]["pbrMetallicRoughness"]["baseColorFactor"][1] < 0.3
    ]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize(
    ("label", "matrix3x3", "parent_matrix3x3", "expected_vol"),
    [
        ("plain", None, None, 8.0),
        ("mirrored_x", (-1, 0, 0, 0, 1, 0, 0, 0, 1), None, 8.0),
        ("mirrored_z", (1, 0, 0, 0, 1, 0, 0, 0, -1), None, 8.0),
        ("stretched", (2, 0, 0, 0, 1, 0, 0, 0, 1), None, 16.0),
        ("mirrored_and_stretched", (-2, 0, 0, 0, 1, 0, 0, 0, 1), None, 16.0),
        (
            "mirrored_twice_through_parent",
            (1, 0, 0, 0, -1, 0, 0, 0, 1),
            (-1, 0, 0, 0, 1, 0, 0, 0, 1),
            8.0,
        ),
        (
            "mirrored_once_through_parent",
            None,
            (-1, 0, 0, 0, 1, 0, 0, 0, 1),
            8.0,
        ),
    ],
)
def test_baked_box_winding_and_normals(tmp_path, label, matrix3x3, parent_matrix3x3, expected_vol):
    skp_path = tmp_path / f"{label}.skp"
    skp_path.write_bytes(_build_single_box_skp(matrix3x3, parent_matrix3x3, front_only_paint=True))
    scene = SkpFile.open(skp_path).build_scene()
    front = _front_red_prim(scene)
    tris, vnorms = _prim_triangles_and_normals(front)

    vol = _signed_volume(tris)
    assert vol == pytest.approx(expected_vol, rel=1e-4), f"{label}: signed volume {vol}"

    for (v0, v1, v2), (n0, n1, n2) in zip(tris, vnorms):
        gn = _geom_normal(v0, v1, v2)
        for vn in (n0, n1, n2):
            assert _dot(vn, gn) > 0.999, f"{label}: vertex normal {vn} disagrees with geom {gn}"


@pytest.mark.parametrize(
    ("label", "matrix3x3", "expected_vol"),
    [
        ("stretched_wedge", (2, 0, 0, 0, 1, 0, 0, 0, 1), 8.0),
        ("mirrored_and_stretched_wedge", (-2, 0, 0, 0, 1, 0, 0, 0, 1), 8.0),
    ],
)
def test_inverse_transpose_normals_on_sloped_wedge(tmp_path, label, matrix3x3, expected_vol):
    # A 45-degree slope under 2x X-stretch has true normal (1, 2, 0)/sqrt(5) in glTF Y-up
    # (or (-1, 2, 0)/sqrt(5) when mirrored on X), whereas naive M * n gives (2, 1, 0)/sqrt(5),
    # which is 37 degrees off and not perpendicular to the sloped face's edges.
    skp_path = tmp_path / f"{label}.skp"
    skp_path.write_bytes(_build_single_box_skp(matrix3x3, wedge=True))
    scene = SkpFile.open(skp_path).build_scene()
    front = _front_red_prim(scene)
    tris, vnorms = _prim_triangles_and_normals(front)

    assert _signed_volume(tris) == pytest.approx(expected_vol, rel=1e-4), label
    for (v0, v1, v2), (n0, n1, n2) in zip(tris, vnorms):
        gn = _geom_normal(v0, v1, v2)
        e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
        e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
        for vn in (n0, n1, n2):
            assert _dot(vn, gn) > 0.999, f"{label}: normal {vn} vs geom {gn}"
            assert abs(_dot(vn, e1)) < 1e-4, f"{label}: normal not orthogonal to edge 1"
            assert abs(_dot(vn, e2)) < 1e-4, f"{label}: normal not orthogonal to edge 2"


def test_loose_edges_uvs_and_instanced_scene_unchanged(tmp_path):
    b = create()
    tex_mat = b.add_texture_material_bytes(
        "Check", _PNG_2X2, applied_width=10.0, applied_height=10.0
    )
    s = 2.0 * INCHES_PER_M
    with b.add_component_definition("Part") as part:
        part.add_face(
            [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0)],
            material=tex_mat,
            back_material=tex_mat,
        )
        # Loose edge outside the face.
        part.add_polyline([(0, 0, s), (s, 0, s)])

    b.add_instance(part, name="Plain", translation=(0, 0, 0))
    b.add_instance(
        part,
        name="Mirrored",
        translation=(5.0 * INCHES_PER_M, 0, 0),
        matrix3x3=(-1, 0, 0, 0, 1, 0, 0, 0, 1),
    )
    skp_path = tmp_path / "loose_uv.skp"
    skp_path.write_bytes(b.to_bytes())

    baked = SkpFile.open(skp_path).build_scene()
    plain_prim = next(p for p in baked.glb_primitives if "Plain" in p.geom_name)
    mirr_prim = next(p for p in baked.glb_primitives if "Mirrored" in p.geom_name)
    # UVs are identical between plain and mirrored placements.
    assert list(mirr_prim.uvs) == pytest.approx(list(plain_prim.uvs), abs=1e-6)
    # Loose edges: mirrored edge endpoints are transformed X -> 5 - X, Y = 2, Z = 0.
    assert len(baked.curve_sets) == 2
    mirr_curve = next(c for c in baked.curve_sets if "Mirrored" in c.path)
    pts = sorted(mirr_curve.points_m)
    assert pts[0] == pytest.approx((3.0, 2.0, 0.0), abs=1e-4)
    assert pts[1] == pytest.approx((5.0, 2.0, 0.0), abs=1e-4)

    # Instanced scene keeps ONE shared local mesh resource with unflipped indices/normals,
    # carrying the reflection in the mirrored node's matrix (det < 0).
    instanced = SkpFile.open(skp_path).build_instanced_scene()
    assert len(instanced.mesh_resources) == 1
    local_prim = instanced.mesh_resources[0].primitives[0]
    assert list(local_prim.indices) == list(plain_prim.indices)
    assert list(local_prim.normals) == pytest.approx(list(plain_prim.normals), abs=1e-6)
    mirr_node = next(n for n in instanced.scene_hierarchy.children if n.name == "Mirrored")
    m = mirr_node.matrix
    det = (
        m[0] * (m[5] * m[10] - m[6] * m[9])
        - m[4] * (m[1] * m[10] - m[2] * m[9])
        + m[8] * (m[1] * m[6] - m[2] * m[5])
    )
    assert det == pytest.approx(-1.0, abs=1e-6)


def test_all_baked_exporters_emit_outward_faces_for_mirrored_box(tmp_path):
    """Verify STL, OBJ, PLY, GLB, DAE, KMZ, IFC, DXF, and USD all export outward faces
    (+8 m^3 volume) for a mirrored 2 m box without double-flipping."""
    skp_path = tmp_path / "mirrored_box.skp"
    skp_path.write_bytes(
        _build_single_box_skp(matrix3x3=(-1, 0, 0, 0, 1, 0, 0, 0, 1), front_only_paint=False)
    )
    scene = SkpFile.open(skp_path).build_scene()

    # 1. STL ASCII
    stl_ascii = stl.to_stl_ascii(scene)
    stl_tris = []
    stl_normals = []
    cur_verts = []
    for line in stl_ascii.splitlines():
        s = line.strip()
        if s.startswith("facet normal "):
            stl_normals.append(tuple(float(x) for x in s.split()[2:5]))
            cur_verts = []
        elif s.startswith("vertex "):
            cur_verts.append(tuple(float(x) for x in s.split()[1:4]))
        elif s == "endfacet":
            stl_tris.append(tuple(cur_verts))
    assert len(stl_tris) == 12
    assert _signed_volume(stl_tris) == pytest.approx(8.0, rel=1e-4)
    for tri, fn in zip(stl_tris, stl_normals):
        assert _dot(fn, _geom_normal(*tri)) > 0.999

    # 2. STL Binary
    stl_bin = stl.to_stl_binary(scene)
    (tri_count,) = struct.unpack_from("<I", stl_bin, 80)
    assert tri_count == 12
    bin_tris = []
    for i in range(tri_count):
        vals = struct.unpack_from("<12fH", stl_bin, 84 + i * 50)
        fn = vals[0:3]
        tri = (vals[3:6], vals[6:9], vals[9:12])
        bin_tris.append(tri)
        assert _dot(fn, _geom_normal(*tri)) > 0.999
    assert _signed_volume(bin_tris) == pytest.approx(8.0, rel=1e-4)

    # 3. OBJ
    obj_text = obj.to_obj(scene)
    obj_verts, obj_norms, obj_tris = [], [], []
    for line in obj_text.splitlines():
        if line.startswith("v "):
            obj_verts.append(tuple(float(x) for x in line.split()[1:4]))
        elif line.startswith("vn "):
            obj_norms.append(tuple(float(x) for x in line.split()[1:4]))
        elif line.startswith("f "):
            parts = line.split()[1:4]
            vi = [int(p.split("/")[0]) - 1 for p in parts]
            ni = [int(p.split("/")[2]) - 1 for p in parts]
            tri = (obj_verts[vi[0]], obj_verts[vi[1]], obj_verts[vi[2]])
            obj_tris.append(tri)
            gn = _geom_normal(*tri)
            for idx in ni:
                assert _dot(obj_norms[idx], gn) > 0.999
    assert len(obj_tris) == 12
    assert _signed_volume(obj_tris) == pytest.approx(8.0, rel=1e-4)

    # 4. PLY ASCII
    ply_ascii = ply.to_ply_ascii(scene)
    hdr, body = ply_ascii.split("end_header\n", 1)
    v_cnt = int(re.search(r"element vertex (\d+)", hdr).group(1))
    f_cnt = int(re.search(r"element face (\d+)", hdr).group(1))
    body_lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    ply_verts, ply_norms = [], []
    for ln in body_lines[:v_cnt]:
        nums = [float(x) for x in ln.split()]
        ply_verts.append((nums[0], nums[1], nums[2]))
        ply_norms.append((nums[3], nums[4], nums[5]))
    ply_tris = []
    for ln in body_lines[v_cnt : v_cnt + f_cnt]:
        idxs = [int(x) for x in ln.split()[1:4]]
        tri = (ply_verts[idxs[0]], ply_verts[idxs[1]], ply_verts[idxs[2]])
        ply_tris.append(tri)
        gn = _geom_normal(*tri)
        for idx in idxs:
            assert _dot(ply_norms[idx], gn) > 0.999
    assert len(ply_tris) == 12
    assert _signed_volume(ply_tris) == pytest.approx(8.0, rel=1e-4)

    # 5. PLY Binary
    ply_bin = ply.to_ply_binary(scene)
    sep = b"end_header\n"
    sep_pos = ply_bin.index(sep)
    b_hdr = ply_bin[:sep_pos].decode("ascii")
    b_v_cnt = int(re.search(r"element vertex (\d+)", b_hdr).group(1))
    b_f_cnt = int(re.search(r"element face (\d+)", b_hdr).group(1))
    offset = sep_pos + len(sep)
    b_verts, b_norms = [], []
    for _ in range(b_v_cnt):
        vals = struct.unpack_from("<8f4B", ply_bin, offset)
        offset += 36
        b_verts.append(vals[0:3])
        b_norms.append(vals[3:6])
    b_tris = []
    for _ in range(b_f_cnt):
        cnt = ply_bin[offset]
        assert cnt == 3
        i0, i1, i2 = struct.unpack_from("<3i", ply_bin, offset + 1)
        offset += 13
        tri = (b_verts[i0], b_verts[i1], b_verts[i2])
        b_tris.append(tri)
        gn = _geom_normal(*tri)
        for idx in (i0, i1, i2):
            assert _dot(b_norms[idx], gn) > 0.999
    assert len(b_tris) == 12
    assert _signed_volume(b_tris) == pytest.approx(8.0, rel=1e-4)

    # 6. GLB
    glb_path = tmp_path / "mirrored.glb"
    skp_for_glb = SkpFile.open(skp_path)
    skp_for_glb.parse()
    glb.export(skp_for_glb, str(glb_path), units="m")
    glb_bytes = glb_path.read_bytes()
    json_len = struct.unpack_from("<I", glb_bytes, 12)[0]
    gltf = json.loads(glb_bytes[20 : 20 + json_len].decode("utf-8"))
    bin_off = 20 + json_len + 8
    bin_chunk = glb_bytes[bin_off:]
    prim_obj = gltf["meshes"][0]["primitives"][0]

    def _read_acc(acc_idx):
        acc = gltf["accessors"][acc_idx]
        bv = gltf["bufferViews"][acc["bufferView"]]
        start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        comp = {5126: "f", 5125: "I", 5123: "H"}[acc["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[acc["type"]]
        sz = struct.calcsize(f"<{ncomp}{comp}")
        out = []
        for k in range(acc["count"]):
            vals = struct.unpack_from(f"<{ncomp}{comp}", bin_chunk, start + k * sz)
            out.append(vals[0] if ncomp == 1 else vals)
        return out

    g_pos = _read_acc(prim_obj["attributes"]["POSITION"])
    g_nor = _read_acc(prim_obj["attributes"]["NORMAL"])
    g_idx = _read_acc(prim_obj["indices"])
    g_tris = []
    for t in range(0, len(g_idx), 3):
        i0, i1, i2 = g_idx[t], g_idx[t + 1], g_idx[t + 2]
        tri = (g_pos[i0], g_pos[i1], g_pos[i2])
        g_tris.append(tri)
        gn = _geom_normal(*tri)
        for idx in (i0, i1, i2):
            assert _dot(g_nor[idx], gn) > 0.999
    assert len(g_tris) == 12
    assert _signed_volume(g_tris) == pytest.approx(8.0, rel=1e-4)

    # 7. DAE (and 8. KMZ, which wraps the DAE inside models/model.dae)
    def _check_dae_xml(dae_xml: str):
        root = ET.fromstring(dae_xml)
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        arrays = {}
        for fa in root.findall(".//c:float_array", ns):
            arrays[fa.attrib["id"]] = [float(x) for x in fa.text.split()]
        pos_arr = next(v for k, v in arrays.items() if "pos" in k)
        nor_arr = next(v for k, v in arrays.items() if "nor" in k)
        p_el = root.find(".//c:triangles/c:p", ns)
        p_vals = [int(x) for x in p_el.text.split()]
        # Input count (pos, nor, uv => stride 3, or stride 2 if no uv).
        inputs = root.findall(".//c:triangles/c:input", ns)
        stride = max(int(inp.attrib["offset"]) for inp in inputs) + 1
        d_tris = []
        for t in range(0, len(p_vals), stride * 3):
            vi = [p_vals[t + k * stride] for k in range(3)]
            tri = tuple((pos_arr[i * 3], pos_arr[i * 3 + 1], pos_arr[i * 3 + 2]) for i in vi)
            d_tris.append(tri)
            gn = _geom_normal(*tri)
            for i in vi:
                vn = (nor_arr[i * 3], nor_arr[i * 3 + 1], nor_arr[i * 3 + 2])
                assert _dot(vn, gn) > 0.999
        assert len(d_tris) == 12
        assert _signed_volume(d_tris) == pytest.approx(8.0, rel=1e-4)

    _check_dae_xml(dae.to_dae(scene).xml)
    kmz_bytes = kmz.to_kmz_bytes(
        skp_for_glb, location=kmz.GeoLocation(0.0, 0.0), scene=scene
    )
    with zipfile.ZipFile(io.BytesIO(kmz_bytes), "r") as zf:
        _check_dae_xml(zf.read("models/model.dae").decode("utf-8"))

    # 9. IFC4 & IFC2x3
    ifc4_text = ifc.to_ifc(scene, schema="IFC4")
    pt_match = re.search(r"IFCCARTESIANPOINTLIST3D\(\((.+?)\)\);", ifc4_text)
    assert pt_match is not None
    ifc_pts = [
        tuple(float(x) for x in m.groups())
        for m in re.finditer(r"\(([^(),]+),([^(),]+),([^(),]+)\)", pt_match.group(1))
    ]
    fs_match = re.search(r"IFCTRIANGULATEDFACESET\(#\d+,\$,\.[TF]\.,\((.+?)\),\$\);", ifc4_text)
    assert fs_match is not None
    ifc_tris = [
        (ifc_pts[int(m.group(1)) - 1], ifc_pts[int(m.group(2)) - 1], ifc_pts[int(m.group(3)) - 1])
        for m in re.finditer(r"\((\d+),(\d+),(\d+)\)", fs_match.group(1))
    ]
    assert len(ifc_tris) == 12
    # IFC exports in millimetres by default (8 m^3 = 8e9 mm^3).
    assert _signed_volume(ifc_tris) == pytest.approx(8.0e9, rel=1e-4)

    ifc2x3_text = ifc.to_ifc(scene, schema="IFC2X3")
    pts_by_id = {
        int(m.group(1)): (float(m.group(2)), float(m.group(3)), float(m.group(4)))
        for m in re.finditer(
            r"#(\d+)=IFCCARTESIANPOINT\(\(([^(),]+),([^(),]+),([^(),]+)\)\);", ifc2x3_text
        )
    }
    ifc2x3_tris = [
        (pts_by_id[int(m.group(1))], pts_by_id[int(m.group(2))], pts_by_id[int(m.group(3))])
        for m in re.finditer(r"IFCPOLYLOOP\(\(#(\d+),#(\d+),#(\d+)\)\);", ifc2x3_text)
    ]
    assert len(ifc2x3_tris) == 12
    assert _signed_volume(ifc2x3_tris) == pytest.approx(8.0e9, rel=1e-4)

    # 10. DXF (polyface & 3dface)
    dxf_pf = dxf.to_dxf(scene, mode="polyface").splitlines()
    pf_verts, pf_tris = [], []
    idx = 0
    while idx < len(dxf_pf):
        if dxf_pf[idx].strip() == "AcDbPolyFaceMeshVertex":
            vx = vy = vz = 0.0
            j = idx + 1
            while j + 1 < len(dxf_pf) and dxf_pf[j].strip() != "0":
                code, val = dxf_pf[j].strip(), dxf_pf[j + 1].strip()
                if code == "10":
                    vx = float(val)
                elif code == "20":
                    vy = float(val)
                elif code == "30":
                    vz = float(val)
                j += 2
            pf_verts.append((vx, vy, vz))
            idx = j
        elif dxf_pf[idx].strip() == "AcDbFaceRecord":
            i0 = i1 = i2 = 0
            j = idx + 1
            while j + 1 < len(dxf_pf) and dxf_pf[j].strip() != "0":
                code, val = dxf_pf[j].strip(), dxf_pf[j + 1].strip()
                if code == "71":
                    i0 = int(val) - 1
                elif code == "72":
                    i1 = int(val) - 1
                elif code == "73":
                    i2 = int(val) - 1
                j += 2
            pf_tris.append((pf_verts[i0], pf_verts[i1], pf_verts[i2]))
            idx = j
        else:
            idx += 1
    assert len(pf_tris) == 12
    # DXF exports in inches by default (8 m^3 = 8 / 0.0254^3 cu in).
    assert _signed_volume(pf_tris) == pytest.approx(8.0 * INCHES_PER_M**3, rel=1e-4)

    dxf_3f = dxf.to_dxf(scene, mode="3dface").splitlines()
    f3_tris = []
    idx = 0
    while idx < len(dxf_3f):
        if dxf_3f[idx].strip() == "AcDbFace":
            coords = {}
            j = idx + 1
            while j + 1 < len(dxf_3f) and dxf_3f[j].strip() != "0":
                coords[dxf_3f[j].strip()] = float(dxf_3f[j + 1].strip())
                j += 2
            f3_tris.append(
                (
                    (coords["10"], coords["20"], coords["30"]),
                    (coords["11"], coords["21"], coords["31"]),
                    (coords["12"], coords["22"], coords["32"]),
                )
            )
            idx = j
        else:
            idx += 1
    assert len(f3_tris) == 12
    assert _signed_volume(f3_tris) == pytest.approx(8.0 * INCHES_PER_M**3, rel=1e-4)

    # 11. USD (baked)
    usda_text = usd.to_usda(scene).usda
    pts_str = re.search(r"point3f\[\] points = \[(.*?)\]", usda_text, re.S).group(1)
    nrm_str = re.search(r"normal3f\[\] normals = \[(.*?)\]", usda_text, re.S).group(1)
    idx_str = re.search(r"int\[\] faceVertexIndices = \[(.*?)\]", usda_text, re.S).group(1)
    u_pts = [
        tuple(float(x) for x in m.groups())
        for m in re.finditer(r"\(([^(),]+),\s*([^(),]+),\s*([^(),]+)\)", pts_str)
    ]
    u_nrm = [
        tuple(float(x) for x in m.groups())
        for m in re.finditer(r"\(([^(),]+),\s*([^(),]+),\s*([^(),]+)\)", nrm_str)
    ]
    u_idx = [int(x.strip()) for x in idx_str.split(",") if x.strip()]
    u_tris = []
    for t in range(0, len(u_idx), 3):
        i0, i1, i2 = u_idx[t], u_idx[t + 1], u_idx[t + 2]
        tri = (u_pts[i0], u_pts[i1], u_pts[i2])
        u_tris.append(tri)
        gn = _geom_normal(*tri)
        for vi in (i0, i1, i2):
            assert _dot(u_nrm[vi], gn) > 0.999
    assert len(u_tris) == 12
    assert _signed_volume(u_tris) == pytest.approx(8.0, rel=1e-4)


@pytest.mark.parametrize(
    ("fixture_name", "max_inverted"),
    [
        ("Untitled.skp", 5),
        ("gondola_v20.skp", 120),
    ],
)
def test_real_fixtures_winding_matches_vertex_normals(fixture_name, max_inverted):
    scene = SkpFile.open(str(FIXTURES_DIR / fixture_name)).build_scene()
    inverted = 0
    total = 0
    for prim in scene.glb_primitives:
        pos = world_positions(prim)
        for t in range(0, len(prim.indices), 3):
            i0, i1, i2 = prim.indices[t], prim.indices[t + 1], prim.indices[t + 2]
            v0 = (pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2])
            v1 = (pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2])
            v2 = (pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2])
            e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
            e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
            cx = e1[1] * e2[2] - e1[2] * e2[1]
            cy = e1[2] * e2[0] - e1[0] * e2[2]
            cz = e1[0] * e2[1] - e1[1] * e2[0]
            if cx * cx + cy * cy + cz * cz < 1e-18:
                continue
            total += 1
            nx = prim.normals[i0 * 3] + prim.normals[i1 * 3] + prim.normals[i2 * 3]
            ny = prim.normals[i0 * 3 + 1] + prim.normals[i1 * 3 + 1] + prim.normals[i2 * 3 + 1]
            nz = prim.normals[i0 * 3 + 2] + prim.normals[i1 * 3 + 2] + prim.normals[i2 * 3 + 2]
            if cx * nx + cy * ny + cz * nz < 0:
                inverted += 1
    assert total > 0
    assert inverted <= max_inverted, f"{fixture_name}: {inverted}/{total} inverted triangles"
