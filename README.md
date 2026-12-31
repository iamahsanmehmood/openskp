<div align="center">

**English** · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [Español](README.es.md) · [Türkçe](README.tr.md)

<img src="assets/logo.png" width="150" alt="OpenSKP logo"/>

# OpenSKP

**Read, write and convert SketchUp `.skp` files. No SketchUp, no SDK, no license key.**

Python · TypeScript · .NET · Dart · C++ · Rust

[![PyPI](https://img.shields.io/pypi/v/openskp.svg?logo=pypi&logoColor=white&label=pypi)](https://pypi.org/project/openskp/)
[![npm](https://img.shields.io/npm/v/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?logo=nuget&logoColor=white)](https://www.nuget.org/packages/OpenSkp)
[![Pub](https://img.shields.io/pub/v/openskp.svg?logo=dart&logoColor=white&label=pub.dev)](https://pub.dev/packages/openskp)
[![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&logo=cplusplus&logoColor=white&label=cpp)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-)
[![crates.io](https://img.shields.io/crates/v/openskp.svg?logo=rust&logoColor=white&label=crates.io)](https://crates.io/crates/openskp)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
<br>
[![Total downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fdownloads-total.json)](https://github.com/iamahsanmehmood/openskp/blob/badges/downloads.json)
[![PyPI downloads](https://static.pepy.tech/badge/openskp/month)](https://pepy.tech/projects/openskp)
[![npm downloads](https://img.shields.io/npm/dm/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![NuGet downloads](https://img.shields.io/nuget/dt/OpenSkp.svg?logo=nuget&logoColor=white&label=nuget%20downloads)](https://www.nuget.org/packages/OpenSkp)
[![pub.dev downloads](https://img.shields.io/pub/dm/openskp.svg?logo=dart&logoColor=white&label=pub.dev%20downloads)](https://pub.dev/packages/openskp)
[![Views](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fviews-openskp.json)](https://github.com/iamahsanmehmood/openskp/blob/badges/views-history.json)
[![crates.io downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fdownloads-crates.json)](https://crates.io/crates/openskp)
[![Contributors](https://img.shields.io/github/contributors/iamahsanmehmood/openskp.svg)](https://github.com/iamahsanmehmood/openskp/graphs/contributors)
[![GitHub Stars](https://img.shields.io/github/stars/iamahsanmehmood/openskp?style=social)](https://github.com/iamahsanmehmood/openskp)

### [Try it in your browser](https://iamahsanmehmood.github.io/openskp/) · [Documentation](https://iamahsanmehmood.github.io/openskp/docs/) · [openskp.com](https://openskp.com) · [Discussions](https://github.com/iamahsanmehmood/openskp/discussions)

<img src="assets/demo.gif" width="760" alt="One villa: OpenSKP reads the .skp file, converts it to GLB, IFC, DXF and more, and writes it again from code"/>

<sub>One villa, read, converted and written again from code by OpenSKP, without SketchUp. The 3D pictures are rendered in Blender. A smaller model to try: [modern_house.skp](examples/web-viewer/samples/modern_house.skp), written with [a Python script](examples/web-viewer/samples/make_modern_house.py).</sub>

</div>

**Watch OpenSKP in 90 seconds:**

https://github.com/user-attachments/assets/0f240ab2-31e0-4981-aa88-7525aa6175a6

<sub>Music: "Cipher" by Kevin MacLeod (incompetech.com), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</sub>

**From 25 scanned drawings to a whole house:**

<div align="center">
<a href="https://openskp.com/blog/robie-house-from-25-drawings.html"><img src="docs/assets/ai-modeling/robie-drawings-to-model.gif" width="760" alt="An AI agent sorts 25 scanned drawings, reads them, builds the Robie House version by version, and lays the model over the plan"/></a>
</div>

An AI agent read the 1963 drawings of Frank Lloyd Wright's Robie House with [SAIE](https://github.com/iamahsanmehmood/saie), our tool for AI agents, and OpenSKP wrote the `.skp` file. SketchUp was closed the whole time: the agent also drew its own pictures of the model and checked it. 95 % of the edges on the main floor plan lie within 50 mm of a drawn line. **[Watch the film](https://openskp.com/blog/robie-house-from-25-drawings.html)** · **[Turn the house around in 3D](https://openskp.com/viewer/?model=robie)** · **[How it was measured](https://github.com/iamahsanmehmood/saie/blob/main/examples/robie-house/README.md)**

<sub>Drawings: Historic American Buildings Survey, Library of Congress.</sub>

**Start in one line:**

```bash
pip install openskp
```

```python
from openskp import SkpFile
from openskp.export import glb

skp = SkpFile.open("house.skp")
model = skp.parse()                  # layers, components, faces, materials, scenes ...
glb.export(skp, "house.glb")         # ... or OBJ, STL, PLY, DXF, IFC4 and JSON
```

The same in [TypeScript](#-typescript--javascript), [.NET](#-net--c), [Dart](#-dart--flutter), [C++](#%EF%B8%8F-c17--cmake) and [Rust](#-rust).

<div align="center">

**⭐ If OpenSKP is useful to you, please [give it a star](https://github.com/iamahsanmehmood/openskp). It helps others find it.**

**Want to help?** Start with a [good first issue](https://github.com/iamahsanmehmood/openskp/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22), or ask in [Discussions](https://github.com/iamahsanmehmood/openskp/discussions).

**Need it built for you?** The maintainer takes [paid custom work](#-custom-work-and-paid-support).

[Quick Start](#-quick-start) · [Features](#-features) · [Add-ons](#-add-ons-for-blender-freecad-and-unreal) · [Custom work](#-custom-work-and-paid-support) · [Built by AI](#-built-by-ai-too) · [SAIE for AI agents](https://openskp.com/saie/) · [Featured](#-featured) · [Used in Production](#-used-in-production) · [Built with OpenSKP](#-built-with-openskp) · [Documentation](#-documentation) · [Contributing](#-contributing)

</div>

---

## 🌟 What is OpenSKP?

OpenSKP is an open-source toolkit for SketchUp (`.skp`) files, built entirely through reverse engineering. Each language has its own native implementation, not a binding around a shared core.

- **Read** SketchUp 2021+ files and the classic ones from SketchUp 3 to 2020 ([known exceptions](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)): geometry, materials and textures, components, tags, scenes, dimensions and attributes.
- **Write** real, editable models from scratch, or extend an existing file with `open_existing()`: `create()` and `open_existing()` save files in the SketchUp 2017 classic format in every language, and Python, TypeScript, .NET and Rust also write SketchUp 2021+ files (`create_vff()`, `createVff()`, `SkpCreate.NewVffFile()`); Dart's `createVff()` has the core of it. No writer needs a file made by SketchUp: the empty document is built in code. See [Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) and [how each writer is checked](docs/LANGUAGE_PARITY.md#writer-validation).
- **Convert** to GLB, OBJ, STL, PLY, DXF, IFC4, COLLADA (`.dae`), Google Earth KMZ and JSON without a CAD or BIM SDK, and to OpenUSD (`.usda`) in Python; also to and from Fragments (`.frag`). See [Export capabilities](docs/DEVELOPER_GUIDE.md#export-capabilities).
- **Clean up and check** files: remove unused components, materials and tags with `purge` (Python, TypeScript and Rust), fix damaged 2021+ files with `repair` (Python and TypeScript); report a model's health, compare two files, and take off quantities (Python). See [Purge](docs/PURGE.md), [Repair](docs/REPAIR.md), [Health](docs/HEALTH.md), [Diff](docs/DIFF.md) and [Quantities](docs/QUANTITIES.md).
- **Generate code** that rebuilds a model, for example as a start for an AI coding agent or to compare two models as text. See [Generating code from a file](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file).

All six are published packages. Not every feature is in every language: see the [feature table](#-feature-support-by-language).

> [!IMPORTANT]
> This project was built by reverse engineering a proprietary binary format. It is not affiliated with or endorsed by Trimble Inc. or SketchUp.

### Who is it for?

- **Developers of 3D, CAD and BIM software** who want their app to open or save `.skp` files on Windows, macOS, Linux or in the browser, without SketchUp's SDK. See [who already does](#-used-in-production).
- **Web developers** who want a SketchUp model on a page: convert it to GLB on a server, or read it in the browser as the [web viewer](https://iamahsanmehmood.github.io/openskp/) does.
- **BIM and construction teams** who need SketchUp models as IFC4, DXF or Fragments in a pipeline, on a server or in CI.
- **Blender, FreeCAD and Unreal users** who just want to open a `.skp`: install an [add-on](#-add-ons-for-blender-freecad-and-unreal), no code needed.
- **People who work with model data**: build [machine-learning datasets](docs/DATASET.md) from folders of models, or [check and clean](docs/PROVENANCE.md) what a file says about where it has been before sharing it.
- **AI coding agents**, which can build real SketchUp models [with nothing but the writer API](#-built-by-ai-too).

### New in 1.11.0

- **Loose edges in the right place**: in instanced scenes, the loose edges of a part drawn more than 100 m from its own origin land on its faces again, in all six languages.
- **Scenes in classic files**: every language can now write them (`add_scene` / `addScene` / `AddScene`: a camera and the tags it hides).
- **Dart writes SketchUp 2021+ files** (`createVff()`): faces, solid materials, tags, components and groups so far.
- **GLB for path tracers** (Python): `openskp convert model.skp out.glb --single-surface` writes each face once, double-sided, for renderers such as Blender Cycles.
- **Rust is on crates.io**: `cargo add openskp`. `layer_by_id()` is new there: it turns the layer id of a face or edge into its layer.

Everything, with the upgrade notes: [CHANGELOG.md](CHANGELOG.md#1110--2026-12-16--all-5-languages) · [release notes](https://openskp.com/release-notes.html#v1-11-0).

---

## ✨ Features

| Feature | Status | Description |
|:--------|:------:|:------------|
| **Parse SKP 2021+ (VFF)** | ✅ | Full support for the modern VFF binary container |
| **Parse classic SKP 3–2020 (MFC)** | ✅ | Classic MFC `CArchive` container — same output shape as VFF. SketchUp 3–2020 are supported, with a known gap on one SketchUp 5 file in the wild — see [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support) |
| **3D Geometry Extraction** | ✅ | Vertices, edges, faces, normals, and UV coordinates |
| **Component Hierarchy** | ✅ | Nested component definitions and instance transforms |
| **Scene Baking / Triangulation** | ✅ | Opt-in scene baking: full placed scene graph resolved to world-space, triangulated, GLB-ready — in all six languages |
| **Layers / Tags** | ✅ | Layer definitions with colors and visibility (`hidden` state) — fully exposed across all six languages |
| **Materials & Textures** | ✅ | Material properties, colors, transparency, colorized materials, and embedded texture images |
| **Styles** | ✅ | `styles[].front_color`/`back_color` (2021+), the model's face colours `face_front_color`/`face_back_color` ([#533](https://github.com/iamahsanmehmood/openskp/issues/533)), and `color_by_tag` ([#697](https://github.com/iamahsanmehmood/openskp/issues/697)) across SketchUp 4–2025; scenes show unpainted faces in those colours |
| **Dynamic Components** | ✅ | Attribute dictionaries on instances, faces, definitions and the model (Dynamic Components formulas and options), with every value type, in 2021+ and pre-2021 files — see [the table](docs/LANGUAGE_PARITY.md#2-feature-matrix) |
| **Observability** | ✅ | Opt-in progress reporting + structured, location-carrying parse errors — see [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) |
| **Convert to GLB / OBJ / STL / PLY / DXF 3D / COLLADA / KMZ / IFC4 / JSON** | ✅ | Native, from-scratch conversion to glTF (GLB), Wavefront OBJ, STL, PLY, DXF 3D (AutoCAD Polyface Mesh), COLLADA (`.dae`), Google Earth KMZ, IFC4 (BIM), and JSON metadata — available in all six languages; OpenUSD (`.usda`) in Python, no third-party CAD/BIM SDK involved — see [Export capabilities](docs/DEVELOPER_GUIDE.md#export-capabilities) |
| **Convert to Fragments (.frag)** | ✅ | Direct SketchUp → [ThatOpen Fragments](https://github.com/ThatOpen/engine_fragment) export for BIM web viewers, no IFC intermediate. Published in Python (`openskp[fragments]`), TypeScript, .NET (`OpenSkp.Fragments`), C++, and Rust; on `main` (not published to pub.dev) in Dart (`openskp_fragments`). See [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) and [Fragments export](docs/DEVELOPER_GUIDE.md#fragments-export) |
| **Read a Fragments (.frag) file back** | ✅ | Parses `.frag` `SHELL` geometry into an `InstancedScene` (`CIRCLE_EXTRUSION` samples are skipped with a warning). Python is verified on a real ThatOpen `IfcImporter` file as well as OpenSKP output; TypeScript, .NET, Dart (on `main`, not published), C++, and Rust are verified on OpenSKP round-trips. See [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) and [Reading a .frag file back](docs/DEVELOPER_GUIDE.md#reading-a-frag-file-back) |
| **Write native `.skp` files** | ✅ | Build new `.skp` files from scratch — geometry (including genuine circular/arc curves, freeform polylines, faces with holes cut out, and non-planar auto-triangulation), solid/textured materials, layers, nested component definitions and groups, instance rotation/visibility, and custom attribute dictionaries. No SDK at runtime — Python and C++ are checked against SketchUp's C library, and CI checks that all six languages write the same bytes (random ids and timestamps aside). See [Writer validation](docs/LANGUAGE_PARITY.md#writer-validation) and [Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) |
| **Edit existing `.skp` files** | ✅ | Load an existing legacy-format file and extend it — reuses its materials, layers, and component definitions, adds new geometry or instances, and saves a new file. All six languages. See [Editing an existing file](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) |
| **Generate rebuild code from a file** | ✅ | Turn a parsed `.skp` file into a human-readable, re-runnable source-code transcript that calls the same language's own writer API to rebuild it — materials, textures, layers, nested definitions, holes, instance-level paint and names. All six languages. See [Generating code from a file](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file) |
| **AI coding-agent ready** | ✅ | A generic, well-documented writer API (no object-specific helpers needed) that AI coding agents can compose freely — proven on five generated models across two AI coding agents, each built from a natural-language or reference-photo prompt with no primitives library involved. See [AI-Generated Models](docs/AI_MODELING.md) |
| **Streaming / low-memory parsing** | ✅ | All six languages walk a 2021+ file one component definition at a time, so the walk needs memory for the largest definition, not for the whole file (TypeScript's finished `SkpModel` can still reach V8's heap limit on files of ~300 MB) — see [Memory architecture](docs/ARCHITECTURE.md#memory-architecture) and [Performance](docs/DEVELOPER_GUIDE.md#performance) |
| **No SketchUp SDK** | ✅ | No SketchUp install or license required. TypeScript, .NET, Dart, and Rust use no native dependencies; C++ builds `miniz`, `TinyGLTF`, and `FlatBuffers` headers privately via CMake; Python requires `numpy`, `shapely`, `mapbox_earcut` (prebuilt native wheels), `trimesh`, and `defusedxml` |
| **Cross-Platform** | ✅ | Works on Linux, macOS, and Windows |

---

## 📺 Featured

OpenSKP and its Blender and FreeCAD add-ons have been covered by [Blender 3D Architect](https://www.youtube.com/@blender3darchitect), a YouTube channel about Blender for architecture:

<table>
<tr>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=q-Gjsa4tuPU"><img src="https://img.youtube.com/vi/q-Gjsa4tuPU/mqdefault.jpg" alt="Blender and FreeCAD Can Now Read and Write SketchUp Files (video)" width="100%"></a><br>
<b>Blender and FreeCAD Can Now Read and Write SketchUp Files</b><br>
<sub>Blender 3D Architect · October 2026</sub>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=M43s__dC3FM"><img src="https://img.youtube.com/vi/M43s__dC3FM/mqdefault.jpg" alt="Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever (video)" width="100%"></a><br>
<b>Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever</b><br>
<sub>Blender 3D Architect · November 2026</sub>
</td>
</tr>
</table>

Also mentioned in:

- **Blender 3D Architect:** [BIMCraft Just Broke Revit's File Lock-In](https://www.youtube.com/watch?v=0uX-DMzZo10), which compares BIMCraft to "the same kind of breakthrough that OpenSKP brought to the SketchUp world"
- **Hacker News:** the front-page thread on [KetchUp, an open-source SketchUp alternative](https://news.ycombinator.com/item?id=50418176), where a commenter notes it reads SketchUp files with OpenSKP
- **Digital Production:** [IngeTrazo: A Home for the Render Farm](https://digitalproduction.com/2026/10/08/ingetrazo-open-source-architectural-modelling/), covering IngeTrazo's `.skp` import through OpenSKP

---

## 🏭 Used in Production

OpenSKP isn't just a library — it's the SketchUp-parsing engine behind real, actively-used production applications:

| Project | Description | How it uses OpenSKP |
|:--------|:-------------|:---------------------|
| <img width="82" height="69" alt="image" src="https://frame-smart.com/assets/img/logo.png" /> [FrameSmart](https://frame-smart.com/) | A 3D collaboration platform for viewing, sharing, and collaborating on 3D models together with their metadata (IFC, SketchUp, and more) — hosted on Linux. | Powers FrameSmart's entire SketchUp import pipeline, end to end. |
|<img width="82" height="69" alt="image" src="https://ingetrazo.com/images/logo.png" /> [IngeTrazo](https://ingetrazo.com/) | A free, Linux-first 3D modeler for civil engineering and architecture — a SketchUp alternative with a BIM → IFC bridge. | Replaced IngeTrazo's Wine + proprietary SketchUp DLL dependency as its native `.skp` import backend. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/rayscaper-dark.svg" /><img width="120" alt="Rayscaper" src="assets/users/rayscaper-light.svg" /></picture> [Rayscaper](https://rayscaper.com/) | A photorealistic render plugin for SketchUp that updates live as you model. | Reads `.skp` models through OpenSKP. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/modlumi-dark.svg" /><img width="120" alt="Modlumi" src="assets/users/modlumi-light.svg" /></picture> [Modlumi](https://modlumi.com/) | A practical 3D modeling app for independent designers and craftspeople, on Windows and in the browser. | Opens and imports existing `.skp` models through OpenSKP. |
| [Sawhorse](https://sawhorse3d.com/) | A free, local-first, SketchUp-style push/pull modeler for woodworkers and makers, in the browser and on the desktop. | Opens `.skp` files through the `openskp` npm package. |
| <img width="56" height="56" alt="DrawPull" src="assets/users/drawpull.svg" /> [DrawPull](https://drawpull3d.com/) | A fast, cross-platform 3D push/pull modeler for architecture and design on desktop and tablets. | Imports and exports `.skp` models natively through OpenSKP's C++ library. |

Using OpenSKP in your own project? [Open an issue](https://github.com/iamahsanmehmood/openskp/issues) or a PR to add it here.

---

## 🌍 Built with OpenSKP

Beyond the production apps above, other developers have built OpenSKP into their own software. These are the public projects we could find on GitHub in December 2026; each one names OpenSKP in its code, notices or docs.

### Apps that open or save `.skp` through OpenSKP

| Project | What it is | How it uses OpenSKP |
|:--------|:-----------|:--------------------|
| [Rodeo](https://rodeo.build) | Free, open-source drawing and 3D modelling in the browser | Opens `.skp` files and saves the 3D model as `.skp` with the npm package (reader and writer) |
| [Hestia BIM](https://www.hestiabim.com) | Browser-based BIM for residential architecture | Imports SketchUp furniture with the npm package |
| [Serpentine3D](https://github.com/chisomobanzi/Serpentine3D) | Open-source NURBS surface modeller on OpenCASCADE | Imports `.skp` on Linux, Windows and Mac with the Python package |
| [ToonStudio](https://www.toonstudio.cloud/) | Webtoon and web-novel creation platform | Imports SketchUp models as 3D backgrounds with the npm package |
| [DeepDraw](https://github.com/lihang185/deepdraw) | Lightweight SketchUp alternative from China ([archieast.com](http://www.archieast.com)) | Its `.skp` import is the OpenSKP C++ library, built in through pybind11 |
| [PushForm](https://github.com/PushForm/pushform-app) | 2D/3D push/pull modeller for carpenters, architects and landscapers | Depends on the npm package for `.skp` files |
| [ModraUp](https://www.modraup.com/) | Free SketchUp-style 3D modeller with plugin support | Opens and saves `.skp` files through OpenSKP |
| [BenchUp](https://benchup.io/) | Free 3D woodworking and furniture design in Rust, for desktop and web | Imports `.skp` with a bundled copy of the C++ library |
| [Ketchup](https://github.com/pietrobb/Ketchup) | Open-source 2D/3D parametric modeller in Rust on Open CASCADE | Reads `.skp` with a bundled copy of the Rust package |
| [SketchyUp](https://github.com/zygote55/sketchyup) | Native Linux 3D modeller (C++20, Qt 6) | Bundles a pinned copy of OpenSKP for `.skp` import |
| [Workbench3D](https://github.com/drakeg/workbench3d) | 3D modeller | Depends on the npm package |
| [ARCA](https://github.com/enygma-id/arca) | BIM-to-GIS converter (GeoJSON, GLB, CityJSON, CityGML) | Converts SketchUp models through an OpenSKP adapter |
| [acoustic-spaces](https://github.com/naelolaiz/acoustic-spaces) | Room-acoustics simulation research | Reads the SketchUp room models of an acoustics dataset |
| [sketchup-to-pdf-converter](https://helggaa.github.io/sketchup-to-pdf-converter/) | Browser `.skp` viewer and PDF exporter | Built with React, Three.js and OpenSKP |
| [SKP Older](https://skpolder.com/) | Browser tool that converts newer `.skp` files to the SketchUp 2017 format, without uploading them | Reads with the npm package and writes the 2017 file with its classic writer |

### Readers ported from OpenSKP or checked against it

| Project | What it is | Link to OpenSKP |
|:--------|:-----------|:----------------|
| [ConstructCraft](https://constructcraft.net) | Open-source BIM authoring in Rust | Its `.skp` reader and writer are a Rust port of OpenSKP |
| [Curiosity XRay.3D](https://github.com/curiosity-ai/x-ray-others) | 3D file reading for Curiosity's search platform | Its C# SketchUp reader follows OpenSKP's record layout, credited in its third-party notices |
| [TeamCraft](https://warr-ev.github.io/TeamCraft/) | Open-source PDM/PLM in Rust | Vendors a Rust port of OpenSKP for SketchUp previews |
| [Hoard](https://azazel-labs.github.io/Hoard/) | Game asset manager | Reads `.skp` with a Rust port of OpenSKP |
| [Xtrude CAD](https://xtrudecad.org) | Push/pull modelling of precise 3D-printable parts, in Rust | Its `.skp` reader is derived from OpenSKP's read path |
| [ModelCraft](https://getcadcraft.com/apps/modelcraft) | Push/pull 3D modelling (CadCraft suite) | Its own reader, checked against OpenSKP's npm package |
| [CivilKit CAD](https://civilkit.io/cad/) | B-rep CAD kernel in Rust and WebAssembly | Its `.skp` reader is checked against OpenSKP's output |
| [skp2ifc](https://github.com/MTPython406/skp2ifc) | SketchUp to IFC4 converter in Python | Its reader is derived from OpenSKP |
| [Struda](https://struda.app) | Free browser viewer and converter for SketchUp and other 3D files | Its `.skp` reader and writer started as a Rust port of OpenSKP 1.8.0 and have been extended since |

### Add-ons by other developers

| Add-on | For | What it does |
|:-------|:----|:-------------|
| [SketchUp Imparator](https://github.com/gurkanerol/sketchup-imparator) | Blender | Native `.skp` importer with OpenSKP bundled inside |
| [freecad_sketchup_plugin](https://github.com/djbarrow/freecad_sketchup_plugin) | FreeCAD | Opens `.skp` models with groups, components, colours and tags |
| [ingetrazo-skp-dc-import](https://github.com/moominot/ingetrazo-skp-dc-import) | IngeTrazo | Imports SketchUp dynamic components |

### Listed in

[awesome-reverse-engineered](https://github.com/alexgaoth/awesome-reverse-engineered) · [3d-resources](https://github.com/devanshutak25/3d-resources) · [Awesome-AECO](https://github.com/osama-ata/Awesome-AECO) · [awesome-digital-built-environment](https://github.com/Z-Arghavan/awesome-digital-built-environment) · the [OSArch](https://osarch.org) software list

Built something with OpenSKP that isn't here? [Open an issue](https://github.com/iamahsanmehmood/openskp/issues) or a PR to add it.

---

## 🧩 Add-ons for Blender, FreeCAD and Unreal

Use `.skp` files inside the tools you already work with. All three add-ons are built on this project: no Trimble SDK, no SketchUp install.

| Add-on | Latest | Works with | What it does | Get it |
|:-------|:------:|:-----------|:-------------|:-------|
| **[Blender](https://github.com/iamahsanmehmood/blender-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/blender-openskp?label=)](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) | Blender 4.2.4 and later | Import and export. Components as collection instances or linked duplicates (a component placed 1,000 times costs one mesh), materials and textures, tags as collections, scenes as cameras, optional texts and dimensions. Exports meshes, collection instances and materials. | In Blender: **Edit → Preferences → Get Extensions**, search **OpenSKP** ([Blender Extensions](https://extensions.blender.org/add-ons/openskp-import-export/)), or the [zip](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) |
| **[FreeCAD](https://github.com/iamahsanmehmood/freecad-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/freecad-openskp?label=)](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest) | FreeCAD 1.1 and later | Import and export as real B-rep geometry, not a triangle mesh. SketchUp's component hierarchy as parts and links, colours and textures, tags, texts and dimensions; options for solids, true circles and cylinders, and assemblies. | The [zip](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest): copy the folder inside it into FreeCAD's `Mod` folder, and [install openskp from PyPI](https://github.com/iamahsanmehmood/freecad-openskp#installation) |
| **[Unreal Engine](https://github.com/iamahsanmehmood/unreal-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/unreal-openskp?include_prereleases&label=)](https://github.com/iamahsanmehmood/unreal-openskp/releases) | Unreal Engine 5.8 on Windows 11 (a first preview; not yet confirmed on Linux) | Import only, by [Noor Ali](https://github.com/nooraliqureshi) and Ahsan Mehmood. One Static Mesh per component, materials with textures and transparency, the model's hierarchy as actors, tags as Layers. | The [zip](https://github.com/iamahsanmehmood/unreal-openskp/releases): copy its `OpenSKP` folder into your project's `Plugins` folder |

Each add-on has its own guide, changelog and issue tracker in its repository; please report anything specific to Blender, FreeCAD or Unreal there. Each add-on moves to a new OpenSKP version with its own next release.

---

## 💼 Custom work and paid support

OpenSKP is free and MIT-licensed, and that does not change. Bug reports and questions stay free too: use [Issues](https://github.com/iamahsanmehmood/openskp/issues) and [Discussions](https://github.com/iamahsanmehmood/openskp/discussions) as before.

If you need something built on top of it, I take paid work. I'm Ahsan, the maintainer.

| You need | What I do |
|:---------|:----------|
| **SketchUp files in your product** | Import and export in your web app, desktop app or server, using the OpenSKP package for your language |
| **A converter or a batch pipeline** | SKP to GLB, IFC, DXF, Fragments or your own format, run on your files and checked against them |
| **A feature or a fix on your schedule** | Built for your deadline and, if you agree, released here for everyone |
| **A plugin or add-on** | SketchUp extensions in Ruby, and add-ons for Blender and FreeCAD |
| **AI that works with 3D and CAD files** | MCP servers and agents that let Claude or ChatGPT read and change models |

**Get in touch:** [Upwork](https://www.upwork.com/freelancers/~013b870f45cd7e4345) or [Fiverr](https://www.fiverr.com/me_ahsanmehmood). Tell me what files you have and what you want out of them, and I'll reply with a fixed price.

---

## 🖥️ Platform Support

| Platform | Version | Status | Install |
|:---------|:--------|:------:|:--------|
| 🐍 **Python** | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) | ✅ Available | `pip install openskp` |
| 📘 **TypeScript / JS** | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) | ✅ Available | `npm install openskp` |
| 🚀 **.NET / C#** | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) | ✅ Available | `dotnet add package OpenSkp` |
| 🎯 **Dart / Flutter** | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) | ✅ Available | `dart pub add openskp` |
| ⚙️ **C++17** | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | ✅ Source package | `find_package(OpenSkp CONFIG REQUIRED)` |
| 🦀 **Rust** | [![crates.io](https://img.shields.io/crates/v/openskp.svg?label=)](https://crates.io/crates/openskp) | ✅ Available | `cargo add openskp` |

All six languages are on **1.11.0** as of the 2026-12-16 release. The
version number is the same, the capability nearly so: Python, TypeScript, .NET
and Rust also write SketchUp 2021+ files, and Dart has the core of that writer; Python and TypeScript have a command
line (`openskp info` / `convert`) and `purge` / `repair`; Python alone has the
health report, `diff`, `quantities`, `evaluate`, face graphs and point clouds,
OpenUSD export, the dataset builder, the provenance report and `openskp scrub`. A few smaller differences are listed below. All six parse both the modern VFF (2021+)
and classic MFC (SketchUp 3–2020) `.skp` containers, and support the same
opt-in scene-baking (`buildScene()`) and observability APIs. Full detail
on what differs between languages, and which real SketchUp file versions
actually parse today, is in the section right below.

---

## 🔀 Feature Support by Language

The main features across the six languages — ✅ in 1.11.0,
🔶 partial (see the cell), ❌ not yet ported. Full detail in
**[docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md)** — this is the condensed
version.

| Feature | Python | TypeScript | .NET | Dart | C++ | Rust |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| Read SketchUp 2021+ files (VFF) and classic files from SketchUp 3 to 2020 ([§4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Geometry, tags, materials and textures, components and groups | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Styles, model face colours (`face_front_color`/`face_back_color`, used in scenes), and `color_by_tag` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Attribute dictionaries on instances, faces, definitions and the model (Dynamic Components), every value type | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Attribute dictionaries in the JSON export (Python also in a GLB sidecar) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scenes, texts, dimensions, construction lines and points | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Section planes of 2021+ files | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| Which section plane cuts, for the model and for each scene (2021+ files) | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Scene baking, instancing-preserving scenes, recoloured textures tinted | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Loose-edge curves (structural framing) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer (`create()`): materials, tags, definitions, groups, faces, curves, images | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: texts, dimensions, section planes, construction geometry | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer for 2021+ files (`create_vff()` / `createVff()` / `NewVffFile()`), scenes included | ✅ | ✅ | ✅ | 🔶 faces, solid materials, tags, components, groups | ❌ | ✅ |
| Writer: scenes in classic files (`add_scene`: camera + hidden tags) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Editor (`open_existing()`), code generator | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Export: GLB / OBJ / STL / PLY / DXF / IFC4 / JSON | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| IFC: units, tag visibility, property sets, classification; curves and arcs as annotations | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Export: COLLADA (`.dae`) and Google Earth KMZ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Export: OpenUSD (`.usda`) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Fragments (`.frag`) export and import** ([details](docs/LANGUAGE_PARITY.md#fragments-frag-support)) | ✅ | ✅ | ✅ | 🔶 on `main`, not on pub.dev | ✅ | ✅ |
| Command line (`openskp info` / `openskp convert`) | ✅ | ✅ `npx openskp` | ❌ | ❌ | ❌ | ❌ |
| Health report (`openskp info --health`), `openskp diff`, and `openskp quantities` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Dataset builder, provenance report, and `openskp scrub` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Face graphs, labelled point clouds, and `openskp evaluate` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Purge unused definitions, materials, tags, tag folders, styles, and thumbnails (`purge` / `openskp purge`) | ✅ | ✅ | ❌ | ❌ | ❌ | ✅ *(after 1.11.0)* |
| Repair damaged 2021+ `.skp` files (`repair` / `openskp repair`) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Component scale-grip mask (`Definition.no_scale_mask`) | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

### Real SketchUp file version support

Classic MFC files from **SketchUp 3 through 2020** and modern VFF files from **SketchUp 2021+** are read across all six languages, real SketchUp 3 files included since 1.8.0. One report is still open: a SketchUp 5 file that failed in TypeScript has not been tested again since the fix for such files. For writing, `create()` and `open_existing()` emit a **SketchUp 2017** (`{17.0.1}`) classic MFC file in every language that SketchUp 2017 and newer open natively; Python's `create_vff()`, TypeScript's `createVff()`, .NET's `SkpCreate.NewVffFile()` and Rust's `create_vff()` also write SketchUp 2021+ VFF files (SketchUp 2025 format), and so does Dart's `createVff()` for faces, solid materials, tags, components and groups. Every writer builds its empty document in code; no package holds a file made by SketchUp.

Full per-version, per-language status table and evidence (synthetic fixtures, SDK-written files, and the real-world multi-version sweep): **[docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)**.

---

## 🚀 Quick Start

Pick your language — every sample below runs against the current public
API (verified while writing this README). For the full picture (the
opt-in `buildScene()` step for triangulated meshes, memory/performance
guidance, progress + error observability, legacy-format support, and the
full writer/editor API), see the
**[Developer Guide](docs/DEVELOPER_GUIDE.md)**.

### 🐍 Python

```bash
pip install openskp
```

```python
from openskp import SkpFile

model = SkpFile.open("my_model.skp").parse()

print(f"SketchUp version: {model.version}")
print(f"Layers: {[l.name for l in model.layers]}")

for def_id, defn in model.definitions.items():
    print(f"{defn.name}: {len(defn.vertices)} verts, {len(defn.faces)} faces")

for material in model.materials:
    print(f"Material: {material.name}", "(has texture)" if material.texture else "")

# Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
scene = SkpFile.open("my_model.skp").build_scene()
print(f"{len(scene.glb_primitives)} renderable mesh primitives")
```

**Writing:**

```python
from openskp import create

builder = create()
red = builder.add_material("Red", (255, 0, 0))
with builder.add_component_definition("Chair") as chair:
    chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
builder.add_instance(chair, translation=(50, 0, 0))
builder.add_instance(chair, translation=(100, 0, 0), hidden=True)
builder.add_face([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], material=red)
builder.save("output.skp")
```

And to extend a file that already exists rather than starting from
scratch, use `open_existing()` — see
[Editing an existing file](docs/DEVELOPER_GUIDE.md#editing-an-existing-file)
in the Developer Guide.

### 📘 TypeScript / JavaScript

```bash
npm install openskp
```

```typescript
import { SkpFile, toGLB } from 'openskp';

// Node.js
const model = SkpFile.open('my_model.skp').parse();

// Browser (isomorphic - same package, no Node APIs)
// const buffer = await fetch('my_model.skp').then(r => r.arrayBuffer());
// const model = parseSkp(buffer);

console.log(model.version, model.layers);

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
const scene = SkpFile.open('my_model.skp').buildScene();
const glb = toGLB(scene);   // ready to write to a .glb file
```

**Writing:**

```typescript
import { create } from 'openskp';

const builder = create();
const red = builder.addMaterial('Red', [255, 0, 0]);
const chair = builder.addComponentDefinition('Chair', (def) => {
  def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]);
});
builder.addInstance(chair, { translation: [50, 0, 0] });
builder.addInstance(chair, { translation: [100, 0, 0], hidden: true });
builder.addFace([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]], { material: red });
builder.save('output.skp');   // Node.js; use builder.toBytes() in the browser
```

### 🚀 .NET / C#

```bash
dotnet add package OpenSkp
```

```csharp
using OpenSkp;

var model = SkpFile.Open("my_model.skp");
Console.WriteLine($"{model.Version} - {model.Layers.Count} layers");

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
var scene = SkpFile.BuildScene("my_model.skp");
Console.WriteLine($"{scene.GlbPrimitives.Count} renderable mesh primitives");

var glb = GlbExport.ToGlb(scene);       // ready to write to a .glb file
GlbExport.ExportGlb(scene, "my_model.glb");
IfcExport.ExportIfc(scene, "my_model.ifc");
```

**Writing:**

```csharp
var builder = SkpCreate.NewFile();
int red = builder.AddMaterial("Red", (255, 0, 0));
var chair = builder.AddComponentDefinition("Chair");
using (chair)
{
    chair.AddFace(new (double, double, double)[] { (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0) });
}
builder.AddInstance(chair, translation: (50, 0, 0));
builder.AddInstance(chair, translation: (100, 0, 0), hidden: true);
builder.AddFace(new (double, double, double)[] { (0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0) }, material: red);
builder.Save("output.skp");
```

### 🎯 Dart / Flutter

```bash
dart pub add openskp
```

```dart
import 'package:openskp/openskp.dart';

final model = SkpFile.open('my_model.skp').parse();
print('${model.version} - ${model.layers.length} layers');

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
final scene = SkpFile.open('my_model.skp').buildScene();
print('${scene.glbPrimitives.length} renderable mesh primitives');

final glb = toGlb(scene);               // ready to write to a .glb file
exportGlb(scene, 'my_model.glb');
exportIfc(scene, 'my_model.ifc');
```

**Writing:**

```dart
final builder = create();
final red = builder.addMaterial('Red', [255, 0, 0]);
final chair = builder.addComponentDefinition('Chair', (def) {
  def.addFace([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)]);
});
builder.addInstance(chair, translation: (50.0, 0.0, 0.0));
builder.addInstance(chair, translation: (100.0, 0.0, 0.0), hidden: true);
builder.addFace([(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)], material: red);
builder.save('output.skp');
```

### ⚙️ C++17 / CMake

```cmake
find_package(OpenSkp CONFIG REQUIRED)
target_link_libraries(your_target PRIVATE OpenSkp::OpenSkp)
```

```cpp
#include <openskp/openskp.hpp>

auto skp = openskp::SkpFile::open("my_model.skp");
auto model = skp.parse();
auto scene = skp.build_scene();
auto glb = openskp::to_glb(scene);
openskp::export_glb(scene, "my_model.glb");
openskp::export_ifc(scene, "my_model.ifc");
```

**Writing:**

```cpp
using namespace openskp;

auto builder = create();
int red = builder->add_material("Red", Color3{255, 0, 0});
auto& chair = builder->add_component_definition("Chair");
chair.add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
chair.close();

InstanceOptions opts1;
opts1.translation = {50, 0, 0};
builder->add_instance(chair, opts1);

InstanceOptions opts2;
opts2.translation = {100, 0, 0};
opts2.hidden = true;
builder->add_instance(chair, opts2);

FaceOptions face_opts;
face_opts.material = red;
builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, face_opts);

builder->save("output.skp");
```

### 🦀 Rust

```bash
cargo add openskp
```

```rust
use openskp::{export_glb, export_obj, GlbOptions, ParseOptions, SkpFile};

let skp = SkpFile::open("my_model.skp")?;
let model = skp.parse(&ParseOptions::default())?;
println!("{}: {} materials", model.version, model.materials.len());

// Opt-in: the placed, triangulated scene
let scene = skp.build_scene(&ParseOptions::default())?;
export_glb(&scene, "my_model.glb", &GlbOptions::new().with_textures(true))?;
export_obj(&scene, "my_model.obj", true)?;
```

**Writing:**

```rust
use openskp::{create, DefinitionOptions, FaceOptions, InstanceOptions};

let mut builder = create();
let red = builder.add_material("Red", [255, 0, 0], None)?;

let mut chair = builder.add_component_definition("Chair", &DefinitionOptions::default())?;
chair.add_face(
    &[[0.0, 0.0, 0.0], [20.0, 0.0, 0.0], [20.0, 20.0, 0.0], [0.0, 20.0, 0.0]],
    &FaceOptions::default(),
)?;
let chair = chair.close()?;

builder.add_instance(chair, &InstanceOptions { translation: [50.0, 0.0, 0.0], ..Default::default() })?;
builder.add_face(
    &[[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [100.0, 100.0, 0.0], [0.0, 100.0, 0.0]],
    &FaceOptions { material: Some(red), ..Default::default() },
)?;
builder.save("output.skp")?;
```

More, including `create_vff()` for SketchUp 2021+ files and the in-browser viewer: [the Rust guide](packages/rust/README.md).

---

## 🤖 Built by AI, Too

The writer above is a generic, well-documented API on purpose — no
`add_chair()` or `add_staircase()` helpers, just materials, faces,
components, and instances. That turns out to make it an unusually good
target for AI coding agents: five showcase models have been generated from
natural-language (or reference-photo) prompts across two AI coding agents,
using nothing but the raw API documented above. Three of them, made by
Antigravity:

<table>
<tr>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/chair-table-armchair.png" alt="AI-generated armchair and side table" width="100%"><br>
<sub>Armchair + side table — tapered legs, curved tessellated backrest</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/executive-desk.png" alt="AI-generated executive desk with drawers" width="100%"><br>
<sub>Executive desk — 8 nested component definitions</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/phone-front-back.png" alt="AI-generated smartphone modeled from a reference photo" width="100%"><br>
<sub>Smartphone — modeled directly from a product reference photo</sub>
</td>
</tr>
</table>

**A whole building, through an MCP server.** [SAIE](https://github.com/iamahsanmehmood/saie) gives AI agents 97 tools for SketchUp models and does its offline `.skp` reading and writing with OpenSKP. An agent used it to build this two-storey villa, 1,201 placed parts in one `.skp` file, without SketchUp. [Watch the two-minute film](https://github.com/iamahsanmehmood/saie#built-with-saie).

<div align="center">
<img src="docs/assets/ai-modeling/saie-villa-parts.gif" width="720" alt="The villa lifted apart into roof, upper floor and ground floor, with its rooms, stairs and furniture"/>
</div>

**A whole house, from 25 scanned drawings.** Another agent built the Robie House from its 1963 survey drawings and measured the result against the sheets. It is shown [at the top of this page](#openskp); the [film, story, model and drawings](https://openskp.com/blog/robie-house-from-25-drawings.html) are on openskp.com.

See [AI-Generated Models](docs/AI_MODELING.md) for the full write-up —
why this works, more examples (including real code excerpts and exact
component/material counts), how to point your own AI coding agent at
OpenSKP today, and open directions for contributors (a render/validate
feedback loop, more showcase models).

---

## 🏛️ Architecture

Two independent flows, both native in all six languages: **reading and
converting** an existing `.skp` file, and **writing** a new one (or
editing an existing one) from nothing but the same public API.

```mermaid
graph TB
    subgraph read[" Reading and converting "]
        direction LR
        SKP1[".skp file<br/>VFF 2021+ or<br/>classic MFC 3-2020"] --> WALK["Streaming TLV walk<br/>one top-level record<br/>at a time"]
        WALK --> RAW["Raw parsed data<br/>defs · layers ·<br/>materials · styles"]
        RAW --> PARSE["parse()<br/>-> SkpModel<br/>no scene resolution"]
        RAW --> SCENE["buildScene()<br/>-> Scene<br/>triangulated, world-space"]
        SCENE --> CONVERT["Convert to 9 formats<br/>GLB · OBJ · STL · PLY · DXF<br/>COLLADA · KMZ · IFC4 · JSON"]
    end

    subgraph write[" Writing and editing "]
        direction LR
        NEW["create()"] --> SPLICE["Add new entities to an<br/>empty document built in code"]
        SKP2[".skp file<br/>to extend"] --> EDIT["open_existing()<br/>parse -> replay -> extend"]
        EDIT --> SPLICE
        SPLICE --> OUT["New .skp file"]
    end

    style SKP1 fill:#f59e0b,color:#000,stroke:#d97706
    style SKP2 fill:#f59e0b,color:#000,stroke:#d97706
    style RAW fill:#8b5cf6,color:#fff,stroke:#7c3aed
    style SPLICE fill:#8b5cf6,color:#fff,stroke:#7c3aed
    style PARSE fill:#3b82f6,color:#fff,stroke:#2563eb
    style SCENE fill:#3b82f6,color:#fff,stroke:#2563eb
    style NEW fill:#3b82f6,color:#fff,stroke:#2563eb
    style EDIT fill:#3b82f6,color:#fff,stroke:#2563eb
    style CONVERT fill:#10b981,color:#fff,stroke:#059669
    style OUT fill:#10b981,color:#fff,stroke:#059669
```

**Reading** streams the TLV tree one record at a time rather than
building the whole thing in memory, and all six languages split the list of
component definitions too. That is what lets them handle real production
files with 100,000+ component definitions: the walk needs memory for the
largest definition, not for the whole file. TypeScript's finished `SkpModel`
can still reach V8's heap limit on files of ~300 MB — see
[Performance](docs/DEVELOPER_GUIDE.md#performance).
`parse()` (light, per-definition) and `buildScene()`
(opt-in, full placed scene graph) are deliberately separate so the
common case never pays for scene-graph resolution it doesn't need.

**Writing** takes the opposite shape: rather than streaming a large
input, it builds an empty SketchUp document in code, field by field, and
adds new class-ref/back-ref entities to it — the same protocol
[docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) documents for reading,
inverted. No file made by SketchUp or its SDK is in any package. `open_existing()` reuses this by fully parsing a source file
first, then replaying everything it understood back through the same
writer API before any new geometry is added.

> 📖 For the full architecture breakdown — including the memory model,
> the writer's design, why .NET needed a genuinely
> different memory fix, and where the six languages' internals map to
> each other — see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## 📁 Project Structure

```
openskp/
├── README.md                  # You are here
├── LICENSE                    # MIT License
├── CONTRIBUTING.md            # Contribution guide
├── CODE_OF_CONDUCT.md         # Contributor Covenant v2.1
├── CHANGELOG.md               # Release history
│
├── packages/
│   ├── python/                # 🐍 Python implementation — parse + write
│   │   ├── src/openskp/       # _core.py, legacy.py, model.py, scene.py, create.py, edit.py, ...
│   │   └── tests/
│   ├── typescript/            # 📘 TypeScript / JavaScript implementation — parse + write
│   │   ├── src/                # index.ts, model.ts, legacy.ts, create.ts, edit.ts, observability.ts, ...
│   │   └── tests/
│   ├── dotnet/                # 🚀 .NET / C# implementation — parse + write + Fragments
│   │   ├── OpenSkp/            # Core.cs, Legacy.cs, Model.cs, Scene.cs, Create.cs, Edit.cs, ...
│   │   ├── OpenSkp.Tests/
│   │   ├── OpenSkp.Fragments/  # Separate NuGet package for ThatOpen Fragments (.frag) export/import
│   │   └── OpenSkp.Fragments.Tests/
│   ├── dart/                  # 🎯 Dart / Flutter implementation — parse + write
│   │   ├── lib/src/            # core.dart, legacy.dart, model.dart, scene.dart, create.dart, edit.dart, ...
│   │   └── test/
│   ├── dart_fragments/        # 🎯 Dart Fragments (.frag) export/import (on main, not published to pub.dev)
│   │   ├── lib/
│   │   └── test/
│   ├── cpp/                   # ⚙️ C++17 / CMake implementation — parse + write
│   │   ├── include/openskp/    # Public API (create.hpp, edit.hpp, fragments_export.hpp, ...)
│   │   ├── src/                # Parser, scene, writer, and exporter implementation
│   │   └── tests/
│   └── rust/                  # 🦀 Pure-Rust implementation (std only; `openskp` on crates.io)
│       ├── src/                # Parser, scene, writer, and exporters
│       ├── tests/
│       └── viewer/             # In-browser wasm32 + WebGL2 viewer
│
├── examples/
│   ├── web-viewer/             # Drag-and-drop 3D viewer (TypeScript + Three.js),
│   │                           # deployed live via GitHub Pages
│   ├── python/                 # Python: converters, writers, reports, notebooks
│   ├── typescript/             # TypeScript: read, export and write a 2021+ file
│   ├── dotnet/                 # .NET: read a file and export GLB
│   ├── dart/                   # Dart: read a file and export GLB
│   ├── cpp/                    # C++: read a file and export GLB, with CMake
│   ├── rust/                   # Rust: read a file and export GLB
│   └── threejs/                # Minimal three.js page
│
├── docs/                       # 📖 Documentation
│   ├── DEVELOPER_GUIDE.md      # Start here — the detailed cross-language guide
│   ├── LANGUAGE_PARITY.md      # Canonical feature, version-support, Fragments, and writer-validation tables
│   ├── AI_MODELING.md          # AI coding agents as a writer target, with real examples
│   ├── OBSERVABILITY.md        # Progress reporting + structured errors, in depth
│   ├── ARCHITECTURE.md         # Library architecture, memory model, writer design
│   ├── API_DESIGN.md           # Cross-platform API quick reference
│   ├── BINARY_FORMAT.md        # Reverse-engineered 2021+ VFF/TLV format spec
│   ├── PURGE.md, REPAIR.md, HEALTH.md, DIFF.md, QUANTITIES.md, ...  # One page per file tool
│   └── assets/                 # Images referenced by the docs above
│
├── research/                   # 🔬 Research notes
│   └── METHODOLOGY.md          # Reverse engineering methodology
│
└── .github/
    ├── workflows/               # CI, per-language release, GitHub Pages deploy
    ├── PULL_REQUEST_TEMPLATE.md
    └── ISSUE_TEMPLATE/
```

---

## 🔬 How It Works

SketchUp `.skp` files use a proprietary binary format called **VFF** (introduced in SketchUp 2021). Here's how OpenSKP reads them:

### 1. Header Validation
Every SKP file starts with a magic marker (`FF FE FF 0E`) followed by a UTF-16LE version string. OpenSKP validates this header to confirm format compatibility.

### 2. ZIP Extraction
The SKP file is a ZIP archive (following the header). Inside, you'll find:
- **`model.dat`** — The binary geometry payload (TLV-encoded)
- **`materials/*/material.xml`** — Material definitions and textures
- **`meta/*.png`** — Thumbnails and preview images

### 3. TLV Parsing
The `model.dat` binary uses **Tag-Length-Value (TLV)** encoding:
- **Tag**: 2-byte identifier (little-endian)
- **Length**: 4-byte payload size (little-endian)
- **Value**: Raw bytes of the specified length

Some tags are *containers* — their payload is a sequence of nested TLV elements, forming a tree structure.

### 4. Model Construction
OpenSKP maps known tags to geometry primitives, component hierarchies, layers, and materials to build a structured, queryable model object.

### 5. Coordinate Conversion
SketchUp uses a **Z-up, inches** coordinate system. The same Y-up axis swap
applies everywhere in OpenSKP's output; only the unit scale differs by
context. For GLB vertex positions (Y-up, **meters**, per the glTF spec):

```
x_m =  x_inches × 0.0254
y_m =  z_inches × 0.0254
z_m = -y_inches × 0.0254
```

Meshes further than 100 m from the origin store float32 `positions` relative to a float64 per-mesh `origin`; add `origin` back (or use the `world_positions` / `worldPositions` / `WorldPositions` helper) when drawing or reading raw positions.

The scene graph's `position_mm` fields (`InstanceNode`/`MeshMetadata`) use
the same axis swap but **millimeters** (`× 25.4`) instead, since they're
metadata for placement/inspection rather than renderer-facing vertex data.

> 📖 The above covers the modern VFF (2021+) container. Pre-2021 files use a
> completely different container (a classic MFC `CArchive` object-graph
> stream, no ZIP involved) — OpenSKP detects and handles SketchUp 3–2020
> transparently behind the same `parse()` call. See
> [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)
> for per-version support, [the Developer Guide's legacy-format section](docs/DEVELOPER_GUIDE.md#legacy-format-support-sketchup-32020)
> for details, and [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) for the
> full VFF/TLV specification.

### Writing

`create()` and `open_existing()` produce a **SketchUp 2017 (`{17.0.1}`) classic MFC**
container in every language — SketchUp 2017 and newer open it natively, and it is
the format this project's classic writer and editor were reverse-engineered
against. Each language's classic writer
[builds the empty SketchUp 2017 document in code](packages/python/src/openskp/_blank_document.py),
field by field, and adds new class-ref/back-ref object-graph entities to it — the
same encoding [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) documents for
reading, just inverted. No file made by SketchUp or its SDK is bundled. Python's
[`create_vff()`](packages/python/src/openskp/create_vff.py), TypeScript's
`createVff()`, .NET's `SkpCreate.NewVffFile()` and Rust's `create_vff()` write
modern **SketchUp 2021+ VFF** files the same way, from an
empty SketchUp 2025 document built in code; Dart's `createVff()` does so for
faces, solid materials, tags, components and groups. See
[Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) in the
Developer Guide for the full API and behavior.

### Converting

`parse()` and `buildScene()` are also the front half of a converter, not
just a reader: `buildScene()`'s output (triangulated, world-space,
grouped by material) is exactly the shape every format's exporter needs,
so converting `.skp` → GLB/OBJ/STL/PLY/DXF/IFC4/COLLADA/KMZ/JSON is a from-scratch
serializer per format on top of that same data, in every language — no
intermediate CAD/BIM SDK, no shelling out to another tool. OpenSKP does not
ship converters in the other direction (glTF/IFC/OBJ → `.skp`), but the writer
above makes one straightforward to build: fill a `SkpBuilder` from the other
format's geometry instead of from a fresh sketch. See
[Export capabilities](docs/DEVELOPER_GUIDE.md#export-capabilities) in the
Developer Guide for the full per-language API.

### File Provenance (Python)

`.skp` files routinely carry full disk paths of textures, loaded components,
imported images, styles, loaded classification schemas, and previous saves,
alongside file and definition GUIDs, save timestamps, geo-location, 3D Warehouse
and plugin dictionaries, and contact strings. Python exposes
`openskp.provenance_report(path)` and `openskp info --provenance [--json] file.skp`
to list every stored item with the exact binary record, tag path, or ZIP entry
it came from, plus path-derived user-folder names, drive letters, network
shares, implied operating systems, and kept attribute dictionaries that hold
folder paths:

```python
import openskp

report = openskp.provenance_report("my_model.skp")
for item in report.paths:
    print(item.kind, item.value, "<-", item.source.format_short())
print(report.derived.distinct_user_folder_count, report.derived.user_folders)
```

```bash
openskp info --provenance my_model.skp
openskp info --provenance --json my_model.skp

# Write a copy without these traces (default: contributor, folder prefixes on paths, definition load times)
openskp scrub my_model.skp my_model_clean.skp
openskp scrub my_model.skp my_model_clean.skp --remove location history guids plugin-dictionaries warehouse
```

`openskp.scrub(src, dst, *, remove=..., keep=..., dry_run=False)` writes a copy
to `dst` (never modifying `src`) by patching only the selected records — without
rebuilding the model via `create()` or `open_existing()` — and **does not
remove** user-typed names, descriptions, leader/dimension text, kept attribute
values (even when they contain folder paths, email addresses, or web addresses),
bare texture/component filenames, or embedded thumbnail pixels; those remain
listed in `result.kept` (with a `--remove plugin-dictionaries` hint when a kept
dictionary holds folder paths) so the user can decide.

The report states only what is stored in the file and never guesses: it does not
say `"created on 3 computers"` or `"written by X"`, it says `"3 different user
folders appear in stored paths"` and lists where — a user-folder name in a
texture or component path is not proof of authorship. See
**[docs/PROVENANCE.md](docs/PROVENANCE.md)** for all item kinds, sources, and
clean-up guarantees.

### Dataset Builder (Python)

Python includes `openskp.dataset.build(folder, out_dir, ...)` and
`openskp dataset build <folder> <out>` to turn a folder of `.skp` models into
deterministic JSONL (`models.jsonl`), per-model NumPy `.npz` arrays
(`arrays/<model_id>.npz`), optional Parquet (`models.parquet` when
`openskp[parquet]` / `pyarrow` is installed), and a timestamp-free build
manifest (`summary.json`) — extracting the world-space triangle mesh, per-face
labels (`tag`, `material`, `definition`, `instance_path`), the scene graph
(`definitions`, placed `nodes`, 4x4 local/world transforms), text/dimension/name/description
fields, and model/scene cameras in one isolated child process per file with a
timeout:

```bash
openskp dataset build ./skp_models ./out_dataset
```

OpenSKP ships tools, not collected models: whether a set of `.skp` models may
be used for training depends on where they came from and on their terms. See
**[docs/DATASET.md](docs/DATASET.md)** for the full record and `.npz` schema.

### Model Health Report (Python)

Python includes `openskp.health_report(path_or_model)` and
`openskp info --health [--json] file.skp` to inspect per-definition and
whole-model geometry, definition, material, tag, size, container-damage, and
reference facts — solids (every edge used by two faces, plus manifold status
with no nested placements), open/stray/non-manifold/zero-length edges,
unused/unreachable/empty definitions, duplicate/unused/missing-texture
materials, unused tags, where the file size goes (heaviest and unused
definitions, textures, attribute dictionaries, and estimated purge savings),
damage checks (`model.dat` over 4 GiB, wrong TLV/ZIP size words, VFF integrity
word, bad ZIP CRCs, classic truncation and partial reads), broken definition,
material, and style references, and a plain verdict (`fine` / `purge would
save ...` / `needs repair`) — each paired with the exact binary record, TLV
tag path, or ZIP entry where it was found:

```bash
openskp info --health my_model.skp
openskp info --health --json my_model.skp
```

See **[docs/HEALTH.md](docs/HEALTH.md)** for every reported field, source, and
SketchUp C SDK counterpart.

### Purge Unused Data (Python, TypeScript and Rust)

Python (`openskp.purge`, `openskp purge`) and TypeScript (`purge`, `purgeFile`,
`npx openskp purge` — browser and Node.js) write a smaller copy of a SketchUp
2021+ (VFF) `.skp` file
without unused component/group definitions (including nested definitions placed
only inside other unused definitions), unused paint materials and their embedded
image files, unused tags (layers), empty tag folders, unused styles and their
archive folders, or thumbnails referenced only by removed definitions — streaming
`model.dat` one definition at a time so files over 4 GiB can be purged in
bounded memory while copying every kept record verbatim and never modifying the
input file:

```bash
openskp purge my_model.skp --dry-run
openskp purge my_model.skp my_model_purged.skp
openskp purge my_model.skp my_model_purged.skp --json
```

In Python, `openskp.purge_check("my_model.skp")` tells first whether that is
worth it: it reports only the unused definitions and their share of the model
data, which is quicker than a dry run.

Rust has the same tools as `purge`, `purge_file`, `purge_check` and
`openskp purge` (after 1.11.0), for files whose `model.dat` is below 4 GiB.

See **[docs/PURGE.md](docs/PURGE.md)** for what is removed and kept (including
selected-material `30D6` handling, active-tag reset, scene tag/folder/style
preservation, and shared asset protection), Python API fields, and current
limitations.

### Repair Damaged Files (Python and TypeScript)

Python (`openskp.repair`, `openskp repair`) and TypeScript (`repair`,
`repairFile`, `npx openskp repair` — browser and Node.js) write a repaired copy
of a damaged SketchUp 2021+ (VFF) `.skp` file without modifying the input —
rebuilding a missing or cut ZIP archive directory from intact local entries,
recomputing wrong `F401` / `F901` / `7017` / `7117` container sizes and optional
`0063` upper-32-bit size words in `model.dat`, and recomputing the VFF header
integrity word, while explicitly reporting any damage that cannot be repaired
safely instead of guessing:

```bash
openskp repair broken.skp --dry-run
openskp repair broken.skp fixed.skp
openskp repair broken.skp fixed.skp --json
```

See **[docs/REPAIR.md](docs/REPAIR.md)** for supported repairs, unrepairable
damage reporting, and safety guarantees.

### Compare Two Files and Take Off Quantities (Python)

`openskp diff` lists what changed between two models, matching definitions,
placements, materials and tags by content rather than internal IDs, so two saves
of the same model compare cleanly even after a resave to another SketchUp
version. `openskp quantities` gives world-space face areas (matching SketchUp's
own), volumes of closed solids, instance counts and edge lengths per tag,
component or material, as CSV or JSON, and lists every placement it could not
treat as a solid with the reason.

```bash
openskp diff before.skp after.skp
openskp quantities model.skp --by tag --output quantities.csv
openskp quantities model.skp --by material --json
```

See **[docs/DIFF.md](docs/DIFF.md)** and **[docs/QUANTITIES.md](docs/QUANTITIES.md)**.

---

## 📖 Documentation

### 🌐 [iamahsanmehmood.github.io/openskp/docs/](https://iamahsanmehmood.github.io/openskp/docs/)

A browsable docs site — install/quick-start per language, the data model, memory & performance numbers, observability, error handling, and the known differences between the six languages, all in one place. Deployed alongside the [web viewer](https://iamahsanmehmood.github.io/openskp/) from [`examples/web-viewer/docs/`](examples/web-viewer/docs/).

The full source for each topic also lives here as plain Markdown:

| Document | Description |
|:---------|:------------|
| [Developer Guide](docs/DEVELOPER_GUIDE.md) | **Start here.** The detailed, verified cross-language guide — API, memory/performance, legacy format, error handling, and known differences between the six languages |
| [Language Parity](docs/LANGUAGE_PARITY.md) | Exactly which features are in every language vs. Python-only today, kept current as ports land |
| [Roadmap](ROADMAP.md) | What's next, what's known-broken, and where to start if you want to contribute |
| [AI-Generated Models](docs/AI_MODELING.md) | Why OpenSKP's writer works well as an AI coding-agent target, real generated examples, and open directions for contributors |
| [Observability Guide](docs/OBSERVABILITY.md) | Progress reporting + structured errors, in depth |
| [File Provenance](docs/PROVENANCE.md) | Inspect `.skp` provenance traces and write a copy without them (`provenance_report`, `scrub`, `openskp info --provenance`, `openskp scrub`) |
| [Dataset Builder](docs/DATASET.md) | Turn folders of `.skp` files into deterministic JSONL, NumPy `.npz` arrays, and optional Parquet for ML pipelines (`openskp.dataset.build`, `openskp dataset build`) |
| [Model Health](docs/HEALTH.md) | Per-definition and model-wide solids, open/stray/non-manifold edges, unused definitions, duplicate/unused materials, unused tags, size breakdown and purge estimate, container/TLV damage checks, broken references, and verdict (`health_report`, `openskp info --health`) |
| [Purge Unused Data](docs/PURGE.md) | Streaming removal of unused definitions, materials, tags, empty tag folders, styles, and thumbnails from 2021+ `.skp` files without rebuilding the model (`purge`, `PurgeResult`, `openskp purge`) |
| [Repair Damaged Files](docs/REPAIR.md) | Rebuild cut ZIP archive directories, recompute `model.dat` container sizes and `0063` high words, and recompute the VFF header integrity word on damaged 2021+ `.skp` files without modifying the input (`repair`, `RepairResult`, `openskp repair`) |
| [Semantic Diff](docs/DIFF.md) | What changed between two `.skp` files, matched by content rather than internal IDs (`diff`, `DiffReport`, `openskp diff`) |
| [Quantity Takeoff](docs/QUANTITIES.md) | Face areas, solid volumes, instance counts and edge lengths per tag, component or material, as CSV or JSON (`quantities`, `QuantitiesReport`, `openskp quantities`) |
| [OpenUSD Export](docs/USD.md) | Write `.usda` files with shared component prototypes, without `pxr` (`openskp.export.usd`, `openskp convert model.skp out.usda`) |
| [Face Graphs and Point Clouds](docs/FACE_GRAPH_AND_POINT_CLOUDS.md) | Face adjacency graphs and seeded, labelled point clouds for machine learning (`build_face_graph`, `sample_point_cloud`) |
| [Evaluating Generated Models](docs/EVALUATION.md) | Check a generated model by itself or against a reference (`evaluate_model`, `openskp evaluate`) |
| [Binary Format Spec](docs/BINARY_FORMAT.md) | Reverse-engineered VFF / TLV format documentation |
| [Architecture](docs/ARCHITECTURE.md) | Library design, memory model, and module structure |
| [API Design](docs/API_DESIGN.md) | Cross-platform API quick reference |
| [Research Methodology](research/METHODOLOGY.md) | How we reverse-engineered the format |
| [Changelog](CHANGELOG.md) | Version history and release notes |
| [Contributing](CONTRIBUTING.md) | How to contribute to OpenSKP |

---

## 🤝 Contributing

We welcome contributions from everyone! Whether it's fixing a bug, adding a feature, improving documentation, or implementing a new platform — every contribution matters.

```bash
# Clone the repository
git clone https://github.com/iamahsanmehmood/openskp.git
cd openskp

# Python
cd packages/python
python -m venv .venv
source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
pytest

# TypeScript
cd packages/typescript
npm install
npm test

# .NET
cd packages/dotnet/OpenSkp.Tests
dotnet test

# Dart
cd packages/dart
dart pub get
dart test

# C++
cmake -S packages/cpp -B build/cpp -DOPENSKP_BUILD_TESTS=ON
cmake --build build/cpp
ctest --test-dir build/cpp --output-on-failure

# Rust
cd packages/rust
cargo test --release
```

Please read our [Contributing Guide](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md) before submitting a pull request.

---

## 📄 License

OpenSKP is released under the [MIT License](LICENSE). You are free to use, modify, and distribute this software in both commercial and non-commercial projects.

---

## 🙏 Credits & Acknowledgements

**Created and maintained by [Ahsan Mehmood](https://github.com/iamahsanmehmood)**

More than 40 people have contributed code, docs and examples. These contributors built major parts of OpenSKP:

| Contributor | What they built |
|:------------|:----------------|
| [Noor Ali Qureshi](https://github.com/nooraliqureshi) | SketchUp 2025 component groups, older-version fixes and material rendering; the first Fragments exporter; the C++ WebAssembly build and streaming parser; the [Unreal Engine plugin](https://github.com/iamahsanmehmood/unreal-openskp) |
| [Marco Sumari](https://github.com/tuxiasumari) | The first reader for classic (pre-2021) files; textures, colourized, instance and back-side materials, and per-face UV mapping; image entities, styles and edge flags; scenes and dimensions |
| [Thomas Loockx](https://github.com/thomasloockx) | The C++17 package with its CMake build, cross-platform CI and tests; styles, scenes, text labels and units of classic files |
| [Francis Rebouças](https://github.com/francisreboucas) | The Rust package: reading, writing, editing, code generation, the converters and the in-browser viewer |
| [modraup](https://github.com/modraup) | Reading and writing in C++ without losing detail: attribute types, entity ids, construction geometry, dimensions, arcs and scale handles; files with containers over 4 GiB |
| [Thomaz Yuji Baba](https://github.com/thomazyujibaba) | TypeScript: SketchUp 2020 files, instanced scenes and GLB, embedded textures, thumbnails, and large savings in memory and file size |
| [Đặng Văn Trường](https://github.com/vantruong-dang) | Rust: the base of the writer for SketchUp 2021+ files |
| [Jason Kraus](https://github.com/zbyte64) | Python: the writer for SketchUp 2021+ files, with textures, curves, attributes, annotations and scenes |
| [OneDev-004](https://github.com/OneDev-004) | TypeScript: reading very large files one definition at a time |
| [ultracat](https://github.com/ultracat) | Section planes that cut, in Python and Rust; what each scene saves; layer ids in Rust |
| [Ni-zav](https://github.com/Ni-zav) | Material colours and names in the PLY, OBJ and MTL exports; construction lines and points in TypeScript, .NET and Dart |
| [Richard Song](https://github.com/richard-epsilla) | Python: the COLLADA and Google Earth KMZ exports, and textures on both sides of a face |

Thanks also to:

- **Features and fixes:** [gsuiaoll](https://github.com/gsuiaoll) (loose edges, true arcs and IFC4 conformance), [telcopro](https://github.com/telcopro) (scenes in classic files), [sunwards-art](https://github.com/sunwards-art) (cameras and scenes in the C++ writer), [moominot](https://github.com/moominot) (attribute dictionaries of definitions and models), [Sebastián Papanicolau](https://github.com/sebipap) (smooth normals and layer colours in TypeScript) and [Akshat Bhaskar](https://github.com/aksbhaskar) (writer and colour fixes).
- **Command line, examples and translations:** [Muhammad Isyan Maulana](https://github.com/isyanpcr) (the Python command line), [Andre Devay](https://github.com/andretorresdg) (`npx openskp`, the Portuguese README and examples), [John Sides](https://github.com/jseiden12) and [Ray W.](https://github.com/rayw-lab) (examples), [浅沼 琉音](https://github.com/Ryuto-dev) (the Japanese README) and [Carlos Diosdado](https://github.com/Cdddo) (the Spanish README).
- **Logo:** [Aaqib Saleem](https://github.com/aaqibsaleem).
- **Everyone else** [on the contributors page](https://github.com/iamahsanmehmood/openskp/graphs/contributors), and everyone who sent test files, bug reports and ideas.
- [Kaitai Struct](https://kaitai.io/) for its binary format analysis patterns, and the Khronos Group for the [glTF](https://www.khronos.org/gltf/) specification.

---

<div align="center">

**⭐ If OpenSKP is useful to you, consider giving it a star on [GitHub](https://github.com/iamahsanmehmood/openskp)!**

Made with ❤️ by [Ahsan Mehmood](https://github.com/iamahsanmehmood)

</div>
