"""Tests for OpenUSD ASCII (``.usda``) export (``openskp.export.usd``, #731)."""

from __future__ import annotations

import pathlib
import re

import pytest

import openskp
from openskp import SkpFile, create, create_vff
from openskp.export import usd

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAIR_AND_TABLE = (
    REPO_ROOT / "examples" / "web-viewer" / "samples" / "chair_and_table.skp"
)


def _add_box(target, dx: float, dy: float, dz: float, *, material=None) -> None:
    faces = [
        [(0.0, 0.0, 0.0), (0.0, dy, 0.0), (dx, dy, 0.0), (dx, 0.0, 0.0)],
        [(0.0, 0.0, dz), (dx, 0.0, dz), (dx, dy, dz), (0.0, dy, dz)],
        [(0.0, 0.0, 0.0), (dx, 0.0, 0.0), (dx, 0.0, dz), (0.0, 0.0, dz)],
        [(0.0, dy, 0.0), (0.0, dy, dz), (dx, dy, dz), (dx, dy, 0.0)],
        [(0.0, 0.0, 0.0), (0.0, 0.0, dz), (0.0, dy, dz), (0.0, dy, 0.0)],
        [(dx, 0.0, 0.0), (dx, dy, 0.0), (dx, dy, dz), (dx, 0.0, dz)],
    ]
    for pts in faces:
        target.add_face(pts, material=material)


@pytest.mark.parametrize("use_vff", [False, True])
def test_instanced_usda_references_and_preview_surface(
    tmp_path: pathlib.Path, use_vff: bool
) -> None:
    b = create_vff() if use_vff else create()
    wood = b.add_material("Oak", (180, 120, 60))
    glass = b.add_material("Glass", (160, 210, 240), opacity=0.4)
    with b.add_component_definition("Cube") as cube:
        _add_box(cube, 10.0, 10.0, 10.0, material=wood)
    b.add_instance(cube, translation=(0.0, 0.0, 0.0), name="CubeA")
    b.add_instance(cube, translation=(30.0, 0.0, 0.0), name="CubeB")
    b.add_instance(cube, translation=(0.0, 30.0, 0.0), material=glass, name="CubeGlass")

    skp_path = tmp_path / ("cubes_vff.skp" if use_vff else "cubes_classic.skp")
    skp_path.write_bytes(b.to_bytes())

    doc = usd.to_usda(skp_path)
    text = doc.usda

    assert text.startswith("#usda 1.0\n")
    assert 'defaultPrim = "World"' in text
    assert "metersPerUnit = 1" in text
    assert 'upAxis = "Y"' in text
    assert 'class "_Prototypes"' in text
    assert 'uniform token info:id = "UsdPreviewSurface"' in text
    assert "float inputs:opacity = 0.4" in text

    # CubeA and CubeB share the exact same prototype reference
    refs = re.findall(r"prepend references = <(/World/_Prototypes/[^>]+)>", text)
    assert len(refs) == 3
    assert len(set(refs)) <= 2
    assert text.count("instanceable = true") == 3

    # 30 inches = 0.762 m appears in CubeB's USD row-vector transform row 3
    assert "(0.762, 0, 0, 1)" in text

    # Balanced braces
    assert text.count("{") == text.count("}")

    # Deterministic repeated serialization
    assert doc.usda == usd.to_usda(skp_path).usda


def test_textured_model_writes_usd_uv_texture_and_sidecar_files(
    tmp_path: pathlib.Path,
) -> None:
    out_usda = tmp_path / "capilla" / "capilla.usda"
    written = usd.export(FIXTURES / "capilla_quiroz_v17.skp", out_usda)
    assert written == out_usda
    text = out_usda.read_text(encoding="utf-8")

    assert 'uniform token info:id = "UsdUVTexture"' in text
    assert 'uniform token info:id = "UsdPrimvarReader_float2"' in text
    assert 'token inputs:sourceColorSpace = "sRGB"' in text
    assert "primvars:st" in text

    tex_refs = re.findall(r"asset inputs:file = @\./([^@]+)@", text)
    assert len(tex_refs) > 0
    for rel in tex_refs:
        img = out_usda.parent / rel
        assert img.is_file() and img.stat().st_size > 0

    # textures=False omits UsdUVTexture and writes no texture files
    doc_no_tex = usd.to_usda(FIXTURES / "capilla_quiroz_v17.skp", textures=False)
    assert "UsdUVTexture" not in doc_no_tex.usda
    assert doc_no_tex.textures == {}


def test_baked_scene_export_and_real_instanced_fixture(tmp_path: pathlib.Path) -> None:
    skp = SkpFile.open(CHAIR_AND_TABLE)
    baked_doc = usd.to_usda(skp.build_scene())
    assert baked_doc.usda.startswith("#usda 1.0\n")
    assert 'class "_Prototypes"' not in baked_doc.usda
    assert 'def Mesh "' in baked_doc.usda
    assert baked_doc.usda.count("{") == baked_doc.usda.count("}")

    inst_out = tmp_path / "chair_and_table.usda"
    rc = openskp.main(["convert", str(CHAIR_AND_TABLE), str(inst_out)])
    assert rc == 0
    inst_text = inst_out.read_text(encoding="utf-8")
    assert 'class "_Prototypes"' in inst_text
    assert "prepend references = </World/_Prototypes/" in inst_text
    assert inst_text.count("{") == inst_text.count("}")


def test_far_from_origin_instanced_root_and_baked_preserve_precision(
    tmp_path: pathlib.Path,
) -> None:
    in_per_m = 1.0 / 0.0254

    # 1. Far root loose geometry at X = 1,000 m + top-level Inner component at X = 0 m
    b_root = create()
    with b_root.add_component_definition("Inner") as inner:
        _add_box(inner, in_per_m, in_per_m, in_per_m)
    x0 = 1000.0 * in_per_m
    x1 = 1001.0 * in_per_m
    y1 = in_per_m
    z1 = in_per_m
    for pts in [
        [(x0, 0.0, 0.0), (x0, y1, 0.0), (x1, y1, 0.0), (x1, 0.0, 0.0)],
        [(x0, 0.0, z1), (x1, 0.0, z1), (x1, y1, z1), (x0, y1, z1)],
        [(x0, 0.0, 0.0), (x1, 0.0, 0.0), (x1, 0.0, z1), (x0, 0.0, z1)],
        [(x0, y1, 0.0), (x0, y1, z1), (x1, y1, z1), (x1, y1, 0.0)],
        [(x0, 0.0, 0.0), (x0, 0.0, z1), (x0, y1, z1), (x0, y1, 0.0)],
        [(x1, 0.0, 0.0), (x1, y1, 0.0), (x1, y1, z1), (x1, 0.0, z1)],
    ]:
        b_root.add_face(pts)
    b_root.add_instance(inner, name="Inner")
    p_root = tmp_path / "far_root.skp"
    p_root.write_bytes(b_root.to_bytes())

    doc_root = usd.to_usda(p_root)
    # Scene Xform carries root_node.matrix (+1000 m) while Inner cancels it (-1000 m)
    assert "(1000, 0, 0, 1)" in doc_root.usda
    assert "(-1000, 0, 0, 1)" in doc_root.usda
    assert doc_root.usda.count("{") == doc_root.usda.count("}")

    # 2. Baked 3,000 km box keeps float32 points local and puts origin in double3 xformOp:translate
    b_far = create()
    fx0 = 3_000_000.0 * in_per_m
    fx1 = 3_000_001.0 * in_per_m
    for pts in [
        [(fx0, 0.0, 0.0), (fx0, y1, 0.0), (fx1, y1, 0.0), (fx1, 0.0, 0.0)],
        [(fx0, 0.0, z1), (fx1, 0.0, z1), (fx1, y1, z1), (fx0, y1, z1)],
    ]:
        b_far.add_face(pts)
    p_far = tmp_path / "far_baked.skp"
    p_far.write_bytes(b_far.to_bytes())

    baked_scene = SkpFile.open(p_far).build_scene()
    doc_baked = usd.to_usda(baked_scene)
    assert "double3 xformOp:translate = (3000000, 0, 0)" in doc_baked.usda
    assert 'uniform token[] xformOpOrder = ["xformOp:translate"]' in doc_baked.usda
    assert doc_baked.usda.count("{") == doc_baked.usda.count("}")


def test_double_sided_for_unpainted_vs_distinct_front_back_and_texture_dir(
    tmp_path: pathlib.Path,
) -> None:
    b = create()
    red = b.add_material("Red", (200, 40, 40))
    blue = b.add_material("Blue", (40, 40, 200))
    # Distinct front/back materials -> emitted as two single-sided meshes (doubleSided = 0)
    b.add_face(
        [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
        material=red,
        back_material=blue,
    )
    p_two = tmp_path / "two_sided_diff.skp"
    p_two.write_bytes(b.to_bytes())
    doc_two = usd.to_usda(p_two)
    assert "bool doubleSided = 0" in doc_two.usda
    assert "bool doubleSided = 1" not in doc_two.usda

    # Unpainted face -> unpainted_back omitted, front stays doubleSided = 1
    b_unp = create()
    b_unp.add_face(
        [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]
    )
    p_unp = tmp_path / "unpainted.skp"
    p_unp.write_bytes(b_unp.to_bytes())
    doc_unp = usd.to_usda(p_unp)
    assert "bool doubleSided = 1" in doc_unp.usda

    # Windows-style backslash texture_dir normalizes cleanly; invalid chars raise ValueError
    doc_win_dir = usd.to_usda(
        FIXTURES / "capilla_quiroz_v17.skp", texture_dir=r"assets\tex"
    )
    assert "@./assets/tex/tex_" in doc_win_dir.usda
    assert 'string inputs:varname = "st"' in doc_win_dir.usda

    with pytest.raises(ValueError, match="texture_dir"):
        usd.to_usda(FIXTURES / "capilla_quiroz_v17.skp", texture_dir="bad@dir")
