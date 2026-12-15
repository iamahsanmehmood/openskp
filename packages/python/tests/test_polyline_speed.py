"""Regression tests for linear-time add_polyline / add_curve_edges scaling."""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from openskp import SkpFile
from openskp.create import SkpWriteError, create
from openskp.create_vff import create_vff


def _add_overlapping_polylines(builder) -> None:
    builder.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
    # Overlaps (0,0)-(10,0), followed by 2 new edges -> curve of 2 edges.
    builder.add_polyline([(0, 0, 0), (10, 0, 0), (20, 0, 0), (30, 0, 0)])
    # Closed wrap-around with 1 pre-existing edge (10,10)-(0,10) -> single wrap run of 3 edges.
    builder.add_polyline([(0, 20, 0), (10, 20, 0), (10, 10, 0), (0, 10, 0)], closed=True)
    # Self-retracing edge within one call: (2,0)-(3,0) then (3,0)-(2,0) splits runs.
    builder.add_polyline([(1, 0, 0), (2, 0, 0), (3, 0, 0), (2, 0, 0), (4, 0, 0)])


def test_vff_polyline_edge_reuse_and_validation(tmp_path: Path) -> None:
    builder = create_vff(
        options={"guid_seed": 7, "save_time": 1_700_000_000, "definition_time": 1_700_000_000}
    )
    _add_overlapping_polylines(builder)
    # 2-point repeated adjacent point still raises SkpWriteError.
    with pytest.raises(SkpWriteError, match="repeated adjacent point"):
        builder.add_polyline([(5.0, 5.0, 0.0), (5.0, 5.0, 0.0)])

    out = tmp_path / "vff_reuse.skp"
    out.write_bytes(builder.to_bytes())
    model = SkpFile(out).parse()
    # 4 face edges + 2 + 3 + 3 = 12 unique edges.
    assert len(model.root.edges) == 12
    curve_ids = {e.curve_id for e in model.root.edges.values() if e.curve_id is not None}
    # 3 runs of length >= 2: 2-edge tail, 3-edge wrap-around, 2-edge prefix before retrace.
    assert len(curve_ids) == 3


def test_classic_polyline_edge_reuse(tmp_path: Path) -> None:
    builder = create()
    _add_overlapping_polylines(builder)
    out = tmp_path / "classic_reuse.skp"
    out.write_bytes(builder.to_bytes())
    model = SkpFile(out).parse()
    assert len(model.root.edges) == 12
    curve_ids = {e.curve_id for e in model.root.edges.values() if e.curve_id is not None}
    assert len(curve_ids) == 3


def test_vff_and_classic_many_polylines_stay_linear(tmp_path: Path) -> None:
    # 5,000 single 2-point lines + 1,000 3-point polylines in VFF (~0.18s locally).
    t0 = time.perf_counter()
    vff = create_vff()
    for i in range(5000):
        vff.add_polyline([(float(i), 0.0, 0.0), (float(i), 1.0, 0.0)])
    for i in range(1000):
        vff.add_polyline(
            [(float(i), 10.0, 0.0), (float(i), 11.0, 0.0), (float(i) + 0.5, 11.0, 0.0)]
        )
    vff_bytes = vff.to_bytes()
    vff_dt = time.perf_counter() - t0
    assert vff_dt < 10.0, f"VFF 6,000 polylines took {vff_dt:.2f}s (expected linear)"
    vff_out = tmp_path / "vff_many.skp"
    vff_out.write_bytes(vff_bytes)
    assert len(SkpFile(vff_out).parse().root.edges) == 7000

    # Same workload in classic writer.
    t1 = time.perf_counter()
    classic = create()
    for i in range(5000):
        classic.add_polyline([(float(i), 0.0, 0.0), (float(i), 1.0, 0.0)])
    for i in range(1000):
        classic.add_polyline(
            [(float(i), 10.0, 0.0), (float(i), 11.0, 0.0), (float(i) + 0.5, 11.0, 0.0)]
        )
    classic_bytes = classic.to_bytes()
    classic_dt = time.perf_counter() - t1
    assert classic_dt < 10.0, f"Classic 6,000 polylines took {classic_dt:.2f}s (expected linear)"
    classic_out = tmp_path / "classic_many.skp"
    classic_out.write_bytes(classic_bytes)
    assert len(SkpFile(classic_out).parse().root.edges) == 7000
