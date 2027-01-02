# File Provenance Report & Clean-Up

`openskp.provenance_report(path)` and `openskp.scrub(src, dst, ...)` (Python, since 1.8.0) inspect and clean up provenance traces in `.skp` files — modern 2021+ VFF and classic SketchUp 3–2020 MFC — without rebuilding the model.

- **`provenance_report`** returns everything the file records about where it came from, paired with the exact binary record, TLV tag path, or ZIP entry each item was read from and the entity it belongs to.
- **`scrub`** writes a copy of the `.skp` file without selected traces (never modifying the input file, and preserving every untouched record, geometry stream, material, texture byte stream, tag, scene, style, and attribute dictionary).

## What It Reports — and Never Guesses

The report records only what is stored in the file and never guesses. It never says `"created on 3 computers"` or `"written by X"`; it says **"3 different user folders appear in stored paths"** and lists where each path was read from.

> [!NOTE]
> **A user-folder name is not proof of authorship.** A texture image, component `.skp`, imported image, `.style` file, or `.skc` classification schema brought in from another person, library, or shared drive keeps the path stored when that asset was created or loaded, so paths from several machines or accounts routinely appear in a single model.

## Python API

```python
import openskp

report = openskp.provenance_report("model.skp")

print(report.format, report.sketchup_version, report.file_guid)
print(report.model_name, report.model_description)

for item in report.items:
    print(item.kind, item.value, "<-", item.source.format_short())

# Derived strictly from stored path fields (every item carries derived=True)
print(report.derived.distinct_user_folder_count, report.derived.user_folders)
print(report.derived.drive_letters, report.derived.network_shares)
print(report.derived.operating_systems)
```

Every `ProvenanceItem` has:
- `kind` (`str`) — one of the item kinds below;
- `value` — the stored string, Unix timestamp (`int`), or dictionary summary (`dict`);
- `source` (`ProvenanceSource`) — `record` (binary offset, TLV path, or ZIP entry), `entity_type` (`"file"`, `"model"`, `"definition"`, `"group_definition"`, `"image_definition"`, `"instance"`, `"group"`, `"image"`, `"material"`, `"layer"`, `"style"`, `"classification"`, `"scene"`, `"face"`, `"edge"`, `"text"`, `"dimension"`, `"section_plane"`), and `entity_name`;
- `derived` (`bool`) — `False` for stored records in `report.items`, `True` for path-derived entries in `report.derived.items`.

`report.to_dict()` returns a JSON-serializable `dict` (adding ISO-8601 `"utc"` strings alongside Unix integer timestamps on `"save_time"` and `"definition_load_time"` items), and `report.format_text()` formats the human-readable report printed by the CLI.

## Command-Line Interface

```bash
# Readable text report
openskp info --provenance model.skp

# Machine-readable JSON report
openskp info --provenance --json model.skp
```

## Stored Item Kinds & Binary Sources

| `kind` | Value | 2021+ VFF source | Classic (SketchUp 3–2020) source | SketchUp C SDK getter |
|:---|:---|:---|:---|:---|
| `format` | `"vff"` or `"classic"` | `VFF file header` | `file header @0x0000` | — |
| `sketchup_version` | Version string, e.g. `"25.0.575"`, `"17.0.1"` | `VFF file header` (`meta/meta.dat > 6400 > 7500` if different) | `file header @0x0020` | `SUModelGetVersion` |
| `file_guid` | Lowercase UUID (`xxxxxxxx-xxxx-...`) | `meta/meta.dat > 6400 > 6600` | `file header @0x0034` | `SUModelGetGuid` |
| `definition_guid` | 22-character IFC Base64 GUID | `model.dat > F901 > 7017 > 7117 > 7C15 > 7D15` | `CComponentDefinition.guid` | `SUComponentDefinitionGetGuid` |
| `save_client` | Client identifier per VFF save-history entry | `meta/meta.dat > 6400 > 7800 > C800 > C900 > CA00[i] > CB00` | — | — |
| `save_time` | Unix `time_t` (`int`) | `meta/meta.dat > 6400 > 7800 > C800 > C900 > CA00[i] > CC00` | `file header` `u32` (after saved-path string) | — |
| `definition_load_time` | Unix `time_t` (`int`) | `model.dat > F901 > 7017 > 7117 > 7C15 > 8115` | `CComponentDefinition.load_time` | `SUComponentDefinitionGetLoadTime` |
| `model_name` | Model name string | `meta/meta.dat > 6400 > 6A00` / `model.dat > 0902 > ModelProperties['Name']` | `CAttributeNamed 'ModelProperties'['Name']` | `SUModelGetName` |
| `model_description` | Model description string | `meta/meta.dat > 6400 > 6B00` / `model.dat > 0902 > ModelProperties['Description']` | `CAttributeNamed 'ModelProperties'['Description']` / `CSketchUpModel` header description | `SUModelGetDescription` |
| `contributor_record` | `dict` of `GSU_ContributorsInfo` entries | `B336('GSU_ContributorsInfo')` on model or definition | `CAttributeNamed 'GSU_ContributorsInfo'` | `SUModelGetAttributeDictionaries` / `SUEntityGetAttributeDictionaries` |
| `model_path` | Previous `.skp` save path | `meta/meta.dat > 6400 > 6F00` | `file header @0x0044` (3rd UTF-16LE string) | — |
| `texture_path` | Source texture file path | `materials/<folder>/material.xml (mat:texture/@textureFilename)` | `CMaterial.tex_file`, `CLayer.tex_file` | `SUTextureGetFilePath` |
| `definition_path` | Loaded `.skp` component path | `model.dat > F901 > 7017 > 7117 > 7C15 > 8015` | `CComponentDefinition.path` | `SUComponentDefinitionGetPath` |
| `image_path` | Imported `Image` file path | Image `7C15 > 8015` & backing `<auto>` `material.xml@textureFilename` | `CImage.path` & backing `<auto>` `CMaterial.tex_file` | `SUImageGetFileName` |
| `style_path` | Source `.style` file path or style watermark image path | `model.dat > 0602 > 7869 > 7969\|7B69 > 6C6B > 6E6B` and `styles/<folder>/style.xml (screenimage/@info_filename)` | `CSkpStyle.path` and `CWatermark.info_filename` | — |
| `classification_path` | Source folder or file path of a loaded `.skc` classification schema | `model.dat > 0502 > 8467 > 8567` | `CSchemaZipFile.path` (`CSchemaFile.path`) | `SUModelGetClassifications` |
| `geolocation` | `GeoReference` entries `dict` or `ShadowInfo` `dict` (`city`, `country`, `latitude`, `longitude`, `tz_offset`, `is_georeferenced`) of the model and of each scene that saves its shadows | `B336('GeoReference')`, `model.dat > 0402 > 9065` and `model.dat > 0702 > 606D > 616D > 4871 > 4E71 > 9065` | `CAttributeNamed 'GeoReference'`, `CShadowInfo` and `CViewPage > CShadowInfo` (without the scene's name when the scene list is not readable) | `SUModelIsGeoReferenced`, `SULocationGetLatLong`, `SUShadowInfoGetValue` |
| `warehouse_dictionary` | `{"name", "entry_count", "entries"}` for `3DWarehouse` | `B336('3DWarehouse')` and `materials/*/material.xml (AttributeDictionary '3DWarehouse')` | `CAttributeNamed '3DWarehouse'` | `SUEntityGetAttributeDictionaries` |
| `plugin_dictionary` | `{"name", "entry_count"}` (plus `"folder_path_count"` when `> 0`) for non-built-in dictionaries | `B336(...)` in `model.dat` and `<n0:AttributeDictionaries>` in `materials/*/material.xml` | `CAttributeNamed` on model, definitions, instances, groups, faces, materials, layers | `SUModelGetAttributeDictionaries` / `SUEntityGetAttributeDictionaries` |
| `email_address` | Email address found inside a stored string | Exact string tag / XML attribute / dictionary key or value | Exact class field / dictionary key or value | — |
| `web_address` | `http://`, `https://`, or `www.` URL in a stored string | Exact string tag / XML attribute / dictionary key or value | Exact class field / dictionary key or value | — |

## Derived Path Summary (`report.derived`)

From `model_path`, `texture_path`, `definition_path`, `image_path`, `style_path`, and `classification_path` items (including `file://` URIs), plus folder-path counts inside attribute dictionaries, `report.derived` computes and marks with `derived=True`:

- **`user_folders`** (`distinct_user_folder_count`, item kind `derived_user_folder`) — account folder names from `X:\Users\<name>\...`, `X:\Documents and Settings\<name>\...`, `/Users/<name>/...`, and `/home/<name>/...`;
- **`drive_letters`** (`distinct_drive_letter_count`, item kind `derived_drive_letter`) — uppercase Windows drive roots (`"C:"`, `"D:"`, …);
- **`network_shares`** (`distinct_network_share_count`, item kind `derived_network_share`) — UNC server/share roots normalized as `\\server\share`;
- **`operating_systems`** (`distinct_operating_system_count`, item kind `derived_operating_system`) — `"Windows"`, `"macOS"`, `"Linux"`, or `"POSIX"` implied by each path's syntax or root prefix;
- **`dictionary_paths`** (item kind `derived_dictionary_path`) — each attribute dictionary whose keys or values contain folder paths (`{"dictionary", "entity_type", "entity_name", "path_count"}`), reporting only the dictionary name, owner, and count (**never** the attribute values).

---

## Clean-Up Before Sharing (`openskp.scrub` / `openskp scrub`)

Files written by OpenSKP up to 1.11.0 hold the full path of every texture that was added from a file. Later versions store only the file name. SketchUp itself still stores full paths.

`openskp.scrub(src, dst, *, remove=None, keep=None, dry_run=False)` writes a copy of `src` to `dst` without chosen provenance traces:

- **2021+ VFF files**: re-encodes only the modified records inside `meta/meta.dat`, `model.dat`, and affected `materials/*/material.xml` and `styles/*/style.xml` entries, preserves the raw compressed stream, compression method, flags, and extra fields of every untouched ZIP entry verbatim, and recomputes the 4-byte VFF header integrity word.
- **Classic (SketchUp 3–2020 MFC) files**: replaces stored path strings (including `CSkpStyle`, `CWatermark`, and `CSchemaZipFile` tail paths), load timestamps, GUIDs, and shadow location fields at their exact byte spans, and replaces removed `CAttributeNamed` dictionaries inside their owning `CAttributeContainer` with an equal-slot empty preamble chain so zero MFC store-map indices shift anywhere in the file.
- **Input safety**: `src` is never modified; passing an output path that resolves to or refers to the same file as `src` raises `ValueError`. If an individual record cannot be modified safely (for example, a classic container whose sole `CAttributeNamed` holds the file's `0xFFFF` class declaration while a later container keeps a dictionary referencing that class slot), it is left untouched and reported in `result.not_removed` with the exact reason.

### Python API

```python
import openskp

# Default clean-up: contributor record, folder prefixes on paths, definition load times
result = openskp.scrub("model.skp", "model_clean.skp")
print(len(result.removed), len(result.kept), len(result.not_removed))

# Opt in to additional categories, or preview without writing dst
result = openskp.scrub(
    "model.skp",
    "model_clean.skp",
    remove=["location", "history", "guids", "plugin-dictionaries", "warehouse"],
    keep=["definition-load-times"],
    dry_run=True,
)
```

`ScrubResult` provides:
- `removed`, `kept`, `not_removed` — tuples of `ScrubActionItem(kind, value, source, after, reason, hint)`, using the exact same `kind` and `ProvenanceSource` as `provenance_report` (when a kept plugin dictionary holds folder paths, `hint` suggests `--remove plugin-dictionaries`);
- `changed_archive_entries` — `ArchiveEntryDiff(name, before_bytes, after_bytes, delta_bytes)` for modified 2021+ ZIP entries (`()` for classic files);
- `changed_byte_ranges` — count of contiguous modified byte ranges in classic files (`0` for VFF files);
- `to_dict()` and `format_text()`.

### CLI

```bash
# Default clean-up (contributor, paths, definition-load-times)
openskp scrub input.skp output.skp

# Opt-in categories (--remove accepts one or more names, comma lists, or 'all')
openskp scrub input.skp output.skp --remove location history guids plugin-dictionaries warehouse

# Retain specific default categories, preview without writing, or emit JSON
openskp scrub input.skp output.skp --remove all --keep guids --dry-run --json
```

### Categories

| Category | Default? | What is changed in the copy |
|:---|:---:|:---|
| `contributor` | **Removed by default** | Removes `GSU_ContributorsInfo` attribute dictionaries (`LastModifiedByKey`, `NicknamesKey`, `UserIdsKey`, …). |
| `paths` | **Removed by default** | Strips directory, drive, and UNC share prefixes from `texture_path`, `definition_path`, `image_path`, `style_path` (including `style.xml` `screenimage/@info_filename` and classic `CWatermark.info_filename`), and `classification_path` so only the bare filename remains (or `""` when the record stores a directory without a filename, as SketchUp's `0502 > 8467 > 8567` and `CSchemaZipFile.path` do), and empties `model_path` to `""`. |
| `definition-load-times` | **Removed by default** | Sets component, group, and image `definition_load_time` (`8115` / `CComponentDefinition.load_time`) to `0`. |
| `location` | `--remove location` | Removes `GeoReference` (and `TempShadowInfo`) dictionaries, sets VFF `meta/meta.dat > 6400 > 7100` to `0`, and clears the place in `ShadowInfo` (`City=""`, `Country=""`, `Latitude=0`, `Longitude=0`, `TZOffset=0`, `North=(0, 1, 0)`), in the model and in every scene that saves its shadows. Times, light and dark stay. |
| `history` | `--remove history` | Empties VFF `meta/meta.dat > 6400 > 7800 > C800 > C900` save-history entries (`save_client` and `save_time`) and sets classic header `save_time` to `0`. |
| `guids` | `--remove guids` | Replaces `file_guid` and every `definition_guid` with fresh random version-4 UUIDs. |
| `plugin-dictionaries` | `--remove plugin-dictionaries` | Removes non-built-in `AttributeDictionary` records across `model.dat`, `materials/*/material.xml`, and classic `CAttributeNamed` containers (model, definitions, instances, groups, faces, edges, materials, layers, scenes, and annotations). |
| `warehouse` | `--remove warehouse` | Removes `3DWarehouse` attribute dictionaries. |

### What `openskp scrub` Does Not Remove

`openskp scrub` **never edits content typed or drawn by the modeller**, even when that content contains an email address, web address, personal name, or project identifier:

1. **Model, component, group, material, tag/layer, scene, style, and section-plane names and descriptions** (`model_name`, `model_description`, definition descriptions, instance names, scene descriptions, style descriptions) are never modified.
2. **3D text, leader-text (`CText` / `F055`), and dimension labels (`CDimensionLinear` / `CC5B`)** are never modified.
3. **Values inside kept attribute dictionaries** (such as `ModelProperties`, `dynamic_attributes`, or plugin/3D Warehouse dictionaries in `model.dat`, `materials/*/material.xml`, or classic `CAttributeNamed` when `plugin-dictionaries` / `warehouse` are not passed to `--remove`) are never altered; dictionaries holding folder paths are flagged by name, owner, and path count in `report.derived.dictionary_paths` and in `result.kept` with a `--remove` hint, and any email or web addresses inside kept strings remain listed in `result.kept`.
4. **Bare filenames on textures, definitions, images, and styles** (for example `brick.png` or `client_logo.png`) are preserved so SketchUp's material and image filename references stay intact.
5. **Embedded preview thumbnails and texture pixel data** (`meta/model_thumbnail.png`, `meta/preview_thumbnail.png`, `CThumbnail`, and material image streams) are copied byte-for-byte so the model and its textures remain identical.
6. **File format and SketchUp version headers** (`format`, `sketchup_version`) are preserved so SketchUp opens the copy under its original format version.
