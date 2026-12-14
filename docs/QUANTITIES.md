# Quantity Takeoff (`openskp quantities`)

`openskp.quantities(src, *, by="component", include_hidden=False)` and `openskp quantities file.skp --by tag|component|material` compute world-space face areas, solid volumes for closed (manifold) groups and components, instance counts, and edge lengths, exporting RFC-4180 CSV or JSON.

## Command-Line Interface

```bash
# Group by component definition (CSV to stdout)
openskp quantities model.skp --by component

# Group by tag (layer) and save to a CSV file
openskp quantities model.skp --by tag --output quantities.csv

# Group by material as JSON (includes full skipped_non_solids breakdown)
openskp quantities model.skp --by material --json

# Include hidden faces, edges, and placements
openskp quantities model.skp --by component --include-hidden
```

## Python API

```python
import openskp

report = openskp.quantities("model.skp", by="component")

print(report.to_csv())
print(report.format_text())

for row in report.rows:
    print(row.group, row.instance_count, row.face_area_sq_m, row.solid_volume_cu_m)

for skipped in report.skipped_non_solids:
    print("Skipped:", skipped.definition_name, skipped.reasons)

payload = report.to_dict()
```

`src` accepts a file path (`str | pathlib.Path`), an `openskp.SkpFile`, or an already-parsed `openskp.SkpModel`. Both classic (SketchUp 3–2020) and 2021+ (VFF) files are supported.

## CSV Columns & Units

Every CSV row carries both SketchUp native inches and SI metric units:

| Column | Meaning |
|:---|:---|
| `group_by` | Grouping mode: `tag`, `component`, or `material` |
| `group` | Tag name, component/group name (`ROOT` for root loose geometry), or material name (`(unpainted)`, `(mixed)`) |
| `instance_count` | Number of placed instances attributed to this group |
| `solid_instance_count` | Number of those instances that are closed manifold solids |
| `skipped_non_solid_count` | Number of placed instances skipped from volume calculation |
| `face_count` | Number of placed faces in this group |
| `face_area_sq_in`, `face_area_sq_m` | World-space face area (subtracting holes; respects non-uniform scale and shear) |
| `edge_count` | Number of placed edges in this group |
| `edge_length_in`, `edge_length_m` | World-space total edge length |
| `solid_volume_cu_in`, `solid_volume_cu_m` | World-space volume of closed manifold solids (scaled by `|det(M)|`) |
| `skipped_non_solid_reasons` | Semicolon-separated list of non-solid definitions skipped in this group and why |

All three groupings (`--by component`, `--by tag`, `--by material`) sum to the exact same whole-model totals without double-counting nested placements. Each definition's local totals are cached once and propagated over the definition DAG by merging equal transforms and multiplicities (scaling uniform transforms by `s`/`s²`/`s³`, scaling solid volumes by `|det|`, and evaluating non-uniform shapes once per distinct transform), so deeply nested repeating assemblies complete in milliseconds.

## Closed Solids vs. Skipped Non-Solids

Following SketchUp's solid definition (`SUComponentInstanceComputeVolume`), a placed group or component contributes to `solid_volume` only when its definition has:

- at least one face (`face_count > 0`),
- zero nested child groups or components (`child_instance_count == 0`),
- every edge referenced by **exactly two** face loops (`open_edges == 0`, `stray_edges == 0`, `non_manifold_edges == 0`), and
- an orientable closed surface.

Non-solid placements are never guessed; they are skipped from volume and explicitly listed in `QuantitiesReport.skipped_non_solids` (JSON `skipped_non_solids` array) and the CSV `skipped_non_solid_reasons` column with the exact reasons (for example `open edges (8)`, `stray edges (2)`, `non-manifold edges (1)`, `contains nested instances (4)`, `no faces`, or `non-orientable surface`). Root loose geometry is included in face area and edge length and excluded from solid volume.

## Verification Against SketchUp's C API

Verified directly against SketchUp 2025's C API (`SUFaceGetAreaWithTransform`, `SUEdgeGetLengthWithTransform`, `SUComponentInstanceComputeVolume`, and entity counts) on writer-made classic and 2021+ VFF models (closed boxes, faces with holes, non-uniformly scaled instances) and real repository models (`chair_and_table.skp`, `SU_File.skp`, `capilla_quiroz_v17.skp`, `gondola_v20.skp`, and `Untitled.skp`), matching every entity count identically and matching face area, edge length, and solid volume to floating-point precision (`<= 3.4e-10` relative difference).
