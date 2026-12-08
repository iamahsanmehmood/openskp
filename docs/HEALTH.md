# Model Health Report

`openskp.health_report(source)` and `openskp info --health` inspect a `.skp` file — modern 2021+ VFF or classic SketchUp 3–2020 MFC — or an already-parsed `SkpModel` and report plain structural facts read from the file, each paired with the binary record, TLV tag path, or ZIP entry where it was found: geometry and solid health, unused/duplicate definitions/materials/tags, where the file size goes and estimated purge savings, container and TLV damage checks, broken references, and a plain verdict line.

## What It Reports — Facts, Not Guesses

Every field in `ModelHealthReport` is a direct count, byte measurement, checksum check, or structural property of the file's records. It does not guess modelling intent, modify the input file, or infer whether open edges or loose polylines are mistakes (for example, a 2D plan drawing or structural framing line model legitimately consists of loose edges with zero faces).

## Python API

```python
import openskp

report = openskp.health_report("model.skp")

print(report.verdict_text)  # "fine", "purge would save 1.4 MB", or "needs repair (...)"
print(report.solid_count, report.open_edge_count, report.stray_edge_count)
print(report.size_breakdown.purge_savings_bytes, report.damage.has_damage)
print(report.broken_reference_count)

for defn in report.size_breakdown.heaviest_definitions[:5]:
    print(defn.name, defn.estimated_disk_bytes, defn.raw_bytes, "unused=" + str(defn.unused))

for ref in report.broken_references:
    print(ref.kind, ref.target, "<-", ref.source.record)
```

`openskp.health_report(...)` accepts a file path (`str` or `pathlib.Path`), an open `SkpFile`, or an already-parsed `SkpModel`.

`report.to_dict(include_edge_ids=False)` returns a JSON-serializable `dict` (pass `include_edge_ids=True` to include the sorted per-definition `open_edge_ids`, `stray_edge_ids`, `non_manifold_edge_ids`, and `zero_length_edge_ids` arrays in addition to their counts), and `report.format_text()` returns the human-readable report printed by `openskp info --health`.

## Command-Line Interface

```bash
# Readable text report
openskp info --health model.skp

# Machine-readable JSON report
openskp info --health --json model.skp
```

## Reported Facts, Sources, and SketchUp C SDK Counterparts

### 1. Per-Definition and Root Geometry Health (`report.root` and `report.definitions`)

Each `DefinitionHealth` entry covers `model.root` (`kind == "root"`, source `model.dat > F601` in VFF or `classic root entity list` in classic files) or one `Definition` in `model.definitions` (`kind` in `{"component", "group", "image"}`, source `model.dat > F901 > 7017 > 7117 > 7C15 (id=...)` in VFF or `CComponentDefinition#<slot>` in classic files):

| Field | Rule | SketchUp C SDK counterpart |
|:---|:---|:---|
| `manifold_edge_count` | Edges in `Definition.edges` referenced by **2** co-edges across `Definition.faces` loops | `SUEdgeGetNumFaces == 2` |
| `open_edge_count` (`open_edge_ids`) | Edges referenced by **1** face co-edge (boundary / leak edges) | `SUEdgeGetNumFaces == 1` |
| `stray_edge_count` (`stray_edge_ids`) | Edges referenced by **0** face co-edges (loose edges) | `SUEdgeGetNumFaces == 0` |
| `non_manifold_edge_count` (`non_manifold_edge_ids`) | Edges referenced by **3 or more** face co-edges (internal fins or shared seams) | `SUEdgeGetNumFaces >= 3` |
| `zero_length_edge_count` (`zero_length_edge_ids`) | Edges whose start and end vertices have identical `(x, y, z)` coordinates (or `v1_id == v2_id`) | `SUEdgeGetStartVertex` / `SUEdgeGetEndVertex` |
| `is_solid` | `face_count > 0`, `edge_count > 0`, and **every edge in the definition is used by exactly two faces** (`manifold_edge_count == edge_count`) | `SUEntitiesGetNumFaces > 0` and all `SUEdgeGetNumFaces == 2` |
| `is_manifold` | `is_solid and child_instance_count == 0` (closed 2-manifold mesh with no nested component, group, or image placements inside it) | `SUComponentDefinitionIsManifold` |
| `instance_count` | Total `Instance` placements anywhere in the file (`model.root` and all `model.definitions`) referencing this definition (`0` on `ROOT`) | `SUComponentDefinitionGetNumInstances` |
| `reachable_from_root` | `True` when `ROOT` reaches this definition through one or more `Instance` placements (`O(\|D\| + \|I\|)` BFS over definition IDs, cycle-safe) | `SUComponentDefinitionGetNumUsedInstances > 0` |
| `unused` | `kind != "root" and instance_count == 0` | `SUComponentDefinitionGetNumInstances == 0` |
| `is_empty` | Zero faces, edges, child placements, texts, dimensions, section planes, construction lines, and construction points | `SUEntities` all counts `== 0` |

> [!NOTE]
> SketchUp's `SUEdgeGetNumFaces` counts co-edge attachments (`SUEdgeUseRef`) on an edge: if a single face contains an interior slit that traverses the same edge forward and backward, SketchUp reports `2` face uses on that edge. `openskp.health_report` counts co-edge entries across `Face.loops` the same way so `open_edge_count`, `stray_edge_count`, `manifold_edge_count`, `non_manifold_edge_count`, and `is_solid` match `SUEdgeGetNumFaces` identically.

### 2. Model-Wide Definition, Material, Tag, and Read-Completeness Facts

| Report collection / field | What is reported | Source location (`HealthSource.record`) | SketchUp C SDK counterpart |
|:---|:---|:---|:---|
| `unused_definitions` (`unused_definition_count`) | Definitions with `instance_count == 0` (no placement anywhere in the file) | `model.dat > F901 > 7017 > 7117 > 7C15 (id=...)` / `CComponentDefinition#<slot>` | `SUComponentDefinitionGetNumInstances == 0` |
| `unreachable_definitions` (`unreachable_definition_count`) | Definitions with `instance_count > 0` that are placed only inside unused definitions (`reachable_from_root == False`) | Same as above | `SUComponentDefinitionGetNumInstances > 0` and `SUComponentDefinitionGetNumUsedInstances == 0` |
| `empty_definitions` (`empty_definition_count`) | Definitions containing zero geometry, child placements, annotations, section planes, or guides | Same as above | — |
| `duplicate_materials` (`duplicate_material_group_count`, `duplicate_material_count`) | Groups of 2+ user materials under distinct names with identical RGB `(r, g, b)`, opacity (`round(transparency, 6)`), colourization mode (`colorized`, `colorize_type`), and raw embedded texture bytes (`SHA-256` and byte length). Internal `Image`-owned materials (`SUMaterialOwnerType_Image`, read directly from binary owner byte `CA32 == 1` in VFF `F701 > C832` and `avg[4] == 1` in classic `CMaterial`, counted in `image_material_count`) are excluded while real `MaterialManager` user materials (including `<auto>1`, `<auto>2`, …) are kept, and materials with missing texture bytes are never merged as equal | `materials/<folder>/material.xml` / `CMaterial#<slot>` | `SUModelGetMaterials` (`SUMaterialGetColor`, `SUMaterialGetUseOpacity`, `SUMaterialGetOpacity`, `SUMaterialGetType`, `SUTextureWriteOriginalToFile`) |
| `unused_materials` (`unused_material_count`) | User materials not referenced by any face (front or back), component/group/image placement, text, dimension, edge, section plane, or guide | `materials/<folder>/material.xml` / `CMaterial#<slot>` | `SUDrawingElementGetMaterial`, `SUFaceGetFrontMaterial`, `SUFaceGetBackMaterial` |
| `missing_texture_materials` (`missing_texture_material_count`) | Textured materials whose embedded image byte stream is absent or empty (`Texture.data` is `None` or `b""`) | `materials/<folder>/material.xml` / `CMaterial#<slot>` | — |
| `unused_tags` (`unused_tag_count`) | Non-`Layer0` tags in `SkpModel.layers` not assigned to any face, edge, placement, text, dimension, section plane, guide, or root/definition container (`8813 > D007 > D207`) | `model.dat > F801 > 983A > 993A > 8C3C (id=...)` / `CLayer#<slot>` | `SUModelPurgeUnusedLayers` |
| `partial_read` (`unread_root_entities`, `unread_root_source`) | Non-zero when a classic MFC file's root entity list stopped early at an unreadable record (`SkpModel.unread_root_entities > 0`) | `classic root entity list` | — |

### 3. Where the Size Goes (`report.size_breakdown`)

`report.size_breakdown` is a `SizeBreakdown` dataclass showing how the file's bytes are distributed and estimating how much purging unused items would save on disk:

| Field | What is measured |
|:---|:---|
| `file_bytes`, `header_bytes` | Total `.skp` file size on disk and (for VFF) the leading SketchUp header bytes before the ZIP signature (`PK\x03\x04`) |
| `model_data_raw_bytes`, `model_data_compressed_bytes` | Uncompressed and compressed size of `model.dat` in VFF (both equal `file_bytes` in classic MFC files) |
| `heaviest_definitions` (`tuple[DefinitionSizeItem, ...]`) | All definitions sorted largest-first by `estimated_disk_bytes`, with exact `raw_bytes` (TLV `7C15` record + thumbnail in VFF; exclusive `CComponentDefinition` bytes in classic MFC), `face_count`, `edge_count`, `instance_count`, `reachable_from_root`, and `unused` |
| `unused_definition_sizes`, `unused_definitions_raw_bytes`, `unused_definitions_disk_bytes` | Every definition not reachable from `ROOT` (both zero-instance unused definitions and nested unreachable definitions placed only inside unused definitions) |
| `heaviest_textures` (`tuple[TextureSizeItem, ...]`), `textures_raw_bytes`, `textures_compressed_bytes`, `unused_textures_raw_bytes`, `unused_textures_disk_bytes` | Embedded texture entries sorted largest-first by compressed size, marked `used_by_reachable=True/False` (textures referenced only inside unused/unreachable definitions are counted as purgeable, matching SketchUp's purge order) |
| `attribute_dictionaries` (`tuple[AttributeDictionarySizeItem, ...]`), `attribute_dictionaries_raw_bytes`, `attribute_dictionaries_disk_bytes` | Aggregate byte footprint, dictionary count (`entry_count`), and key count (`key_count`) grouped by dictionary name across `model.dat` (`B436`+`B536`), VFF `materials/*/material.xml` (`<n0:AttributeDictionary>`), and classic `CAttributeNamed` records |
| `styles_compressed_bytes`, `thumbnails_compressed_bytes`, `other_compressed_bytes` | Remaining archive/file categories |
| `purge_savings_bytes` | Estimated disk bytes freed by purging unreachable definitions (scaled by `model.dat`'s compression ratio in VFF, plus exclusive definition thumbnails), materials not used by any reachable entity (and their `material.xml` + exclusive texture entries), and unused VFF styles |

### 4. File and Container Damage (`report.damage`)

`report.damage` is a `DamageReport` dataclass (`damage.has_damage` is `True` if any check trips). On a damaged `.skp` file (valid SketchUp header magic `\xff\xfe\xff\x0e`) whose full `parse()` raises `SkpParseError`, `health_report()` still returns a populated `ModelHealthReport` carrying all container/TLV findings and `damage.parse_error` instead of crashing; non-SKP files (bad header magic) and missing paths still raise `SkpParseError` / `FileNotFoundError`.

| Field | What is checked |
|:---|:---|
| `model_data_over_4gib`, `model_data_size_bytes` | Flags VFF files whose `model.dat` ZIP entry exceeds the 32-bit TLV limit (`>= 4 GiB`), checked in `O(1)` RAM from the ZIP64 directory and streaming inflation |
| `wrapped_size_words` (`tuple[WrongSizeWord, ...]`) | Identifies 32-bit wrapped container lengths (`F401`, `F901`, `7017`, `7117`) when `model.dat >= 4 GiB` |
| `wrong_size_words` (`tuple[WrongSizeWord, ...]`) | Header-only TLV scan of `model.dat` and `meta/meta.dat` flagging overflowing record size words (`kind="overflow"`), trailing bytes after top-level TLV records (`kind="trailing_bytes"`), ZIP local-vs-central or decompressed size mismatches (`kind="zip_size_mismatch"`), truncated ZIP directories (`kind="truncated"`), and classic MFC truncation (`tag="MFC"`, `kind="truncated"`) |
| `integrity_word_checked`, `integrity_word_valid`, `stored_integrity_word`, `expected_integrity_word`, `integrity_word_source` | Verifies the 32-bit VFF header integrity word across all ZIP entry CRC-32 values (even-indexed entries via reflected un-pre-inverted CRC-32 with post-inversion, then odd-indexed entries via standard CRC-32 of `(crc - 42) & 0xFFFFFFFF`), matching SketchUp 2021–2026 desktop and C SDK saves regardless of `meta/meta.dat` index |
| `bad_crc_entries` (`tuple[BadCrcEntry, ...]`) | Streams every VFF ZIP entry in 1 MiB chunks (`O(1)` RAM), checking local vs central header CRC-32, DEFLATE integrity, and computed vs stored CRC-32 |
| `parse_error`, `parse_error_source` | Fatal parser error message (plain ASCII) when full model decoding could not complete |

#### Observed SketchUp C API (`SketchUpAPI.dll` 2025) behaviour on damaged copies

Tested on damaged copies of models built with `create()` / `create_vff()` and `garden_studio_su2017.skp`:

| Damage / Broken-Reference Kind | SketchUp C API (`SUModelCreateFromFile` / `SUModelFixErrors`) | `openskp.health_report` |
|:---|:---|:---|
| Wrong VFF header integrity word | Opens silently (`rc=0`, `SUModelFixErrors` fixes 0) | `needs repair (wrong integrity word)` |
| Bad ZIP CRC on texture or thumbnail | Opens silently (`rc=0`, `SUModelFixErrors` fixes 0) | `needs repair (1 bad ZIP CRC)` |
| Bad ZIP CRC on `model.dat` or `style.xml` | Refuses (`rc=7` or `rc=12`) | `needs repair (1 bad ZIP CRC, parse error)` |
| Truncated VFF ZIP directory or wrong ZIP local size | Refuses (`rc=7`) | `needs repair (1 wrong size word...)` |
| Synthetic ZIP64 `model.dat >= 4 GiB` header | Refuses (`rc=7`) | `needs repair (model data over 4 GiB, ...)` |
| Wrong TLV size word (top-level or nested in `F901`) | Refuses (`rc=12`) | `needs repair (N wrong size word(s)...)` |
| Missing VFF `materials/<name>/material.xml` | Opens silently (`rc=0`, `SUModelFixErrors` fixes 0) | `needs repair (1 broken material reference)` |
| Dangling VFF face `material_id` or instance definition ID | Refuses (`rc=12`) | `needs repair (1 broken material/definition reference)` |
| Missing VFF active/working style, dangling scene style ID, or classic SketchUp 6+ file with no styles | Refuses (`rc=12`) | `needs repair (N broken style reference(s))` |
| Classic truncated file or partial root read | Refuses (`rc=12`) | `needs repair (...)` |

### 5. Broken References (`report.broken_references`)

`report.broken_references` (`report.broken_reference_count`) lists `BrokenReference` items (`kind` in `{"definition", "material", "style"}`, `target`, `source`, `reference_count`, `detail`) for entities referenced by the file that are missing or malformed:

- **Definitions:** any `Instance` in `model.root` or `model.definitions` whose `ref_idx` is absent from `model.definitions`.
- **Materials:** in VFF, any `model.dat > F701 > C832` entry whose `materials/<folder>/material.xml` is missing or malformed XML (when not already explained by a bad ZIP CRC on its texture); in both formats and in-memory `SkpModel`, any face, placement, text, or dimension referencing a `material_id` absent from `model.materials_by_id`.
- **Styles:** in VFF, any active (`0602 > 7869 > 7A69`), catalog-listed (`7969`), working-copy (`7B69`), or scene (`0702 > 7148 > 4C71`) style reference whose style ID is absent from the catalog or whose `styles/<name>/style.xml` is missing or malformed XML; in classic SketchUp 6–2020 files, an empty style table (`len(model.styles) == 0`; SketchUp 3–5 files legitimately omit styles).

### 6. Plain Verdict Line (`report.verdict` and `report.verdict_text`)

Every report carries a short machine code `report.verdict` and a plain ASCII `report.verdict_text` (also printed as the first line of `format_text()`):

- `verdict == "needs_repair"` -> `"needs repair (<comma-separated damage, partial-read, or broken-reference reasons>)"`
- `verdict == "purge"` -> `"purge would save <size>"` (when undamaged and `size_breakdown.purge_savings_bytes > 0`)
- `verdict == "fine"` -> `"fine"` (when undamaged, no broken references, and nothing purgeable)
