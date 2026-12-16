"""Instanced scene building (openskp#200, ported from TypeScript's
``buildInstancedScene()``/``toInstancedGLB()``).

The strongest correctness evidence available: run BOTH builders over the
repository's real .skp fixtures and require that flattening the instanced
result reproduces the baked builder's world-space triangles exactly. This
covers, on genuine files, everything a synthetic test would cover
piecewise - nested groups/components, instance-painted materials, layers,
front/back materials, textures, holes, mirrored transforms - because
whatever those files happen to contain has to come out the same either way.
"""

import json
import os
import struct

import pytest

from openskp import SkpFile
from openskp.export import glb, instanced_glb

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "fixtures")

# One modern VFF container plus two legacy MFC ones, so both parse paths
# feed the instanced builder here too.
FIXTURES = [
    "SU_File.skp",
    "Untitled.skp",
    "capilla_quiroz_v17.skp",
    "gondola_v20.skp",
    "single_material_v17.skp",
]

# Float32 round-off only, same tolerance and justification as the
# TypeScript reference: the baked path transforms in float64 then stores
# the world-space result as float32; the instanced path stores the
# local-space value as float32 and transforms afterwards. Both are
# single-rounding-step correct, but round at different moments, so a
# coordinate can land one float32 ulp apart between them.
_TOLERANCE = 1e-5


def _mul4(a, b):
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + row] * b[col * 4 + k]
            out[col * 4 + row] = s
    return tuple(out)


def _apply_matrix(m, p):
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


_IDENTITY4 = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)


def _flatten_instanced(scene):
    """Walk the instanced tree, composing node transforms, and emit every
    triangle in world space - i.e. reconstruct what build_scene() bakes.
    Test-only: the whole point of the instanced output is to avoid
    materialising this."""
    by_id = {r.id: r for r in scene.mesh_resources}
    out = []

    def visit(node, parent_matrix):
        world = _mul4(parent_matrix, node.matrix)
        if node.mesh_resource_id is not None:
            res = by_id.get(node.mesh_resource_id)
            if res:
                # Column-major upper-left 3x3 determinant: a mirrored world
                # transform reverses triangle winding in glTF, matching
                # build_scene()'s baked flip.
                world_det = (
                    world[0] * (world[5] * world[10] - world[6] * world[9])
                    - world[4] * (world[1] * world[10] - world[2] * world[9])
                    + world[8] * (world[1] * world[6] - world[2] * world[5])
                )
                mirrored = world_det < 0.0
                for prim in res.primitives:
                    for i in range(0, len(prim.indices), 3):
                        tri = []
                        for k in range(3):
                            vi = prim.indices[i + k]
                            tri.append(_apply_matrix(world, (
                                prim.positions[vi * 3],
                                prim.positions[vi * 3 + 1],
                                prim.positions[vi * 3 + 2],
                            )))
                        if mirrored:
                            out.append((tri[0], tri[2], tri[1], prim.material_index))
                        else:
                            out.append((tri[0], tri[1], tri[2], prim.material_index))
        for child in node.children:
            visit(child, world)

    visit(scene.scene_hierarchy, _IDENTITY4)
    return out


def _flatten_baked(scene):
    out = []
    for prim in scene.glb_primitives:
        for i in range(0, len(prim.indices), 3):
            tri = []
            for k in range(3):
                vi = prim.indices[i + k]
                tri.append((prim.positions[vi * 3], prim.positions[vi * 3 + 1], prim.positions[vi * 3 + 2]))
            out.append((tri[0], tri[1], tri[2], prim.material_index))
    return out


def _instanced_buffer_bytes(scene) -> int:
    total = 0
    for r in scene.mesh_resources:
        for p in r.primitives:
            total += (
                len(p.positions) * 4 + len(p.normals) * 4 + len(p.uvs) * 4 + len(p.indices) * 4
            )
    return total


def _baked_buffer_bytes(scene) -> int:
    total = 0
    for p in scene.glb_primitives:
        total += len(p.positions) * 4 + len(p.normals) * 4 + len(p.uvs) * 4 + len(p.indices) * 4
    return total


def _compare_triangles_in_order(actual, expected, actual_materials, expected_materials, tolerance=_TOLERANCE):
    """Compare two triangle sets IN ORDER, with a numeric tolerance and
    materials matched by CONTENT rather than index (both paths build the
    same glTF material table but allocate into it in their own encounter
    order). Both builders walk the same instance tree in the same order and
    group faces by the same rule, so the k-th triangle of one corresponds to
    the k-th triangle of the other - a set/nearest-neighbour comparison
    would happily pair a triangle with the wrong coincident twin instead."""
    worst_delta = 0.0
    first_mismatch = None
    material_mismatches = 0

    n = min(len(actual), len(expected))
    for i in range(n):
        a = actual[i]
        e = expected[i]

        a_mat = json.dumps(actual_materials[a[3]], sort_keys=True)
        e_mat = json.dumps(expected_materials[e[3]], sort_keys=True)
        if a_mat != e_mat:
            material_mismatches += 1
            if first_mismatch is None:
                first_mismatch = f"triangle {i}: material {a_mat} != {e_mat}"

        for pa, pe in zip(a[:3], e[:3]):
            for k in range(3):
                d = abs(pa[k] - pe[k])
                if d > worst_delta:
                    worst_delta = d
                if d > tolerance and first_mismatch is None:
                    first_mismatch = f"triangle {i}: coordinate delta {d:.3e} ({pa} vs {pe})"

    return worst_delta, first_mismatch, material_mismatches


def _walk_metadata_parity(baked_node, instanced_node):
    assert instanced_node.name == baked_node.name
    assert instanced_node.definition_name == baked_node.definition_name
    assert instanced_node.layer == baked_node.layer
    assert instanced_node.position_mm == baked_node.position_mm
    assert instanced_node.properties == baked_node.properties
    assert len(instanced_node.children) == len(baked_node.children)
    for b_child, i_child in zip(baked_node.children, instanced_node.children):
        _walk_metadata_parity(b_child, i_child)


@pytest.mark.parametrize("fixture_name", FIXTURES)
def test_reproduces_build_scenes_world_space_triangles(fixture_name):
    baked = SkpFile.open(os.path.join(FIXTURES_DIR, fixture_name))
    baked.parse()
    baked_scene = baked.build_scene()

    instanced = SkpFile.open(os.path.join(FIXTURES_DIR, fixture_name))
    instanced.parse()
    instanced_scene = instanced.build_instanced_scene()

    baked_tris = _flatten_baked(baked_scene)
    instanced_tris = _flatten_instanced(instanced_scene)

    assert len(instanced_tris) == len(baked_tris)

    worst_delta, first_mismatch, material_mismatches = _compare_triangles_in_order(
        instanced_tris, baked_tris, instanced_scene.gltf_materials, baked_scene.gltf_materials
    )

    assert first_mismatch is None, first_mismatch
    assert material_mismatches == 0
    assert worst_delta < _TOLERANCE


@pytest.mark.parametrize("fixture_name", FIXTURES)
def test_never_stores_more_geometry_than_the_baked_path(fixture_name):
    path = os.path.join(FIXTURES_DIR, fixture_name)
    baked = SkpFile.open(path)
    baked.parse()
    instanced = SkpFile.open(path)
    instanced.parse()

    baked_bytes = _baked_buffer_bytes(baked.build_scene())
    instanced_bytes = _instanced_buffer_bytes(instanced.build_instanced_scene())

    # Equal when nothing repeats; strictly smaller once anything does.
    assert instanced_bytes <= baked_bytes


@pytest.mark.parametrize("fixture_name", FIXTURES)
def test_resolves_the_same_layers_and_dynamic_properties_per_node(fixture_name):
    path = os.path.join(FIXTURES_DIR, fixture_name)
    baked = SkpFile.open(path)
    baked.parse()
    instanced = SkpFile.open(path)
    instanced.parse()

    baked_scene = baked.build_scene()
    instanced_scene = instanced.build_instanced_scene()

    # Walk both trees in lockstep: the instance walk order is identical, so
    # a divergence in metadata shows up as a mismatch here.
    _walk_metadata_parity(baked_scene.scene_hierarchy, instanced_scene.scene_hierarchy)


def _flatten_instanced_curves(scene):
    """Walk the instanced tree, composing node transforms, and emit every
    curve run's points in world space - the loose-edge counterpart of
    _flatten_instanced above, reconstructing what build_scene()'s
    curve_sets bakes."""
    by_id = {r.id: r for r in scene.curve_resources}
    out = []

    def visit(node, parent_matrix):
        world = _mul4(parent_matrix, node.matrix)
        if node.curve_resource_id is not None:
            res = by_id.get(node.curve_resource_id)
            if res:
                for c in res.curves:
                    world_pts = tuple(_apply_matrix(world, p) for p in c.points_m)
                    out.append((world_pts, c.closed, c.layer, c.arc))
        for child in node.children:
            visit(child, world)

    visit(scene.scene_hierarchy, _IDENTITY4)
    return out


def _flatten_baked_curves(scene):
    return [
        (tuple(cs.points_m), cs.closed, cs.layer, cs.arc) for cs in scene.curve_sets
    ]


@pytest.mark.parametrize("fixture_name", FIXTURES)
def test_reproduces_build_scenes_curve_sets(fixture_name):
    """openskp#316 added loose-edge curve sets to build_scene() only -
    build_instanced_scene() had no equivalent at all, so a definition made
    entirely of loose edges (a structural-framing/light-gauge-steel member
    drawn as a construction line rather than a solid) contributed nothing
    to the instanced scene whatsoever. Same cross-validation strategy as
    the triangle-equivalence test above: both paths have to agree on
    genuine fixture files, not just a synthetic case."""
    path = os.path.join(FIXTURES_DIR, fixture_name)
    baked = SkpFile.open(path)
    baked.parse()
    instanced = SkpFile.open(path)
    instanced.parse()

    baked_curves = _flatten_baked_curves(baked.build_scene())
    instanced_curves = _flatten_instanced_curves(instanced.build_instanced_scene())

    assert len(instanced_curves) == len(baked_curves)

    for i, (inst, base) in enumerate(zip(instanced_curves, baked_curves)):
        inst_pts, inst_closed, inst_layer, inst_arc = inst
        base_pts, base_closed, base_layer, base_arc = base

        assert len(inst_pts) == len(base_pts), f"run {i}: point count differs"
        for pa, pe in zip(inst_pts, base_pts):
            for k in range(3):
                assert abs(pa[k] - pe[k]) < _TOLERANCE, f"run {i}: coordinate mismatch"
        assert inst_closed == base_closed, f"run {i}: closed flag differs"
        assert inst_layer == base_layer, f"run {i}: layer differs"
        assert (inst_arc is None) == (base_arc is None), f"run {i}: arc-detection differs"


class TestInstancedGlbExport:
    FIXTURE = os.path.join(FIXTURES_DIR, "capilla_quiroz_v17.skp")

    def _built(self, tmp_path):
        skp = SkpFile.open(self.FIXTURE)
        skp.parse()
        return skp

    def test_omits_images_by_default(self, tmp_path):
        skp = self._built(tmp_path)
        out = instanced_glb.export(skp, str(tmp_path / "out.glb"))
        with open(out, "rb") as f:
            data = f.read()
        json_len = struct.unpack("<I", data[12:16])[0]
        gltf_json = json.loads(data[20:20 + json_len])
        assert "images" not in gltf_json
        assert b"\xff\xd8\xff" not in data

    def test_embeds_textures_when_asked(self, tmp_path):
        skp = self._built(tmp_path)
        out = instanced_glb.export(skp, str(tmp_path / "out_tex.glb"), textures=True)
        with open(out, "rb") as f:
            data = f.read()
        json_len = struct.unpack("<I", data[12:16])[0]
        gltf_json = json.loads(data[20:20 + json_len])
        assert "images" in gltf_json
        assert b"\xff\xd8\xff" in data

    def test_is_smaller_than_the_baked_export_on_a_file_with_repeated_geometry(self, tmp_path):
        # gondola_v20.skp reuses definitions heavily - the instanced export
        # should come out substantially smaller than the baked one.
        baked_skp = SkpFile.open(os.path.join(FIXTURES_DIR, "gondola_v20.skp"))
        baked_skp.parse()
        instanced_skp = SkpFile.open(os.path.join(FIXTURES_DIR, "gondola_v20.skp"))
        instanced_skp.parse()

        baked_out = glb.export(baked_skp, str(tmp_path / "baked.glb"))
        instanced_out = instanced_glb.export(instanced_skp, str(tmp_path / "instanced.glb"))

        assert os.path.getsize(instanced_out) < os.path.getsize(baked_out)

    def test_writes_a_metadata_sidecar(self, tmp_path):
        skp = self._built(tmp_path)
        instanced_glb.export(skp, str(tmp_path / "out.glb"))
        meta_path = str(tmp_path / "out_metadata.json")
        assert os.path.exists(meta_path)
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        assert meta["instanced"] is True
        assert meta["total_mesh_resources"] == 3
        assert meta["scene_hierarchy"]["name"] == "ROOT"
        # InstancedScene.layer_hidden exists on the dataclass but was never
        # threaded into this sidecar - a consumer wanting to match the
        # source file's own default layer visibility (as glb.export()'s own
        # sidecar already lets them) had no way to get it from here.
        assert "layer_hidden" in meta
        assert isinstance(meta["layer_hidden"], dict)


class TestInstancedNodeHidden:
    def test_sdk_classic_and_vff_fixtures(self):
        expected_classic = [
            ("VisibleComp", False),
            ("HiddenComp", True),
            ("VisibleGroup", False),
            ("HiddenGroup", True),
            ("VisibleOuter", False),
        ]
        expected_vff = [
            ("VisibleComp", False),
            ("HiddenComp", True),
            ("VisibleOuter", False),
            ("VisibleGroup", False),
            ("HiddenGroup", True),
        ]
        expected_nested = [
            ("NestedVisible", False),
            ("NestedHidden", True),
            ("NestedHiddenGroup", True),
        ]

        for fixture_name, expected_top in (
            ("instanced_hidden_classic.skp", expected_classic),
            ("instanced_hidden_vff.skp", expected_vff),
        ):
            skp = SkpFile.open(os.path.join(FIXTURES_DIR, fixture_name))
            skp.parse()
            root = skp.build_instanced_scene().scene_hierarchy
            assert root.hidden is False
            assert [(n.name, n.hidden) for n in root.children] == expected_top
            outer = next(n for n in root.children if n.name == "VisibleOuter")
            assert [(n.name, n.hidden) for n in outer.children] == expected_nested

    def test_writer_roundtrip_and_fragments_unset(self, tmp_path):
        from openskp import create
        from openskp.instanced_scene import InstancedNode

        assert InstancedNode().hidden is None

        builder = create()
        with builder.add_component_definition("Box") as box:
            box.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
        with builder.add_component_definition("Outer") as outer:
            outer.add_instance(box, name="NestedVisible")
            outer.add_instance(box, name="NestedHidden", translation=(20, 0, 0), hidden=True)
        with builder.add_group(name="HiddenGroup", translation=(60, 0, 0), hidden=True) as grp:
            grp.add_face([(0, 0, 0), (8, 0, 0), (8, 8, 0), (0, 8, 0)])
        builder.add_instance(box, name="Visible")
        builder.add_instance(box, name="Hidden", translation=(20, 0, 0), hidden=True)
        builder.add_instance(outer, name="OuterHidden", translation=(40, 0, 0), hidden=True)

        skp_path = str(tmp_path / "written_hidden.skp")
        builder.save(skp_path)
        skp = SkpFile.open(skp_path)
        skp.parse()
        scene = skp.build_instanced_scene()
        root = scene.scene_hierarchy
        assert root.hidden is False
        assert [(n.name, n.hidden) for n in root.children] == [
            ("HiddenGroup", True),
            ("Visible", False),
            ("Hidden", True),
            ("OuterHidden", True),
        ]
        assert [(n.name, n.hidden) for n in root.children[3].children] == [
            ("NestedVisible", False),
            ("NestedHidden", True),
        ]

        pytest.importorskip("flatbuffers")
        from openskp.export import fragments

        rebuilt = fragments.from_fragments(fragments.to_fragments(scene, raw=True))

        def assert_unset(node):
            assert node.hidden is None
            for child in node.children:
                assert_unset(child)

        assert_unset(rebuilt.scene_hierarchy)
