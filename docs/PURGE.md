# Purging Unused Data (`openskp purge`)

`openskp.purge(src, dst=None, *, dry_run=False)` and `openskp purge` write a copy of a SketchUp 2021+ (VFF) `.skp` file without unused component/group definitions, unused paint materials and their embedded image files, or thumbnails referenced only by removed definitions — without rebuilding the model and without modifying the input file.

## Why It Exists

SketchUp keeps every component and group definition in `model.dat` until someone runs *Purge Unused*, even after all placements of that component are deleted. Files that accumulate imported and deleted components over time can grow far larger than their visible geometry — sometimes pushing `model.dat` past 4 GiB so SketchUp itself cannot open or save them.

`openskp.purge` reads `model.dat` as a stream one definition at a time, using bounded memory even when `model.dat` exceeds 4 GiB, and cuts unused records out while copying every kept record and archive entry byte for byte.

## Command-Line Interface

```bash
# Preview what would be removed without writing a file
openskp purge model.skp --dry-run

# Write a purged copy (the input file is never modified)
openskp purge model.skp model_purged.skp

# Machine-readable JSON summary
openskp purge model.skp model_purged.skp --json
openskp purge model.skp --dry-run --json
```

If no output path is given without `--dry-run`, or if the output path resolves to the input file, `openskp purge` exits with status `1` and writes nothing.

## Python API

```python
import openskp

# Preview without writing
preview = openskp.purge("model.skp", dry_run=True)
print(preview.format_text())

# Write a purged copy
result = openskp.purge("model.skp", "model_purged.skp")
print(result.definitions_removed, result.materials_removed, result.archive_entries_removed)
print(result.model_data_bytes_before, "->", result.model_data_bytes_after)
```

`PurgeResult` fields:

| Field | Type | Meaning |
|:---|:---|:---|
| `input_path`, `output_path` | `str`, `str \| None` | Input and output file paths |
| `written` | `bool` | `True` when a purged copy was written; `False` on `--dry-run` or `dst=None` |
| `input_bytes`, `output_bytes` | `int`, `int \| None` | Compressed `.skp` file size on disk before and after |
| `model_data_bytes_before`, `model_data_bytes_after` | `int` | Uncompressed `model.dat` size before and after |
| `definitions_before`, `definitions_removed` | `int` | Definition count before purge and count removed |
| `definition_bytes_removed` | `int` | Uncompressed bytes of removed `7C15` definition records |
| `materials_before`, `materials_removed` | `int` | Material count in `F701` before purge and count removed |
| `archive_entries_removed` | `int` | Embedded ZIP entries removed (`materials/...` and `thumbnails/...`) |
| `notes` | `list[str]` | Non-fatal notes (for example, if the input's integrity word did not match the known rule) |

`result.to_dict()` returns a JSON-serializable `dict`, and `result.format_text()` returns the plain-ASCII report printed by the CLI.

## What Is Removed — and What Is Kept

Every rule follows **"when unsure, keep"**:

- **Component and group definitions (`F901 > 7017 > 7117 > 7C15`)**: reachability is computed by cycle-safe BFS from the root model (`_reachable_definition_ids`, shared with `openskp.health_report`). Definitions not reachable from `ROOT` — including nested definitions placed only inside other unused definitions — are cut out; every kept definition is copied verbatim.
- **Paint materials (`F701 > 30D4 > 30D5 > C832`) and their files (`materials/<folder>/...`)**:
  - A material is removed only when its `CA32` owner byte is `0` (user paint material) and no root record or kept definition references its ID (`D107` entity/front material or `AF0D` back material).
  - **Selected material (`30D6`)**: the material currently selected in SketchUp is kept by default, matching SketchUp's own *Purge Unused*. Whenever a `30D6` tag points to a material ID that is not among the kept materials, `30D6` is omitted from `30D4` because SketchUp's C API refuses files with a dangling `30D6` reference.
  - **Non-paint materials (`CA32 != 0`) and external material folders**: tag-colour materials (such as `Layer_*` folders referenced in `F801`) and image-backing materials are never removed, even when a user paint material shares the same XML `name` attribute.
  - **Shared textures**: a removed material's archive folder is dropped only when no kept `material.xml` references `materials/<folder>/` (protecting colourized copies and SketchUp 2025 PBR materials that share another material's image file).
- **Definition thumbnails (`thumbnails/...`)**: dropped only when referenced (`2A23`) exclusively by removed definitions and not by the root model or any kept definition.
- **Container sizes and integrity word**:
  - Container sizes are read as 64-bit values combining each outer container's 32-bit header size with its `0063` upper-32-bit size word (`F401`, `F901`, `7017`, `7117`), and rewritten with updated low/high words when purged (so a file that started over 4 GiB drops back to `0063 = 0` once under 4 GiB).
  - Every untouched ZIP entry is copied with its raw compressed stream and exact original filename bytes (preventing CP437 corruption of non-ASCII UTF-8 entry names written without ZIP bit 11).
  - The 4-byte VFF header integrity word is recomputed with `_vff_integrity_word_from_crcs` (shared with `openskp.health_report`), matching SketchUp 2021–2026 desktop and C SDK saves.

## Safety & Error Handling

- The input file is never modified; passing an output path that resolves to or refers to the input file raises `ValueError`.
- Output is written to a sibling `.purge-tmp` file and atomically renamed into place; on any error, the temporary file is removed and nothing is left behind.
- Damaged archives (bad ZIP directory, bad CRC-32 / corrupt DEFLATE stream, truncated `model.dat`, or mismatched container size words) raise `SkpParseError`.

## Current Scope & Limitations

- **2021+ VFF files only**: pre-2021 classic MFC `.skp` files raise `ValueError` (`not a SketchUp 2021+ file`).
- **Output under 4 GiB**: input `model.dat` may exceed 4 GiB, provided the purged output fits under 4 GiB (ZIP64 output is planned separately under `#825`).
- **Not purged yet**: unused tags/layers and unused styles remain untouched (planned separately under `#825`).
