# Developer Guide

This is the detailed, practical guide to building on OpenSKP: what each
language's API actually gives you, how memory and performance behave on
real files, how to plug in progress/error observability, and where the
six ports currently differ from each other. If you just want the pitch
and a five-line example, see the [README](../README.md). If you want the
raw binary format itself, see [BINARY_FORMAT.md](BINARY_FORMAT.md). If you
want the observability feature in full depth, see
[OBSERVABILITY.md](OBSERVABILITY.md). If you're pointing an AI coding
agent at OpenSKP, see [AI_MODELING.md](AI_MODELING.md).

Every claim in this guide — every number, every code sample, every "this
works"/"this doesn't yet" — was checked against the actual current source
and, where practical, run against real `.skp` files while writing this
document. Where a language's behavior is genuinely different from the
others, that's stated plainly rather than smoothed over.

## Contents

- [Installation](#installation)
- [Two entry points: parse() and buildScene()](#two-entry-points-parse-and-buildscene)
- [The data model](#the-data-model)
- [Legacy format support (SketchUp 3–2020)](#legacy-format-support-sketchup-32020)
- [Memory and performance](#performance)
- [Observability: progress and errors](#observability)
- [Error handling](#error-handling)
- [Export capabilities](#export-capabilities)
  - [Fragments export](#fragments-export)
- [Write capabilities](#write-capabilities)
- [The web viewer](#the-web-viewer)
- [Known cross-language differences](#known-cross-language-differences)
- [Troubleshooting](#troubleshooting)

---

## Installation

| Language | Install | Current version |
|---|---|---|
| Python | `pip install openskp` | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) |
| TypeScript / JavaScript | `npm install openskp` | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) |
| .NET / C# | `dotnet add package OpenSkp` | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) |
| Dart / Flutter | `dart pub add openskp` | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) |
| C++17 / CMake | build/install `packages/cpp`, then `find_package(OpenSkp CONFIG REQUIRED)` | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) |
| Rust | `cargo add openskp` | [![crates.io](https://img.shields.io/crates/v/openskp.svg?label=)](https://crates.io/crates/openskp) |

All six are independent packages sharing one reverse-engineered format
specification, not bindings around a shared native core — each is a
from-scratch, idiomatic implementation in its own language, cross-validated
against the others on the same real files.

## Two entry points: `parse()` and `buildScene()`

Every language exposes the same two-tier API, and the split exists for the
same reason everywhere: **memory**.

```
SkpFile.open(path)
  ├── .parse()       → SkpModel   (fast, light: raw per-definition geometry)
  └── .buildScene()  → Scene      (opt-in, heavier: full placed scene graph,
                                    triangulated, world-space, GLB-ready)
```

**`parse()`** reads each component/group definition's geometry exactly
once — vertices, edges, faces, and the *un-resolved* instance placements
(which definition, what transform) — with no scene-graph walking and no
triangulation. This is what you want for metadata inspection, custom
geometry processing, or anything that doesn't need a renderable mesh.

**`buildScene()`** walks the *entire placed scene graph*: every instance
of every component, nested arbitrarily deep, each with its transform
resolved to world space, each face triangulated via ear clipping (`mapbox_earcut`
in Python, with `shapely` retained to merge overlapping holes; `earcut` in
TypeScript; and ported `earcut` in .NET, Dart, C++, and Rust) and grouped by
resolved color into GLB-ready mesh primitives. For a file that reuses a handful
of definitions
across many thousands of placements (a park bench repeated 400 times, say),
this can produce **far more data** than the file's raw, un-instanced
geometry — that's the whole reason it's a separate, opt-in call rather than
something `parse()` always pays for.

**They're independent, not layered.** Calling `buildScene()` does not
require calling `parse()` first, and it does not reuse a prior `parse()`
call's data — it re-runs the underlying parse on its own. Calling both on
the same buffer/file means parsing the raw TLV data twice; this is a
deliberate trade of a bit of extra CPU time for guaranteeing that a plain
`parse()` call's memory footprint never includes scene-baking's cost.

```python
# Python
model = SkpFile.open("model.skp").parse()          # light
scene = SkpFile.open("model.skp").build_scene()     # opt-in, heavier
```
```typescript
// TypeScript
const model = SkpFile.open("model.skp").parse();
const scene = SkpFile.open("model.skp").buildScene();
```
```csharp
// .NET
var model = SkpFile.Open("model.skp");
var scene = SkpFile.BuildScene("model.skp");
```
```dart
// Dart
final model = SkpFile.open("model.skp").parse();
final scene = SkpFile.open("model.skp").buildScene();
```
```cpp
// C++
auto skp = openskp::SkpFile::open("model.skp");
auto model = skp.parse();
auto scene = skp.build_scene();
auto glb = openskp::to_glb(scene);
openskp::export_glb(scene, "model.glb");
```
```rust
// Rust
use openskp::{export_glb, GlbOptions, ParseOptions, SkpFile};

let skp = SkpFile::open("model.skp")?;
let options = ParseOptions::default();
let model = skp.parse(&options)?;
let scene = skp.build_scene(&options)?;
export_glb(&scene, "model.glb", &GlbOptions::default())?;
```

**A third, opt-in option: `buildInstancedScene()`.** Where `buildScene()`
bakes every placement out into its own triangles, `buildInstancedScene()`
(`build_instanced_scene()` in Python, C++ and Rust, `BuildInstancedScene()` in
.NET) keeps the instancing SketchUp already recorded — each distinct
definition is triangulated once, and every placement becomes a node
carrying a transform, so output scales with unique geometry plus instance
transforms rather than definition geometry times placement count. Pair it
with `toInstancedGLB()` (`to_instanced_glb()` in Python, C++ and Rust,
`InstancedGlbExport.ToInstancedGlb()`/`.ExportInstancedGlb()` in .NET,
`toInstancedGlb()` in Dart) to write a glTF/GLB where many nodes reference
one mesh instead of duplicating it per placement. It produces exactly the
same triangles as `buildScene()` — lossless instancing preservation, not
mesh decimation — and is worth reaching for whenever a file reuses
definitions across many placements (see the 1.2.0 entry in
[CHANGELOG.md](../CHANGELOG.md) for size/speed numbers on a repeated-1,000-times case).

## The data model

All six languages produce structurally equivalent output for the same
file — same counts, same coordinates, same topology, cross-validated
directly against each other on real fixtures (not just against each
language's own idea of what the format means).

| Concept | Python | TypeScript | .NET | Dart | C++ | Rust |
|---|---|---|---|---|---|---|
| Entry point | `.open().parse()` | `.open().parse()` | `SkpFile.Open()` | `.open().parse()` | `SkpFile::open().parse()` | `SkpFile::open()?.parse(&options)?` |
| Top-level result | `SkpModel` | `SkpModel` | `SkpModel` | `SkpModel` | `SkpModel` | `SkpModel` |
| Definitions | `dict` | `Map` | `Dictionary` | `Map` | `std::map` | `BTreeMap` |
| Vertex | dataclass | object | class | class | struct | struct |
| Edge / Face | dataclass | object | class | class | struct | struct |
| Layer / Material | dataclass | object | class | class | struct | struct |
| Instance | dataclass | object | class | class | struct | struct |

Coordinates are always **inches, Z-up** (SketchUp's native units) in the
`parse()` result. `buildScene()`'s output converts to **meters, Y-up**
(glTF convention) — see [BINARY_FORMAT.md §4](BINARY_FORMAT.md#4-coordinate-system)
for the exact conversion.

### The root definition

Every `.skp` file has an *implicit* top-level "definition" — geometry drawn
directly in the model (not inside any component/group) and the top-level
placed instances. Every language keeps it apart from the numbered definitions,
as `model.root` (`model.Root` in .NET, `model.root()` in C++ and Rust) — see
[Known cross-language differences](#root-level-definition-access).

<a id="legacy-format-support-sketchup-20132020"></a>
## Legacy format support (SketchUp 3–2020)

SketchUp 2021 switched `.skp`'s container from a classic MFC `CArchive`
object-graph serialization (SketchUp 3 through 2020; OpenSKP supports SketchUp
3–2020 across all ports — see [LANGUAGE_PARITY.md § 4](LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)
for per-version status and open gaps) to the VFF/ZIP container the rest of this
guide describes. OpenSKP
reads **both**, transparently — `SkpFile.open()`/`.parse()` auto-detects
which era a file uses (by header bytes) and routes to the matching walker.
There is no separate API to call for old files; the same code path handles
both, and the resulting `SkpModel`/`Scene` shape is identical either way.

The legacy walker was reverse-engineered independently of the public
"2017 format notes" — several details (edge/loop record ordering, entity
preamble structure, per-version byte-count differences between v16 and
v17+) were established by clean-room analysis and cross-validated against
the *same models re-saved as VFF*, matching face/edge counts, surface area,
and bounding boxes exactly. See the extensive docstring at the top of each
language's `legacy.*` reader (`legacy/` in Rust) for the full
list of documented deviations from the public spec, if you're working on
the parser itself rather than just consuming it.

Legacy files quietly cost more CPU per byte than modern VFF files (the MFC
object-graph format requires resolving a shared, order-dependent slot
table rather than a self-describing TLV tree), but the same lazy,
streaming architecture applies — see [Performance](#performance).

## Performance

### The memory architecture

Real production `.skp` files can have well over 100,000 separate component
definitions. The naive approach — parse the entire file into one in-memory
tree, then walk it — means peak memory scales with the *whole file's* node
count, which is what made large files crash outright before this was fixed.

All six languages parse a 2021+ file **one top-level record at a time**:
`iter_top_level_lazy()` / `iterTopLevelLazy()` / `IterTopLevelLazy()` do a
cheap flat header scan (O(sibling count), not O(total node count)) to find
each top-level block, build *only that one record's* subtree, hand it to
the caller, and let it be reclaimed before the next one is built. That
pre-scan also unwraps the `F901 > 7017 > 7117` definition-list wrapper chain
([#264](https://github.com/iamahsanmehmood/openskp/issues/264)) in every
language, so each `7C15` definition is built and dropped individually. Peak
**walk** memory is bounded by the size of the **single
largest** record rather than the file's total size (see below for
TypeScript's materialized-model V8 heap ceiling) — and the same header scan
gives the total record count for [progress reporting](#observability) with
no extra pass over the file.

The underlying per-tag extraction logic (every tag's decoding, every field)
was untouched; only the orchestration loop changed.

### .NET's additional fix: no array-size ceiling

.NET has one constraint the other five don't: the CLR's array and
`MemoryStream` types are capped at roughly 2.1 GB regardless of GC
settings, and a decompressed `model.dat` can exceed that on real files (a
compression ratio of ~10x on this binary format is common, so a 300 MB
`.skp` file can decompress to several GB). This needed a genuine
architecture change, not just a tuning flag: `ChunkedBuffer`, a
multi-segment byte buffer, plus widening every TLV offset from `int` to
`long` throughout the parser. As a result, **.NET has no practical
file-size ceiling today** — verified against a 620 MB real file (153,586
definitions) with zero special configuration.

### Verified numbers (real files, this session)

| Language | File | Size | Definitions | Config needed | Time |
|---|---|---|---|---|---|
| .NET | `Sunner - Iron Ore Windows _ side skp.skp` | 620 MB | 153,586 | none | ~230–270s parse, ~17s scene build |
| Python | `The Suite on 49th.skp` | 294 MB | 336,254 | none | ~400s |
| Dart | `The Suite on 49th.skp` | 294 MB | 336,253 | `DART_VM_OPTIONS="--old_gen_heap_size=4096"` | ~82s |
| TypeScript | `IronTech_IFC-04.skp` | 18.5 MB | 1,264 | none | ~4s |
| TypeScript | `Barzona IFC01.skp` | 26.8 MB | 2,554 | none | ~8s |
| TypeScript | `McDonalds_chnages.skp` | 113 MB | 132,879 | `node --max-old-space-size=16384` | ~34s |
| TypeScript | `The Suite on 49th.skp` | 294 MB | 336,254 | — | **fails even at 16 GB heap** |

Python and .NET need no configuration regardless of file size in the files
tested. Dart and TypeScript run on V8/the Dart VM's own heap, which
defaults to a few GB — for files past roughly 50–100 MB (thousands to tens
of thousands of definitions), raise it:

```bash
# Dart
DART_VM_OPTIONS="--old_gen_heap_size=4096" dart run your_script.dart

# Node.js
node --max-old-space-size=8192 your-script.js
```

**TypeScript's ceiling is a real, currently open limitation**, not just a
"needs a bigger flag" story: a 113 MB file needed somewhere between 8 GB
and 16 GB of heap, and a 294 MB file failed even at 16 GB. This is very
likely V8's per-object memory overhead on the millions of individual small
`{id, x, y, z}`-shaped objects a large file's vertices/edges/faces become
(the lazy top-level iteration above bounds the *walk's* peak memory, but
doesn't change the size of the *final* `SkpModel` result sitting in
memory afterward — and V8 objects cost meaningfully more per unit of data
than Python tuples, .NET structs, or Dart's typed collections). Investigating
a more compact internal representation is tracked as follow-up work, not
yet done. **Practical guidance today:** TypeScript is solid for files up to
the tens-of-MB / low-hundreds-of-thousands-of-definitions range; for larger
files, prefer Python or .NET, or process on the server side rather than in
a browser tab (which has its own, usually much lower, heap ceiling
regardless of Node flags).

## Observability

All six languages support opt-in progress reporting and structured error
context — silent by default, never printing or logging unless you ask.
This is substantial enough to have [its own document](OBSERVABILITY.md);
the short version:

```python
import logging
logging.basicConfig(level=logging.DEBUG)
logging.getLogger("openskp").setLevel(logging.DEBUG)
model = SkpFile.open("model.skp").parse()   # now logs progress/stages
```
```typescript
const model = SkpFile.open("model.skp").parse({
  onProgress: (info) => console.log(`${info.stage}: ${info.current}/${info.total}`),
  onLog: (level, message) => console.log(`[${level}] ${message}`),
});
```
```csharp
var options = new SkpParseOptions {
    Progress = new Progress<SkpParseProgress>(p => Console.WriteLine($"{p.Stage}: {p.Current}/{p.Total}")),
    OnLog = (level, msg) => Console.WriteLine($"[{level}] {msg}"),
};
var model = SkpFile.Open("model.skp", options);
```
```dart
final model = SkpFile.open("model.skp").parse(ParseOptions(
  onProgress: (info) => print('${info.stage}: ${info.current}/${info.total}'),
  onLog: (level, message) => print('[$level] $message'),
));
```
```cpp
openskp::ParseOptions options;
options.progress = [](const openskp::ParseProgress& p) { /* update UI */ };
options.log = [](openskp::LogLevel level, std::string_view message) { /* log */ };
auto model = openskp::SkpFile::open("model.skp").parse(options);
```
```rust
use std::sync::Arc;

let options = openskp::ParseOptions {
    progress: Some(Arc::new(|p| println!("{}: {}/{}", p.stage, p.current, p.total))),
    log: Some(Arc::new(|level, message| println!("[{level:?}] {message}"))),
    ..Default::default()
};
let model = openskp::SkpFile::open("model.skp")?.parse(&options)?;
```

See [OBSERVABILITY.md](OBSERVABILITY.md) for the full stage vocabulary,
error field reference, and design rationale.

## Error handling

Every language raises, throws or (in Rust) returns a structured error type —
never a bare string — for failures anywhere in the parse or scene-build path:
`SkpParseError` (Python, TypeScript, C++, Rust) / `SkpParseException` (.NET, Dart).
Full field reference in [OBSERVABILITY.md](OBSERVABILITY.md#error-fields).

Two other exceptions you may see that are *not* this type, and mean
something more basic:

- **File-not-found / wrong extension** — Python: `FileNotFoundError`
  /`ValueError`; TypeScript: n/a in the browser (you supply the buffer),
  Node's `SkpFile.open()` throws whatever `fs.readFileSync` throws; .NET:
  `FileNotFoundException`/`ArgumentException`; Dart:
  `FileSystemException`/`ArgumentError`; C++: `std::filesystem::filesystem_error`
  / `std::invalid_argument`; Rust: `SkpFile::open()` returns a `std::io::Error`
  of kind `NotFound` / `InvalidInput`. These happen before any actual
  parsing starts.

## Export capabilities

This is where OpenSKP converts, not just reads: `buildScene()`'s result
(`Scene`, `GlbPrimitive[]`, `gltfMaterials`) is already exactly the data
a converter needs — triangulated, world-space, grouped by material — and
every language ships a native, from-scratch converter on top of it for
every format below, with no third-party CAD/BIM SDK involved. What
differs is only naming, per each language's own convention:

| Language | Scene data (`buildScene()`) | GLB | OBJ | STL | PLY | DXF 3D (AutoCAD R2000) | IFC4 (BIM) | JSON metadata |
|---|---|---|---|---|---|---|---|---|
| Python | ✅ | ✅ `openskp.export.glb` | ✅ `openskp.export.obj` | ✅ `openskp.export.stl` | ✅ `openskp.export.ply` | ✅ `openskp.export.dxf` | ✅ `openskp.export.ifc` | ✅ `openskp.export.json_export` |
| TypeScript | ✅ | ✅ `toGLB(scene)` | ✅ `toOBJ(scene)` / `exportOBJ` | ✅ `toSTLAscii` / `exportSTL` | ✅ `toPLYAscii` / `exportPLY` | ✅ `toDXF(scene)` / `exportDXF` | ✅ `toIFC(scene)` / `exportIFC` | ✅ `toJSON(model, scene?)` |
| .NET | ✅ | ✅ `GlbExport.ExportGlb` | ✅ `ObjExport.ExportObj` | ✅ `StlExport.ExportStl` | ✅ `PlyExport.ExportPly` | ✅ `DxfExport.ToDxf` / `ExportDxf` | ✅ `IfcExport.ToIfc` / `ExportIfc` | ✅ `JsonExport.ToDict` (in-memory only) |
| Dart | ✅ | ✅ `exportGlb` | ✅ `exportObj` | ✅ `exportStl` | ✅ `exportPly` | ✅ `toDxf` / `exportDxf` | ✅ `toIfc` / `exportIfc` | ✅ `toJson` (in-memory only) |
| C++ | ✅ | ✅ `export_glb` | ✅ `export_obj` | ✅ `export_stl` | ✅ `export_ply` | ✅ `to_dxf` / `export_dxf` | ✅ `to_ifc` / `export_ifc` | ✅ `export_json` |
| Rust | ✅ | ✅ `export_glb` | ✅ `export_obj` | ✅ `export_stl` | ✅ `export_ply` | ✅ `to_dxf` / `export_dxf` | ✅ `to_ifc` / `export_ifc` | ✅ `export_json` |

Every language, Rust included, also writes COLLADA 1.4.1 (`.dae`, textures written beside it) and Google Earth KMZ (placed from the model's own geo-location, or one you pass): Python `openskp.export.dae` / `openskp.export.kmz`, TypeScript `toDAE` / `exportDAE` and `toKMZBytes` / `exportKMZ`, .NET `DaeExport.ExportDae` and `KmzExport.ExportKmz`, Dart `toDae` / `exportDae` and `toKmzBytes` / `exportKmz`, C++ and Rust `to_dae` / `export_dae` and `to_kmz_bytes` / `export_kmz`. Python (`openskp.export.usd`) and Rust (`to_usda` / `export_usd`, after 1.11.0) also write OpenUSD (`.usda`, see [USD.md](USD.md)).

All six languages provide built-in converters for GLB, OBJ, STL, PLY, DXF 3D, IFC4 (BIM), and JSON metadata; file-writing (not just in-memory bytes/objects) is included for every format in every language, with two exceptions: TypeScript's GLB export and TypeScript/.NET/Dart's JSON export are in-memory only (see below for both). Below is the Python conversion example:

```python
from openskp import SkpFile
from openskp.export import glb, obj, stl, ply, dxf, ifc, json_export

skp = SkpFile.open("model.skp")
model = skp.parse()
scene = skp.build_scene()

glb.export(skp, "output.glb")               # takes the SkpFile, writes .glb + .json via trimesh
obj.export(scene, "output.obj")              # takes a built Scene, writes .obj + companion .mtl
stl.export(scene, "output.stl", binary=True) # writes 3D printing STL (ASCII/binary)
ply.export(scene, "output.ply", binary=True) # writes Stanford PLY mesh
dxf.export(scene, "output.dxf")              # writes AutoCAD R2000 3D Polyface Mesh DXF
ifc.export(scene, "output.ifc")              # writes ISO 10303-21 STEP IFC4 BIM model
json_export.export(model, "output.json", scene=scene)  # scene= populates scene_hierarchy
```

The same in Rust, where the options are plain arguments:

```rust
use openskp::*;

let skp = SkpFile::open("model.skp")?;
let options = ParseOptions::default();
let model = skp.parse(&options)?;
let scene = skp.build_scene(&options)?;

export_glb(&scene, "output.glb", &GlbOptions::default())?;
export_obj(&scene, "output.obj", true)?;                           // true: also the .mtl file
export_stl(&scene, "output.stl", true, 1000.0)?;                   // binary; metres to millimetres
export_ply(&scene, "output.ply", true)?;                           // binary
export_ifc(&scene, "output.ifc", 1000.0, "IFC4", None, false)?;
export_json(&model, "output.json", Some(&scene), 2)?;              // 2: indent
```

Notes on each:

- **`glb.export(skp_file, output_path, ...)`** requires `skp_file.parse()`
  to have been called first. Internally it calls the same public
  `openskp.scene.build_scene()` this guide describes elsewhere, then hands
  the resulting primitives to trimesh purely for GLB binary serialization
  - so every fix made to `scene.build_scene()` reaches real `.glb` output
  automatically, with no separate scene-baking pipeline to fall out of
  sync.
- **`obj.export(scene, output_path)`** (and `to_obj()` / `to_mtl()`) takes
  a built `Scene` (not the raw model) and writes one `o` group per
  `GlbPrimitive` with `v` positions, `vt` UVs, `vn` normals, `mtllib` /
  `usemtl` material assignments, and a companion `.mtl` material library
  (`Kd`, `d`, `map_Kd`).
- **`json_export.to_dict(model, scene=None)` / `.export(...)`** serialize
  definitions/layers/materials from `model` always; `scene_hierarchy` is
  `None` unless a built `Scene` is passed via `scene=`, in which case it's
  the real, resolved, world-space instance tree.

Unlike every other export format, JSON file-writing exists in only three of
the six languages: Python's `json_export.export(...)` and `export_json(...)`
in C++ and Rust write straight to disk. TypeScript's `toJSON(model, scene?)`,
.NET's `JsonExport.ToDict(model, scene)`, and Dart's `toJson(model, [scene])`
all return the in-memory object/dictionary only — there is no
`exportJSON`/`ExportJson`/`exportJson` file-writing counterpart in those
three languages. Write the result to disk yourself with each language's
own JSON encoder, e.g. TypeScript's `fs.writeFileSync(path, JSON.stringify(toJSON(model, scene)))`,
.NET's `File.WriteAllText(path, JsonSerializer.Serialize(JsonExport.ToDict(model, scene)))`,
or Dart's `File(path).writeAsStringSync(jsonEncode(toJson(model, scene)))`.

TypeScript's `toGLB(scene)` provides complete, public, in-memory-to-`.glb`
bytes only (no file-write variant). C++, .NET, Dart, and Rust all provide both:
in-memory bytes (`to_glb`/`ToGlb`/`toGlb`) and direct file output
(`export_glb`/`ExportGlb`/`exportGlb`). These writers
are from-scratch implementations with no new
dependency — .NET added a small internal JSON serializer since
`netstandard2.0` has none built in; C++'s writer uses a private, pinned
TinyGLTF dependency that does not appear in installed consumer
interfaces; Dart's uses `dart:convert`'s built-in JSON support directly; Rust's uses only
the standard library, like the rest of the crate.
OBJ+MTL export is native in all six languages, not just Python — see the
capability table above (`openskp.export.obj` / `toOBJ`+`toMTL`+`exportOBJ` /
`ObjExport.ToObj`+`ToMtl`+`ExportObj` / `toObj`+`toMtl`+`exportObj` /
`to_obj`+`to_mtl`+`export_obj` in C++ and Rust), writing `v`/`vt`/`vn`/`usemtl` records and
the companion `.mtl` library from the baked `Scene`.

### Fragments export

> **Install & package status** (see [docs/LANGUAGE_PARITY.md § Fragments](LANGUAGE_PARITY.md#fragments-frag-support) for the full table):
> - **Python:** `pip install "openskp[fragments]"` (pulls `flatbuffers>=24.0`)
> - **TypeScript / JS:** `npm install openskp` (included in `openskp`)
> - **.NET:** `dotnet add package OpenSkp.Fragments` (separate NuGet package alongside `OpenSkp`)
> - **Dart:** `packages/dart_fragments` (`openskp_fragments` — on `main`, **not published to pub.dev**; depend via Git or path)
> - **C++17 / CMake:** included in `OpenSkp::OpenSkp` (`<openskp/fragments_export.hpp>`, `FlatBuffers` headers fetched by CMake)
> - **Rust:** `cargo add openskp` (included in `openskp`, no extra dependency)
>
> Both exporting to `.frag` and reading `.frag` back are implemented across all six ports.

`openskp.export.fragments` / `openskp::to_fragments()` write [ThatOpen's Fragments](https://github.com/ThatOpen/engine_fragment)
format — a public FlatBuffers-based binary format designed for fast loading
in BIM web viewers (`@thatopen/fragments`) — directly from an
`InstancedScene`, with no IFC intermediate step:

```python
from openskp import SkpFile
from openskp.export import fragments

skp = SkpFile.open("model.skp")
scene = skp.build_instanced_scene()

fragments.export(scene, "output.frag")          # writes the file directly
data = fragments.to_fragments(scene, raw=True)   # or get the raw flatbuffer bytes
```

Requires the optional `fragments` extra (`pip install openskp[fragments]`,
pulls in `flatbuffers>=24.0`). `raw=False` (the default) produces the
zlib-compressed container `@thatopen/fragments` expects from a file on disk;
`raw=True` returns the uncompressed flatbuffer directly, matching how the
loader auto-detects either.

```cpp
#include <openskp/openskp.hpp>

auto skp = openskp::SkpFile::open("model.skp");
auto scene = skp.build_instanced_scene();

openskp::export_fragments(scene, "output.frag");          // writes the file directly
auto data = openskp::to_fragments(scene, /*raw=*/true);    // or get the raw flatbuffer bytes
```

No extra CMake dependency needed — FlatBuffers is already one of the three
`FetchContent`-fetched dependencies (alongside miniz and TinyGLTF) the C++
package pulls in for every build. Same `raw` semantics as Python's
`to_fragments()`.

```rust
use openskp::{export_fragments, to_fragments, ParseOptions, SkpFile};

let scene = SkpFile::open("model.skp")?.build_instanced_scene(&ParseOptions::default())?;

export_fragments(&scene, "output.frag", false)?; // writes the file directly
let data = to_fragments(&scene, true);           // or get the raw flatbuffer bytes
```

What's carried through from the source `.skp` file:

- **Real nested spatial hierarchy** — matches the source file's own
  component nesting (a component with both its own geometry and a nested
  sub-component instance gets both correctly represented), not a flattened
  list.
- **Display names** — the same name-resolution priority
  `build_instanced_scene()` already uses (third-party plugin attribute
  dictionaries' `name`/`label`/`code`, falling back to the component
  definition name), written in the same `["Name", value, "STRING"]`
  attribute convention the real `IfcImporter` uses for its own name field —
  so a viewer that already knows how to read an IFC-derived `.frag` file's
  names reads a directly-exported one the same way.
- **Per-item GUIDs** — the source file's real per-instance SketchUp GUID
  when available (VFF/2021+ files' `6819` tag), a stable synthetic GUID
  otherwise (legacy pre-2021 files have no equivalent field to read).
- **Non-unit scale and mirrored instances** — baked directly into the
  geometry (Fragments' `Transform` struct has no scale field at all, unlike
  glTF), with shells still deduplicated by `(resource, primitive, baked
  scale)` so instances sharing the same non-unit scale still share geometry.
- **Per-layer default visibility** — via a `Model.metadata` JSON sidecar
  (see the callout below — this is *not* part of the public Fragments
  schema).

**Known limitations, stated plainly, not glossed over:**

- The Fragments schema has no native visibility field anywhere. There is no
  way to make this "just read the file correctly" — any consumer needs to
  know to read `Model.metadata`'s JSON for per-layer hidden state, a
  convention this project defined for this purpose, not a public part of
  the format.
- `Model.guid` — the single model-level identifier, distinct from each
  item's own per-instance guid above — is still an unpopulated placeholder.
- Published in Python (`openskp[fragments]`), TypeScript, .NET
  (`OpenSkp.Fragments`), C++, and Rust, and on `main` (not published to pub.dev)
  in Dart (`openskp_fragments`) — see
  [docs/LANGUAGE_PARITY.md § Fragments](LANGUAGE_PARITY.md#fragments-frag-support).
  TypeScript uses the real, canonical ThatOpen FlatBuffers schema (not
  hand-rolled), with TRS decomposition and scale/mirror baking matching
  Python/C++, verified via a real round-trip through the
  `@thatopen/fragments` npm package's own `SingleThreadedFragmentsModel`,
  not just this project's own generated bindings.
- C++'s raw model (`ParsedAttribute` in `model.hpp`) preserves typed
  attribute values (`String`, `Integer`, `Float`, `Length`, `Boolean`,
  `Vec`, `Array`, and `Null` across both classic and VFF files), while
  scene, JSON, IFC, and `.frag` exports stringify named dictionaries (same
  as the other ports). See [docs/LANGUAGE_PARITY.md](LANGUAGE_PARITY.md).

### Reading a `.frag` file back

> **Implemented across all six ports** (published in Python, TypeScript,
> .NET `OpenSkp.Fragments`, C++, and Rust; on `main`, not published to pub.dev,
> in Dart `openskp_fragments`) — see
> [docs/LANGUAGE_PARITY.md § Fragments](LANGUAGE_PARITY.md#fragments-frag-support).

The mirror direction: `openskp.export.fragments.read()`/`from_fragments()`
(Python), `fromFragments()` (TypeScript), `readFragments()`/`fromFragments()`
(Dart `openskp_fragments`), `FragmentsExport.ReadFragments()`/`FromFragments()`
(.NET `OpenSkp.Fragments`), or `openskp::read_fragments()`/`from_fragments()`
(C++ and Rust) parse `.frag` `SHELL` geometry into an `InstancedScene` — OpenSKP's
6th input format alongside `.skp` (see below for verification scope per
language and `CIRCLE_EXTRUSION` handling):

```python
from openskp.export import fragments

scene = fragments.read("model.frag")

# Rides every other export this project already has, same as a scene
# from SkpFile.build_instanced_scene() would:
from openskp.export import instanced_glb
# ...or convert straight back to .skp via the writer, or to GLB/OBJ/
# STL/PLY/DXF/IFC4/JSON — whatever the file needs next.
```

```typescript
import { fromFragments, toInstancedGLB } from 'openskp';
import * as fs from 'fs';

const scene = fromFragments(fs.readFileSync('model.frag'));
// Rides every other export this project already has, same as a scene
// from buildInstancedScene() would.
```

```csharp
using OpenSkp.Fragments;

var scene = FragmentsExport.ReadFragments("model.frag");
// ...or FragmentsExport.FromFragments(bytes) directly from an in-memory
// buffer. Rides every other export this project already has.
```

```dart
import 'package:openskp_fragments/openskp_fragments.dart';

final scene = readFragments('model.frag');
// ...or fromFragments(bytes) directly from an in-memory buffer. Rides
// every other export this project already has.
```

```cpp
#include <openskp/fragments_export.hpp>

auto scene = openskp::read_fragments("model.frag");
// ...or openskp::from_fragments(data) directly from an in-memory
// std::vector<std::uint8_t>. Rides every other export this project
// already has.
```

```rust
let scene = openskp::read_fragments("model.frag")?;
// ...or openskp::from_fragments(&bytes)? directly from an in-memory
// buffer. Rides every other export this project already has.
```

**Python** verified two ways: round-trips this project's own output
exactly (world-space vertex positions match to the last bit, not just
object counts — see `tests/test_fragments.py`'s `TestFromFragments`), and
reads a real ThatOpen-produced production file (a genuine IFC-derived
building, 5,751 nodes / 100,332 vertices) cleanly — re-exporting that
file through this same module and loading the result back through the
actual `@thatopen/fragments` runtime preserves real IFC GUIDs and
category names.

**TypeScript, .NET, Dart, C++, and Rust** all verified round-trips this
project's own output exactly (including a primitive large enough to
force the export side to split across multiple shells — the read side
has to walk every sample for an item and reassemble them, not just read
the first one) — not yet tested against a real ThatOpen-produced file
the way Python's port was, stated honestly rather than implied
equivalent. Two ports additionally found and fixed real, previously-
undetected bugs their own write sides had:

- **Dart's writer**: an odd number of distinct materials silently
  corrupted the materials vector on export (a `package:flat_buffers`
  struct-vector alignment quirk - `Material` is the only struct in this
  schema whose size isn't a multiple of 4 bytes, so this never surfaced
  until something finally read materials back). See
  `fragments_export.dart`'s own comment on the fix.
- **C++'s new reader itself**: a dangling-reference bug in a hand-written
  JSON parser (`MinimalJsonParser` stored a `const std::string&` member,
  which one call site fed a temporary that was destroyed before the
  parser ever read it - silently came back empty instead of crashing).
  See `fragments_export.cpp`'s own comment on the fix.

**Known limitations, stated plainly** (apply identically across all six
languages — every port mirrors Python's exact read-side behavior, not an
independently-improved version):

- No UVs anywhere in the schema (`Shell` is points + triangle indices
  only) — every reconstructed primitive gets an all-zero UV band.
  Materials are flat RGBA; there's no texture reference to read either.
- No stored vertex normals — rebuilt as one flat per-face normal,
  duplicated across that face's 3 vertices. Correct for a hard-edged
  shell; the original smooth-shading groups are gone, since Fragments
  never had anywhere to keep them.
- A purely organizational (non-geometry) node's own local transform was
  never serialized on export — only geometry-bearing items' full WORLD
  transforms survive via `Meshes.GlobalTransforms`. Reconstructed wrapper
  nodes get an identity matrix; since every geometry leaf's own matrix is
  its full world transform directly, the composed result is still
  correct — it just can't recover what the original per-level split
  looked like before export.
- `RepresentationClass.CIRCLE_EXTRUSION` (round profiles — rebar, pipes)
  has no reader yet, only `SHELL`. A real `IfcImporter`-produced file can
  contain these; such samples are skipped with a warning rather than
  silently dropped or misread as shells.
- **Not previously documented here**: `positionMm`/`properties`/
  `attributeDictionaries` on each reconstructed node are left at their
  defaults (`[0,0,0]`/`{}`/`{}`) — the Fragments format doesn't carry
  these separately from the `Name` attribute this function does extract
  (see `from_fragments`'s source directly; Python's own dataclass
  defaults confirm this isn't overridden anywhere in the read path).

## Write capabilities

Everything above this section is about reading `.skp` files. All six
languages can also go the other direction: create a new `.skp` file from
nothing, or load and extend a file that already exists. The write path
landed in Python first, where features are validated against SketchUp's C
library; TypeScript, .NET, and Dart are checked byte-for-byte against
Python's output in CI, C++ is checked against SketchUp via
`packages/cpp/tools/check_native_skp.py` and tested across GCC, Clang, and
MSVC in CI, and the Rust writer is checked byte-for-byte against
C++. See [LANGUAGE_PARITY.md § Writer validation](LANGUAGE_PARITY.md#writer-validation)
for exact per-language verification and feature differences (for example,
Dart's 2021+ writer has no textures, curves, annotations or scenes yet, and
C++ writes classic files only).

| Language | Write new `.skp` files | Start building | Edit an existing file | Write SketchUp 2021+ files |
|---|---|---|---|---|
| Python | ✅ SketchUp 2017 classic (`{17.0.1}`) | `openskp.create()` | `openskp.open_existing()` | ✅ `openskp.create_vff()` |
| TypeScript | ✅ SketchUp 2017 classic (`{17.0.1}`) | `create()` | `openExisting()` | ✅ `createVff()` |
| .NET | ✅ SketchUp 2017 classic (`{17.0.1}`) | `SkpCreate.NewFile()` | `SkpEdit.OpenExisting()` | ✅ `SkpCreate.NewVffFile()` |
| Dart | ✅ SketchUp 2017 classic (`{17.0.1}`) | `create()` | `openExisting()` | 🔶 `createVff()`: faces, solid materials, tags, components, groups |
| C++ | ✅ SketchUp 2017 classic (`{17.0.1}`) | `openskp::create()` | `openskp::open_existing()` | ❌ |
| Rust | ✅ SketchUp 2017 classic (`{17.0.1}`) | `openskp::create()` | `openskp::open_existing()` | ✅ `openskp::create_vff::create_vff()` |

Every language's entry point returns an `SkpBuilder` that assembles a
classic MFC `CArchive`-format `.skp` file byte-for-byte — geometry,
materials (solid-color and PNG/JPEG-textured), named layers, reusable
component definitions with multiple positioned instances, and groups —
then a save call writes it to disk. No SketchUp SDK is involved at
import, build, or save time; the writer works by inverting this project's
own reader logic (the same class-ref/back-ref object-graph protocol and
entity encodings), starting from an empty **SketchUp 2017 (`{17.0.1}`)**
document that it builds in code and splices new entities into (no file made
by SketchUp is bundled; the output is readable natively by SketchUp 2017 and
newer; see
[LANGUAGE_PARITY.md § 4](LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)).

Method names follow each language's own convention on top of the same
underlying shape — the examples below are all Python, but the mapping is
mechanical for the plain methods:

| Python | TypeScript | .NET | Dart | C++ and Rust |
|---|---|---|---|---|
| `add_material` | `addMaterial` | `AddMaterial` | `addMaterial` | `add_material` |
| `add_texture_material` | `addTextureMaterial` | `AddTextureMaterial` | `addTextureMaterial` | `add_texture_material` |
| `add_layer` | `addLayer` | `AddLayer` | `addLayer` | `add_layer` |
| `add_instance` | `addInstance` | `AddInstance` | `addInstance` | `add_instance` |
| `add_face` | `addFace` | `AddFace` | `addFace` | `add_face` |
| `add_circle` | `addCircle` | `AddCircle` | `addCircle` | `add_circle` |
| `add_arc` | `addArc` | `AddArc` | `addArc` | `add_arc` |
| `add_polyline` | `addPolyline` | `AddPolyline` | `addPolyline` | `add_polyline` |
| `save(path)` / (no `to_bytes`, see below) | `save(path)` / `toBytes()` | `Save(path)` / `ToBytes()` | `save(path)` / `toBytes()` | `save(path)` / `to_bytes()` |

One thing does *not* map mechanically: how a component definition's scope
is delimited, since it has to match each language's own idiom for "run
this code, then finalize." Python uses a `with` context manager;
TypeScript and Dart take a callback that receives the definition builder
and auto-close on return; .NET's `AddComponentDefinition` returns an
`IDisposable` for a `using` block; C++ returns a reference you must call
`.close()` on explicitly (no RAII auto-close, since half-built state on an
exception mid-construction can't safely finish writing anyway); Rust's
`.close()?` is explicit too, and returns the handle you place instances with. In
Rust every option beyond the required arguments goes in an options struct
(`FaceOptions { material: Some(red), ..Default::default() }`), and every call
returns a `Result` — see each
language's own snippet below.

```python
from openskp import create

builder = create()
red = builder.add_material("Red", (255, 0, 0))
with builder.add_component_definition("Chair") as chair:
    chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
builder.add_instance(chair, translation=(50, 0, 0))
builder.add_face([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], material=red)
builder.save("output.skp")
```

One ordering rule falls out of how the format's internal slot numbering
works: every `add_component_definition`/`add_group` call must happen
before any `add_face`/`add_instance` call on the builder itself — placing
root-level geometry locks in the numbering for everything that comes
after it. `ComponentDefinitionBuilder` (the object yielded by the `with`
block) is exported alongside `SkpBuilder` from the top-level `openskp`
package.

A definition can also nest instances of another, already-closed
definition inside its own body, to any depth (an assembly containing its
own sub-parts) - `ComponentDefinitionBuilder.add_instance` has the same
signature as `SkpBuilder.add_instance`:

```python
with builder.add_component_definition("Wheel") as wheel:
    wheel.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
with builder.add_component_definition("Car") as car:
    car.add_instance(wheel, translation=(0, 0, 0))
    car.add_instance(wheel, translation=(100, 0, 0))
builder.add_instance(car)
```

A nested placement can also be a *group* rather than a component
instance (`add_group_instance`, same signature as `add_instance` again).
Unlike root-level `add_group`, a nested group can't be declared inline -
this format has no way to embed one definition's declaration inside
another's, so its geometry still needs a normal `add_component_definition`
first:

```python
with builder.add_component_definition("Engine") as engine:
    engine.add_face([(0, 0, 0), (30, 0, 0), (30, 30, 0), (0, 30, 0)])
with builder.add_component_definition("Car") as car:
    car.add_face([(0, 0, 0), (150, 0, 0), (150, 60, 0), (0, 60, 0)])
    car.add_group_instance(engine, translation=(50, 0, 10))
builder.add_instance(car)
```

`add_instance`/`add_group`/`add_group_instance` all also accept
`rotation=(axis, angle_radians)` as a convenience alternative to
hand-deriving a `matrix3x3` rotation matrix yourself - pass at most one
of the two:

```python
import math
builder.add_instance(wheel, translation=(0, 0, 0), rotation=((0, 0, 1), math.radians(90)))
```

`add_instance`/`add_group`/`add_group_instance` also all take
`hidden=True` to hide that specific placement (its contents still exist
in the file, just not shown by default), and `add_layer` takes
`color=(r, g, b)`/`hidden=True` for the layer's own color and default
visibility:

```python
roof = builder.add_layer("Roof", color=(180, 60, 40), hidden=True)
builder.add_instance(chair, hidden=True)
```

A face's texture can also be explicitly positioned (scaled, rotated,
sheared, offset - independently per side) instead of the default planar
projection, given 3 world-point/UV correspondences - on a face of any
orientation, tilted or not:

```python
brick = builder.add_texture_material("Brick", "brick.png")
builder.add_face(
    [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)],
    material=brick,
    front_uv=[
        ((0, 0, 0), (0.0, 0.0)),
        ((50, 0, 0), (1.0, 0.0)),
        ((0, 50, 0), (0.0, 1.0)),
    ],
)
```

The picture is embedded in the file. Of its path, only the file name is
stored, so a shared file does not show your folders; pass `filename` to
store something else.

The in-plane 2D basis this uses for a tilted face - the face's own first
edge direction as one axis, the plane normal crossed with that as the
other - was found by comparing an SDK-authored file's own computed
matrix against several candidate formulas, then confirmed exactly (all
6 matrix values matching) against a correspondence deliberately chosen
not to align with the face's own edges.

`add_face` only stores true planar faces (all it can represent), so
non-coplanar points raise by default - pass `auto_triangulate=True` to
fan-triangulate instead, the same silent fallback real SketchUp's own UI
applies to a not-quite-flat quad you draw by hand:

```python
warped_quad = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 5)]
builder.add_face(warped_quad, auto_triangulate=True)  # -> 2 triangular faces
```

A face can also have one or more holes cut out of it - `holes=` takes
a list of independent closed polygons, each on the same plane as the
face itself; winding direction doesn't matter:

```python
wall = [(0, 0, 0), (200, 0, 0), (200, 100, 0), (0, 100, 0)]
window = [(80, 30, 0), (120, 30, 0), (120, 70, 0), (80, 70, 0)]
builder.add_face(wall, holes=[window])
```

Ground-truth-derived from an SDK-authored window-in-a-wall face: a hole
is a real additional loop in the same `CFace` record - structurally
identical to the boundary loop, differing only in one flag byte.
Confirmed against the real SDK that the hole's area is genuinely
subtracted (`SUFaceGetArea`), not just structurally present.

Component definitions, instances, and faces can also carry custom
key/value metadata - the same mechanism SketchUp's own "dynamic
component" attributes use - via each of their `attributes` parameters
(values may be `str`, `int`, or `float`):

```python
with builder.add_component_definition("Chair", attributes={"sku": "CH-100", "price": 49.99}) as chair:
    chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
builder.add_instance(chair, attributes={"serial": "A1"})
```

Not yet supported on groups - ground truth shows a group's own attribute
pointer is always null, unlike a component instance's (real) one.

A circular face (`add_circle`) is a genuine, editable-by-radius
SketchUp arc/circle entity (`CArcCurve`), not `num_segments`
disconnected straight edges that merely trace that shape - every edge in
the tessellation shares one real curve backref, the same object graph
real SketchUp's own Circle tool produces:

```python
builder.add_circle((50, 50, 0), normal=(0, 0, 1), radius=40, num_segments=24)
```

Confirmed against the real SDK: every edge's `SUEdgeGetCurve` resolves to
the exact same curve object, typed as a genuine arc (`SUCurveGetType`)
with the requested edge count.

A partial (open) arc (`add_arc`) is the same underlying `CArcCurve`
entity, but a chain of edges with no face - given `start_angle`/
`end_angle` (radians), swept from an arbitrary but fixed reference
direction in the arc's own plane:

```python
import math
builder.add_arc((50, 50, 0), normal=(0, 0, 1), radius=40, start_angle=0, end_angle=math.pi / 2)
```

Confirmed against the real SDK that the written endpoint coordinates
land exactly where the requested sweep says they should - not just that
some curve object exists with the right edge count.

A freeform polyline (`add_polyline`) groups an arbitrary chain of
straight edges into one genuine `CCurve` entity - distinct from
`CArcCurve`: no geometric frame of its own, just a type tag and an edge
count, the same grouping real SketchUp's own Freehand tool produces.
`closed=True` also connects the last point back to the first:

```python
builder.add_polyline([(0, 0, 0), (10, 10, 0), (20, 0, 0), (30, 10, 0)])
```

Confirmed against the real SDK that every edge shares the same curve
object, typed as `SUCurveType_Simple` (distinct from the arc/circle
tests' `SUCurveType_ArcCurve`), with the correct edge count.

Explicitly out of scope for this first pass: declaring a group's
geometry inline nested inside another definition (as opposed to placing
an already-built one via `add_group_instance`), and attributes on
groups. See [`openskp/create.py`](../packages/python/src/openskp/create.py)
for the full, current scope notes, and the [Python package README](../packages/python/README.md#writing)
for a longer worked example.

<a id="the-same-feature-set-in-the-other-four-languages"></a>
### The same feature set in the other five languages

Every capability walked through above — materials/textures, layers,
nested definitions and groups, rotation, hidden flags, custom
attributes, circles/arcs/polylines, `auto_triangulate`, holes,
`front_uv`/`back_uv` texture positioning, and `open_existing()` editing —
is available identically in TypeScript, .NET, Dart, C++, and Rust, with the
same parameter names under each language's own casing convention (see
the method-name table above). One representative example per language,
covering materials, a colored/hidden layer, a component definition with
custom attributes, a rotated+hidden instance, and root-level geometry:

**TypeScript:**

```typescript
import { create } from 'openskp';

const builder = create();
const red = builder.addMaterial('Red', [255, 0, 0]);
const roof = builder.addLayer('Roof', { color: [180, 60, 40], hidden: true });
const chair = builder.addComponentDefinition(
  'Chair',
  (def) => def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]),
  { attributes: { sku: 'CH-100', price: 49.99 } }
);
builder.addInstance(chair, {
  translation: [50, 0, 0],
  rotation: { axis: [0, 0, 1], angleRadians: Math.PI / 2 },
  hidden: true,
});
builder.addFace([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]], { material: red, layer: roof });
builder.save('output.skp');
```

**.NET:**

```csharp
var builder = SkpCreate.NewFile();
int red = builder.AddMaterial("Red", (255, 0, 0));
int roof = builder.AddLayer("Roof", color: (180, 60, 40), hidden: true);
var chair = builder.AddComponentDefinition(
    "Chair", attributes: new Dictionary<string, object> { ["sku"] = "CH-100", ["price"] = 49.99 });
using (chair)
{
    chair.AddFace(new (double, double, double)[] { (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0) });
}
builder.AddInstance(chair, translation: (50, 0, 0), rotation: ((0, 0, 1), Math.PI / 2), hidden: true);
builder.AddFace(new (double, double, double)[] { (0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0) },
    material: red, layer: roof);
builder.Save("output.skp");
```

**Dart:**

```dart
import 'dart:math';

final builder = create();
final red = builder.addMaterial('Red', [255, 0, 0]);
final roof = builder.addLayer('Roof', color: [180, 60, 40], hidden: true);
final chair = builder.addComponentDefinition(
  'Chair',
  (def) => def.addFace([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)]),
  attributes: {'sku': 'CH-100', 'price': 49.99},
);
builder.addInstance(chair,
    translation: (50.0, 0.0, 0.0), rotation: ((0.0, 0.0, 1.0), pi / 2), hidden: true);
builder.addFace([(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)],
    material: red, layer: roof);
builder.save('output.skp');
```

**C++:**

```cpp
using namespace openskp;

constexpr double kHalfPi = 1.5707963267948966;  // avoids the M_PI portability wrinkle on MSVC

auto builder = create();
int red = builder->add_material("Red", Color3{255, 0, 0});

LayerOptions lopts;
lopts.color = Color4{180, 60, 40, 255};
lopts.hidden = true;
int roof = builder->add_layer("Roof", lopts);

DefinitionOptions dopts;
dopts.attributes = {{"sku", std::string{"CH-100"}}, {"price", 49.99}};
auto& chair = builder->add_component_definition("Chair", dopts);
chair.add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
chair.close();

InstanceOptions iopts;
iopts.translation = {50, 0, 0};
iopts.rotation = Rotation{{0, 0, 1}, kHalfPi};
iopts.hidden = true;
builder->add_instance(chair, iopts);

FaceOptions fopts;
fopts.material = red;
fopts.layer = roof;
builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, fopts);

builder->save("output.skp");
```

**Rust:**

```rust
use openskp::{create, DefinitionOptions, FaceOptions, InstanceOptions, LayerOptions};
use std::f64::consts::FRAC_PI_2;

let mut builder = create();
let red = builder.add_material("Red", [255, 0, 0], None)?;
let roof = builder.add_layer(
    "Roof",
    &LayerOptions { color: Some([180, 60, 40, 255]), hidden: true, ..Default::default() },
)?;

let mut chair = builder.add_component_definition(
    "Chair",
    &DefinitionOptions {
        attributes: [("sku".into(), "CH-100".into()), ("price".into(), 49.99.into())].into(),
        ..Default::default()
    },
)?;
chair.add_face(
    &[[0.0, 0.0, 0.0], [20.0, 0.0, 0.0], [20.0, 20.0, 0.0], [0.0, 20.0, 0.0]],
    &FaceOptions::default(),
)?;
let chair = chair.close()?; // a handle for placing it

builder.add_instance(
    chair,
    &InstanceOptions {
        translation: [50.0, 0.0, 0.0],
        rotation: Some(([0.0, 0.0, 1.0], FRAC_PI_2)),
        hidden: true,
        ..Default::default()
    },
)?;
builder.add_face(
    &[[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [100.0, 100.0, 0.0], [0.0, 100.0, 0.0]],
    &FaceOptions { material: Some(red), layer: Some(roof), ..Default::default() },
)?;
builder.save("output.skp")?;
```

Each language's own test suite (`packages/<language>/tests/` or
`packages/<language>/test/`) exercises every other capability from the
Python walkthrough above — circles/arcs/polylines, holes,
`auto_triangulate`, explicit texture positioning, nested definitions and
groups — with the same coverage depth Python's own tests have.

### Editing an existing file

`openskp.create` only ever builds a brand-new file from its own empty
document - real SketchUp never patches a file in place either (it fully
re-serializes the whole document on every save), so there's no stable
byte region to append to for an arbitrary existing file the way there is
for that empty document. `openskp.open_existing()` takes the other
viable approach: fully parse the existing file with this project's own
reader, then replay everything it understood - materials, layers, every
component definition, all root-level geometry and instances - back
through the writer's own API, producing a brand-new file with equivalent
content that more geometry can still be added to before saving:

```python
from openskp import open_existing

builder, warnings, definitions = open_existing("building.skp")
for w in warnings:
    print("not fully reproduced:", w)

builder.add_circle((0, 0, 100), (0, 0, 1), radius=50)
builder.save("building_edited.skp")
```

Only a classic MFC (pre-2021) source file is accepted (see
[LANGUAGE_PARITY.md § 4](LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)
for supported classic versions), and the saved output is always a fresh
SketchUp 2017 (`{17.0.1}`) classic file. The
returned `warnings` list is the honest account of what couldn't be
faithfully reproduced for that specific file - per-edge flags collapsed
to a per-face approximation, a projected/distorted texture falling back
to the default projection, a colorized (tinted) material variant losing
its tint, section planes/text/dimensions not carried over on replay (the
writer can *create* new ones via `add_section_plane`/`add_text`/
`add_dimension`, just not reproduce existing ones from the source file), and
an original circle/arc's curve grouping (this project's reader doesn't
preserve it, so it round-trips as a plain straight-edged face) - see
[`openskp/edit.py`](../packages/python/src/openskp/edit.py)'s own
module docstring for the complete, itemized list and the reasoning
behind each one. Round-trip-validated against real, non-writer-authored
architectural models, not just files this project's own writer produced.
A material's real-world texture tile size *is* preserved, via an explicit
`front_uv`/`back_uv` pin computed from it on every replayed textured face
(not left to the writer's own default projection).

Every material/layer the source had is already reachable on the
returned `builder` without a separate lookup - `builder.materials_by_name
["Walnut"]`/`builder.layers_by_name["Roof"]` - and `definitions` maps
each replayed component definition's own name to its builder, for
placing more instances of something the source already defined:

```python
builder.add_face(points, material=builder.materials_by_name["Walnut"])
builder.add_instance(definitions["Wheel"], translation=(50, 0, 0))
```

What the returned `builder` can no longer do is register a genuinely
NEW material, layer, or component definition/group - by the time
replay finishes writing the source's own root-level geometry, this
writer's usual file-format ordering requirement (materials/layers/
definitions must be finalized before any geometry) is already
satisfied, so `add_material`/`add_layer`/`add_component_definition`/
`add_group` all raise on this particular builder. Build anything new
into a separate `create()` call instead.

### Generating code from a file

`openskp.to_python_code()` (and its equivalent in every other language -
`toTypeScriptCode`, `Codegen.ToCSharpCode`, `toDartCode`, `to_cpp_code`, `to_rust_code`)
takes the opposite approach from `open_existing()`: instead of returning
a builder you keep editing programmatically, it returns a **string of
source code** - a faithful, human-readable, re-runnable transcript of
`create()`/`SkpBuilder` calls that rebuilds an equivalent file when run:

```python
from openskp import SkpFile, to_python_code

model = SkpFile.open("building.skp").parse()
print(to_python_code(model))
```

```python
import base64
import os
import tempfile

from openskp import create


def build():
    builder = create()

    # --- Materials (1) ---
    mat0 = builder.add_material('Red', (255, 0, 0, 255))

    # --- Layers (2) ---
    layer0 = builder.add_layer('Layer0', color=(255, 84, 84), hidden=False)
    layer1 = builder.add_layer('Roof', color=(200, 60, 60), hidden=False)

    # 'Wheel' - 1 faces, 0 nested instances
    with builder.add_component_definition('Wheel') as def0:
        def0.add_face([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)], material=mat0, auto_triangulate=True)

    # --- Root instances (1) ---
    builder.add_instance(def0, translation=(50.0, 0.0, 0.0), matrix3x3=(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0), material=mat0, name='')

    return builder.to_bytes()
```

(`base64`/`tempfile` are always imported, whether or not this particular
model has a textured material - they're only exercised when one does,
decoding its embedded image data back out to a temp file for
`add_texture_material` to read)

This is useful anywhere you want a file's structure as *editable code*
rather than as an opaque binary - handing a real model to an AI coding
agent as a starting point it can read and modify, generating a diffable/
reviewable text representation of a `.skp` file for version control, or
just understanding how a specific file was built without a SketchUp
license. It's not an alternative to `open_existing()` for programmatic
editing - the returned string still needs to be executed to produce a
file, and every fidelity gap `open_existing()` has (see above) applies
here too, since both share the same UV/hole/instance-paint reconstruction
logic. One difference: `to_python_code()`'s output always pins UVs
explicitly (`front_uv`/`back_uv`) on every textured face, even ones that
originally used default projection, so the regenerated material's applied
height never needs to match the source's.

Only reproduces geometry reachable by walking a definition's faces -
standalone/construction edges and curves that don't bound any face aren't
reproduced (doesn't affect materials, textures, instance paint, or any
visible face/surface geometry). See each language's own `codegen` module
docstring (`packages/python/src/openskp/codegen.py`,
`packages/typescript/src/codegen.ts`, `packages/dotnet/OpenSkp/Codegen.cs`,
`packages/dart/lib/src/codegen.dart`, `packages/cpp/src/codegen.cpp`,
`packages/rust/src/codegen.rs`) for
the exact same itemized gap list `open_existing()` has, since both share
it.

## The web viewer

[`examples/web-viewer/`](../examples/web-viewer/) is a full drag-and-drop
3D viewer built on the TypeScript package and Three.js — deployed live at
the link in the [README](../README.md). It calls both `parseSkp()` (for
version/layers/materials metadata) and `buildScene()` (for the actual
renderable meshes) on the same buffer, and uses Three.js's own
`GLTFExporter` for the "Export GLB" button rather than this package's
`toGLB()`.

To run it locally:

```bash
cd packages/typescript
npm run build && npm run copy-dist
cd ../../examples/web-viewer
python serve.py    # serves the directory at http://localhost:8000
```

It's deployed automatically by `.github/workflows/deploy-pages.yml` on
every push to `main` that touches `packages/typescript/**` or
`examples/web-viewer/**` — the workflow runs exactly the two build steps
above, then publishes `examples/web-viewer/` to GitHub Pages.

### WASM fast-preview path for large files

The pure-JS path above has a hard ceiling: the browser's own JS heap. A
file large or complex enough can exhaust it mid-parse, freezing or
crashing the tab instead of failing cleanly. The large-file warning
dialog offers a second option for exactly that case: **"Load fast
preview (WASM)"**, which hands the raw bytes to the C++ engine's WASM
build (`examples/web-viewer/wasm/openskp.js`/`openskp.wasm`,
`packages/cpp`'s `OPENSKP_BUILD_WASM` target) and renders the GLB it
returns via Three.js's `GLTFLoader`, instead of `parseSkp()`/`buildScene()`.

This is a real tradeoff, not a strict upgrade: `parseSkpToGLB()` only
returns triangulated geometry and counts, none of the `SkpModel`/scene
metadata the normal path uses for the Layers panel, Properties
Inspector, or any export format besides the geometry itself — all three
are disabled for a WASM-loaded file. It's meant for "I need to actually
see this large model," not as a replacement for the full-featured path.

It also doesn't scale indefinitely: this viewer renders each component
as its own `THREE.Mesh`, so a scene with tens of thousands of components
means tens of thousands of draw calls per frame. Verified directly: a
real 359MB/31,625-component file parses correctly via WASM (confirmed
byte-for-byte correct geometry/material/mesh counts) but the browser's
WebGL compositor never manages to actually paint a frame — the GPU
command queue backs up faster than it can drain, independent of how fast
the parsing itself was. A 165MB/9,614-component file, by contrast, both
parses and renders fine. For the point where a scene is too large for
even this fast-preview path to render usefully, `openskp.export.fragments`
(this project's own direct-to-ThatOpen-Fragments exporter, `.frag`
format) is the intended path — it's built for exactly this kind of
large-scale, instanced streaming geometry, unlike a naive per-mesh
Three.js scene graph.

To rebuild the WASM module after a change to `packages/cpp`, install
[Emscripten](https://emscripten.io/docs/getting_started/downloads.html),
then:

```bash
cd packages/cpp
emcmake cmake -S . -B build-wasm -DCMAKE_BUILD_TYPE=Release \
  -DOPENSKP_BUILD_TESTS=OFF -DOPENSKP_BUILD_EXAMPLES=OFF -DOPENSKP_BUILD_WASM=ON
cmake --build build-wasm --config Release
cp build-wasm/openskp.js build-wasm/openskp.wasm ../../examples/web-viewer/wasm/
```

This isn't currently rebuilt by CI — the committed `wasm/openskp.js`/
`openskp.wasm` are the build artifact itself, checked in directly like
`examples/web-viewer/dist/`.

## Known cross-language differences

Honest list of places where the six ports currently do *not* behave
identically. None of these are bugs in the sense of "produces wrong data"
— each language's behavior is internally consistent and correct for what
it does — but code written against one language's shape will not port
directly to another's without adjustment.

### Root-level definition access

Resolved — all six languages agree.
`model.definitions`/`model.Definitions` is strictly numeric-keyed (no
root entry mixed in) in every language; the implicit top-level
definition is always a separate `model.root` / `model.Root` /
`model.root()` (C++ and Rust) property with the same `Definition` shape. (Python
previously mixed a string `'ROOT'` key into `model.definitions`, requiring
consumers to `isinstance(key, int)`-check every key — fixed to match the
others; TypeScript previously dropped root-level data from `parse()`
entirely — also fixed.)

### GLB/OBJ/STL/PLY/DXF/IFC/JSON export

Covered above under [Export capabilities](#export-capabilities) — GLB, Wavefront OBJ+MTL, STL (3D Printing), PLY (Stanford Mesh), DXF 3D (AutoCAD R2000 compliant), IFC4 (BIM ISO STEP), and JSON metadata conversion are natively supported in all six languages. Both in-memory formatting (`to_ifc`/`toIFC`/`toIfc`/`ToIfc`, etc.) and direct file output (`export_ifc`/`exportIFC`/`exportIfc`/`ExportIfc`, etc.) are provided everywhere except TypeScript's GLB (`toGLB`, bytes only) and TypeScript/.NET/Dart's JSON (`toJSON` / `JsonExport.ToDict` / `toJson`, in-memory object/dictionary only).

### Progress/logging mechanism

Not a bug, but worth restating: Python's progress is DEBUG-level log
records through the standard `logging` module (`logging.getLogger("openskp")`),
preserving standard Python library conventions without requiring explicit callback
delegates; TypeScript/.NET/Dart/C++/Rust have an explicit progress callback
distinct from logging. See [OBSERVABILITY.md](OBSERVABILITY.md#per-language-mechanism)
for the full comparison and rationale.

### .NET static `SkpFile` API shape

The .NET port exposes `SkpFile` as a static class with factory methods
(`SkpFile.Parse`, `SkpFile.BuildScene`, `SkpFile.Open`), rather than requiring an
instantiated file handle object before invoking `.Parse()`. This is a deliberate
C# idiom choice that matches standard .NET framework library designs (e.g. `System.IO.File`).

<a id="c-materials_by_id-helper"></a>
### `materials_by_id()` in C++ and Rust

`SkpModel::materials_by_id()` returns a `std::map<EntityId, Material*>` (or `const Material*`),
providing an enumerable map of materials keyed by numeric TLV entity ID; Rust's returns a
`BTreeMap<EntityId, &Material>`. This matches the
enumerable dictionary/map properties exposed by Python (`model.materials_by_id`), TypeScript
(`model.materialsById`), Dart (`model.materialsById`), and .NET (`model.MaterialsById`).

## Troubleshooting

**"Not a valid SketchUp file (bad header magic)"** — the file doesn't
start with `FF FE FF 0E`. Either it's not a `.skp` file, or it's been
corrupted/truncated. Check `error.stage === 'header'`
(TypeScript)/`e.Stage == "header"` (.NET)/etc.

**Parsing a large file runs out of memory** — see
[Memory and performance](#performance) above. Try the light `parse()`
before `buildScene()` if you don't need the baked scene; raise your
runtime's heap limit (Node/Dart) if you do.

**A file parses but geometry looks empty/wrong** — check
`model.layers`/`model.materials` populated correctly first (confirms the
ZIP/XML side worked); if those are fine but geometry is missing, the file
may use a TLV tag combination not yet handled — please
[open an issue](https://github.com/iamahsanmehmood/openskp/issues) with
the file if you're able to share it (or a minimal reproduction).

**`buildScene()` is slow / produces more data than expected** — this is
expected for files that reuse a small number of definitions across many
placements; see [the two-entry-point explanation](#two-entry-points-parse-and-buildscene)
above. If you only need per-definition geometry (not resolved world-space
instances), use `parse()` instead.
