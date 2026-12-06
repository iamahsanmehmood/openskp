"""The folder provenance example must match the report and survive bad files."""

import csv
import importlib.util
import os
import pathlib
import shutil
import sys

import pytest

from openskp.provenance import ProvenanceItem, ProvenanceSource

root = pathlib.Path(__file__).resolve().parents[3]
path = root / "examples/python/provenance_folder.py"
spec = importlib.util.spec_from_file_location("provenance_folder", path)
example = importlib.util.module_from_spec(spec)
spec.loader.exec_module(example)

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def read_rows(csv_path):
    with csv_path.open(newline="", encoding="utf-8") as stream:
        return {row["file"]: row for row in csv.DictReader(stream)}


def test_rows_for_the_provenance_fixtures(tmp_path):
    source = tmp_path / "in"
    (source / "sub").mkdir(parents=True)
    shutil.copy(FIXTURES / "provenance_traces_2021.skp", source / "a.skp")
    shutil.copy(FIXTURES / "provenance_traces_2017.skp", source / "sub" / "b.SKP")
    out = tmp_path / "report.csv"

    assert example.main([str(source), str(out)]) == 0
    assert list(read_rows(out)) == ["a.skp"]  # not recursive by default

    assert example.main([str(source), str(out), "--recursive"]) == 0
    rows = read_rows(out)
    shared = {
        "save_time": "2026-11-28T07:50:26Z",
        "user_folders": "3",
        "contributor_record": "yes",
        "geolocation": "San Francisco, ExampleLand (37.7749, -122.4194)",
        "georeferenced": "yes",
        "plugin_dictionaries": "ExampleBimPlugin;ExampleRenderPlugin",
        "error": "",
    }
    assert rows["a.skp"] == {"file": "a.skp", "sketchup_version": "25.0.575", **shared}
    assert rows["sub/b.SKP"] == {"file": "sub/b.SKP", "sketchup_version": "17.0.1", **shared}


def test_bad_file_gets_an_error_row_and_the_run_continues(tmp_path, capsys):
    source = tmp_path / "in"
    source.mkdir()
    (source / "a_junk.skp").write_text("not a sketchup file")
    shutil.copy(FIXTURES / "provenance_traces_2017.skp", source / "b_good.skp")
    out = tmp_path / "report.csv"

    assert example.main([str(source), str(out)]) == 1
    rows = read_rows(out)
    assert rows["a_junk.skp"]["error"].startswith("SkpParseError: ")
    assert rows["a_junk.skp"]["sketchup_version"] == ""
    assert rows["b_good.skp"]["sketchup_version"] == "17.0.1"
    captured = capsys.readouterr()
    assert "FAILED  a_junk.skp" in captured.err
    assert "1 read, 1 failed" in captured.out


@pytest.mark.parametrize("make_alias", [None, os.link, os.symlink])
def test_output_that_is_an_input_model_is_refused(tmp_path, capsys, make_alias):
    source = tmp_path / "in"
    source.mkdir()
    model = source / "a.skp"
    shutil.copy(FIXTURES / "provenance_traces_2017.skp", model)
    before = model.read_bytes()
    out = model
    if make_alias:
        out = tmp_path / "report.csv"
        make_alias(model, out)

    with pytest.raises(SystemExit) as exit_info:
        example.main([str(source), str(out)])
    assert exit_info.value.code == 2
    assert "output would overwrite an input model" in capsys.readouterr().err
    assert model.read_bytes() == before


@pytest.mark.skipif(sys.platform != "linux", reason="needs non-UTF-8 file names")
def test_non_utf8_file_name_does_not_stop_the_run(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    (source / os.fsdecode(b"a_\xff.skp")).write_text("not a sketchup file")
    shutil.copy(FIXTURES / "provenance_traces_2017.skp", source / "b_good.skp")
    out = tmp_path / "report.csv"

    assert example.main([str(source), str(out)]) == 1
    rows = read_rows(out)
    assert rows["a_\\udcff.skp"]["error"].startswith("SkpParseError: ")
    assert rows["b_good.skp"]["sketchup_version"] == "17.0.1"


def test_component_geo_reference_is_not_the_model_location():
    entries = {"Latitude": 1.0, "Longitude": 2.0, "UsesGeoReferencing": True}
    item = ProvenanceItem(
        "geolocation",
        {"kind": "GeoReference", "entries": entries},
        ProvenanceSource("B336('GeoReference')", "definition", "Part"),
    )
    assert example.describe_location([item]) == ("", False)


def test_multiline_plugin_name_survives_the_csv(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    shutil.copy(FIXTURES / "attribute_string_whitespace_2021.skp", source / "a.skp")
    out = tmp_path / "report.csv"

    assert example.main([str(source), str(out)]) == 0
    assert "\ttab_dict\n" in read_rows(out)["a.skp"]["plugin_dictionaries"].split(";")
