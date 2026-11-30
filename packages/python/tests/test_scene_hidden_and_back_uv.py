"""Cross-version ground-truth tests for hidden entities (#749) and back-side
texture placement (#750) across ``build_scene`` and ``build_instanced_scene``
(#754).

Verifies all three SketchUpAPI-authored fixtures (classic 2017, classic 2020,
and 2021+ VFF) and matching ``create()`` / ``create_vff()`` writer outputs:
1. A hidden face next to a visible one;
2. A hidden component instance;
3. A hidden group;
4. A hidden instance inside a visible one and a visible one inside a hidden one;
5. A definition with a hidden face placed twice;
6. A face with one texture on both sides and the back positioned differently
   (shifted and scaled);
7. The same with identical placements (stays one double-sided set);
8. A face with a positioned texture on the front and no material on the back,
   inside an instance painted with that same texture (front keeps its own
   positioned UVs; back uses the inherited texture's unpositioned tile UVs).
"""

from __future__ import annotations

from pathlib import Path
import struct
import zlib

import pytest

from openskp import SkpFile
from openskp.create import create
from openskp.create_vff import create as create_vff

FIXTURES = Path(__file__).parent / "fixtures"
SDK_FIXTURES = (
    "sdk_scene_hidden_back_uv_2017.skp",
    "sdk_scene_hidden_back_uv_2020.skp",
    "sdk_scene_hidden_back_uv_2021.skp",
)
INCH = 0.0254


def _make_png_4x4() -> bytes:
    palette = [(210, 70, 50), (60, 150, 210), (80, 180, 90), (220, 180, 60)]
    rows = []
    for y in range(4):
        row = bytearray([0])
        for x in range(4):
            q = (1 if x >= 2 else 0) + (2 if y >= 2 else 0)
            row.extend(palette[q])
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _baked_tris_by_z(scene) -> dict[int, int]:
    out: dict[int, int] = {}
    for prim in scene.glb_primitives:
        for t in range(len(prim.indices) // 3):
            vi = prim.indices[3 * t]
            z = round(prim.positions[3 * vi + 1] / INCH)
            out[z] = out.get(z, 0) + 1
    return out


def _baked_textured_at_z(scene, z_target: int):
    front_uvs: dict[tuple[int, int], tuple[float, float]] = {}
    back_uvs: dict[tuple[int, int], tuple[float, float]] = {}
    front_tris = 0
    back_tris = 0
    ds_tris = 0
    for prim in scene.glb_primitives:
        mat = scene.gltf_materials[prim.material_index]
        if mat.get("name") != "SignTex":
            continue
        ds = bool(mat.get("doubleSided"))
        back_set = set(prim.back_triangles)
        for t in range(len(prim.indices) // 3):
            vi0 = prim.indices[3 * t]
            if round(prim.positions[3 * vi0 + 1] / INCH) != z_target:
                continue
            is_back = t in back_set
            if ds:
                ds_tris += 1
            if is_back:
                back_tris += 1
            else:
                front_tris += 1
            target = back_uvs if is_back else front_uvs
            for k in range(3):
                vi = prim.indices[3 * t + k]
                x = round(prim.positions[3 * vi] / INCH)
                y = round(-prim.positions[3 * vi + 2] / INCH)
                target[(x, y)] = (round(float(prim.uvs[2 * vi]), 4), round(float(prim.uvs[2 * vi + 1]), 4))
    return front_tris, back_tris, ds_tris, front_uvs, back_uvs


def _instanced_resource_uvs(instanced, res_id: str):
    res = next(r for r in instanced.mesh_resources if r.id == res_id)
    front_uvs: dict[tuple[int, int], tuple[float, float]] = {}
    back_uvs: dict[tuple[int, int], tuple[float, float]] = {}
    front_tris = 0
    back_tris = 0
    ds_tris = 0
    for prim in res.primitives:
        mat = instanced.gltf_materials[prim.material_index]
        ds = bool(mat.get("doubleSided"))
        back_set = set(prim.back_triangles)
        for t in range(len(prim.indices) // 3):
            is_back = t in back_set
            if ds:
                ds_tris += 1
            if is_back:
                back_tris += 1
            else:
                front_tris += 1
            target = back_uvs if is_back else front_uvs
            for k in range(3):
                vi = prim.indices[3 * t + k]
                x = round(prim.positions[3 * vi] / INCH)
                y = round(-prim.positions[3 * vi + 2] / INCH)
                target[(x, y)] = (round(float(prim.uvs[2 * vi]), 4), round(float(prim.uvs[2 * vi + 1]), 4))
    return front_tris, back_tris, ds_tris, front_uvs, back_uvs


def _quad(x0: float, y0: float, z0: float):
    return [(x0, y0, z0), (x0 + 10.0, y0, z0), (x0 + 10.0, y0 + 10.0, z0), (x0, y0 + 10.0, z0)]


def _build_writer_model(tmp_path: Path, factory, tag: str) -> SkpFile:
    tex_path = tmp_path / "tex.png"
    tex_path.write_bytes(_make_png_4x4())
    b = factory()
    sign_tex = b.add_texture_material("SignTex", str(tex_path), 10.0, 20.0, filename="tex.png")

    with b.add_component_definition("HiddenCompDef") as d:
        d.add_face(_quad(0.0, 0.0, 1.0))
    with b.add_group("HiddenGroup", translation=(60.0, 0.0, 39.0), hidden=True) as g:
        g.add_face(_quad(0.0, 0.0, 1.0))
    with b.add_component_definition("NestedLeafDef") as leaf:
        leaf.add_face(_quad(0.0, 0.0, 1.0))
    with b.add_component_definition("OuterWithHiddenChildDef") as ov:
        ov.add_instance(leaf, name="InnerHiddenInst", hidden=True)
    with b.add_component_definition("OuterWithVisibleChildDef") as oh:
        oh.add_instance(leaf, name="InnerVisibleInst", hidden=False)
    with b.add_component_definition("MixedFacesDef") as md:
        md.add_face(_quad(0.0, 0.0, 1.0))
        md.add_face(_quad(0.0, 0.0, 6.0), hidden=True)
    with b.add_component_definition("InheritedBackDef") as idf:
        idf.add_face(
            _quad(0.0, 0.0, 1.0),
            material=sign_tex,
            front_uv=[
                ((0.0, 0.0, 1.0), (0.3, 0.4)),
                ((10.0, 0.0, 1.0), (2.3, 0.4)),
                ((0.0, 10.0, 1.0), (0.3, 1.9)),
            ],
        )

    b.add_face(_quad(0.0, 0.0, 10.0))
    b.add_face(_quad(20.0, 0.0, 20.0), hidden=True)
    b.add_instance(d, name="HiddenCompInst", translation=(40.0, 0.0, 29.0), hidden=True)
    b.add_instance(ov, name="VisibleOuterInst", translation=(80.0, 0.0, 49.0), hidden=False)
    b.add_instance(oh, name="HiddenOuterInst", translation=(100.0, 0.0, 59.0), hidden=True)
    b.add_instance(md, name="MixedCopyA", translation=(120.0, 0.0, 69.0))
    b.add_instance(md, name="MixedCopyB", translation=(140.0, 0.0, 79.0))
    b.add_face(
        _quad(160.0, 0.0, 90.0),
        material=sign_tex,
        back_material=sign_tex,
        front_uv=[
            ((160.0, 0.0, 90.0), (0.0, 0.0)),
            ((170.0, 0.0, 90.0), (1.0, 0.0)),
            ((160.0, 10.0, 90.0), (0.0, 0.5)),
        ],
        back_uv=[
            ((160.0, 0.0, 90.0), (0.25, 0.15)),
            ((170.0, 0.0, 90.0), (2.25, 0.15)),
            ((160.0, 10.0, 90.0), (0.25, 1.65)),
        ],
    )
    same_pins = [
        ((180.0, 0.0, 100.0), (0.1, 0.2)),
        ((190.0, 0.0, 100.0), (1.1, 0.2)),
        ((180.0, 10.0, 100.0), (0.1, 1.2)),
    ]
    b.add_face(
        _quad(180.0, 0.0, 100.0),
        material=sign_tex,
        back_material=sign_tex,
        front_uv=same_pins,
        back_uv=same_pins,
    )
    b.add_instance(idf, name="PaintedParentInst", translation=(200.0, 0.0, 109.0), material=sign_tex)

    out = tmp_path / f"writer_{tag}.skp"
    out.write_bytes(b.to_bytes())
    return SkpFile.open(str(out))


def _assert_ground_truth(skp: SkpFile) -> None:
    baked = skp.build_scene()
    assert _baked_tris_by_z(baked) == {10: 4, 70: 4, 80: 4, 90: 4, 100: 2, 110: 4}
    top_baked = {n.name: n for n in baked.scene_hierarchy.children}
    assert set(top_baked) == {"VisibleOuterInst", "MixedCopyA", "MixedCopyB", "PaintedParentInst"}
    assert top_baked["VisibleOuterInst"].children == []

    # Case 6: two-sided textured face with shifted & scaled back
    ft6, bt6, ds6, fuv6, buv6 = _baked_textured_at_z(baked, 90)
    assert (ft6, bt6, ds6) == (2, 2, 0)
    assert fuv6 == {(160, 0): (0.0, 0.0), (170, 0): (1.0, 0.0), (170, 10): (1.0, 0.5), (160, 10): (0.0, 0.5)}
    assert buv6 == {(160, 0): (0.25, 0.15), (170, 0): (2.25, 0.15), (170, 10): (2.25, 1.65), (160, 10): (0.25, 1.65)}

    # Case 7: identical placement on both sides stays one double-sided set
    ft7, bt7, ds7, fuv7, buv7 = _baked_textured_at_z(baked, 100)
    assert (ft7, bt7, ds7) == (2, 0, 2)
    assert fuv7 == {(180, 0): (0.1, 0.2), (190, 0): (1.1, 0.2), (190, 10): (1.1, 1.2), (180, 10): (0.1, 1.2)}
    assert buv7 == {}

    # Case 8: positioned front texture, no own back material, inside painted instance
    ft8, bt8, ds8, fuv8, buv8 = _baked_textured_at_z(baked, 110)
    assert (ft8, bt8, ds8) == (2, 2, 0)
    assert fuv8 == {(200, 0): (0.3, 0.4), (210, 0): (2.3, 0.4), (210, 10): (2.3, 1.9), (200, 10): (0.3, 1.9)}
    assert buv8 == {(200, 0): (0.0, 0.0), (210, 0): (1.0, 0.0), (210, 10): (1.0, 0.5), (200, 10): (0.0, 0.5)}

    # include_hidden=True brings back all 7 hidden quads (z = 20, 30, 40, 50, 60, 75, 85)
    baked_all = skp.build_scene(include_hidden=True)
    assert _baked_tris_by_z(baked_all) == {
        10: 4, 20: 4, 30: 4, 40: 4, 50: 4, 60: 4,
        70: 4, 75: 4, 80: 4, 85: 4, 90: 4, 100: 2, 110: 4,
    }
    top_all = {n.name: n for n in baked_all.scene_hierarchy.children}
    assert {"HiddenCompInst", "HiddenGroup", "HiddenOuterInst"}.issubset(top_all)
    assert [c.name for c in top_all["VisibleOuterInst"].children] == ["InnerHiddenInst"]
    assert [c.name for c in top_all["HiddenOuterInst"].children] == ["InnerVisibleInst"]

    # Instanced: hidden placements remain nodes with hidden=True; hidden faces inside meshes are omitted
    inst = skp.build_instanced_scene()
    top_inst = {n.name: n for n in inst.scene_hierarchy.children}
    assert top_inst["HiddenCompInst"].hidden is True
    assert top_inst["HiddenGroup"].hidden is True
    assert top_inst["VisibleOuterInst"].hidden is False
    assert top_inst["VisibleOuterInst"].children[0].name == "InnerHiddenInst"
    assert top_inst["VisibleOuterInst"].children[0].hidden is True
    assert top_inst["HiddenOuterInst"].hidden is True
    assert top_inst["HiddenOuterInst"].children[0].name == "InnerVisibleInst"
    assert top_inst["HiddenOuterInst"].children[0].hidden is False

    assert top_inst["MixedCopyA"].mesh_resource_id == top_inst["MixedCopyB"].mesh_resource_id
    mixed_res = next(r for r in inst.mesh_resources if r.id == top_inst["MixedCopyA"].mesh_resource_id)
    assert sum(len(p.indices) // 3 for p in mixed_res.primitives) == 4
    root_res = next(r for r in inst.mesh_resources if r.id == inst.scene_hierarchy.mesh_resource_id)
    assert sum(len(p.indices) // 3 for p in root_res.primitives) == 10

    ift8, ibt8, ids8, ifuv8, ibuv8 = _instanced_resource_uvs(inst, top_inst["PaintedParentInst"].mesh_resource_id)
    assert (ift8, ibt8, ids8) == (2, 2, 0)
    assert ifuv8 == {(0, 0): (0.3, 0.4), (10, 0): (2.3, 0.4), (10, 10): (2.3, 1.9), (0, 10): (0.3, 1.9)}
    assert ibuv8 == {(0, 0): (0.0, 0.0), (10, 0): (1.0, 0.0), (10, 10): (1.0, 0.5), (0, 10): (0.0, 0.5)}

    inst_all = skp.build_instanced_scene(include_hidden=True)
    top_inst_all = {n.name: n for n in inst_all.scene_hierarchy.children}
    mixed_res_all = next(r for r in inst_all.mesh_resources if r.id == top_inst_all["MixedCopyA"].mesh_resource_id)
    assert sum(len(p.indices) // 3 for p in mixed_res_all.primitives) == 8
    root_res_all = next(r for r in inst_all.mesh_resources if r.id == inst_all.scene_hierarchy.mesh_resource_id)
    assert sum(len(p.indices) // 3 for p in root_res_all.primitives) == 14


@pytest.mark.parametrize("fixture_name", SDK_FIXTURES)
def test_sdk_ground_truth_fixtures(fixture_name: str) -> None:
    _assert_ground_truth(SkpFile.open(str(FIXTURES / fixture_name)))


@pytest.mark.parametrize("factory,tag", [(create, "classic"), (create_vff, "vff")])
def test_writer_roundtrip_matches_ground_truth(tmp_path: Path, factory, tag: str) -> None:
    _assert_ground_truth(_build_writer_model(tmp_path, factory, tag))
