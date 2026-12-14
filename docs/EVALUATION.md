# Evaluating Generated SketchUp Models (`openskp evaluate`)

`openskp.evaluate_model` and `openskp evaluate` score a generated `.skp` model on intrinsic structural health and — when a reference `.skp` is supplied — on geometric closeness to that reference.

## Command-Line Interface

```bash
# Intrinsic checks only (openability, solids, bounds, component reuse)
openskp evaluate generated.skp

# Compare against a reference model (adds bbox, area, volume, and point-cloud distances)
openskp evaluate generated.skp --reference ground_truth.skp

# Machine-readable JSON output with custom sampling budget
openskp evaluate generated.skp --reference ground_truth.skp --points 4096 --seed 42 --json
```

When `generated.skp` is corrupt, truncated, or missing, `openskp evaluate` still emits a complete report (`Opens: no (...)` or `"opens": false` in JSON) and exits `0` so batch evaluation harnesses do not crash on failed generations. Errors reading `--reference` or invalid CLI options print to `stderr` and exit `1`.

## Python API

```python
import openskp

report = openskp.evaluate_model(
    "generated.skp",
    reference="ground_truth.skp",
    num_points=2048,
    seed=0,
    units="m",
)

print(report.format_text())
payload = report.to_dict()

if report.opens and report.metrics is not None:
    print("Solids:", report.metrics.solid_instance_count, "/", report.metrics.solid_fraction)
    print("Component reuse:", report.metrics.component_reuse.has_component_reuse)
    if report.comparison is not None:
        print("BBox IoU:", report.comparison.bbox_iou)
        print("Chamfer L1 (m):", report.comparison.chamfer_l1)
        print("Hausdorff (m):", report.comparison.hausdorff)
        print("F-score:", report.comparison.f_score)
```

## Metrics Reported

- **Openability (`opens`, `error`)**: whether `SkpFile.open(...).parse()` succeeds without raising; failure reasons are captured in `error` instead of throwing.
- **Solid / closed counts (`metrics`)**:
  - `solid_instance_count`, `non_solid_instance_count`, `solid_fraction`, and `skipped_non_solid_reasons` (using `openskp.quantities()`).
  - `face_count`, `edge_count`, `total_surface_area` (`m²` or `in²`), `solid_volume` (`m³` or `in³` — the sum of each closed solid instance's volume, matching `openskp.quantities()`, not the volume of the boolean union), and world-space Z-up `bounds_min` / `bounds_max` / `bounds_size`.
- **Component reuse (`metrics.component_reuse`)**:
  - `total_definitions_used`, `total_instances`, `reused_definition_count` (definitions placed 2+ times), `reused_instance_count`, `reused_instance_share` (`reused_instance_count / total_instances`), `dedup_savings_ratio` (`(total_instances - total_definitions_used) / total_instances`), `has_component_reuse`, `loose_root_face_count`, and `top_reused_definitions`.
- **Reference comparison (`comparison`)** (when `reference` is provided and `opens=True`):
  - **Bounding box**: 3-D axis-aligned `bbox_iou` (with planar fallback for flat models), `bbox_center_distance`, `bbox_size_delta`, and `bbox_max_corner_error`.
  - **Area & volume**: `area_abs_error`, `area_rel_error`, `volume_abs_error`, and `volume_rel_error` (the sum of closed solid instance volumes, matching `openskp.quantities()`).
  - **Point-cloud distances**: seeded, area-weighted surface clouds via `openskp.sample_point_cloud(..., num_points=num_points, seed=seed)` evaluated with symmetric `chamfer_l1` (`0.5 * (mean(d_c2r) + mean(d_r2c))` in `units`), `chamfer_l2` (`mean(d_c2r²) + mean(d_r2c²)` in `units²`), `hausdorff` (`max(max(d_c2r), max(d_r2c))` in `units`), and `precision` / `recall` / `f_score` at `f_score_threshold` (default `2%` of the reference bounding-box diagonal). Pass `num_points=0` (`--points 0`) to skip point-cloud sampling.
