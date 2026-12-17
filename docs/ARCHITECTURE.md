# Architecture

## Design principles

1. **Reverse-engineered specifications, six independent implementations.**
   Python, TypeScript, .NET, Dart, C++, and Rust each
   parse the binary formats from scratch in their own idiomatic style — not
   bindings around a shared native core. [BINARY_FORMAT.md](BINARY_FORMAT.md)
   documents the **2021+ VFF/TLV container** (`model.dat`), while the **classic
   pre-2021 MFC `CArchive` container** (parsed by every port's `legacy.*` reader
   and emitted as a SketchUp 2017 file by every port's `create.*` writer) is
   documented in the `legacy.*` and `create.*` module docstrings.
2. **Zero SketchUp SDK.** Pure implementations, no proprietary dependencies,
   no license required.
3. **Two-tier API, split for memory, not just abstraction.** `parse()`
   (light, per-definition, no scene resolution) and `buildScene()`
   (opt-in, full placed scene graph, triangulated) are genuinely separate
   code paths — `buildScene()` re-parses independently rather than
   building on a prior `parse()` call, so a plain `parse()` never pays for
   the heavier work. See [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md#two-entry-points-parse-and-buildscene).
4. **Streaming over materializing.** The whole file's TLV tree is never
   held in memory at once — see [Memory architecture](#memory-architecture)
   below. Real production files can have 100,000+ component definitions
   (verified in Python, .NET, and Dart; TypeScript still hits V8's
   per-object heap ceiling on ~300 MB files — see
   [#where-typescripts-fix-falls-short](#where-typescripts-fix-falls-short)).
5. **Cross-validated, not just cross-implemented.** Every non-trivial
   feature (materials, styles, legacy MFC support, scene-baking,
   triangulation, memory behavior) is checked against real `.skp` files
   and against the other five languages' output for the same
   file, not just unit-tested against synthetic fixtures.

## Two container eras, one output shape

SketchUp changed `.skp`'s container format in 2021. OpenSKP transparently
handles both:

```mermaid
graph TD
    A[".skp file bytes"] --> B{"Header + byte\npattern detection"}
    B -->|"2021+, VFF/ZIP"| C["VFF container walker"]
    B -->|"3-2020, MFC CArchive"| D["Legacy walker"]
    C --> E["Shared raw-parse shape\n(defs, layers, materials, styles)"]
    D --> E
    E --> F["parse() -> SkpModel\n(light, no scene resolution)"]
    E --> G["buildScene() -> Scene\n(opt-in: full instance tree,\ntriangulated, world-space)"]
    G --> H["Exporters (GLB, OBJ, STL, PLY, DXF, IFC, JSON)\n(all six languages)"]
```

**VFF path** (`core.*` / `_core.py`): validate the `FF FE FF 0E` header,
locate the embedded ZIP, extract `model.dat` plus material/style XML,
stream-walk `model.dat`'s top-level TLV records.

**Legacy path** (`legacy.*`): pre-2021 files are not ZIP containers at
all — after the same UTF-16 header records, the body is one uncompressed
MFC `CArchive` object-graph stream with a single global 1-based store map.
The legacy walker resolves that store map (including a bootstrap step to
locate the absolute slot base, since the pre-model region's classes are
walked opaquely) and adapts its output to the *same* shape the VFF path
produces, so everything downstream — `parse()`, `buildScene()`, error
handling, observability — is identical regardless of which walker ran.
See [DEVELOPER_GUIDE.md's legacy section](DEVELOPER_GUIDE.md#legacy-format-support-sketchup-32020)
for what's specific to this format, and [LANGUAGE_PARITY.md § 4](LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)
for per-version reader support.

## Memory architecture

The change that made large real files (hundreds of MB, 100,000+
definitions) actually work, instead of crashing:

**Before:** parse the *entire* file into one TLV tree in memory (every
definition, every layer, every material — all of it, simultaneously),
*then* walk the tree to extract geometry. Peak memory scaled with the
whole file's total node count.

**After:** a cheap flat-header pre-scan (`_flat_headers`/`flatHeaders`/
`FlatHeaders`) finds each **top-level** record's (offset, size) — O(sibling
count), not O(total node count) — and `iter_top_level_lazy()` /
`iterTopLevelLazy()` / `IterTopLevelLazy()` yields one top-level record's
**fully-built** subtree at a time. That pre-scan also unwraps the
`F901 > 7017 > 7117` definition-list wrapper chain
([#264](https://github.com/iamahsanmehmood/openskp/issues/264)) in all six
languages, so each `7C15` component definition is built and dropped
individually. Peak **walk** memory is bounded by the single
largest record rather than the file's total size (for TypeScript's final
materialized `SkpModel` ceiling, see
[#where-typescripts-fix-falls-short](#where-typescripts-fix-falls-short) below).

```mermaid
graph LR
    A["model.dat"] --> B["Flat header scan\nO(sibling count)"]
    B --> C["Top-level record 1\n(built fully, processed,\nthen released)"]
    B --> D["Top-level record 2\n(built fully, processed,\nthen released)"]
    B --> E["... record N"]
```

The per-tag extraction logic (every field, every tag's decoding) was **not
touched**; only the orchestration loop that decides how much of the tree
exists in memory at once changed. It's also what makes progress reporting
free: the flat header scan already knows the total record count, so
"N of total" needs no extra pass over the file (see
[OBSERVABILITY.md](OBSERVABILITY.md#granularity-why-500)).

### .NET's additional constraint

The CLR's array and `MemoryStream` types have a hard ~2.1 GB size ceiling
regardless of GC configuration. Since a decompressed `model.dat` can
legitimately exceed that (SketchUp's binary format commonly compresses at
~10x), the lazy-iteration fix alone wasn't sufficient for .NET — it also
needed `ChunkedBuffer` (a multi-segment byte buffer abstraction) and every
TLV offset widened from `int` to `long`. This is the one place where a
language's memory fix required an actual architecture addition beyond the
shared streaming-iteration change; see `packages/dotnet/OpenSkp/ChunkedBuffer.cs`.

### Where TypeScript's fix falls short

The lazy top-level iteration bounds the **walk's** peak memory in
TypeScript like the other five languages. What it doesn't change
is the size of the **final** `SkpModel` result: for a file with millions
of vertices/edges/faces, that result is millions of small JS object
literals, and V8's per-object overhead makes that final result
significantly larger in memory than the equivalent Python tuples, .NET
structs, or Dart typed collections. See
[DEVELOPER_GUIDE.md's performance section](DEVELOPER_GUIDE.md#performance)
for verified numbers and current practical guidance; a more compact
internal representation is tracked as follow-up work.

## Writer architecture

All six languages can also write: create a new `.skp` file from nothing,
or load and extend one that already exists. In every language `create()` emits
a **SketchUp 2017 (`{17.0.1}`) classic MFC `CArchive`** container — the same
format the legacy reader above decodes, just inverted. Every language except
C++ also has a VFF (2021+) writer, described below.

Real SketchUp never patches a file in place; it fully re-serializes the
whole document on every save. `create()` follows the same discipline in
spirit. Each language's writer first **builds the empty document in code**
(every record SketchUp itself emits on a brand-new document — cameras,
styles, the default layer, and dozens of other structural records — is
written field by field through named builder methods, with OpenSKP's own
defaults; see
[`_blank_document.py`](../packages/python/src/openskp/_blank_document.py)
and [BINARY_FORMAT.md § 8](BINARY_FORMAT.md#8-classic-mfc-container--blank-v17-document)).
No file made by SketchUp or its SDK, and no byte blob, is bundled in any
package. The writer then **splices new entities into that document**:
new materials/layers/definitions/geometry are appended as fresh
class-ref/back-ref objects using the exact same slot-numbering protocol
[BINARY_FORMAT.md](BINARY_FORMAT.md) documents for reading, and a handful
of fixed pointers in the blank document's own tail region are renumbered
(`_shift_ref`/`shiftRef`/`ShiftRef`) to account for the newly-inserted
slots — including widening to the format's 6-byte "big-tag" escape form
if a shift crosses the 0x7FFE short-reference ceiling, and cascading that
growth through any later fixed position in the same buffer.

Python's `create_vff` module, TypeScript's `createVff()`, .NET's
`SkpCreate.NewVffFile()`, Dart's `createVff()` and Rust's `create_vff()` write
the modern VFF container. They build an empty SketchUp 2025 document in code
(`build_blank_vff()` / `buildBlankVff()`; a template file can be passed
instead), parse its `model.dat` record tree, append new records to the
model's own pools, allocate ids above the next-id counter, and repack the archive
(recomputing every ZIP CRC and the header integrity word). New records use
the same TLV tags the reader documents in
[BINARY_FORMAT.md § 7](BINARY_FORMAT.md#7-vff-writer-python-2021). The shared
methods mirror `create()`'s names, argument order, defaults and errors, so
one model-building function can target either writer. It covers faces,
materials and textures, tags, definitions, instances and groups, curves,
attributes, texts, dimensions, guides, section planes and scenes; Dart's has
faces, solid materials, tags, definitions, instances and groups so far.

`open_existing()` takes the complementary approach for a file that
already has real content: rather than trying to patch or append to an
arbitrary existing file's own byte layout (which has no stable region to
splice into, unlike the blank document), it fully parses the source with
this project's own reader, then **replays** everything it understood —
materials, layers, every component definition, all root-level geometry
and instances — back through the same writer API that `create()` uses,
producing a brand-new file with equivalent content that more geometry can
still be added to before saving. This is the "full-parse-and-replay, not
byte-patching" design each language's `edit.*` module follows.

Ported across all six languages: Python and C++ are
checked against SketchUp's C library, while TypeScript, .NET, and Dart are
verified byte-for-byte against Python in CI (and Rust against C++) — see
[LANGUAGE_PARITY.md § Writer validation](LANGUAGE_PARITY.md#writer-validation)
for how each port is checked and where feature sets differ, and
[Write capabilities](DEVELOPER_GUIDE.md#write-capabilities) in the
Developer Guide for the full API and the per-language naming convention.

`to_python_code()`/`toTypeScriptCode()`/etc. reuse `open_existing()`'s own
replay logic (the same UV/hole/instance-paint reconstruction), but emit
the resulting sequence of writer API calls as **source text** rather than
executing them directly — a third mode alongside `create()` and
`open_existing()`, for when the goal is an editable transcript rather
than an immediately-rebuilt file. See
[Generating code from a file](DEVELOPER_GUIDE.md#generating-code-from-a-file).

## Module layout

Each language groups the same responsibilities, named idiomatically per
platform:

| Responsibility | Python | TypeScript | .NET | Dart | C++ | Rust |
|---|---|---|---|---|---|---|
| Raw parse orchestration | `_core.py` | `index.ts` | `Core.cs` | `core.dart` | `core.cpp` | `internal/core.rs` |
| Low-level TLV parsing / lazy iteration | `_core.py` | `parser.ts` | `Tlv.cs` | `tlv.dart` | `tlv.cpp` | `internal/bytes.rs` |
| VFF container | `vff.py` | `vff.ts` | `Vff.cs` | `vff.dart` | `vff.cpp` | `internal/vff.rs` |
| Legacy MFC container | `legacy.py` | `legacy.ts` | `Legacy.cs` | `legacy.dart` | `legacy.cpp` | `legacy/` |
| Geometry extraction | `_core.py` | `geometry.ts` | `Geometry.cs` | `geometry.dart` | `geometry.cpp` | `internal/geometry.rs` |
| Public model | `model.py` | `model.ts` | `Model.cs` | `model.dart` | `model.cpp` | `model.rs` |
| Scene baking | `scene.py` | `model.ts` | `Scene.cs` | `scene.dart` | `scene.cpp` | `scene_build.rs`, `instanced_scene_build.rs` |
| Exporters (GLB, OBJ, STL, PLY, DXF, IFC, JSON; COLLADA and KMZ in `dae` / `kmz` files in every language) | `export/` | `index.ts`, `instanced-glb.ts`, `obj.ts`, `stl.ts`, `ply.ts`, `dxf.ts`, `ifc.ts` | `Glb.cs`, `InstancedGlb.cs`, `ObjExport.cs`, `StlExport.cs`, `PlyExport.cs`, `DxfExport.cs`, `IfcExport.cs`, `JsonExport.cs` | `glb.dart`, `instanced_glb.dart`, `obj_export.dart`, `stl_export.dart`, `ply_export.dart`, `dxf_export.dart`, `ifc_export.dart`, `json_export.dart` | `glb.cpp`, `instanced_glb.cpp`, `obj_export.cpp`, `stl_export.cpp`, `ply_export.cpp`, `dxf_export.cpp`, `ifc_export.cpp`, `json_export.cpp` | `glb.rs`, `instanced_glb.rs`, `obj_export.rs`, `stl_export.rs`, `ply_export.rs`, `dxf_export.rs`, `ifc_export.rs`, `json_export.rs` |
| Triangulation | `triangulator.py` | `triangulator.ts` | `Triangulator.cs` + `Earcut.cs` | `triangulator.dart` + `earcut.dart` | `triangulator.cpp` + `earcut.cpp` | `triangulator.rs` + `earcut.rs` |
| Transform math | `transforms.py` | `transforms.ts` | `Transforms.cs` | `transforms.dart` | `transforms.cpp` | `transforms.rs` |
| Errors / observability | `errors.py` / logging | `errors.ts` / `observability.ts` | `Errors.cs` / `Observability.cs` | `errors.dart` / `observability.dart` | `errors.cpp` / `observability.cpp` | `errors.rs` / `observability.rs` |
| Public entry point | `model.py` | `index.ts` | `Parser.cs` | `parser.dart` | `parser.cpp` | `parser.rs` |
| Writer (create new files) | `create.py` | `create.ts` | `Create.cs` | `create.dart` | `create.hpp` / `create.cpp` | `create/` |
| Writer (create VFF 2021+ files) | `create_vff.py` + `_vff_writer/` | `create-vff.ts` | `CreateVff.cs` + `VffWriter/` | `create_vff.dart` + `vff_writer/` | — | `create_vff/` |
| Writer (edit existing files) | `edit.py` | `edit.ts` | `Edit.cs` | `edit.dart` | `edit.hpp` / `edit.cpp` | `edit.rs` |
| Writer (generate rebuild code) | `codegen.py` | `codegen.ts` | `Codegen.cs` | `codegen.dart` | `codegen.hpp` / `codegen.cpp` | `codegen.rs` |

Note Python has no dedicated `observability.py` — it's instrumented
directly at each call site using the standard-library `logging` module,
which needs no shared helper module the way the other five
languages' callback-based approach does. See
[OBSERVABILITY.md](OBSERVABILITY.md#per-language-mechanism) for why.

### Triangulation: earcut across all ports (with Shapely retained in Python for overlapping holes)

Python originally used `shapely` (a full computational-geometry library,
Delaunay-style). TypeScript used [earcut](https://github.com/mapbox/earcut)
(Mapbox's compact ear-clipping algorithm with hole support) from the start.
When scene-baking was ported to .NET, Dart, C++, and Rust, `earcut` was ported
faithfully (`Earcut.cs`, `earcut.dart`, `earcut.cpp`, `earcut.rs`), and Python's own scene
builder (`_core.py`) likewise switched to `mapbox_earcut` (with a fan fast-path
for convex polygons and `shapely.ops.unary_union` retained to merge
overlapping or touching holes before ear-clipping; only the standalone
`triangulator.py` helper still calls `shapely.ops.triangulate`). Where
`shapely` and `earcut` are compared, the two algorithms can legitimately
produce different (but each individually valid) triangulations of the same
polygon — the *rendered result* is equivalent, not the internal triangle split.

## Cross-platform dependency map

| Component | Python | TypeScript | .NET | Dart | C++ | Rust |
|---|---|---|---|---|---|---|
| ZIP / DEFLATE | `zipfile` / `zlib` | `fflate` (`^0.8.0`) | `System.IO.Compression` | `archive` (`^4.0.9`) | private `miniz` 3.1.2 | in-tree `inflate.rs` / `deflate.rs` / `zip.rs` (`std` only) |
| XML parsing | `defusedxml` (`>=0.7.1`) | manual / DOM | `System.Xml` | `xml` (`^7.0.1`) | focused scanner | focused scanner |
| Triangulation | `mapbox_earcut` (`>=1.0`; `shapely >=1.8` for overlapping holes & `triangulator.py`) | `earcut` (`^3.1.0`) | ported earcut | ported earcut | ported earcut | ported earcut |
| Matrix math, hashing & annotations | `numpy` (`>=2.2.6`) + `hashlib` | native | native + `System.Security.Cryptography` | native + `crypto` (`^3.0.3`), `meta` (`^1.9.0`) | native | native (`std` only) |
| GLB/OBJ/STL/PLY/DXF/IFC/JSON export | native + `trimesh` (`>=3.0`) | all native | all native | all native | native + private `TinyGLTF` 2.9.7 | all native |
| Scene & GLB colorized texture baking | optional `pillow` (`>=12.3.0`, `openskp[textures]`) | built-in PNG (`fflate`); optional `imageCodec` for JPEG | built-in PNG (BCL); optional `ISkpImageCodec` for JPEG | built-in PNG (`archive`); optional `SkpImageCodec` for JPEG | private `stb_image` / `miniz` / `encode_jpeg_444` | built-in PNG (`inflate`/`deflate`); optional `ImageCodec` for JPEG |
| Fragments (`.frag`) serialization | optional `flatbuffers` (`>=24.0`, `openskp[fragments]`) | `flatbuffers` (`^25.9.23`) | `Google.FlatBuffers` (`25.2.10`, in `OpenSkp.Fragments`) | `flat_buffers` (`^25.9.23`, in `openskp_fragments`) | private `FlatBuffers` 25.12.19 headers | in-tree `flatbuffers.rs` (`std` only) |

## Testing philosophy

Every language's test suite includes at least one real, binary `.skp`
fixture (not just synthetic byte sequences) checked in under
`tests/fixtures/` (or the language's equivalent), with assertions on exact
face/edge/vertex counts, specific vertex coordinates, material names, and
bounding boxes — cross-validated against the other languages' output for
the *same file*. In CI, `.github/workflows/ci-writer-parity.yml` diffs writer
output byte-for-byte across languages, `.github/workflows/ci-cpp.yml` runs the
C++ test suite under AddressSanitizer and UndefinedBehaviorSanitizer, and
`.github/workflows/ci-fuzz.yml` mutates the checked-in fixtures (bit flips,
truncations, insertions, deep nesting) across all six readers under per-file
time and memory limits. Beyond the checked-in small fixtures, larger real
production files (tens to hundreds of MB, sourced from actual SketchUp/BIM
workflows) are used for memory and performance verification but are not
committed to the repository.
