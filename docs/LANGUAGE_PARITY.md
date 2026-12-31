# Language Parity & Version Support

OpenSKP ships as six native packages — Python, TypeScript, .NET, Dart, C++
and Rust — not bindings around a shared core. Each one reverse-engineers and implements
the format on its own, cross-validated against the others on real files.
Features don't always land in every language at the same time: most new
capability is researched and ground-truthed in Python or C++ first, then ported
once it's proven. The Rust package started as a port of the C++ one and has
since passed it, so Python is now its reference too; only the classic writer is
still checked against C++, byte for byte. This page is the single, current picture of where that
stands — package versions, the full feature matrix, what remains open across
ports, and which real SketchUp file versions parse today.

For what's tracked as still outstanding, see
[issue #285](https://github.com/iamahsanmehmood/openskp/issues/285) (the
cross-language porting backlog) and [`ROADMAP.md`](../ROADMAP.md).

## 1. Package versions

All 6 languages ship **1.11.0**. Same version number does not mean
byte-for-byte identical capability — see [§2](#2-feature-matrix) and
[§3](#3-whats-still-outstanding-after-1110) for the exact differences, and
[CHANGELOG.md](../CHANGELOG.md) for what shipped in each release.

| Language | Registry | Released version |
|:---|:---|:---:|
| 🐍 Python | [PyPI](https://pypi.org/project/openskp/) | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) |
| 📘 TypeScript | [npm](https://www.npmjs.com/package/openskp) | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) |
| 🚀 .NET | [NuGet](https://www.nuget.org/packages/OpenSkp) | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) |
| 🎯 Dart | [pub.dev](https://pub.dev/packages/openskp) | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) |
| ⚙️ C++ | [GitHub Releases](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) |
| 🦀 Rust | [crates.io](https://crates.io/crates/openskp) | [![crates.io](https://img.shields.io/crates/v/openskp.svg?label=)](https://crates.io/crates/openskp) |

Each published language releases independently by pushing its own tag — see
[CONTRIBUTING.md § Releasing](../CONTRIBUTING.md#releasing-maintainers) for
the exact tag format per language (Dart uses the bare `vX.Y.Z` tag rather than
`dart-vX.Y.Z`).

## 2. Feature matrix

Every feature OpenSKP has, across all 6 languages. ✅ = shipped in **1.11.0**.
🔶 = partial, or in a separate unpublished package — see cell text. ❌ = not
yet in that language; see [§3](#3-whats-still-outstanding-after-1110).

| Feature | Python | TypeScript | .NET | Dart | C++ | Rust |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Reading** | | | | | | |
| Parse VFF (2021+), including wrapped 4 GiB `model.dat` recovery | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Parse classic MFC (SketchUp 3–2020; [§4](#4-real-sketchup-file-version-support)), 64-level recursion cap, `unread_root_entities` + warning | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Geometry (vertices/edges/faces/UVs) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Component hierarchy / nested definitions / canonical UUID GUIDs | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Component scale-grip suppression mask (`Definition.no_scale_mask`, VFF + classic) | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| Layers/tags (color, visibility in classic + VFF `8E3C`, line style `line_style` / `lineStyle` / `LineStyle`, file order, VFF `Layer_*` exclusion) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Materials & textures (solid, textured, colorized flag/type, PNG/JPEG/BMP/GIF/TGA/TIFF) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Styles (`name`, `description`, `front_color`/`back_color`, `items`, `folder`, `active`/`working_copy`/`modified` on SketchUp 6–2020 classic `CSkpStyle` and 2021+ VFF `style.xml` + `0602 > 7869`, [#285](https://github.com/iamahsanmehmood/openskp/issues/285); plus 2021+ `watermarks` in C++ and Rust) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Model rendering-options face colours (`face_front_color`/`face_back_color`, SketchUp 4–2025, [#533](https://github.com/iamahsanmehmood/openskp/issues/533)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Model rendering-options "Color by Tag" setting (`color_by_tag` / `colorByTag` / `ColorByTag`, SketchUp 4–2025, [#697](https://github.com/iamahsanmehmood/openskp/issues/697)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scenes show unpainted faces in the model's front/back face colours (`unpainted_faces`, `surface_primitives`, [#533](https://github.com/iamahsanmehmood/openskp/issues/533)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Dynamic Component / entity attributes (instance & face dictionaries in classic MFC + 2021+ VFF; single, multiple, and empty dictionaries; [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Definition- & model-level attribute dictionaries (Dynamic Components formulas/options, VFF + classic) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Attribute dicts: full 9-value-type support, **legacy (pre-2021) format** (`Point3d`/`Vector3d`/`Length`/`Timestamp`/nested lists) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Attribute dicts: typed value decoding, **VFF (2021+) format** (`AD38`/`AA38`/`AF38`/`A938`/`A738`/`AC38`/`B438`/`B538`/`AE38`) | ✅ 9/9 | ✅ 9/9 | ✅ 9/9 | ✅ 9/9 | ✅ 9/9 | ✅ 9/9 |
| Attribute dicts surfaced in GLB/JSON metadata export (not just IFC Psets) | ✅ (GLB sidecar + JSON) | ✅ (JSON) | ✅ (JSON) | ✅ (JSON) | ✅ (JSON) | ✅ (JSON) |
| VFF pages/scenes + dimension & text parsing (`offset_vector`, leaders/screen text, `layer`/`hidden`, VFF component ownership) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| VFF 2021+ section planes (plane, name, label, hidden) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Legacy (pre-2021) pages/scenes reading (`CViewPage`, SketchUp 2018 schema-12 compact layout fallback, `hidden_entity_ids` + `persistent_id`, [#754](https://github.com/iamahsanmehmood/openskp/issues/754)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Selected scene (`Page.selected`, VFF `6D62` + classic `CViewPage` trailing ref) and model saved view (`SkpModel.camera`, VFF `FA01 > 34BC` + classic prefix `CCamera`, [#754](https://github.com/iamahsanmehmood/openskp/issues/754)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Which section plane cuts (`SectionPlane.id`, `Definition.active_section_plane_id` from VFF `1394`, `Page.active_section_plane_id` from VFF `7151`; classic plane ids only, [#920](https://github.com/iamahsanmehmood/openskp/issues/920)) | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Classic text labels attached to a vertex inside nested components (`TextEntity.point` lifted through instance path, [#754](https://github.com/iamahsanmehmood/openskp/issues/754)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Classic linear dimensions attached to geometry inside components/groups or on edges, faces, and guides (`Dimension.a`/`b` lifted through instance path in owner coordinates, [#840](https://github.com/iamahsanmehmood/openskp/issues/840)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Material of text labels and dimensions (`TextEntity.material_id` / `Dimension.material_id`, classic + 2021+ VFF `07D0 > 07D1`, [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scene capture flags (`Page.capture_flags` / `use_*`, [#660](https://github.com/iamahsanmehmood/openskp/pull/660)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Construction lines/points reading (`layer` + `hidden`, legacy + VFF) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Per-edge/per-face layer, `Edge#curve` pointers, `ArcCurve` frames (legacy + VFF) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Edge shadow casting (`Edge.casts_shadows` / `castsShadows` / `CastsShadows`, 2021+ VFF `D307` bit `0x02` & classic `CDrawBase` byte 3; [#814](https://github.com/iamahsanmehmood/openskp/pull/814), [#835](https://github.com/iamahsanmehmood/openskp/issues/835)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `mesh_index[...].properties` & `attribute_dictionaries` populated (VFF + classic) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Scene building & observability** | | | | | | |
| Scene baking / triangulation (`build_scene()`, hidden faces, loose edges and placements skipped by default + `include_hidden`, mirrored-component outward winding & inverse-transpose normals, `Scene.pages`, `Scene.unread_root_entities`, unified Python-reference material order and exact material opacity verified in CI) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Instancing-preserving scene output (`build_instanced_scene()`, `InstancedNode.hidden`, hidden faces and loose edges skipped in mesh and curve resources by default + `include_hidden`, `InstancedScene.pages`, `unread_root_entities`, unified Python-reference mesh/primitive/material/node order verified in CI) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scenes: painted-instance material inheritance, colorized texture baking (`Scene` & `InstancedScene`), skipped-texture warning & `original_textures` ([#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ *(Pillow)* | ✅ *(PNG built-in; JPEG via `imageCodec`)* | ✅ *(PNG built-in; JPEG via `ImageCodec`)* | ✅ *(PNG built-in; JPEG via `imageCodec`)* | ✅ *(PNG, JPEG & BMP/GIF/TGA built-in)* | ✅ *(PNG built-in; JPEG via `ImageCodec`)* |
| Scenes: per-side UVs when front and back share a texture with different placement (explicit or inherited from painted instance, [#754](https://github.com/iamahsanmehmood/openskp/issues/754)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scenes: SketchUp material `name` preserved on `gltf_materials` and GLB `materials` ([#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scenes: `InstanceNode.definition_attribute_dictionaries` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Scenes: float64 per-mesh origin for far-from-origin geometry (>100 m; baked + instanced + `#903` nested-child undo + loose edges of instanced scenes + GLB/OBJ/STL/PLY/DAE/DXF/IFC, [#834](https://github.com/iamahsanmehmood/openskp/issues/834), [#903](https://github.com/iamahsanmehmood/openskp/issues/903), [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Loose-edge curve support in scenes (`curve_sets`, `curve_resources`, `include_curve_sets`) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Public typed model: `Edge.layer`/`Edge.curve_id`/`Face.layer`, `loose_edge_runs()` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Earcut-based triangulation (concave-quad diagonal check + overlapping-hole and empty-earcut fan fallback) | ✅ *(overlapping holes cut as their union)* | ✅ *(overlapping holes: whole triangles kept or dropped by their centroid, so a hole can stay covered)* | ✅ *(as TypeScript)* | ✅ *(as TypeScript)* | ✅ *(as TypeScript)* | ✅ *(as TypeScript)* |
| Large-file `F901 > 7017 > 7117` per-definition streaming ([#264](https://github.com/iamahsanmehmood/openskp/issues/264)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Opt-in progress reporting, structured parse errors, no unsolicited stderr/console output | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Writing** | | | | | | |
| Writer base (`create()`): materials, layers, definitions (`guid`), groups, faces, holes, auto-triangulate, `set_document_options`, `attribute_dicts`, long strings, non-finite coordinate/placement checks ([#857](https://github.com/iamahsanmehmood/openskp/pull/857)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: circular/arc curves (positive + finite radius check, [#856](https://github.com/iamahsanmehmood/openskp/pull/856), [#857](https://github.com/iamahsanmehmood/openskp/pull/857)) + polylines (`layer` on polylines) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: instance/group rotation + visibility | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: Image entities (`add_image`), in-memory texture materials (`add_texture_material_bytes`), + optional stored texture `filename` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: applied texture width + material opacity (including RGBA alpha-as-opacity and finite opacity check, [#841](https://github.com/iamahsanmehmood/openskp/pull/841), [#857](https://github.com/iamahsanmehmood/openskp/pull/857)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: textured-material average colour (`CMaterial` image average + paint colour, [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ *(PNG, JPEG, TIFF via Pillow)* | ✅ *(PNG built-in; JPEG/TIFF white)* | ✅ *(PNG built-in; JPEG/TIFF white)* | ✅ *(PNG built-in; JPEG/TIFF white)* | ✅ *(PNG & JPEG built-in; TIFF white)* | ✅ *(PNG built-in; JPEG/TIFF white)* |
| Writer: material/layer handle validation | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer: linear dimensions (`offset_vector`, `layer`, `hidden`, `text`) + leader/screen text | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Measure axis of linear dimensions, read (`Dimension.axis_direction`) and written (`measure_axis`, [#989](https://github.com/iamahsanmehmood/openskp/issues/989)) | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| Writer: section planes (root + component definitions, `layer`, `hidden`, `locked`) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer (2021+ files): the section plane a scene cuts with (`add_scene(section_plane=...)`) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Writer: construction lines/points (root + component definitions, `layer` + `hidden`) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer for 2021+ files (`create_vff()` / `createVff()` / `NewVffFile()`: faces, materials, UVs, tags, components, groups, curves, attributes, texts/dimensions, guides, section planes, scenes/camera) | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| Writer: scenes (`add_scene`: camera + hidden layers, classic + 2021+ where available, [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Writer (classic files): start camera of the model (`set_camera()` / `setCamera()`, [#1005](https://github.com/iamahsanmehmood/openskp/issues/1005)) | ❌ | ✅ | ❌ | ❌ | ✅ | ❌ |
| Editor (`open_existing()`) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| SKP-to-code generator (`to_*_code()`), round-tripping `applied_width`/opacity/`filename` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Export** | | | | | | |
| GLB (flat & instanced, linear `baseColorFactor`) / OBJ+MTL / STL / PLY / DXF 3D / IFC4 / JSON | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| GLB contents ([#817](https://github.com/iamahsanmehmood/openskp/issues/817)): positions in metres (glTF's unit), `alphaMode` (`BLEND` for see-through materials, `MASK` for textured ones), texture images only when asked (`textures` option, off by default) | ✅ *(metres with `units="m"`; the API default is still `"mm"` until a later release, `openskp convert` writes metres)* | ✅ | ✅ | ✅ | ✅ | ✅ |
| GLB single-surface mode (`single_surface=True` / `--single-surface`: one double-sided surface per face with front paint winning, for path tracers such as Blender Cycles) | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ *(after 1.11.0)* |
| COLLADA 1.4.1 (`.dae`) and Google Earth KMZ (geo-located placement; [#752](https://github.com/iamahsanmehmood/openskp/pull/752), [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| OpenUSD ASCII (`.usda`) export, `openskp convert … .usda` ([USD.md](USD.md), [#731](https://github.com/iamahsanmehmood/openskp/issues/731)) | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ *(after 1.11.0)* |
| GLB & scene colorized texture baking (hue shift & tint within `1/255` of `SUTextureGetColorizedImageRep`, GLB JPEG EXIF `APP1` strip; [#285](https://github.com/iamahsanmehmood/openskp/issues/285)) | ✅ *(Pillow)* | ✅ *(PNG built-in; JPEG via `imageCodec`)* | ✅ *(PNG built-in; JPEG via `ImageCodec`)* | ✅ *(PNG built-in; JPEG via `imageCodec`)* | ✅ *(PNG & JPEG built-in)* | ✅ *(PNG built-in; JPEG via `ImageCodec`)* |
| Command-line tool (`openskp info` / `openskp convert`, [#570](https://github.com/iamahsanmehmood/openskp/issues/570), [#571](https://github.com/iamahsanmehmood/openskp/issues/571); `.glb` in metres with `--textures` / `--instanced`, [#817](https://github.com/iamahsanmehmood/openskp/issues/817)) | ✅ | ✅ (`npx openskp`) | ❌ | ❌ | ❌ | ✅ *(after 1.11.0)* |
| IFC export: mm unit/axis fix, real names + layer visibility, plugin-attribute Psets, full-path classification | ✅ *(+ `IFCELEMENTASSEMBLY`, 3-arg classifier)* | ✅ *(2-arg classifier; no `IFCELEMENTASSEMBLY`)* | ✅ *(2-arg classifier; no `IFCELEMENTASSEMBLY`)* | ✅ *(2-arg classifier; no `IFCELEMENTASSEMBLY`)* | ✅ *(2-arg classifier; no `IFCELEMENTASSEMBLY`)* | ✅ *(+ `IFCELEMENTASSEMBLY`, 3-arg classifier, after 1.11.0)* |
| IFC export: loose-edge curve sets + analytic arcs as `IfcAnnotation` / `IfcIndexedPolyCurve`, IFC4 STEP conformance | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Direct SketchUp → Fragments (`.frag`) export ([details](#fragments-frag-support)) | ✅ | ✅ | ✅ | 🔶 on `main`, not on pub.dev | ✅ | ✅ |
| **File tools** | | | | | | |
| Purge unused definitions, materials, tags, tag folders, styles and thumbnails from 2021+ files (`purge` / `openskp purge`, [PURGE.md](PURGE.md)) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Quick check whether purging a 2021+ file is worth it (`purge_check` / `purgeCheck`, [#972](https://github.com/iamahsanmehmood/openskp/issues/972), [PURGE.md](PURGE.md)) | ✅ *(after 1.11.0)* | ✅ *(after 1.11.0)* | ❌ | ❌ | ❌ | ❌ |
| Repair damaged 2021+ files (`repair` / `openskp repair`, [REPAIR.md](REPAIR.md)) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Model health report (`health_report` / `openskp info --health`, [HEALTH.md](HEALTH.md)) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Semantic diff (`diff` / `openskp diff`, [DIFF.md](DIFF.md)) and quantity takeoff (`quantities` / `openskp quantities`, [QUANTITIES.md](QUANTITIES.md)) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Dataset builder ([DATASET.md](DATASET.md)), provenance report and `scrub` ([PROVENANCE.md](PROVENANCE.md)) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Face adjacency graph and labelled point clouds (`build_face_graph`, `sample_point_cloud`, [FACE_GRAPH_AND_POINT_CLOUDS.md](FACE_GRAPH_AND_POINT_CLOUDS.md)), evaluation of generated models (`evaluate_model` / `openskp evaluate`, [EVALUATION.md](EVALUATION.md)) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Import** | | | | | | |
| Read a `.frag` file back (6th input format alongside `.skp`; [details](#fragments-frag-support)) | ✅ | ✅ | ✅ | 🔶 on `main`, not on pub.dev | ✅ | ✅ |

### Fragments (`.frag`) support

Both directions — exporting an `InstancedScene` to [ThatOpen's Fragments](https://github.com/ThatOpen/engine_fragment) (`.frag`) format and reading a `.frag` file's `SHELL` geometry back into an `InstancedScene` — are implemented across all six ports. Packaging, registry status, and test coverage differ by language:

| Language | Package & install | Export (`.skp` → `.frag`) | Read (`.frag` → `InstancedScene`) | Registry status | Verification scope |
|:---|:---|:---|:---|:---|:---|
| 🐍 Python | `pip install "openskp[fragments]"` (`openskp.export.fragments`) | `to_fragments()`, `export()` | `from_fragments()`, `read()` | ✅ On [PyPI](https://pypi.org/project/openskp/) (`1.11.0`) | Self round-trip + real `@thatopen/fragments` (`IfcImporter`) production `.frag` file (`CIRCLE_EXTRUSION` samples skipped with warning) |
| 📘 TypeScript | `npm install openskp` (included in `openskp`) | `toFragments()`, `skp.toFragments()` | `fromFragments()` | ✅ On [npm](https://www.npmjs.com/package/openskp) (`1.11.0`) | Self round-trip + real `@thatopen/fragments` (`SingleThreadedFragmentsModel`) load check on export; not tested on external `IfcImporter` `.frag` input |
| 🚀 .NET | `dotnet add package OpenSkp.Fragments` (`OpenSkp.Fragments`) | `FragmentsExport.ToFragments()`, `ExportFragments()` | `FragmentsExport.FromFragments()`, `ReadFragments()` | ✅ On [NuGet](https://www.nuget.org/packages/OpenSkp.Fragments) (`1.11.0`) | Self round-trip (including multi-shell splits); not tested on external `IfcImporter` `.frag` input |
| 🎯 Dart | Git / path dependency on `packages/dart_fragments` (`openskp_fragments`) | `toFragments()`, `exportFragments()` | `fromFragments()`, `readFragments()` | 🔶 On `main`, **not published to pub.dev** (`publish_to: none`) | Self round-trip (including multi-shell splits); not tested on external `IfcImporter` `.frag` input |
| ⚙️ C++ | Included in `OpenSkp::OpenSkp` (`<openskp/fragments_export.hpp>`) | `openskp::to_fragments()`, `export_fragments()` | `openskp::from_fragments()`, `read_fragments()` | ✅ [GitHub release](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) (`cpp-v1.11.0`) | Self round-trip (including multi-shell splits); not tested on external `IfcImporter` `.frag` input |
| 🦀 Rust | `cargo add openskp` (included in `openskp`) | `to_fragments()`, `export_fragments()` | `from_fragments()`, `read_fragments()` | ✅ On [crates.io](https://crates.io/crates/openskp) (`1.11.0`) | Self round-trip (including multi-shell splits); not tested on external `IfcImporter` `.frag` input |

### Writer validation

Not every language's `.skp` writer (`create()` / `open_existing()`) is checked directly against SketchUp's C library — here is what each writer is actually verified against and what CI enforces on every writer change ([`.github/workflows/ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml)):

| Language | What the writer is checked against | Automated cross-writer CI check | Measured byte differences |
|:---|:---|:---|:---|
| ⚙️ **C++** | SketchUp's C library via [`packages/cpp/tools/check_native_skp.py`](../packages/cpp/tools/check_native_skp.py) (including `--resave` to modern VFF) + native binary invariants + self round-trip test suite | Unified reference baseline for all six classic writers across 7 scenarios in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) | Baseline (masks only random UUIDs at `0x34..0x43`, definition/instance UUIDs, and `u32` definition timestamps) |
| 🐍 **Python** | SketchUp's C library (`SketchUpAPI`, including `--resave` to modern VFF and direct VFF `create_vff()` validation) during feature development + C++'s classic writer output, byte-for-byte + self round-trip test suite | Classic `create()` asserted byte-identical to C++ across all 7 scenarios, and 2021+ `create_vff()` reference baseline for TypeScript, .NET, Rust, and Dart across 5 scenarios in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) | **0** non-GUID/timestamp bytes vs C++ (classic) |
| 📘 **TypeScript** | SketchUp's C library (`SketchUpAPI` on classic & 2021+ `createVff()` scenarios) + C++'s classic and Python's classic & 2021+ VFF writer output, byte-for-byte + self round-trip test suite | Classic `create()` asserted byte-identical to C++ across 7 scenarios, and 2021+ `createVff()` asserted entry-by-entry byte-identical to Python's `create_vff()` across 5 scenarios in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) | **0** non-GUID/timestamp bytes vs C++ (classic) and vs Python (2021+ VFF; **0** masked bytes when seeded) |
| 🚀 **.NET** | SketchUp's C library (`SketchUpAPI` on classic & 2021+ `NewVffFile()` scenarios) + C++'s classic and Python's classic & 2021+ VFF writer output, byte-for-byte + self round-trip test suite | Classic `NewFile()` asserted byte-identical to C++ across all 7 scenarios, and 2021+ `NewVffFile()` asserted entry-by-entry byte-identical to Python's `create_vff()` across 5 scenarios in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) | **0** non-GUID/timestamp bytes vs C++ (classic) and vs Python (2021+ VFF; **0** masked bytes when seeded) |
| 🎯 **Dart** | SketchUp's C library (`SketchUpAPI` on classic & 2021+ `createVff()` scenarios) + C++'s classic and Python's classic & 2021+ VFF writer output, byte-for-byte + self round-trip test suite | Classic `create()` asserted byte-identical to C++ across all 7 scenarios, and 2021+ `createVff()` asserted entry-by-entry byte-identical to Python's `create_vff()` across 5 scenarios in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) | **0** non-GUID/timestamp bytes vs C++ (classic) and vs Python (2021+ VFF; **0** masked bytes when seeded) |
| 🦀 **Rust** | SketchUp's C library (`SketchUpAPI` on RGBA opacity) + C++'s writer output, byte-for-byte (`tests/create_reference_test.rs`) + self round-trip test suite | Asserted byte-identical to C++ across all 7 scenarios in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) and `ci-rust.yml` | **0** non-GUID/timestamp bytes vs C++ |

*Floating-point trigonometry note:* `sin` and `cos` (used when writing circles, arcs, and rotations) come from each language runtime's math library (for example C's `glibc` or Windows UCRT `libm` vs JavaScript V8's FDLIBM) and can therefore differ in the last bit (`1` ULP of an IEEE-754 `double`) on some angles across languages or platforms. The cross-writer parity check in [`ci-writer-parity.yml`](../.github/workflows/ci-writer-parity.yml) allows for this by choosing rotation angles and curve segment counts whose `sin`/`cos` values round identically across the tested math libraries, so every non-random byte in the parity scenarios is still compared bit-for-bit without masking geometry floats.

## 3. What's still outstanding after 1.11.0

What remains open across languages after **1.11.0** is tracked in
[issue #285](https://github.com/iamahsanmehmood/openskp/issues/285):

| Item | Present in | Needs porting to |
|:---|:---|:---|
| Writer for 2021+ VFF files (`create_vff()` / `createVff()` / `NewVffFile()`: faces, solid/textured materials, UVs, tags, components, groups, curves, attribute dictionaries, texts/dimensions, guides, section planes, scenes/camera) | Python (`create_vff.py`), TypeScript (`create-vff.ts`), .NET (`CreateVff.cs`), Dart (`create_vff.dart`), Rust (`create_vff/`) | C++ *(plus VFF `add_image`, vertex-attached dimensions, and VFF `open_existing()`)* |
| Command-line tool (`openskp info` / `openskp convert`, [#570](https://github.com/iamahsanmehmood/openskp/issues/570), [#571](https://github.com/iamahsanmehmood/openskp/issues/571)) | Python (`cli.py`), TypeScript (`cli.ts`), Rust (`main.rs`) | .NET, Dart, C++ |
| IFC `IFCELEMENTASSEMBLY` wrapper grouping and 3-arg custom `classifier(name, layer, path)` | Python (`export/ifc.py`), Rust (`ifc_export.rs`, `to_ifc_with_path_classifier`) | TypeScript, .NET, Dart, C++ — 2-arg custom `classifier` and no `IFCELEMENTASSEMBLY` |
| Component scale-grip suppression mask (`Definition.no_scale_mask`, read + written + replayed + codegen) | C++ (`model.hpp`, `create.hpp`), Rust (`model.rs`, `create/mod.rs`) | Python, TypeScript, .NET, Dart |
| Attribute dictionaries of guide points and lines (`ConstructionPoint` / `ConstructionLine::attribute_dictionaries`, `GuideOptions`; read, written in classic files, replayed) | C++ (`model.hpp`, `create.hpp`), Rust (`model.rs`, `create/mod.rs`; also written in 2021+ files) | Python, TypeScript, .NET, Dart |
| Where a guide point was measured from (`ConstructionPoint::from_position`, `display_as_line`; 2021+ files) | C++ (`model.hpp`) | Python, TypeScript, .NET, Dart, Rust |
| Which section plane cuts: `SectionPlane.id`, `Definition.active_section_plane_id`, `Page.active_section_plane_id` ([#920](https://github.com/iamahsanmehmood/openskp/issues/920)) | Python, Rust *(2021+ files; the active plane of classic files is open everywhere)* | TypeScript, .NET, Dart, C++ |
| Writer (2021+ files): the section plane a scene cuts with (`add_scene(section_plane=...)`) | Python | TypeScript, .NET, Dart, Rust *(C++ has no writer for 2021+ files)* |
| Writer (classic files): start camera of the model (`set_camera()` / `setCamera()`, [#1005](https://github.com/iamahsanmehmood/openskp/issues/1005)) | C++ (`create.hpp`), TypeScript (`create.ts`) | Python, .NET, Dart, Rust |
| Public helpers of [#896](https://github.com/iamahsanmehmood/openskp/issues/896): `face_uv_basis` / `compute_face_uv`, `Face.uv_projection`, `layers_by_id`, `Dimension.axis`, `Instance.matrix4x4` | Python, Rust | TypeScript, .NET, Dart, C++ |
| Single-surface GLB (`single_surface`, for path tracers) | Python (`export/glb.py`, `export/instanced_glb.py`), Rust (`ParseOptions::single_surface`) | TypeScript, .NET, Dart, C++ — not scheduled yet |
| OpenUSD (`.usda`) export ([USD.md](USD.md)) | Python (`export/usd.py`), Rust (`usd_export.rs`) | TypeScript, .NET, Dart, C++ — not scheduled yet |
| Overlapping holes of one face cut as their union (TypeScript, .NET, Dart, C++ and Rust drop whole triangles by their centroid instead; `Untitled.skp` has four such faces) | Python (`_merge_overlapping_hole_loops`) | TypeScript, .NET, Dart, C++, Rust |
| Purge and repair of 2021+ files (`purge`, `repair`, [#825](https://github.com/iamahsanmehmood/openskp/issues/825), [#827](https://github.com/iamahsanmehmood/openskp/issues/827)) | Python (`purge.py`, `repair.py`), TypeScript (`purge.ts`, `repair.ts`) | .NET, Dart, C++, Rust |
| Quick check before purging (`purge_check` / `purgeCheck`, [#972](https://github.com/iamahsanmehmood/openskp/issues/972)) | Python (`purge.py`), TypeScript (`purge.ts`) | .NET, Dart, C++, Rust *(all four need `purge` first)* |
| Health report, semantic diff, quantity takeoff, `evaluate`, face graphs and point clouds, dataset builder, provenance report and `scrub` ([#731](https://github.com/iamahsanmehmood/openskp/issues/731)) | Python | TypeScript, .NET, Dart, C++, Rust — not scheduled yet ([#731](https://github.com/iamahsanmehmood/openskp/issues/731)) |

## 4. Real SketchUp file version support

**Reading:** OpenSKP reads both the modern **VFF** container (SketchUp 2021+)
and the classic **MFC `CArchive`** container (SketchUp 3–2020; SketchUp
numbering jumps from `8` directly to `2013` / header `13`, with no `9`–`12`
releases). SketchUp 3 parses on synthetic SDK-written fixtures and, since 1.8.0
(#705), on the real V3 project in every reader. Every classic version SketchUp's
own C library saves (SketchUp 4 through 2020, plus 2021+) is read across all
six ports with matching rendering-options face colours
([#533](https://github.com/iamahsanmehmood/openskp/issues/533),
[#550](https://github.com/iamahsanmehmood/openskp/pull/550)).

**Writing (`create()` and `open_existing()`):** Every port's classic writer
constructs the same **SketchUp 2017 (`{17.0.1}`)** classic MFC `CArchive`
blank document in code (`5,796` bytes; no bundled `.skp` template or byte blob)
and splices entities at the positions returned by that builder. These writers never
emit VFF (2021+) or any classic version other than SketchUp 2017 (Python's
separate `create_vff()`, TypeScript's `createVff()`, .NET's
`SkpCreate.NewVffFile()`, Dart's `createVff()`, and Rust's `create_vff()` write 2021+ VFF files from their own code-built blank
document with no bundled `.skp` template); SketchUp 2017 and every newer
SketchUp release open classic output
natively. `open_existing()`
accepts any classic MFC (pre-2021) file `parse()` reads, replays it through
`create()`, and writes a new SketchUp 2017 (`{17.0.1}`) file (rejecting VFF
2021+ inputs).

### Reader support by SketchUp version

| SketchUp version (header) | Container | Python | TS / .NET / Dart / C++ / Rust | Synthetic & SDK-written files | Real files & open gaps |
|:---|:---|:---:|:---:|:---|:---|
| **3** (`{3.0.*}`) | Classic MFC | ✅ | ✅ | **All 6 (tests):** `legacy_v3_synthetic.skp`, `legacy_v3_textured.skp` (`face_front_color`/`face_back_color` unset), `legacy_v3_curves_and_text.skp`, `legacy_v3_no_materials.skp` (#705), and `legacy_v3_def_thumbnail.skp` (rendered `CDib` definition thumbnail + non-zero inline camera, [#831](https://github.com/iamahsanmehmood/openskp/issues/831)). | ✅ Since 1.8.0 (#705): the real multi-version project's V3 save reads in every reader and matches its V6 save (definitions, faces, curves, texts; [#284](https://github.com/iamahsanmehmood/openskp/issues/284)); rendered definition thumbnails read in all 6 (#831). |
| **4** (`{4.0.*}`) | Classic MFC | ✅ | ✅ | **All 6 (tests):** `legacy_v4_synthetic.skp`, `legacy_v4_textured.skp`, `legacy_v4_image.skp`, `face_colors_v4.skp`, and `legacy_v4_def_thumbnail.skp` ([#831](https://github.com/iamahsanmehmood/openskp/issues/831)) (plus a 47-definition / 13-dimension SDK-written model checked across readers). (V4 stores no instance/group names or image paths/GUIDs.) | ✅ Real V4 cube sample, real V4 files with rendered definition thumbnails (#831), and the real multi-version project's V4 save parse with totals matching V6/2021/2025. |
| **5** (`{5.0.*}`) | Classic MFC | ✅ (SDK) | ⚠️ TS failed wild file before #831; .NET / Dart / C++ / Rust ✅ (SDK) | **All 6 (tests):** `legacy_v5_synthetic.skp`, `legacy_v5_textured.skp`, `face_colors_v5.skp`, and `legacy_v5_def_thumbnail.skp` (rendered `CDib` definition thumbnail, [#831](https://github.com/iamahsanmehmood/openskp/issues/831)) (plus the 47-definition SDK-written model). | ⚠️ The multi-version sweep's V5 save is a corrupted 0-byte file. Rendered `CDib` definition thumbnails in V5 now parse in all 6 readers (#831); the reported wild V5 file (`{5.0.262}`, `back-ref to unwalked slot 20617` on a PNG header, [#284](https://github.com/iamahsanmehmood/openskp/issues/284)) has not been re-tested directly as the file is not in this repo. |
| **6** (`{6.0.*}`) | Classic MFC | ✅ | ✅ | **All 6 (tests):** `legacy_v6_synthetic.skp`, `nesting_v6.skp`, `instance_scale_term_v6.skp`, `face_colors_v6.skp`. | ✅ Real multi-version project's V6 save parses in all published readers with identical totals. |
| **7, 8, 2013** (`{7.0.*}`, `{8.0.*}`, `{13.0.*}`) | Classic MFC | ✅ | ✅ | **All 6 (tests):** `nesting_2013.skp`, `legacy_v8_image.skp` (`CImage` GUID gated on `ver >= 14` and definition-count loop stopped at non-definition records, [#853](https://github.com/iamahsanmehmood/openskp/issues/853)); **Python, TS, .NET, Dart (tests):** `legacy_v7_synthetic.skp` (same `ver >= 14` instance-GUID gate in C++ and Rust). | ✅ Real multi-version project's V7, V8, and 2013 saves parse in all published readers with identical totals. |
| **2014–2018** (`{14.0.*}`–`{18.*}`) | Classic MFC | ✅ | ✅ | **All 6 (tests):** `arcs_2017.skp`, `nesting_2017.skp`, `legacy_text_arrows_2017.skp`, `legacy_textured_colorize_2017.skp`, `single_material_v17.skp`, `face_colors_{2016,2017,2018}.skp`, `texture_tiff_2017.skp`, `scene_capture_flags_{2015,2016,2017,2018}.skp`, `scene_hidden_entities_2017.skp`, `legacy_attribute_dictionaries_{2017,2018}.skp`, `sdk_scene_instance_paint_2017.skp`, `sdk_scene_hidden_back_uv_2017.skp`, `classic_scenes_2018.skp`, `text_labels_2018.skp`, `annotation_colors_2018.skp`, `style_transparency_{off,on}_2017.skp`. | ✅ Real multi-version project's 2014–2018 saves plus committed app-saved fixtures `capilla_quiroz_v17.skp` (`{17.0.18899}`) and `zero_material_custom_layer_v18.skp` (`{18.0.16975}`) parse in all 6. |
| **2019–2020** (`{19.0.*}`, `{20.*}`) | Classic MFC | ✅ | ✅ | **All 6 (tests):** `legacy_v2019_synthetic.skp`, `legacy_v2020_textured.skp`, `legacy_empty_2020.skp`, `arcs_2020.skp`, `nesting_2020.skp`, `sdk_saved_{2019,2020}.skp`, `sdk_saved_sections_{2019,2020}.skp`, `sdk_saved_tag_line_styles_{2019,2020,materials_2020}.skp`, `sdk_saved_textured_tag_line_styles_{2019,2020}.skp`, `face_colors_{2019,2020}.skp`, `scene_capture_flags_{2019,2020}.skp`, `scene_hidden_entities_{2019,2020}.skp`, `sdk_scene_instance_paint_2020.skp`, `sdk_scene_hidden_back_uv_2020.skp`, `style_transparency_{off,on}_2020.skp`. | ✅ Real multi-version project's 2019 and 2020 saves plus committed app-saved fixture `gondola_v20.skp` (`{20.1.235}`) parse in all 6. |
| **2021+** (`{21.*}`–`{27.*}`) | VFF (ZIP + TLV) | ✅ | ✅ | **All 6 (tests):** `arcs_2021.skp`, `nesting_2021.skp`, `scene_without_camera_2021.skp`, `instance_scale_term_2021.skp`, `face_colors_2021.skp`, `texture_{bmp,gif,tga,tiff}_2021.skp`, `scene_hidden_entities_2024.skp`, `sdk_scene_instance_paint_2021.skp`, `sdk_scene_hidden_back_uv_2021.skp`, `definition_attribute_dictionaries_2026.skp` (`{26.2.243}`), `text_labels_2027.skp`, `annotation_colors_2027.skp`, `style_transparency_{off,on}_2021.skp`. | ✅ Real multi-version project's 2021 and 2025 saves plus committed app-saved fixtures `SU_File.skp` and `Untitled.skp` parse in all 6. |

### Note on the multi-version real-project sweep ([#284](https://github.com/iamahsanmehmood/openskp/issues/284))

The real-world sweep consists of 16 saves of one 5 MB, 146-definition textured
project across SketchUp 3 through 2025; its V5 save is a corrupted 0-byte file,
leaving **15 usable files**. **14 of those 15 usable saves** (V4, V6, V7, V8,
2013, 2014, 2015, 2016, 2017, 2018, 2019, 2020, 2021, and 2025) parse in all
the Python, TypeScript, .NET, Dart and C++ readers with identical geometry and placement totals (32,982
vertices, 40,925 edges, 9,652 faces, and 150 instances; full scene-build and
export verification on that project was run in Python). The 15th, **V3**,
reads in all six readers since 1.8.0 (#705), with the same totals. If you hit an unparsed classic file in
the wild, please report it on
[issue #284](https://github.com/iamahsanmehmood/openskp/issues/284).

## Reporting a gap

If you hit a feature that behaves differently — or is missing — in one
language versus another, please
[open an issue](https://github.com/iamahsanmehmood/openskp/issues/new) with
the language, the feature, and (ideally) a real `.skp` file that reproduces
it. This page gets updated as gaps are found and closed.
