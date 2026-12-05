from pathlib import Path
import openskp

TESTS_DIR = Path(__file__).resolve().parent


def _test_two_cube_file(filename: str):
    skp_path = TESTS_DIR / filename
    if not skp_path.exists():
        return

    model = openskp.load(str(skp_path))
    qft_def = next(d for d in model.definitions.values() if d.name == "QFT_Quad_Cube")
    soft_def = next(d for d in model.definitions.values() if d.name == "SoftenSmooth_Cube")

    qft_diags = [e for e in qft_def.edges.values() if e.soft and e.smooth and not e.casts_shadows]
    soft_diags = [e for e in soft_def.edges.values() if e.soft and e.smooth and e.casts_shadows]

    assert len(qft_diags) == 6
    assert len(soft_diags) == 6
    assert all(e.casts_shadows for e in soft_def.edges.values())

    scene = openskp.build_instanced_scene(str(skp_path))
    res_by_name = {r.definition_name: r for r in scene.mesh_resources}

    assert len(res_by_name["QFT_Quad_Cube"].qft_diagonals) == 6
    assert len(res_by_name["SoftenSmooth_Cube"].qft_diagonals) == 0


def test_qft_vs_soften_smooth_vff_2023():
    _test_two_cube_file("openskptestcube_1_2023.skp")


def test_qft_vs_soften_smooth_classic_2020():
    _test_two_cube_file("openskptestcube_1_2020.skp")
