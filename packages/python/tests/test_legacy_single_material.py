"""Regression test for legacy (pre-2021 MFC) .skp files with fewer than
two materials.
"""
from __future__ import annotations

import pathlib

from openskp import SkpFile
from openskp._blank_document import build_blank_v17
from openskp.legacy import is_legacy

SINGLE_MATERIAL = pathlib.Path(__file__).parent / "fixtures" / "single_material_v17.skp"


class TestLegacySingleMaterial:
    def test_detects_both_inputs_as_legacy(self):
        assert is_legacy(build_blank_v17().data) is True
        assert is_legacy(SINGLE_MATERIAL.read_bytes()) is True

    def test_parses_a_zero_material_legacy_file(self, tmp_path):
        # No CMaterial record anywhere in this file - exercises the
        # CLayer-pattern fallback for locating the walk's start position,
        # not just the bootstrap trick itself.
        blank_path = tmp_path / "zero_material_v17.skp"
        blank_path.write_bytes(build_blank_v17().data)
        model = SkpFile.open(str(blank_path)).parse()
        assert model.version == "{17.0.1}"
        assert len(model.materials) == 0
        assert [layer.name for layer in model.layers] == ["Layer0"]
        assert len(model.definitions) == 0
        assert len(model.root.instances) == 0

    def test_parses_a_single_material_legacy_file(self):
        model = SkpFile.open(str(SINGLE_MATERIAL)).parse()
        assert model.version == "{17.0.1}"
        assert len(model.materials) == 1
        assert model.materials[0].name == "RedMat"
        assert [layer.name for layer in model.layers] == ["Layer0"]
