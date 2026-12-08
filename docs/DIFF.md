# Semantic Diff (`openskp diff`)

`openskp.diff(before, after, *, tolerance=1e-6)` and `openskp diff a.skp b.skp` report what changed between two SketchUp (`.skp`) models, matching definitions, instances, materials, and tags **by content** rather than internal numeric slot or TLV entity IDs.

## Why It Exists

Two saves of the same SketchUp model often have completely different internal IDs — for example after re-saving a classic (pre-2021) file to 2021+ VFF format, re-running a parametric generator script, or copying geometry between files. Byte-level or ID-based diffs fail on those pairs.

`openskp diff` canonicalises each definition's geometry, material names, and tag names into an ID-independent content hash and matches placements inside each parent scope by semantic definition, instance name, and optimal transform proximity.

## Command-Line Interface

```bash
# Human-readable summary of what changed
openskp diff before.skp after.skp

# Machine-readable JSON output
openskp diff before.skp after.skp --json

# Custom numeric tolerance (in SketchUp inches, default 1e-6)
openskp diff before.skp after.skp --tolerance 1e-4
```

Example text output:

```text
Before: before.skp
After:  after.skp
Definitions:
  - Lamp (faces=6, bounds (0, 0, 0)..(8, 8, 16))
Instances:
  - Lamp 'DeskLamp' at (10, 10, 30)
  ~ Chair 'SideChair': delta (10, 0, 0) ((30, 0, 0) -> (40, 0, 0))
Materials:
  ~ Oak (colour rgb(180, 130, 75) -> rgb(100, 60, 30))
```

When two models have the same semantic content, `openskp diff` prints `No differences found.` and exits with status `0`. File or parse errors print to `stderr` and exit with status `1`.

## Python API

```python
import openskp

report = openskp.diff("before.skp", "after.skp")

if report.has_changes:
    print(report.format_text())

for def_change in report.definitions_changed:
    print(def_change.name, def_change.face_count_delta, def_change.bounds_changed)

for move in report.instances_moved:
    print(move.parent_definition, move.definition_name, move.translation_delta)

for mat_change in report.materials_changed:
    print(mat_change.name, mat_change.recoloured, mat_change.opacity_changed)

for tag_change in report.tags_changed:
    print(tag_change.name, tag_change.recoloured, tag_change.visibility_changed)

payload = report.to_dict()
```

`before` and `after` each accept a file path (`str | pathlib.Path`), an `openskp.SkpFile`, or an already-parsed `openskp.SkpModel`. Both classic (SketchUp 3–2020) and 2021+ (VFF) files — including classic-vs-VFF pairs — are supported.

## What Is Compared

All coordinates, bounding boxes, 4×4 row-major transform matrices, and translation deltas are in SketchUp's native **inches** (Z-up) coordinate space.

- **Definitions** (`definitions_added`, `definitions_removed`, `definitions_changed`):
  - Matched in deterministic passes without ever comparing internal definition IDs:
    1. Exact `(name, content_hash)` (unchanged definitions, including unnamed groups).
    2. Exact non-empty `name` (edited component definitions — reporting `face_count_delta`, `edge_count_delta`, `bounds_changed`, and `geometry_changed`).
    3. Exact non-empty `guid` (renamed definitions that kept their GUID).
    4. Exact `content_hash` (renamed definitions with fresh GUIDs, or unnamed groups with identical geometry).
- **Root loose geometry** (`root_changed`): face count, edge count, vertex bounding box, and direct face/edge geometry at the model root (independent of root instances, so moving a component never triggers a spurious root geometry diff).
- **Instances** (`instances_added`, `instances_removed`, `instances_moved`, `instances_changed`):
  - Diffed per matched parent scope (`ROOT`, plus each matched component/group definition), so moving a parent assembly reports one move at the parent rather than duplicating moves across every nested child.
  - Within each matched semantic definition, exact unchanged placements are paired first, followed by metadata-only edits at the same transform, named instance moves, and minimum-distance optimal pairing (Hungarian assignment) for unnamed duplicates.
  - `instances_moved` holds placements whose transform changed beyond `tolerance` (with `before_matrix`, `after_matrix`, `translation_delta`, and `rotation_or_scale_changed`); `instances_changed` holds all modified placements (including tag, inherited material, visibility, or name-only changes).
- **Materials** (`materials_added`, `materials_removed`, `materials_changed`): matched by name; detects RGB recolouring (`recoloured`), opacity changes (`opacity_changed`), and embedded texture changes (`texture_changed`, comparing SHA-256 of raw texture bytes, tile dimensions, and colourisation settings).
- **Tags / layers** (`tags_added`, `tags_removed`, `tags_changed`): matched by name; detects RGB recolouring (`recoloured`), visibility toggles (`visibility_changed`), and line-style changes (`line_style_changed`).
