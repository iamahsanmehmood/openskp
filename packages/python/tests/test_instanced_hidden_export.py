"""Tests for hiding hidden InstancedNodes in instanced GLB, Fragments, and USD export."""

from __future__ import annotations

import json
import pathlib
import struct
import zlib

import pytest

import openskp
from openskp import SkpFile, create, create_vff
from openskp.export import glb, instanced_glb, usd

FIXTURES_DIR = pathlib.Path(__file__).parent / "fixtures"
FAR_LOOSE_EDGES = FIXTURES_DIR / "far_loose_edges_2017.skp"


def _make_solid_png(r: int, g: int, b: int, width: int = 2, height: int = 2) -> bytes:
    """Build a minimal valid RGB PNG in pure stdlib (no Pillow dependency)."""

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes([r, g, b]) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


def _parse_glb(data: bytes) -> tuple[dict, bytes]:
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF"
    assert version == 2
    assert length == len(data)
    json_len, json_type = struct.unpack_from("<II", data, 12)
    assert json_type == 0x4E4F534A
    gltf = json.loads(data[20 : 20 + json_len].decode("utf-8"))
    bin_off = 20 + json_len
    if bin_off + 8 <= len(data):
        bin_len, bin_type = struct.unpack_from("<II", data, bin_off)
        assert bin_type == 0x004E4942
        bin_chunk = data[bin_off + 8 : bin_off + 8 + bin_len]
    else:
        bin_chunk = b""
    return gltf, bin_chunk


def _mat4_mul(a: list[float], b: list[float]) -> list[float]:
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
    return out


def _node_local_matrix(node: dict) -> list[float]:
    if "matrix" in node:
        return [float(x) for x in node["matrix"]]
    m = [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]
    t = node.get("translation")
    r = node.get("rotation")
    s = node.get("scale")
    if r is not None:
        qx, qy, qz, qw = [float(x) for x in r]
        xx, yy, zz = qx * qx, qy * qy, qz * qz
        xy, xz, yz = qx * qy, qx * qz, qy * qz
        wx, wy, wz = qw * qx, qw * qy, qw * qz
        m[0], m[4], m[8] = 1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)
        m[1], m[5], m[9] = 2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)
        m[2], m[6], m[10] = 2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)
    if s is not None:
        sx, sy, sz = [float(x) for x in s]
        for row in range(3):
            m[0 * 4 + row] *= sx
            m[1 * 4 + row] *= sy
            m[2 * 4 + row] *= sz
    if t is not None:
        m[12], m[13], m[14] = float(t[0]), float(t[1]), float(t[2])
    return m


def _read_accessor(gltf: dict, bin_chunk: bytes, acc_idx: int) -> list:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    count = acc["count"]
    ctype = acc["componentType"]
    atype = acc["type"]
    fmt_map = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
    size_map = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
    ncomp_map = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
    fmt = fmt_map[ctype]
    ncomp = ncomp_map[atype]
    stride = bv.get("byteStride") or (size_map[ctype] * ncomp)
    out = []
    for i in range(count):
        off = base + i * stride
        vals = struct.unpack_from(f"<{ncomp}{fmt}", bin_chunk, off)
        out.append(vals[0] if ncomp == 1 else vals)
    return out


def _extract_glb_world_triangles(data: bytes, *, decimals: int = 4) -> list[tuple]:
    """Return sorted canonical world-space triangles from a GLB (handling instancing)."""
    gltf, bin_chunk = _parse_glb(data)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    scenes = gltf.get("scenes", [])
    if not scenes:
        return []
    scene_idx = gltf.get("scene", 0)
    root_indices = scenes[scene_idx].get("nodes", [])
    ident = [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]
    tris: list[tuple] = []

    def _walk(node_idx: int, parent_m: list[float]) -> None:
        node = nodes[node_idx]
        world = _mat4_mul(parent_m, _node_local_matrix(node))
        if "mesh" in node:
            mesh = meshes[node["mesh"]]
            for prim in mesh.get("primitives", []):
                pos_acc = prim["attributes"]["POSITION"]
                positions = _read_accessor(gltf, bin_chunk, pos_acc)
                if "indices" in prim:
                    indices = _read_accessor(gltf, bin_chunk, prim["indices"])
                else:
                    indices = list(range(len(positions)))
                wpos = []
                for x, y, z in positions:
                    wx = world[0] * x + world[4] * y + world[8] * z + world[12]
                    wy = world[1] * x + world[5] * y + world[9] * z + world[13]
                    wz = world[2] * x + world[6] * y + world[10] * z + world[14]
                    wpos.append((round(wx, decimals), round(wy, decimals), round(wz, decimals)))
                for i in range(0, len(indices) - 2, 3):
                    a, b, c = wpos[indices[i]], wpos[indices[i + 1]], wpos[indices[i + 2]]
                    # Canonicalize cyclic vertex order while preserving winding orientation.
                    rotations = ((a, b, c), (b, c, a), (c, a, b))
                    tris.append(min(rotations))
        for child_idx in node.get("children", []):
            _walk(child_idx, world)

    for r_idx in root_indices:
        _walk(r_idx, ident)
    tris.sort()
    return tris


def _collect_node_names(node) -> list[str]:
    names = [node.name]
    for child in node.children:
        names.extend(_collect_node_names(child))
    return names


def _collect_dict_names(node_dict: dict) -> list[str]:
    names = [node_dict["name"]]
    for child in node_dict.get("children", []):
        names.extend(_collect_dict_names(child))
    return names


@pytest.mark.parametrize("fixture_name", ["instanced_hidden_vff.skp", "instanced_hidden_classic.skp"])
def test_instanced_glb_matches_flat_glb_on_hidden_fixtures(
    tmp_path: pathlib.Path, fixture_name: str
) -> None:
    skp_path = FIXTURES_DIR / fixture_name
    skp = SkpFile.open(str(skp_path))
    skp.parse()

    # build_instanced_scene() itself stays unchanged and still carries hidden nodes.
    inst_scene = skp.build_instanced_scene()
    all_scene_names = _collect_node_names(inst_scene.scene_hierarchy)
    assert "HiddenComp" in all_scene_names
    assert "HiddenGroup" in all_scene_names
    assert "NestedHidden" in all_scene_names
    assert "NestedHiddenGroup" in all_scene_names

    flat_path = tmp_path / "flat.glb"
    inst_path = tmp_path / "inst.glb"
    inst_all_path = tmp_path / "inst_all.glb"

    glb.export(skp, str(flat_path), units="m")
    instanced_glb.export(skp, str(inst_path), units="m")
    instanced_glb.export(skp, str(inst_all_path), units="m", include_hidden=True)

    flat_tris = _extract_glb_world_triangles(flat_path.read_bytes())
    inst_tris = _extract_glb_world_triangles(inst_path.read_bytes())
    inst_all_tris = _extract_glb_world_triangles(inst_all_path.read_bytes())

    assert len(flat_tris) == 12
    assert inst_tris == flat_tris
    assert len(inst_all_tris) == 28

    # Sidecar metadata excludes hidden nodes and hidden-only mesh resources.
    meta = json.loads((tmp_path / "inst_metadata.json").read_text(encoding="utf-8"))
    meta_names = _collect_dict_names(meta["scene_hierarchy"])
    assert "VisibleComp" in meta_names
    assert "VisibleGroup" in meta_names
    assert "VisibleOuter" in meta_names
    assert "NestedVisible" in meta_names
    for hidden_name in ("HiddenComp", "HiddenGroup", "NestedHidden", "NestedHiddenGroup"):
        assert hidden_name not in meta_names
    assert meta["total_mesh_resources"] == 2
    assert len(meta["mesh_resources"]) == 2

    # include_hidden=True sidecar restores all 4 mesh resources and hidden nodes.
    meta_all = json.loads((tmp_path / "inst_all_metadata.json").read_text(encoding="utf-8"))
    meta_all_names = _collect_dict_names(meta_all["scene_hierarchy"])
    assert "HiddenComp" in meta_all_names
    assert "HiddenGroup" in meta_all_names
    assert meta_all["total_mesh_resources"] == 4


def test_cli_instanced_glb_matches_flat_glb_on_hidden_fixture(tmp_path: pathlib.Path) -> None:
    src = FIXTURES_DIR / "instanced_hidden_vff.skp"
    flat_out = tmp_path / "cli_flat.glb"
    inst_out = tmp_path / "cli_inst.glb"
    assert openskp.main(["convert", str(src), str(flat_out)]) == 0
    assert openskp.main(["convert", str(src), str(inst_out), "--instanced"]) == 0
    assert _extract_glb_world_triangles(inst_out.read_bytes()) == _extract_glb_world_triangles(
        flat_out.read_bytes()
    )


@pytest.mark.parametrize("use_vff", [True, False])
def test_hidden_only_materials_and_textures_omitted_across_exporters(
    tmp_path: pathlib.Path, use_vff: bool
) -> None:
    b = create_vff() if use_vff else create()
    vis_png_path = tmp_path / "visible.png"
    hid_png_path = tmp_path / "hidden.png"
    vis_png_path.write_bytes(_make_solid_png(30, 180, 60))
    hid_png_path.write_bytes(_make_solid_png(220, 40, 40))
    vis_mat = b.add_texture_material(
        "VisibleTex", str(vis_png_path), applied_width=10.0, applied_height=10.0, filename="visible.png"
    )
    hid_mat = b.add_texture_material(
        "HiddenTex", str(hid_png_path), applied_width=10.0, applied_height=10.0, filename="hidden.png"
    )

    with b.add_component_definition("VisBox") as vis_def:
        vis_def.add_face(
            [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            material=vis_mat,
            back_material=vis_mat,
        )
    with b.add_component_definition("HidBox") as hid_def:
        hid_def.add_face(
            [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            material=hid_mat,
            back_material=hid_mat,
        )

    b.add_instance(vis_def, name="VisInst")
    b.add_instance(hid_def, name="HidInst", translation=(30.0, 0.0, 0.0), hidden=True)

    skp_path = tmp_path / ("hidden_tex_vff.skp" if use_vff else "hidden_tex_classic.skp")
    b.save(str(skp_path))

    skp = SkpFile.open(str(skp_path))
    skp.parse()

    # 1. Instanced GLB: omits hidden mesh, material, and image by default.
    glb_vis = tmp_path / "vis.glb"
    glb_all = tmp_path / "all.glb"
    instanced_glb.export(skp, str(glb_vis), units="m", textures=True)
    instanced_glb.export(skp, str(glb_all), units="m", textures=True, include_hidden=True)

    gltf_vis, _ = _parse_glb(glb_vis.read_bytes())
    gltf_all, _ = _parse_glb(glb_all.read_bytes())

    assert len(gltf_vis.get("images", [])) == 1
    assert len(gltf_all.get("images", [])) == 2
    assert len(gltf_vis.get("meshes", [])) < len(gltf_all.get("meshes", []))
    vis_mat_names = {m.get("name", "") for m in gltf_vis.get("materials", [])}
    all_mat_names = {m.get("name", "") for m in gltf_all.get("materials", [])}
    assert "HiddenTex" not in vis_mat_names
    assert "HiddenTex" in all_mat_names

    # Flat GLB and default instanced GLB match triangle-for-triangle.
    glb_flat = tmp_path / "flat.glb"
    glb.export(skp, str(glb_flat), units="m", textures=True)
    assert _extract_glb_world_triangles(glb_vis.read_bytes()) == _extract_glb_world_triangles(
        glb_flat.read_bytes()
    )

    # 2. USD: omits hidden prototype, hidden material, and hidden sidecar texture file.
    inst_scene = skp.build_instanced_scene()
    usd_vis = usd.to_usda(inst_scene)
    usd_all = usd.to_usda(inst_scene, include_hidden=True)

    assert "HidBox" not in usd_vis.usda
    assert "HidInst" not in usd_vis.usda
    assert "HiddenTex" not in usd_vis.usda
    assert len(usd_vis.textures) == 1
    assert "HidBox" in usd_all.usda
    assert "HidInst" in usd_all.usda
    assert "HiddenTex" in usd_all.usda
    assert len(usd_all.textures) == 2

    # 3. Fragments: omits hidden node, shell, and material by default.
    pytest.importorskip("flatbuffers")
    from openskp._fragments_fb.Model import Model
    from openskp.export import fragments

    frag_vis_bytes = fragments.to_fragments(inst_scene, raw=True)
    frag_all_bytes = fragments.to_fragments(inst_scene, raw=True, include_hidden=True)

    m_vis = Model.GetRootAsModel(bytearray(frag_vis_bytes), 0)
    m_all = Model.GetRootAsModel(bytearray(frag_all_bytes), 0)
    assert m_vis.LocalIdsLength() == 1
    assert m_vis.Meshes().ShellsLength() == 1
    assert m_vis.Meshes().MaterialsLength() == 1
    assert m_all.LocalIdsLength() == 2
    assert m_all.Meshes().ShellsLength() == 2
    assert m_all.Meshes().MaterialsLength() == 2

    rebuilt_vis = fragments.from_fragments(frag_vis_bytes)
    rebuilt_all = fragments.from_fragments(frag_all_bytes)
    assert [c.name for c in rebuilt_vis.scene_hierarchy.children] == ["VisInst"]
    assert {c.name for c in rebuilt_all.scene_hierarchy.children} == {"VisInst", "HidInst"}


def test_switched_off_tag_stays_visible_like_flat_export(tmp_path: pathlib.Path) -> None:
    b = create_vff()
    off_tag = b.add_layer("OffTag", hidden=True)
    with b.add_component_definition("Tile") as tile:
        tile.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    b.add_instance(tile, name="OnOffTag", layer=off_tag)

    skp_path = tmp_path / "off_tag.skp"
    b.save(str(skp_path))
    skp = SkpFile.open(str(skp_path))
    skp.parse()

    flat_path = tmp_path / "flat.glb"
    inst_path = tmp_path / "inst.glb"
    glb.export(skp, str(flat_path), units="m")
    instanced_glb.export(skp, str(inst_path), units="m")

    flat_tris = _extract_glb_world_triangles(flat_path.read_bytes())
    inst_tris = _extract_glb_world_triangles(inst_path.read_bytes())
    assert len(flat_tris) > 0
    assert inst_tris == flat_tris


def test_far_loose_edges_without_hidden_is_byte_for_byte_identical(tmp_path: pathlib.Path) -> None:
    skp = SkpFile.open(str(FAR_LOOSE_EDGES))
    skp.parse()

    inst_scene = skp.build_instanced_scene()
    # Curve resource origins still match their mesh resources' origins.
    mesh_origin_by_def = {r.definition_id: r.origin for r in inst_scene.mesh_resources}
    for cres in inst_scene.curve_resources:
        if cres.definition_id in mesh_origin_by_def:
            assert cres.origin == mesh_origin_by_def[cres.definition_id]

    glb_default = tmp_path / "far_default.glb"
    glb_include = tmp_path / "far_include.glb"
    glb_flat = tmp_path / "far_flat.glb"

    instanced_glb.export(skp, str(glb_default), units="m")
    instanced_glb.export(skp, str(glb_include), units="m", include_hidden=True)
    glb.export(skp, str(glb_flat), units="m")

    assert glb_default.read_bytes() == glb_include.read_bytes()
    assert _extract_glb_world_triangles(glb_default.read_bytes()) == _extract_glb_world_triangles(
        glb_flat.read_bytes()
    )

    # USD byte-for-byte identical when there are no hidden nodes.
    assert usd.to_usda(inst_scene) == usd.to_usda(inst_scene, include_hidden=True)

    # Fragments byte-for-byte identical when there are no hidden nodes.
    pytest.importorskip("flatbuffers")
    from openskp.export import fragments

    assert fragments.to_fragments(inst_scene, raw=True) == fragments.to_fragments(
        inst_scene, raw=True, include_hidden=True
    )


def test_all_hidden_model_exports_cleanly(tmp_path: pathlib.Path) -> None:
    b = create_vff()
    with b.add_component_definition("OnlyHidden") as d:
        d.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)])
    b.add_instance(d, name="Gone", hidden=True)

    skp_path = tmp_path / "all_hidden.skp"
    b.save(str(skp_path))
    skp = SkpFile.open(str(skp_path))
    skp.parse()

    out_glb = tmp_path / "empty.glb"
    instanced_glb.export(skp, str(out_glb), units="m")
    assert _extract_glb_world_triangles(out_glb.read_bytes()) == []
    meta = json.loads((tmp_path / "empty_metadata.json").read_text(encoding="utf-8"))
    assert meta["total_mesh_resources"] == 0
    assert meta["bounds"] is None

    inst_scene = skp.build_instanced_scene()
    doc = usd.to_usda(inst_scene)
    assert 'class "_Prototypes"' not in doc.usda
    assert "Gone" not in doc.usda

    pytest.importorskip("flatbuffers")
    from openskp._fragments_fb.Model import Model
    from openskp.export import fragments

    frag_bytes = fragments.to_fragments(inst_scene, raw=True)
    m = Model.GetRootAsModel(bytearray(frag_bytes), 0)
    assert m.LocalIdsLength() == 0
    assert m.Meshes().ShellsLength() == 0
