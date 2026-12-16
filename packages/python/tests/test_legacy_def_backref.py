"""Regression tests for #923:
1. A classic (pre-2021) file whose top-level component definition list holds a
   plain MFC object back-reference (u16 in 1..0x7FFE, or 0x7FFF + u32 without
   its high bit) to a CComponentDefinition already serialized nested inside an
   earlier definition must keep reading the definition list rather than stopping
   early and misreading the root entity list.
2. The opposite #853 overstated-definition-count case (count one too high,
   jumping straight to the root entity count) must keep working cleanly.
"""
from __future__ import annotations

import pathlib
import struct

import pytest

from openskp import SkpFile, SkpParseError

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _rewrite_backref_as_big_ref(raw: bytes, *, high_bit: bool = False) -> bytes:
    """Replace the top-level u16 back-ref to definition slot 12 (immediately
    before root entity count 105) with the 0x7FFF + u32 big-index encoding."""
    needle = struct.pack("<HI", 12, 105)
    pos = raw.index(needle)
    assert raw.count(needle) == 1
    big = (0x80000000 | 12) if high_bit else 12
    return raw[:pos] + struct.pack("<HI", 0x7FFF, big) + raw[pos + 2 :]


def test_legacy_top_level_definition_u16_backref_reads_all_root_entities():
    model = SkpFile.open(FIXTURES / "legacy_v7_def_backref.skp").parse()

    assert model.unread_root_entities == 0
    assert sorted(d.name for d in model.definitions.values()) == ["A", "B"]
    for defn in model.definitions.values():
        assert len(defn.faces) == 1
        assert len(defn.edges) == 4
    def_a = next(d for d in model.definitions.values() if d.name == "A")
    def_b = next(d for d in model.definitions.values() if d.name == "B")
    assert len(def_a.instances) == 1
    assert len(def_b.instances) == 0
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 100


def test_legacy_top_level_definition_big_u32_backref_reads_all_root_entities(tmp_path):
    raw = (FIXTURES / "legacy_v7_def_backref.skp").read_bytes()
    path = tmp_path / "legacy_v7_def_big_backref.skp"
    path.write_bytes(_rewrite_backref_as_big_ref(raw, high_bit=False))

    model = SkpFile.open(path).parse()

    assert model.unread_root_entities == 0
    assert sorted(d.name for d in model.definitions.values()) == ["A", "B"]
    for defn in model.definitions.values():
        assert len(defn.faces) == 1
        assert len(defn.edges) == 4
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 100


def test_legacy_top_level_definition_big_class_ref_not_treated_as_object_backref(tmp_path):
    raw = (FIXTURES / "legacy_v7_def_backref.skp").read_bytes()
    path = tmp_path / "legacy_v7_def_bad_big_ref.skp"
    path.write_bytes(_rewrite_backref_as_big_ref(raw, high_bit=True))

    with pytest.raises(SkpParseError):
        SkpFile.open(path).parse()


def test_legacy_overstated_definition_count_r12_still_parses_all_root_entities():
    model = SkpFile.open(FIXTURES / "legacy_v7_def_overcount_r12.skp").parse()

    assert model.unread_root_entities == 0
    assert sorted(d.name for d in model.definitions.values()) == ["A", "B"]
    for defn in model.definitions.values():
        assert len(defn.faces) == 1
        assert len(defn.edges) == 4
    assert len(model.root.faces) == 1
    assert len(model.root.edges) == 4
    assert len(model.root.instances) == 12
