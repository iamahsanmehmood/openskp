# Dataset Builder

`openskp.dataset.build(src, out_dir, ...)` and `openskp dataset build <folder> <out>` (Python, since 1.8.0) turn a folder of `.skp` files — modern 2021+ VFF and classic SketchUp 3–2020 MFC — into deterministic machine-learning records using OpenSKP's existing reader (`SkpFile.parse()`, `SkpModel`, and scene triangulation/transform helpers).

> [!IMPORTANT]
> **OpenSKP ships tools, not collected models.** Whether a set of `.skp` models may be used for training or evaluation depends on where those models came from and on their licence and terms of use. Checking and complying with those terms stays with the person building the dataset.

For inspecting and removing stored user-folder paths, contributor keys, geo-location, or plugin dictionaries before sharing or indexing `.skp` files, see **[docs/PROVENANCE.md](PROVENANCE.md)** (`openskp info --provenance` and `openskp scrub`).

---

## Installation

JSONL (`models.jsonl`), compressed NumPy archives (`arrays/<model_id>.npz`), and `summary.json` work out of the box with `openskp`. Install the optional `parquet` extra to also emit `models.parquet`:

```bash
pip install openskp
pip install "openskp[parquet]"   # optional: enables models.parquet via pyarrow
```

---

## Command-Line Interface

```bash
# Build JSONL + per-model .npz arrays (+ models.parquet automatically if pyarrow is installed)
openskp dataset build ./skp_models ./out_dataset

# Control worker count, per-file timeout (seconds), Parquet output, and JSON summary output
openskp dataset build ./skp_models ./out_dataset --workers 4 --timeout 180 --no-parquet
openskp dataset build ./skp_models ./out_dataset --parquet --json
```

Flags:
- `--workers N` — maximum concurrent worker processes (default: `min(os.cpu_count(), 4)`).
- `--timeout SECONDS` — per-file timeout in seconds (`<= 0` disables the timeout; default: `120`).
- `--parquet` / `--no-parquet` — require `models.parquet` (error if `pyarrow` is missing) or skip it even when `pyarrow` is installed. When neither flag is passed, `models.parquet` is written if and only if `pyarrow` is installed.
- `--include-hidden` — include faces (`Face.hidden`) and placements (`Instance.hidden`) carrying SketchUp's *Hide* flag (omitted by default, matching `build_scene()`).
- `--no-recursive` — inspect only `.skp` files directly inside `<folder>` rather than recursing into subdirectories.
- `--json` — print the deterministic `summary.json` object to standard output.

---

## Python API

```python
import json
import numpy as np
import openskp

summary = openskp.dataset.build(
    "./skp_models",
    "./out_dataset",
    workers=4,
    timeout=120.0,
    parquet=None,          # auto-detect pyarrow; True requires it, False skips it
    include_hidden=False,
    recursive=True,
)
print(summary.format_text())

# Inspect one record and its companion NumPy arrays
with open("./out_dataset/models.jsonl", encoding="utf-8") as fh:
    rec = json.loads(fh.readline())

with np.load(f"./out_dataset/{rec['arrays_path']}", allow_pickle=False) as arrs:
    vertices = arrs["vertices"]                    # (V, 3) float32, glTF Y-up metres
    triangles = arrs["triangles"]                  # (T, 3) int32
    tri_face = arrs["triangle_face_index"]         # (T,) int32 -> 0 .. F-1
    face_mat = arrs["face_material"]               # (F,) int32 -> -1 or index into rec["labels"]["materials"]
    tri_mat = face_mat[tri_face]                   # (T,) int32 per-triangle material index
```

To extract a single `.skp` file in-process without writing files to disk:

```python
record, arrays = openskp.dataset.extract_model("chair.skp", include_hidden=False)
```

---

## Output Layout & Determinism

```text
<out>/
├── models.jsonl          # UTF-8 JSON Lines (LF), one record per succeeded model, sorted by source_file
├── models.parquet        # Optional Snappy-compressed Parquet table mirroring models.jsonl (when pyarrow is installed)
├── summary.json          # Deterministic build manifest (counts, partial_files, failed_files; no timestamps)
└── arrays/
    └── <model_id>.npz    # Pickle-free NumPy .npy v1.0 arrays per model with fixed ZIP timestamps
```

- **Same input, same bytes out:** discovered `.skp` paths are sorted in POSIX relative order; label vocabularies, definitions, tags, and materials are canonically sorted; `-0.0` and non-finite floats are normalized to `0.0`; `models.jsonl` and `summary.json` use `\n` line endings and carry no wall-clock timestamps (`DatasetBuildSummary.elapsed_seconds` is returned only in memory); and every `.npz` entry uses `.npy` format `1.0` (`allow_pickle=False`), sorted member names, deflate level `6`, and fixed ZIP header timestamp `1980-01-01 00:00:00`.
- **One process per file with timeout:** `openskp.dataset.build` spawns a fresh `python -m openskp.dataset --_worker` child process for each `.skp` file so peak memory is reclaimed by the OS after every model and any hung or crashing file is terminated cleanly after `timeout` seconds and recorded in `summary.json`.

---

## Record Schema (`models.jsonl` and `models.parquet`)

Each row in `models.jsonl` (and `models.parquet`) represents one successfully parsed `.skp` file:

| Field | Type | Description & Reader Source |
|:---|:---|:---|
| `schema_version` | `str` | Dataset record schema version (`"1.0"`). |
| `model_id` | `str` | Filesystem-safe slug derived from `source_file` (disambiguated with an 8-hex SHA-256 suffix when stems collide or exceed 64 characters). |
| `source_file` | `str` | Forward-slash path of the `.skp` file relative to `<folder>` (or bare filename when `<folder>` is a single file). |
| `file_sha256` | `str` | Lowercase SHA-256 digest of the input `.skp` bytes. |
| `format` | `str` | `"vff"` (SketchUp 2021+ ZIP/TLV container) or `"classic"` (SketchUp 3–2020 MFC `CArchive` container), from `openskp.legacy.is_legacy`. |
| `sketchup_version` | `str` | File version string without braces (e.g. `"25.0.575"`, `"17.0.1"`), from `SkpModel.version`. |
| `units` | `str \| null` | Unit-system name from VFF `meta/meta.dat` (`SkpModel.units`), or `null` on classic files where unit enum integers live in `UnitsOptions`. |
| `partial_read` | `bool` | `true` when `unread_root_entities > 0`. |
| `unread_root_entities` | `int` | Count of classic top-level entities dropped after an unreadable root record (`SkpModel.unread_root_entities`, `0` on complete reads and VFF files). |
| `warnings` | `list[str]` | Unique `openskp.*` logger warnings emitted while reading the file (e.g. classic partial-read stop warnings or unsupported embedded texture formats). |
| `arrays_path` | `str` | Relative path `"arrays/<model_id>.npz"` to this model's NumPy archive. |
| `mesh` | `object` | World-space mesh summary: `coordinate_frame` (`"gltf_y_up_meters"`), `vertex_count` (`V`), `triangle_count` (`T`), `face_count` (`F`), `tagged_face_count` (faces whose resolved tag is not `"Layer0"`), `painted_face_count` (faces with a resolved front material), `definition_face_count` (faces belonging to a non-`ROOT` definition), `bounds_min` (`[x, y, z]` or `null`), and `bounds_max` (`[x, y, z]` or `null`). |
| `labels` | `object` | Per-model string vocabularies indexed by the integer label arrays in `<model_id>.npz`: `tags` (sorted tag names), `materials` (sorted material names), `definitions` (`["ROOT", ...]` aligned 1:1 with `scene_graph.definitions`), and `instance_paths` (`["ROOT", ...]` aligned 1:1 with `scene_graph.nodes`). |
| `tag_metadata` | `list[object]` | Sorted tags from `SkpModel.layers`: `name`, `color_rgb` (`[r, g, b]`), `hidden`, `line_style`. |
| `material_metadata` | `list[object]` | Sorted materials from `SkpModel.materials`: `name`, `color_rgba` (`[r, g, b, a]`), `opacity` (`(a / 255) * Material.transparency`, matching `_face_groups.resolve_transparency`), `has_texture`, `texture_filename` (basename only, never a host folder path), and `colorized`. |
| `scene_graph` | `object` | `definitions` and flattened pre-order `nodes` (detailed below). |
| `text_fields` | `object` | `model_name`, `model_description`, `texts`, `dimension_texts`, `names`, and `descriptions` (detailed below). |
| `cameras` | `object` | `model_camera` (`SkpModel.camera`) and `scenes` (`SkpModel.pages`) in both native SketchUp Z-up inches and glTF Y-up metres (detailed below). |

### Scene Graph (`scene_graph`)

- **`scene_graph.definitions`** (`0 .. D-1`, aligned 1:1 with `labels.definitions` and `face_definition`):
  - `definition_index` (`int`), `key` (`"ROOT"` or `"def_k"`), `label` (unique label in `labels.definitions`, disambiguated with `[0]`/`[1]` if two definitions share the same name), `name` (raw `Definition.name`, `"ROOT"` for root), `description` (`Definition.description`, `SkpModel.description` on `ROOT`), `guid` (`Definition.guid`), `kind` (`"root"`, `"component"`, `"group"`, `"image"`), `is_group`, `is_image`, `always_faces_camera`, `own_vertex_count`, `own_edge_count`, `own_face_count`, and `instances` (direct child `Instance` placements from `Definition.instances` with `skp_matrix_in` 13-float SketchUp matrix in inches and `local_matrix` 16-float row-major 4x4 matrix in Y-up metres).
- **`scene_graph.nodes`** (`0 .. N-1`, aligned 1:1 with `labels.instance_paths`, `face_instance_path`, `instance_local_matrices`, and `instance_world_matrices`):
  - Pre-order traversal of placed instances starting at `node_index = 0` (`"ROOT"`, `parent_index = -1`).
  - Repeated sibling step names under the same parent are disambiguated as `StepName[0]`, `StepName[1]`, etc. (e.g. `"ROOT / WorkTable / SteelLeg[0]"`), while `name_is_generated` mirrors `InstanceNode.name_is_generated` (`true` when neither an explicit `Instance.name` nor a non-generic `Definition.name` was stored).
  - `own_tag` is the placement's own tag (`Instance.layer`, defaulting to `"Layer0"`), `tag` is the inherited effective tag down the placement chain, `material` is the placement's own painted material (`Instance.material_id`), `inherited_material` is the material inherited by unpainted faces inside this placement, and `local_matrix` / `world_matrix` are flattened 16-float row-major 4x4 transforms in glTF Y-up metres (`world[child] == world[parent] @ local[child]`).

### Text Fields (`text_fields`) and Cameras (`cameras`)

- **`text_fields.model_name` / `model_description`**: from `SkpModel.name` and `SkpModel.description` (`meta/meta.dat` `0x006A`/`0x006B` with `0902` `ModelProperties` fallback in VFF; `ModelProperties` and header description in classic files).
- **`text_fields.texts`**: leader and screen texts from `Definition.texts` (`TextEntity`), with `owner` (`"ROOT"` or definition label), `text`, `tag`, `hidden`, `leader_type`, `point_in`, `leader_in`, and `screen_position`.
- **`text_fields.dimension_texts`**: linear dimensions from `Definition.dimensions` (`Dimension`), with `owner`, `text` (explicit override text, or `""` when SketchUp displays the live measurement), `measured_length_in` (`||b - a||` in inches), `tag`, `hidden`, `a_in`, and `b_in`.
- **`text_fields.names`**: grouped strings from the model (`model`, `definitions`, `instances`, `tags`, `materials`, `scenes`, `styles`, `section_planes`).
- **`text_fields.descriptions`**: non-empty `model` and `definition` descriptions (`Definition.description` from `7C15 > 7F15` in VFF and `CComponentDefinition` in classic files).
- **`cameras.model_camera`**: active viewport camera (`SkpModel.camera`) with `eye_in`, `target_in`, `up` (SketchUp Z-up inches), `eye_yup_m`, `target_yup_m`, `up_yup` (glTF Y-up metres), `fov_deg`, `parallel`, `ortho_height_in`, and `ortho_height_m`.
- **`cameras.scenes`**: saved scene tabs (`SkpModel.pages`) with the same camera fields (`null` when `use_camera` is `false`), plus `name`, `selected`, `use_camera`, `capture_flags`, `hidden_tags`, and `hidden_entity_ids`.

---

## Per-Model NumPy Arrays (`arrays/<model_id>.npz`)

Every `<model_id>.npz` archive contains 12 little-endian arrays (`<f4` `float32` and `<i4` `int32`, readable with `np.load(..., allow_pickle=False)`):

| Array | Shape | Dtype | Description & Reader Source |
|:---|:---|:---|:---|
| `vertices` | `(V, 3)` | `<f4` | World-space vertex positions in glTF Y-up metres (`(x, z, -y) * 0.0254`), transformed by each placement's folded 13-element SketchUp matrix (`_core._fold_scale`, `_core.multiply_matrices`). |
| `normals` | `(V, 3)` | `<f4` | Unit world-space face normals in glTF Y-up, transformed by `(M[:3, :3]^-1)^T`. |
| `uvs` | `(V, 2)` | `<f4` | Front-side texture UV coordinates computed by `_face_groups.face_uv_basis` and `_face_groups.compute_face_uv` using `Face.uv_transform` and the resolved front material's `(Texture.width, Texture.height)` tile scale. |
| `triangles` | `(T, 3)` | `<i4` | Zero-based indices into `vertices` (`0 .. V-1`) from `_core.triangulate_face_3d` (supporting arbitrary planar polygons and interior hole loops). Winding is reversed automatically when `det(M[:3, :3]) < 0` so mirrored placements preserve outward counter-clockwise front winding. |
| `triangle_face_index` | `(T,)` | `<i4` | Maps each triangle `t` (`0 .. T-1`) to its placed SketchUp planar face `f` (`0 .. F-1`). |
| `face_tag` | `(F,)` | `<i4` | Per-face tag index into `labels.tags`. Uses the face's own tag (`Face.layer` via `layer_id_to_name`) when non-default, otherwise inherits the enclosing placement's effective tag (matching SketchUp's *Color by Tag* rules). |
| `face_material` | `(F,)` | `<i4` | Per-face front material index into `labels.materials`, or `-1` when unpainted. Uses `Face.material_id` when set, otherwise inherits the nearest painted enclosing group/component (`Instance.material_id`), matching SketchUp and `_face_groups`. |
| `face_back_material` | `(F,)` | `<i4` | Per-face back material index into `labels.materials`, or `-1` when unpainted (`Face.back_material_id`, inheriting enclosing instance paint when unset). |
| `face_definition` | `(F,)` | `<i4` | Owning definition index (`0 .. D-1`), indexing both `labels.definitions` and `scene_graph.definitions` (`0` for `ROOT` faces). |
| `face_instance_path` | `(F,)` | `<i4` | Enclosing scene-graph node index (`0 .. N-1`), indexing `labels.instance_paths`, `scene_graph.nodes`, `instance_local_matrices`, and `instance_world_matrices`. |
| `instance_local_matrices` | `(N, 4, 4)` | `<f4` | Parent-relative row-major 4x4 transforms in glTF Y-up metres for all `N` scene-graph nodes (`node 0` is `I_4`). |
| `instance_world_matrices` | `(N, 4, 4)` | `<f4` | World-space row-major 4x4 transforms in glTF Y-up metres for all `N` scene-graph nodes (`world[n] = world[parent] @ local[n]`). |

> [!TIP]
> Because `triangle_face_index` has shape `(T,)` with values in `0 .. F-1`, converting any per-face label array to a per-triangle label array is a single NumPy index operation: `tri_tags = arrs["face_tag"][arrs["triangle_face_index"]]`.

---

## Build Manifest (`summary.json`)

`summary.json` records the outcome of the entire folder run without timestamps:

- `schema_version`, `total_files`, `succeeded_count`, `partial_read_count`, `warning_file_count`, `failed_count`, `parquet_written`;
- `totals`: corpus-wide sums (`vertices`, `triangles`, `faces`, `tagged_faces`, `painted_faces`, `definition_faces`, `definitions`, `instance_paths`, `placed_instances`, `texts`, `dimensions`, `scenes`) and distinct label counts (`distinct_tags`, `distinct_materials`, `distinct_definitions`);
- `partial_files`: every succeeded model that had `unread_root_entities > 0` or reader `warnings`, with `source_file`, `model_id`, `unread_root_entities`, and `warnings`;
- `failed_files`: every file that could not be parsed or exceeded `--timeout`, with `source_file`, `reason` (`"parse_error"`, `"timeout"`, or `"worker_error"`), `stage`, and `error`.
