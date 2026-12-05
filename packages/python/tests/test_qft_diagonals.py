from pathlib import Path
import openskp

TESTS_DIR = Path(__file__).resolve().parent


def _test_two_cube_file(filename: str):
    skp_path = TESTS_DIR / filename
    assert skp_path.exists(), f"Missing test fixture: {skp_path}"

    skp = openskp.SkpFile.open(str(skp_path))
    model = skp.parse()
    defs = model.definitions.values() if isinstance(model.definitions, dict) else model.definitions
    qft_def = next(d for d in defs if d.name == "QFT_Quad_Cube")
    soft_def = next(d for d in defs if d.name == "SoftenSmooth_Cube")

    qft_edges = qft_def.edges.values() if isinstance(qft_def.edges, dict) else qft_def.edges
    soft_edges = soft_def.edges.values() if isinstance(soft_def.edges, dict) else soft_def.edges

    qft_diags = [e for e in qft_edges if e.soft and e.smooth and not e.casts_shadows]
    soft_diags = [e for e in soft_edges if e.soft and e.smooth and e.casts_shadows]

    assert len(qft_diags) == 6
    assert len(soft_diags) == 6
    assert all(e.casts_shadows for e in soft_edges)

    scene = skp.build_instanced_scene()
    res_by_name = {r.definition_name: r for r in scene.mesh_resources}

    assert len(res_by_name["QFT_Quad_Cube"].qft_diagonals) == 6
    assert len(res_by_name["SoftenSmooth_Cube"].qft_diagonals) == 0


def test_qft_vs_soften_smooth_vff_2023():
    _test_two_cube_file("openskptestcube_1_2023.skp")


def test_qft_vs_soften_smooth_classic_2020():
    _test_two_cube_file("openskptestcube_1_2020.skp")
