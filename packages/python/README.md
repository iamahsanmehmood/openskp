# OpenSKP

**The open-source SketchUp (`.skp`) file parser, writer, and converter — Python edition.**

Parse, write, and convert `.skp` files without SketchUp. No SDK. No license. Just code.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![PyPI](https://img.shields.io/pypi/v/openskp.svg?logo=pypi&logoColor=white&label=pypi)](https://pypi.org/project/openskp/)
[![Python Versions](https://img.shields.io/pypi/pyversions/openskp.svg?logo=python&logoColor=white)](https://pypi.org/project/openskp/)

🏠 [openskp.com](https://openskp.com) · 🌐 [Try the Live Web Viewer](https://iamahsanmehmood.github.io/openskp/) · 📖 [Docs](https://iamahsanmehmood.github.io/openskp/docs/) · [Changelog](https://github.com/iamahsanmehmood/openskp/blob/main/CHANGELOG.md)

![One villa: OpenSKP reads the .skp file, converts it to GLB, IFC, DXF and more, and writes it again from code](https://raw.githubusercontent.com/iamahsanmehmood/openskp/main/assets/demo.gif)

Questions and ideas are welcome in [Discussions](https://github.com/iamahsanmehmood/openskp/discussions). If OpenSKP is useful to you, a [star on GitHub](https://github.com/iamahsanmehmood/openskp) helps others find it.

> [!IMPORTANT]
> This project was built by reverse engineering a proprietary binary format. It is not affiliated with or endorsed by Trimble Inc. or SketchUp.

## What is OpenSKP?

OpenSKP is an open-source, cross-platform parser for SketchUp
binary files — reverse-engineered from both the modern **VFF container**
(SketchUp 2021+) and the classic **MFC `CArchive`** container (SketchUp
3–2020; see [version support](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)). It gives you full programmatic access to geometry, materials,
components, layers, and metadata, with no SketchUp installation and no
proprietary SDK required. The same parser and export API also ship as
first-class packages for TypeScript, .NET, Dart, and C++ — see the
[project README](https://github.com/iamahsanmehmood/openskp) for the full
cross-language picture.

This Python package can also *write* new `.skp` files from scratch, and
edit existing ones, validated against SketchUp's C library (see
[Writing](#writing) below) — writers also ship in TypeScript, .NET, Dart,
and C++ (see [Writer validation](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#writer-validation)).

## Features

- **Full-fidelity parsing** — vertices, edges, faces, normals, UV
  coordinates, nested component hierarchies, layers/tags, materials,
  textures, styles, and dynamic-component attributes.
- **Both SketchUp file generations** — modern VFF (2021+) and classic MFC
  (SketchUp 3–2020) containers, transparently, behind one `parse()` call.
- **Scene baking** — an opt-in `build_scene()` pass resolves the full placed
  scene graph to world-space, triangulated, export-ready geometry.
- **Native multi-format conversion** — glTF (GLB), Wavefront OBJ/MTL, STL,
  PLY, AutoCAD DXF (3DFACE and Polyface Mesh), IFC4 (BIM/ISO 10303-21 STEP),
  and JSON — all written from scratch, no third-party CAD/BIM SDK involved.
  The DXF writer is verified against real desktop AutoCAD, not just lenient
  DXF readers. Also COLLADA 1.4.1 (`.dae`) and Google Earth KMZ, placed on
  the globe from the model's own SketchUp geo-location, and OpenUSD (`.usda`).
- **Streaming / low-memory parsing** — peak memory is bounded by the
  largest single definition, not the whole file.
- **Structured observability** — opt-in progress reporting and
  location-carrying parse errors for debugging malformed or unusual files.
- **Write support** — build new legacy-format `.skp` files from scratch:
  geometry (including true, editable circular/arc curves, freeform
  polylines, faces with holes cut out, and non-planar auto-triangulation),
  materials (solid + PNG/JPEG textures), layers, nested component
  definitions and groups, instance rotation/visibility, and custom
  attribute dictionaries — or load and extend an existing file with
  `open_existing()`. No SDK at runtime; validated against SketchUp's C
  library. Writers also ship in TypeScript, .NET, Dart, and C++ (see
  [Writer validation](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#writer-validation)). See [Writing](#writing) below.

## Installation

```bash
pip install openskp
```

Or install from source:

```bash
git clone https://github.com/iamahsanmehmood/openskp.git
cd openskp/packages/python
pip install -e .
```

## Quick Start

```python
from openskp import SkpFile

# Parse an SKP file
skp = SkpFile.open("model.skp")
model = skp.parse()

# Inspect layers
for layer in model.layers:
    print(f"{layer.name}: rgb({layer.color_r}, {layer.color_g}, {layer.color_b})")

# Inspect definitions (component geometry)
for defn in model.definitions.values():
    print(f"{defn.name}: {len(defn.faces)} faces, {len(defn.vertices)} vertices")

# Tags on faces and edges ("" is the default tag; .layer is the raw layer id)
for face in model.root.faces.values():
    print(face.layer_name)

# Inspect resolved, world-space scene hierarchy (opt-in, heavier)
scene = skp.build_scene()
for inst in scene.scene_hierarchy.children:
    print(f"  {inst.name} [{inst.layer}] @ {inst.position_mm}")
```

When reading or drawing `GlbPrimitive.positions` directly, add `prim.origin` (or call `openskp.scene.world_positions(prim)`) — meshes further than 100 m from the origin store float32 `positions` relative to a float64 `origin`.

## Exporting

```python
from openskp.export import glb, obj, stl, ply, dxf, ifc, json_export

# Export to GLB (glTF 2.0 binary) - takes the SkpFile itself. units="m" writes
# metres, glTF's own unit; the default is still "mm" and changes to "m" in a
# later release. Pass single_surface=True for path tracers such as Blender
# Cycles to write each face once, double-sided, with the front's paint (where
# front and back have different paint, the front wins).
glb.export(skp, "output.glb", units="m")
glb.export(skp, "output_cycles.glb", units="m", textures=True, single_surface=True)

# Export to Wavefront OBJ (+ companion .mtl) - takes a built Scene
obj.export(scene, "output.obj")

# Export to STL (3D Printing ASCII/Binary)
stl.export(scene, "output.stl", binary=True)

# Export to PLY (Stanford 3D Triangle Mesh)
ply.export(scene, "output.ply", binary=True)

# Export to AutoCAD 3D DXF (AutoCAD R2000 compliant, Polyface Mesh by default)
dxf.export(scene, "output.dxf")

# Export to IFC4 / BIM (ISO 10303-21 STEP ASCII format)
ifc.export(scene, "output.ifc")

# Export to COLLADA 1.4.1 (Z-up metres; textures go to textures/ next to it)
from openskp.export import dae, kmz
dae.export(scene, "output.dae")

# Export to a Google Earth KMZ - takes the SkpFile. A model geo-located in
# SketchUp is placed from its own location (heading included); location
# ground tags and hidden tags are left out.
kmz.export(skp, "output.kmz")
# Not geo-located? Say where its origin goes:
kmz.export(skp, "output.kmz", location=kmz.GeoLocation(latitude=48.8584, longitude=2.2945))

# Export metadata as JSON - pass scene= to include the resolved hierarchy
meta = json_export.to_dict(model, scene=scene)
json_export.export(model, "output.json", scene=scene)
```

STL contains only the front winding of each SketchUp face, including faces
painted differently on each side; STL does not carry colour. GLB and the
colour-capable OBJ, PLY, DXF, IFC and Fragments exports retain separately
painted sides by default. For GLB, pass `single_surface=True` (or
`--single-surface` on `openskp convert`) to emit each face once with the
front's paint and `doubleSided: true` (preventing overlapping coplanar back
faces in path tracers such as Blender Cycles); where front and back have
different paint or texture placement, the front side wins.

### Colorized textures in scenes and GLB

With `openskp[textures]` (`Pillow`) installed, `SkpFile.build_scene()` and
`SkpFile.build_instanced_scene()` bake colorized textures directly into
`Scene.textures` / `InstancedScene.textures` with SketchUp's hue shift or tint
(within 1/255 of `SUTextureGetColorizedImageRep`), keeping sRGB
`baseColorFactor` on scene materials for single-colour exporters while omitting
`extras.sketchup.colorized` on baked entries. When `textures=True` (the default)
is passed to `glb.export()` / `glb.to_glb()` or `instanced_glb.export()` /
`instanced_glb.to_instanced_glb()`, baked textures are embedded with a white
material factor `[1, 1, 1, alpha]` and JPEG EXIF `APP1` orientation blocks are
stripped without re-encoding. Without `Pillow`, PNG and JPEG textures stay
untinted with their material tint factor, logging one warning.

## CLI

Installing `openskp` also provides an `openskp` command-line tool:

```bash
# Inspect version, units, counts, tags, and materials
openskp info model.skp
openskp info --json model.skp

# Report stored provenance records, paths, GUIDs, timestamps, and derived path summary
openskp info --provenance model.skp
openskp info --provenance --json model.skp

# Report geometry/solid health, size breakdown, purge savings, damage, broken refs, and verdict
openskp info --health model.skp
openskp info --health --json model.skp

# Write a copy without these traces (input file is never modified)
openskp scrub model.skp model_clean.skp
openskp scrub model.skp model_clean.skp --remove location history guids plugin-dictionaries warehouse

# Write a copy of a 2021+ .skp file without unused definitions, materials, tags, empty tag folders, styles, or thumbnails
openskp purge model.skp --dry-run
openskp purge model.skp model_purged.skp
openskp purge model.skp model_purged.skp --json

# Write a repaired copy of a damaged 2021+ .skp file (input file is never modified)
openskp repair broken.skp --dry-run
openskp repair broken.skp fixed.skp
openskp repair broken.skp fixed.skp --json

# List what changed between two files, matched by content rather than internal IDs
openskp diff before.skp after.skp
openskp diff before.skp after.skp --json

# Quantity takeoff: areas, volumes, lengths and counts per tag, component or material
openskp quantities model.skp --by tag --output quantities.csv
openskp quantities model.skp --by material --json

# Check a generated model by itself, or against a reference
openskp evaluate generated.skp
openskp evaluate generated.skp --reference truth.skp --json

# Build deterministic JSONL + per-model .npz arrays (+ models.parquet if openskp[parquet] is installed)
openskp dataset build ./skp_models ./out_dataset
openskp dataset build ./skp_models ./out_dataset --workers 4 --timeout 180 --no-parquet

# Convert to .glb, .obj, .stl, .ply, .dxf, .ifc, .json, .dae, .kmz, or .usda (inferred from extension)
openskp convert model.skp output.glb                           # metres, glTF's own unit
openskp convert model.skp output.glb --textures --instanced    # embed textures, share component meshes
openskp convert model.skp output.glb --textures --single-surface  # one double-sided mesh per face (front paint wins; for Cycles)
openskp convert model.skp output.obj
openskp convert model.skp output.ifc
openskp convert model.skp output.usda           # OpenUSD, components as shared prototypes
openskp convert model.skp output.kmz            # geo-located model
openskp convert model.skp output.kmz --latitude 48.8584 --longitude 2.2945
```

Programmatically, `openskp.provenance_report("model.skp")` returns a `ProvenanceReport` where every item carries `kind`, `value`, and `source` (`record`, `entity_type`, `entity_name`), and `report.derived` summarizes distinct user folders, drive letters, network shares, implied operating systems, and kept attribute dictionaries holding folder paths (dictionary name, owner, and path count — never the values) without guessing authorship. `openskp.scrub("model.skp", "model_clean.skp", remove=..., keep=..., dry_run=False)` writes a copy without selected provenance traces (never modifying the input file or rebuilding the model) and never alters user-authored names, descriptions, text/dimension labels, kept attribute values, bare filenames, or thumbnail pixels — see [docs/PROVENANCE.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/PROVENANCE.md).

For machine-learning corpora, `openskp.dataset.build("./skp_models", "./out_dataset")` extracts deterministic `models.jsonl`, per-model `arrays/<model_id>.npz` (world-space triangle mesh, per-face `tag`/`material`/`definition`/`instance_path` integer labels, and 4x4 local/world transforms), optional `models.parquet` (`pip install "openskp[parquet]"`), and `summary.json` (reporting `unread_root_entities`, warnings, failures, and timeouts, running one isolated process per file) — see [docs/DATASET.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/DATASET.md). OpenSKP ships tools, not collected models: whether a set of models may be used for training depends on where they came from and on their terms.

`openskp.health_report("model.skp")` (or `openskp.health_report(model)`) returns a `ModelHealthReport` with per-definition and whole-model solids (every edge used by two faces, plus `is_manifold` with no nested placements), open/stray/non-manifold/zero-length edges, unused/unreachable/empty definitions, duplicate materials (same colour, texture bytes, and opacity under different names), unused or missing-texture materials, unused tags, size breakdown and estimated purge savings (heaviest/unused definitions, textures, and attribute dictionaries), file and container damage checks (`model.dat` over 4 GiB, wrong TLV/ZIP size words, VFF integrity word, bad ZIP CRCs, classic truncation and partial reads), broken definition/material/style references, and a plain verdict (`fine` / `purge would save ...` / `needs repair`), each paired with its binary `HealthSource` — see [docs/HEALTH.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/HEALTH.md).

`openskp.purge_check("model.skp")` tells quickly whether purging is worth it: it returns a `PurgeCheck` with `definitions`, `unused_definitions` and `unused_share` (the share of `model.dat` taken by unused definitions), and `worth_purging(0.3)` is `True` when that share is above 30%. It finds the same unused definitions as `purge("model.skp", dry_run=True)` without looking at materials, tags, styles or thumbnails, and writes nothing.

`openskp.purge("model.skp", "model_purged.skp", dry_run=False)` returns a `PurgeResult` and writes a copy of a SketchUp 2021+ (VFF) `.skp` file without unreachable component/group definitions (including nested definitions placed only inside unused definitions), unused paint materials and their embedded image files (keeping the selected `30D6` material, omitting dangling `30D6` tags, and preserving kept layer/image materials and shared texture folders), unused tags/layers (keeping `Layer0` and every tag on hidden, nested, edge, or instance entities, resetting an unused active tag `3A9A` to `Layer0`, cleaning scene `7150` hidden-tag lists, and dropping unreferenced `materials/Layer_*` folders), empty tag folders (including folders emptied by removing unused tags or subfolders, cleaning scene `7159` hidden-folder lists), unused styles and their `styles/<folder>/...` archive entries (keeping the active `697A` style, its `697B` working copy, every scene `714C` style, and any shared style asset folder), or thumbnails referenced only by removed definitions. `model.dat` is streamed one definition at a time (reading 64-bit `0063` container sizes so files over 4 GiB can be purged in bounded memory), every kept record and archive entry is copied verbatim, and the input file is never modified — see [docs/PURGE.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/PURGE.md).

`openskp.repair("broken.skp", "fixed.skp", dry_run=False)` returns a `RepairResult` and writes a repaired copy of a damaged SketchUp 2021+ (VFF) `.skp` file without modifying the input: rebuilding a missing or cut ZIP archive directory from verified intact local entries (omitting damaged non-essential entries and reporting them), recomputing wrong `F401`, `F901`, `7017`, and `7117` container sizes and `0063` upper-32-bit size words in `model.dat` after walking exact top-level record boundaries, and recomputing the VFF header integrity word. Unrepairable damage (cut or corrupt `model.dat`/`meta/meta.dat`, child TLV records overrunning their definition, missing styles, dangling definition/material references, or missing `material.xml`) is reported in `unrepaired` instead of guessed over — see [docs/REPAIR.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/REPAIR.md).

`openskp.diff("before.skp", "after.skp")` returns a `DiffReport` listing added, removed and changed definitions, placements, materials and tags. It matches them by content, not by internal IDs, so two saves of the same model compare cleanly even after a resave to another SketchUp version — see [docs/DIFF.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/DIFF.md).

`openskp.quantities("model.skp", by="tag")` returns a `QuantitiesReport` with world-space face areas (matching SketchUp's own), volumes of closed solids, instance counts and edge lengths per tag, component or material, written as CSV or JSON; every placement it could not treat as a solid is listed with the reason — see [docs/QUANTITIES.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/QUANTITIES.md).

`openskp.evaluate_model("generated.skp", reference="truth.skp")` returns an `EvaluationReport`: whether the file opens, closed solids, area, volume, size and component reuse, and against a reference the box overlap and surface distances — see [docs/EVALUATION.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/EVALUATION.md). `openskp.build_face_graph` and `openskp.sample_point_cloud` give NumPy-ready face graphs and labelled point clouds — see [docs/FACE_GRAPH_AND_POINT_CLOUDS.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/FACE_GRAPH_AND_POINT_CLOUDS.md). OpenUSD export is `openskp.export.usd` — see [docs/USD.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/USD.md).

## Writing

OpenSKP can also *create* new `.skp` files from scratch — a genuine,
from-scratch binary writer that emits a **SketchUp 2017 (`{17.0.1}`)** classic
MFC `CArchive` file (the empty document is built in code, readable in
SketchUp 2017+), with no SketchUp SDK and no file made by SketchUp involved at any point. Feature-complete
for common modeling needs and validated feature-by-feature against the
real SketchUp SDK: geometry, materials
(solid + PNG/JPEG textures), layers (with color and default visibility),
component definitions with multiple instances, groups, nested
definitions and nested group instances (an assembly containing instances
or groups of its own sub-parts, to any depth), per-instance rotation and
visibility, explicit per-side texture positioning (on a face of any
orientation), custom key/value attribute dictionaries on
definitions/instances/faces (the same mechanism SketchUp's own "dynamic
component" attributes use), and circular faces and partial arcs (genuine,
editable-by-radius arc/circle entities, not disconnected straight edges
that merely trace that shape), and freeform polyline curves (an arbitrary
chain of edges grouped into one genuine `CCurve` entity) are all
supported, along with faces with one or more holes cut out (a window
opening in a wall, say) and an `add_face(..., auto_triangulate=True)`
fallback for non-planar input. `openskp.open_existing()` can also load an
*existing* legacy-format file and rebuild it as a new builder, so more
geometry can be added to it before saving (see
[Editing an existing file](#editing-an-existing-file) below). See
[`openskp/create.py`](https://github.com/iamahsanmehmood/openskp/blob/main/packages/python/src/openskp/create.py) for the full scope notes.

The same writer is also available in TypeScript, .NET, Dart, and C++ —
see each package's own README, or
[Write capabilities](https://github.com/iamahsanmehmood/openskp/blob/main/docs/DEVELOPER_GUIDE.md#write-capabilities)
in the Developer Guide for the naming convention each one follows.

```python
from openskp import create

builder = create()

# Materials and layers
red = builder.add_material("Red", (255, 0, 0))
brick = builder.add_texture_material("Brick", "brick.png")
roof_layer = builder.add_layer("Roof", color=(180, 60, 40))

# All add_component_definition/add_group calls must come before any
# add_instance/add_face call - placing anything locks in the file's
# slot numbering for what comes after.
with builder.add_component_definition("Chair") as chair:
    chair.add_face(
        [(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)],
        material=brick,
        # Explicit texture positioning: 3 (world point, uv) pairs pin the
        # texture's scale/rotation/offset instead of the default projection.
        front_uv=[((0, 0, 0), (0.0, 0.0)), ((10, 0, 0), (1.0, 0.0)), ((0, 10, 0), (0.0, 1.0))],
    )

# A one-off group (placed automatically when its `with` block exits)
with builder.add_group("Table", translation=(100, 0, 0)) as table:
    table.add_face([(0, 0, 0), (60, 0, 0), (60, 40, 0), (0, 40, 0)])

# Now place instances of the reusable component
builder.add_instance(chair, translation=(0, 0, 0))
# rotation=(axis, angle_radians) is a shortcut for a hand-derived matrix3x3
import math
builder.add_instance(chair, translation=(50, 0, 0), rotation=((0, 0, 1), math.radians(180)))
# hidden=True hides this specific placement (its contents still exist)
builder.add_instance(chair, translation=(100, 0, 0), hidden=True)

# Root-level geometry
builder.add_face(
    [(0, 0, 0), (200, 0, 0), (200, 150, 0), (0, 150, 0)],
    material=red, layer=roof_layer,
)

# A true, editable circular face - not disconnected straight edges
builder.add_circle((100, 75, 0), normal=(0, 0, 1), radius=30, num_segments=24)

# A partial (open) arc - same real curve entity, but edges only, no face
builder.add_arc((100, 75, 0), normal=(0, 0, 1), radius=30, start_angle=0, end_angle=math.pi / 2)

# A freeform polyline - an arbitrary edge chain grouped into one curve
builder.add_polyline([(0, 0, 0), (10, 10, 0), (20, 0, 0), (30, 10, 0)])

# A non-planar "quad" - auto_triangulate fans it into 2 real triangular
# faces instead of raising, the same thing SketchUp's own UI does
warped_quad = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 5)]
builder.add_face(warped_quad, auto_triangulate=True)

# A face with a hole cut out - a window opening in a wall
wall = [(0, 0, 0), (200, 0, 0), (200, 100, 0), (0, 100, 0)]
window = [(80, 30, 0), (120, 30, 0), (120, 70, 0), (80, 70, 0)]
builder.add_face(wall, holes=[window])

builder.save("output.skp")
```

### Writing VFF (SketchUp 2021+) files

Python also has a native VFF writer, `openskp.create_vff`. It starts from an
empty SketchUp 2025 document that it builds in code (no file made by SketchUp
is bundled), or from a template file you pass, and extends that document's
record tree, so the file keeps every engine-level section SketchUp needs and
gets a recomputed ZIP/integrity header. Its shared methods follow `create()`'s names, argument order,
defaults and `SkpWriteError` cases, so the same model-building code can use
either writer:

```python
from openskp import create_vff

builder = create_vff()
red = builder.add_material("Red", (255, 0, 0))
tag = builder.add_layer("Roof", (0, 153, 135))
with builder.add_component_definition("Box") as box:
    box.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
builder.add_instance(box, translation=(20, 0, 0), layer=tag)
with builder.add_group("Base", translation=(0, 20, 0), layer=tag) as base:
    base.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
builder.add_circle((40, 0, 0), (0, 0, 1), 10, attributes={"kind": "circle"})
builder.save("modern.skp")
```

This version covers the container/template and integrity word, faces (holes,
edge flags, `auto_triangulate`, `front_uv`/`back_uv`), solid and image-textured
materials, tags, component definitions and instances, (nested) groups,
attribute dictionaries on faces/definitions/instances/groups (plus the
VFF-only `set_model_attributes`), polyline/circle/arc curves, texts,
dimensions, guides, section planes, scenes and the start camera.
`open_existing()` does not yet extend VFF sources, and `add_image` is not
implemented. `set_guid` and the default `set_document_options` are supported;
non-default document display settings are not encoded yet.

### Editing an existing file

`create()` only ever starts from an empty document. To load an *existing*
legacy-format `.skp` file and add to it, use `open_existing()` instead —
it fully parses the file with OpenSKP's own reader and replays
everything it understood (materials, layers, every component definition,
all root-level geometry/instances) back through the writer's own API,
producing a brand-new file with equivalent content:

```python
from openskp import open_existing

builder, warnings, definitions = open_existing("building.skp")
for w in warnings:
    print("not fully reproduced:", w)

# Every material/layer the source had is already reusable, no separate lookup:
builder.add_circle((0, 0, 100), (0, 0, 1), radius=50, material=builder.materials_by_name.get("Roofing"))
# definitions maps each replayed component's own name to its builder:
builder.add_instance(definitions["Window"], translation=(0, 300, 0))
builder.save("building_edited.skp")
```

`warnings` lists anything the source file had that couldn't be
faithfully reproduced (a projected/draped texture falling back to
default projection, a colorized material's tint, and several others) —
see [`openskp/edit.py`](https://github.com/iamahsanmehmood/openskp/blob/main/packages/python/src/openskp/edit.py) for the complete, itemized
scope.

### Generating code from a file

`to_python_code()` takes the opposite approach: instead of a builder you
keep editing, it returns a **string of source code** — a re-runnable
transcript of `create()` calls that rebuilds an equivalent file when run:

```python
from openskp import SkpFile, to_python_code

model = SkpFile.open("building.skp").parse()
print(to_python_code(model))
```

Useful for handing a real model to an AI coding agent as editable
starting code, or for a diffable, reviewable text representation of a
`.skp` file. Shares the same fidelity scope as `open_existing()` above.

## Package Structure

| Module | Purpose |
|---|---|
| `openskp.parser` | TLV binary parser for SketchUp's internal format |
| `openskp.model` | Dataclasses for geometry, layers, materials |
| `openskp.vff` | VFF/ZIP container handling |
| `openskp.triangulator` | 3D planar polygon triangulation |
| `openskp.materials` | Material and layer XML parsing |
| `openskp.metadata` | Dynamic properties and scene hierarchy |
| `openskp.transforms` | 3D matrix transforms and coordinate conversion |
| `openskp.export` | GLB, OBJ/MTL, STL, PLY, DXF, IFC4, JSON, COLLADA, KMZ, and OpenUSD exporters |
| `openskp.create` | Writer — build new `.skp` files from scratch |
| `openskp.create_vff` | Writer — build new VFF (SketchUp 2021+) files |
| `openskp.edit` | Load an existing legacy `.skp` file and rebuild it as a new writer |
| `openskp.provenance` | Inspect stored provenance records and path-derived summaries (`provenance_report`) |
| `openskp.scrub` | Write a copy of a `.skp` file with selected provenance traces edited in place (`scrub`) |
| `openskp.dataset` | Build deterministic JSONL, NumPy `.npz` arrays, and optional Parquet datasets (`dataset.build`) |
| `openskp.health` | Inspect geometry health, size breakdown, damage, broken references, and verdict (`health_report`) |
| `openskp.purge` | Write a copy of a 2021+ file without unused definitions, materials, tags, tag folders, styles and thumbnails (`purge`), or check quickly whether that is worth it (`purge_check`) |
| `openskp.repair` | Write a repaired copy of a damaged 2021+ file and report what could not be fixed (`repair`) |
| `openskp.diff` | Compare two models by content (`diff`, `DiffReport`) |
| `openskp.quantities` | Areas, volumes, lengths and counts per tag, component or material (`quantities`, `QuantitiesReport`) |
| `openskp.build_face_graph`, `openskp.sample_point_cloud` | Face adjacency graphs and seeded, labelled point clouds |
| `openskp.evaluate_model` | Measure a generated model by itself or against a reference (`EvaluationReport`) |

## Requirements

- Python ≥ 3.10 (tested on 3.10–3.14)
- `numpy >= 2.2.6` (prebuilt wheel)
- `trimesh >= 3.0`
- `shapely >= 1.8` (prebuilt wheel)
- `defusedxml >= 0.7.1`
- `mapbox_earcut >= 1.0` (prebuilt wheel)

Optional extras:
- `openskp[textures]`: `pillow >= 12.3.0` (bakes colorized textures in scenes and GLB exports)
- `openskp[fragments]`: `flatbuffers >= 24.0`
- `openskp[parquet]`: `pyarrow >= 14.0` (writes `models.parquet` alongside `models.jsonl` in `openskp.dataset.build`)

## Used in Production

OpenSKP powers the SketchUp import pipeline for
[FrameSmart](https://frame-smart.com/) (a 3D collaboration platform) and
[IngeTrazo](https://ingetrazo.com/) (a
SketchUp-alternative 3D modeler with a BIM → IFC bridge). Using OpenSKP in
your own project? [Open an issue](https://github.com/iamahsanmehmood/openskp/issues)
or a PR to get added here.

## License

MIT — see the [root repository](https://github.com/iamahsanmehmood/openskp) for
full documentation and multi-language packages.
