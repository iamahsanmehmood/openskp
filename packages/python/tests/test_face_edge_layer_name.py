"""Face.layer_name / Edge.layer_name: the tag's name on the typed model (#816).

``layer`` stays the raw layer id; ``layer_name`` is that id resolved the way
the other ports resolve their ``layer`` string, ``""`` for the default.
"""
import pathlib

import pytest

from openskp import SkpFile, create, create_vff

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _entities(path):
    model = SkpFile.open(str(path)).parse()
    definitions = [model.root, *model.definitions.values()]
    faces = [f for d in definitions for f in d.faces.values()]
    edges = [e for d in definitions for e in d.edges.values()]
    return model, faces, edges


def test_classic_file_with_tagged_faces_and_edges():
    model, faces, edges = _entities(FIXTURES / "gondola_v20.skp")
    tag = "Gondulas Laterais"

    assert tag in {layer.name for layer in model.layers}
    assert sum(f.layer_name == tag for f in faces) == 229
    assert sum(e.layer_name == tag for e in edges) == 1102
    # Everything else is on the default: no id on edges, id 0 on faces.
    assert {f.layer_name for f in faces} == {"", tag}
    assert {e.layer_name for e in edges} == {"", tag}
    assert all(f.layer == 0 for f in faces if f.layer_name == "")
    assert all(e.layer is None for e in edges if e.layer_name == "")


def test_vff_file_with_tagged_faces_and_edges():
    model, faces, edges = _entities(FIXTURES / "vff_writer" / "written_spike.skp")

    assert "SpikeTag" in {layer.name for layer in model.layers}
    assert [f.layer_name for f in faces] == ["SpikeTag"] * 12
    assert [e.layer_name for e in edges] == ["SpikeTag"] * 24


@pytest.mark.parametrize("builder_factory", [create, create_vff], ids=["classic", "vff"])
def test_written_tags_read_back_by_name(builder_factory, tmp_path):
    builder = builder_factory()
    roof = builder.add_layer("Roof", color=(180, 60, 40))
    builder.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], layer=roof)
    builder.add_face([(20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0)])
    path = tmp_path / "tagged.skp"
    builder.save(str(path))

    _, faces, _ = _entities(path)

    assert sorted(f.layer_name for f in faces) == ["", "Roof"]
