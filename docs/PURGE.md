# Purging Unused Data (`openskp purge`)

`openskp.purge(src, dst=None, *, dry_run=False)` and `openskp purge` write a copy of a SketchUp 2021+ (VFF) `.skp` file without unused component/group definitions, unused paint materials and their embedded image files, unused tags (layers), empty tag folders, unused styles and their archive folders, or thumbnails referenced only by removed definitions — without rebuilding the model and without modifying the input file.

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
print(
    result.definitions_removed,
    result.materials_removed,
    result.tags_removed,
    result.tag_folders_removed,
    result.styles_removed,
    result.archive_entries_removed,
)
print(result.model_data_bytes_before, "->", result.model_data_bytes_after)
```

To decide first whether purging a large file is worth it, `purge_check` finds the same unused definitions as `purge(src, dry_run=True)`, but skips materials, tags, styles and thumbnails, so it is quicker. It writes nothing:

```python
check = openskp.purge_check("model.skp")
print(check.unused_definitions, "of", check.definitions, "definitions are unused")
if check.worth_purging(0.3):  # unused definitions take more than 30% of model.dat
    openskp.purge("model.skp", "model_purged.skp")
```

`PurgeCheck` has `input_path`, `model_data_bytes`, `definitions`, `unused_definitions`, `unused_definition_bytes` and `unused_share` (0.0 to 1.0), and `check.to_dict()` returns them as a JSON-serializable `dict`. A low share says only that few definitions are unused: the file can still hold unused materials, tags or styles.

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
| `tags_before`, `tags_removed` | `int` | Tag (layer) count in `F801` before purge and count removed |
| `tag_folders_before`, `tag_folders_removed` | `int` | Non-root tag folder count in `F801` before purge and count removed |
| `styles_before`, `styles_removed` | `int` | Style count in `0602` before purge and count removed |
| `archive_entries_removed` | `int` | Embedded ZIP entries removed (`materials/...`, `styles/...`, and `thumbnails/...`) |
| `notes` | `list[str]` | Non-fatal notes (for example, if the input's integrity word did not match the known rule) |

`result.to_dict()` returns a JSON-serializable `dict`, and `result.format_text()` returns the plain-ASCII report printed by the CLI.

## TypeScript / Browser API

TypeScript exports `purge(input, { dryRun })` (browser and Node.js, operating on `Uint8Array` / `ArrayBuffer` without mutating the input), `purgeFile(srcPath, dstPath, { dryRun })` (Node.js, atomic write, refuses same-file overwrite), `purgeCheck(input)` and `purgeCheckFile(srcPath)` (quick definition-only check returning a `PurgeCheck` with `unusedShare` and `worthPurging(minShare)`), `formatPurgeResult(result)`, and `npx openskp purge INPUT [OUTPUT] [--dry-run] [--json]`:

```typescript
import { purge, purgeCheck } from 'openskp';

const check = purgeCheck(skpBytes);
if (check.worthPurging(0.3)) {
  const { data } = purge(skpBytes);
}
```

Because JavaScript operates on an in-memory buffer, `model.dat` sizes of 4 GiB or larger are rejected cleanly and directed to the streaming Python CLI (`openskp purge`).

## Rust API

Rust has `purge(data, &options)` on bytes and `purge_file(src, dst, &options)` on files, `purge_check` / `purge_check_file`, and `openskp purge` on the command line, with the same results, report and JSON as Python:

```rust
use openskp::{purge_check_file, purge_file, PurgeOptions};
use std::path::Path;

if purge_check_file("model.skp")?.worth_purging(0.3) {
    let result = purge_file(
        "model.skp",
        Some(Path::new("model_purged.skp")),
        &PurgeOptions::default(), // dry_run: true only reports
    )?;
    println!("{}", result.format_text());
}
```

The whole file is held in memory, so `model.dat` must be smaller than 4 GiB.

## What Is Removed — and What Is Kept

Every rule follows **"when unsure, keep"**:

- **Component and group definitions (`F901 > 7017 > 7117 > 7C15`)**: reachability is computed by cycle-safe BFS from the root model (`_reachable_definition_ids`, shared with `openskp.health_report`). Definitions not reachable from `ROOT` — including nested definitions placed only inside other unused definitions — are cut out; every kept definition is copied verbatim.
- **Paint materials (`F701 > 30D4 > 30D5 > C832`) and their files (`materials/<folder>/...`)**:
  - A material is removed only when its `CA32` owner byte is `0` (user paint material) and no root record or kept definition references its ID (`D107` entity/front material or `AF0D` back material).
  - **Selected material (`30D6`)**: the material currently selected in SketchUp is kept by default, matching SketchUp's own *Purge Unused*. Whenever a `30D6` tag points to a material ID that is not among the kept materials, `30D6` is omitted from `30D4` because SketchUp's C API refuses files with a dangling `30D6` reference.
  - **Non-paint materials (`CA32 != 0`) and external material folders**: image-backing materials and kept tag-colour materials (such as `Layer_*` folders referenced in `F801`) are never removed, even when a user paint material shares the same XML `name` attribute.
  - **Shared textures**: a removed material's archive folder is dropped only when no kept `material.xml` references `materials/<folder>/` (protecting colourized copies and SketchUp 2025 PBR materials that share another material's image file).
- **Tags / layers (`F801 > 3A98 > 3A99 > 3C8C`) and their tag-colour files (`materials/Layer_<folder>/...`)**:
  - `Layer0` (Untagged) is never removed.
  - Any other tag is kept if any root entity, hidden entity, nested entity, edge, instance, or kept definition references its ID (`D207`), and removed if unused or used only inside definitions removed in the same pass.
  - If the active tag (`3A9A`) is removed as unused, `3A9A` is reset to `Layer0`'s entity ID, matching SketchUp's own *Purge Unused*.
  - Removed tag IDs are stripped from scene hidden-tag lists (`0702 > 6D60 > 6D61 > 7148 > 7150`) and from tag folder member lists (`3E84`).
  - A removed tag's `3C8F > 32C8 > 32CC` `materials/<folder>/` archive entries are removed only when no kept material, kept tag, or kept `material.xml` still references that folder.
- **Empty tag folders (`F801 > 3A98 > 3A9B > 3E80`)**:
  - Non-root tag folders with no remaining tags and no non-empty child folders — including folders that become empty once unused tags or empty subfolders are removed — are pruned recursively (matching SketchUp's `layers.purge_unused_folders` / `SUModelPurgeEmptyLayerFolders`).
  - Removed folder IDs are stripped from scene hidden-folder lists (`0702 > 6D60 > 6D61 > 7148 > 7159`).
  - Any folder carrying an unexpected TLV subtag is kept conservatively.
- **Styles (`0602 > 6978 > 6979 > 6B6C`) and their files (`styles/<folder>/...`)**:
  - Keeps the active style (`697A`), its working-copy style (`697B > 6B6C`), and every style referenced by a scene (`0702 > 6D60 > 6D61 > 7148 > 714C`).
  - Removes all other styles and drops their `styles/<folder>/...` ZIP entries only when no kept style record, working copy, or kept `style.xml` references `styles/<folder>/`.
  - Never leaves a model with zero styles if the active style ID is missing or unresolvable.
- **Definition thumbnails (`thumbnails/...`)**: dropped only when referenced (`2A23`) exclusively by removed definitions and not by the root model or any kept definition.
- **Container sizes, ZIP64, and integrity word**:
  - Container sizes are read as 64-bit values combining each outer container's 32-bit header size with its `0063` upper-32-bit size word (`F401`, `F901`, `7017`, `7117`), and rewritten with updated low/high words when purged — dropping back to `0063 = 0` once under 4 GiB, or keeping `0063 >= 1` when the purged model still exceeds 4 GiB.
  - When a purged entry's uncompressed size, compressed size, archive offset, central directory size/offset, or entry count reaches the 32-bit/16-bit ZIP limits, `openskp.purge` writes standard ZIP64 local extra fields, Central Directory ZIP64 extra fields, and (when needed) ZIP64 End of Central Directory / Locator records matching SketchUp's layout.
  - Every untouched ZIP entry is streamed directly with its raw compressed bytes and exact original filename bytes (preventing CP437 corruption of non-ASCII UTF-8 entry names written without ZIP bit 11).
  - The 4-byte VFF header integrity word is recomputed with `_vff_integrity_word_from_crcs` (shared with `openskp.health_report`), matching SketchUp 2021–2026 desktop and C SDK saves.

## Safety & Error Handling

- The input file is never modified; passing an output path that resolves to or refers to the input file raises `ValueError`.
- Output is written to a sibling `.purge-tmp` file and atomically renamed into place; on any error, the temporary file is removed and nothing is left behind.
- Damaged archives (bad ZIP directory, bad CRC-32 / corrupt DEFLATE stream, truncated `model.dat`, or mismatched container size words) raise `SkpParseError`.

## Current Scope & Limitations

- **2021+ VFF files only**: pre-2021 classic MFC `.skp` files raise `ValueError` (`not a SketchUp 2021+ file`); pre-2021 reporting/purging and ports to .NET, Dart and C++ are tracked separately under `#825`.
