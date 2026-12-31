# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added — Rust: shadow and sun settings of the model and its scenes (#983)

- `SkpModel::shadow_info`, `ModelHeader::shadow_info` and `Page::shadow_info` read SketchUp's `ShadowInfo` (time, location, north angle, switches, light and dark) from classic and 2021+ files, as in C++ (#977).
- `DocumentOptions::shadow_info` and the `shadow_info` of `SceneOptions` and `VffSceneOptions` write it, with `create()` and `create_vff()`. A scene without its own settings gets the document's. Without the option, files are written byte for byte as before.

### Fixed — Rust: a classic file with a turned north keeps its location and shadow settings (#983)

- The shadow record stores north as one unit vector, `(sin a, cos a, 0)`. Rust read it as an angle followed by a 2D vector, so in files from SketchUp 2020 and earlier whose north is turned, `open_existing` replaced all of the file's shadow settings with the defaults.

### Added — TypeScript: `setCamera` in the classic writer (#1005)

- `create()` can set the model's start camera, the view the file opens with. `setCamera(eye, target, up?, options?)` takes the same arguments and defaults as the one of `createVff()`; the camera record it writes is byte for byte the one of C++'s `set_camera`. Scenes keep their own cameras, and files written without the call are unchanged. Not yet ported to Python, .NET, Dart and Rust.

### Fixed — TypeScript: the classic writer stores the right y axis for arcs (#1006)

- `addArc` and `addCircle` wrote `(0, radius, 0)` as the arc's y axis whatever its direction. That is only right for an arc in the XY plane whose x axis is +X; it is now `normal x xAxis`, as SketchUp stores it. Python, .NET and Dart had the same fault (#1008); C++ and Rust were already right.

### Fixed — Python: the classic writer stores the right y axis for arcs (#1008)

- `add_arc` and `add_circle` of `create()` wrote `(0, radius, 0)` as the arc's y axis whatever its direction. It is now `normal x xaxis`, as in TypeScript (#1006), C++ and Rust.

### Added — C++: attribute dictionaries on guide points and guide lines

- `ConstructionPoint` and `ConstructionLine` now have `attribute_dictionaries` (classic and 2021+ files) and `typed_attribute_dictionaries` (classic files). `GuideOptions` takes the same attribute inputs as `PolylineOptions`, and `open_existing` keeps the dictionaries it finds. Guides without attributes are written byte for byte as before. Not yet ported to the other languages.

### Added — Rust: attribute dictionaries on guide points and guide lines (#1009)

- `ConstructionPoint` and `ConstructionLine` now have `attribute_dictionaries` (classic and 2021+ files) and `typed_attribute_dictionaries` (classic files), as in C++. `GuideOptions` takes the same attribute inputs as `PolylineOptions` in both writers (`create()` and `create_vff()`), and `open_existing` keeps the dictionaries it finds. Guides without attributes are written byte for byte as before.
- `GuideOptions` is no longer `Eq` (attribute values can be floating point); it is still `PartialEq`.

### Added — Python: `purge_check` tells quickly whether purging a file is worth it (#972)

- `openskp.purge_check(src)` returns a `PurgeCheck` with `definitions`, `unused_definitions`, `unused_definition_bytes`, `unused_share` and `worth_purging(min_share)`. It finds the same unused definitions as `purge(src, dry_run=True)`, but reads only the references between definitions, not materials, tags, styles or thumbnails. Nothing is written.
- 2021+ files only, as `purge`. Not yet ported to the other languages.

### Added — TypeScript: `purgeCheck` / `purgeCheckFile` tells quickly whether purging a file is worth it (#999)

- `purgeCheck(input)` (browser and Node.js) and `purgeCheckFile(srcPath)` (Node.js) return a `PurgeCheck` with `inputPath`, `modelDataBytes`, `definitions`, `unusedDefinitions`, `unusedDefinitionBytes`, `unusedShare`, `worthPurging(minShare)`, and `toJSON()`. They find the same unused definitions as `purge(input, { dryRun: true })`, scanning only definition references and skipping materials, tags, styles, and thumbnails.
- 2021+ VFF files only, matching Python's `purge_check` (#994).

### Added — Python: scenes with a section cut in 2021+ files

- `add_scene(..., section_plane=handle)` of `create_vff()`: the plane that cuts the model in this scene, so a file can hold one plan per floor. `add_section_plane` now returns that handle. As soon as one scene has a cut, the scenes without one save "no cut"; otherwise SketchUp would keep the last cut when you switch to them. Files whose scenes name no plane are written exactly as before.
- Checked with SketchUp's own library: it names the same plane for every scene.

### Changed — All 6 languages: the folder of a texture is no longer stored in the file

- **Changed results:** a texture or image added from a path stores only its file name (`brick.png`) in the `.skp` file. Until now the whole path was written, for example `C:\Users\<name>\project\brick.png`, so every shared file showed the author's folders. The picture itself was and is embedded, so nothing is lost.
- `add_texture_material` in the classic writers (Python, .NET, Dart, C++, Rust) and in the 2021+ writers (Python, TypeScript, .NET, Dart, Rust), and `add_image`. A `filename` you pass yourself is stored unchanged, as is the `texturePath` you pass next to image bytes in TypeScript.
- Files written earlier: `openskp scrub in.skp out.skp` removes the folders.

### Fixed — Python, TypeScript, .NET, Dart and Rust: dimensions with a scalar offset in 2021+ files are no longer constrained to the X axis (#988)

- `add_dimension(p1, p2, offset)` of the 2021+ writers saved axis `1`, which measures along the frame's X axis, with a fixed frame X axis of `(1, 0, 0)`. A dimension along Y was therefore saved as one that measures its extent along X, which is 0. They now save axis `0`, as the classic writers do. Dimensions with an offset vector are written as before.

### Changed — Web viewer: the villa from the film is the sample model

- `examples/web-viewer/viewer.js` opens `samples/villa.skp` (the two-storey villa of the README film, written by OpenSKP) instead of `modern_house.skp`, seen from its garden side. `modern_house.skp` stays in `samples/`.
- Light and shadows follow the size of the loaded model: a warmer, stronger sun whose shadow area is fitted to the model, and the ground grid sits below models that reach under the ground instead of cutting through them.
- Untextured glass and water materials (by name, or with an opacity already below 1) are drawn see-through.
- Embedded mode (`?embed=1`): meshes are merged by material, clicking does not select, drawing stops while the viewer is off screen or the tab is hidden, the model does not turn for visitors who ask for reduced motion, and the page that embeds it is told with a `postMessage` (`openskp-viewer-ready`) when the model is on screen.

### Fixed — .NET and Dart: the classic writer stores the right y axis for arcs (#1008)

- `AddArc`/`AddCircle` (.NET) and `addArc`/`addCircle` (Dart) wrote `(0, radius, 0)` as the arc's y axis whatever its direction; it is now `normal x xAxis`, as in TypeScript.

### Fixed — Python: binary PLY faces of models with several primitives (#981)

- `packages/python/src/openskp/export/ply.py`: `to_ply_binary` moved the face indices on by the last primitive's vertex count instead of the current one's, so faces pointed at the wrong vertices when the counts differ. `to_ply_ascii` was not affected.

### Fixed — Rust, Python and TypeScript: classic text labels whose anchor is written inside the label

- `packages/rust/src/legacy/archive/mod.rs`, `packages/python/src/openskp/legacy.py`, `packages/typescript/src/legacy.ts`: a label anchored to an entity that nothing had referenced yet carries that entity in full, and the reader failed with "entity ref is a new object" (a label in a component definition took the whole file with it). The entity is now read in place, as a dimension's is. Not yet ported to .NET, Dart and C++.

### Fixed — Rust, Python and TypeScript: classic guide line followed by an entity written earlier

- `packages/rust/src/legacy/archive/mod.rs`, `packages/python/src/openskp/legacy.py`, `packages/typescript/src/legacy.ts`: when the first construction line of a file was followed in its list by a back-reference (an edge a face had already written), the length of the line's trailer was guessed as 0. Its bytes were then read as null list items: the file failed far from the cause, or a list ended early and lost its last entities without any error. The back-reference is now recognised. Not yet ported to .NET, Dart and C++.

### Added — C++: shadow and sun settings of the model and its scenes

- `SkpModel::shadow_info` and `Page::shadow_info` read SketchUp's `ShadowInfo` (time, location, north angle, switches, light and dark) from classic and 2021+ files; `DocumentOptions::shadow_info` and `SceneOptions::shadow_info` write it. Checked against SketchUp 2026's own library in both directions.
- Fixed: `open_existing` dropped all of a classic file's shadow settings when its north was turned. The record stores north as one unit vector, not as an angle and a vector.

### Fixed — Python: a classic file with a turned north keeps its location and shadow settings (#983)

- The shadow record stores north as one unit vector, `(sin a, cos a, 0)`. Python read it as an angle followed by a 2D vector, so in files from SketchUp 2020 and earlier whose north is turned, `openskp.open_existing` replaced all of the file's shadow settings with the defaults, and `provenance_report` and `openskp info --provenance` did not list the stored location.
- `openskp.scrub` with `location` wrote the north `(0, 0, 1)`, a vector pointing straight up, into classic and 2021+ files. It now writes `(0, 1, 0)`, north angle 0.

### Fixed — Python and Rust: scenes of files saved by SketchUp 2017

- `packages/python/src/openskp/legacy.py`, `packages/rust/src/legacy/pages.rs`: files saved by SketchUp 2017 lost all their scenes when these carry every bit of `PAGE_USE_ALL` (`0xFFF`), as the ones Enscape makes do. Bits `0x400` and `0x800` are now accepted (they add no section), and the pid bytes are read although the file declares schema 12 for `CViewPage` and 1 for `CSkpStyle`.

### Added — Rust: streaming definition visitor API (#950)

- `parse_skp_streaming` / `SkpVisitor` / `ModelHeader`: streams each `7C15` component definition (and the root definition) from annotation-free 2021+ VFF files, materialising and dropping one `Definition` at a time. Classic MFC files (SketchUp 3–2020) and VFF files containing `5BCC` dimension or `55F0` text annotations still use the buffered `SkpModel` path, then deliver the same values to the visitor.

### Changed — Rust: compact internal LegacyValue to 48 bytes (#950)

- `packages/rust/src/legacy/value.rs`: replaced the flat 888-byte internal `LegacyValue` struct with a 48-byte `enum` on 64-bit. The common mesh kinds (`Vertex`, `Edge`, `EdgeUse`, `Loop`, `Curve`) stay inline and rarer/larger classes keep their fields in a boxed `LegacyRich`, with no public API or behavioural change.

### Fixed — GLB textures were upside down in TypeScript, .NET, Dart, Rust and C++ (#954)

- **Changed results:** the GLB writers (`toGLB` / `toInstancedGLB`, `ToGlb` / `ToInstancedGlb`, `toGlb` / `toInstancedGlb`, `to_glb` / `to_instanced_glb`, `to_glb` / `to_instanced_glb` in C++) now write `TEXCOORD_0` as `(u, 1 - v)`. glTF's V runs down from the image's top-left corner and SketchUp's runs up, so textures were shown upside down in glTF viewers. Python's GLB export, which goes through trimesh, already did this, and the scenes themselves (`uvs`) are unchanged in every language.

### Added — Dart: complete SketchUp 2021+ (VFF) writer, VFF reader parity, and 5-way VFF parity CI (#285)

- Completed the native SketchUp 2021+ (VFF) writer in Dart (`packages/dart/lib/src/create_vff.dart`, `packages/dart/lib/src/vff_writer/template.dart`, `uv.dart`, `jpeg_average.dart`):
  - Added PNG and 8-bit baseline/extended/progressive JPEG textured materials (`addTextureMaterial`, `addTextureMaterialBytes`) with pure-Dart Pillow-compatible average RGB decoding (including 16-bit non-interlaced greyscale PNG `v >> 8` handling, libjpeg ISLOW integer IDCT, triangle chroma upsampling, and 178M-pixel cap) and per-face positioned UV pin matrices (`frontUv`, `backUv`, `VffUvPair`).
  - Added true `CCurve` / `CArcCurve` curves (`addCircle`, `addCircleCurve`, `addArc`, `addPolyline`, `VffCurveHandle` holes, shared-edge run splitting, and O(1) edge-table lookup), typed attribute dictionaries across model, solid/textured materials (`material.xml` `<n0:AttributeDictionaries>` with CDATA `]]>` splitting), layers, faces, circles, definitions, instances, and groups (`setModelAttributes`, `attributes`, `attributeDicts`, `typedAttributeDicts` covering all 10 value types), leader and HUD texts (`addText`), linear dimensions (`addDimension` with scalar offset or 3D `offsetVector` and custom text override), construction lines and points (`addConstructionLine`, `addConstructionPoint`), section planes (`addSectionPlane`), scenes (`addScene`), and the model start camera (`setCamera`).
  - Fixed Dart's 2021+ VFF reader (`packages/dart/lib/src/tlv.dart`, `geometry.dart`, `pages_dimensions.dart`) to read 2021+ section planes (`9313` -> `5C44`), 2021+ dimension text overrides (`59D8` -> `59D9`), and `material.xml` `<n0:AttributeDictionaries>`.
  - Added Dart to the 2021+ VFF cross-writer byte parity check in `.github/workflows/ci-writer-parity.yml` (now 5-way: Python == TypeScript == .NET == Rust == Dart across all 5 scenarios, 0 masked bytes when seeded, 0 non-GUID/timestamp diffs when unseeded), added `packages/dart/test/create_vff_part2_test.dart`, and updated `docs/LANGUAGE_PARITY.md`, `ROADMAP.md`, and `packages/dart/README.md`.
- Added root-level `VffBuilder.add_group_instance` in Python (`packages/python/src/openskp/create_vff.py`) and Rust (`packages/rust/src/create_vff/builder.rs`), matching Dart, .NET, and TypeScript (and classic `SkpBuilder.add_group_instance` in all six languages).
- Fixed both Python writers (`packages/python/src/openskp/create.py`, `create_vff.py`, `_vff_writer/tlv.py`, `_vff_writer/template.py`, `_vff_writer/uv.py`) so huge or overflowing coordinates, normals, rotation axes, curve points, UV pins, and `AttrFloat` values (e.g. `1e300`) raise `SkpWriteError` instead of raw `OverflowError` or silently writing non-finite/zero normals (with matching finite-length guards in Dart's `create.dart` and `create_vff.dart`).

### Fixed — All 6 languages: classic JPEG `CDib` thumbnails

- Classic (pre-2021) SketchUp 6+ `CDib` records carrying JPEG data (`subtype == 1`) append a trailing 4-byte `u32` quality value (for example `90` / `0x5a` or `70` / `0x46`), whereas SketchUp 3–5 and PNG/TIFF/TGA payloads omit it. All six classic readers (Python, TypeScript, .NET, Dart, C++, and Rust) now consume that `u32` inside the `CDib` reader itself (including `CThumbnail` and `CViewPage` thumbnails), rather than only hiding it inside material texture blocks.
- `classic_scenes_2018.skp` now reads with `unread_root_entities == 0` (6 faces, 12 edges, and 1 guide line matching SketchUp's C API) instead of misreading the leftover `90` as the root entity count (`unread_root_entities == 65`).

### Changed — Rust viewer: drop the parsed model before building the scene (#285)

- `packages/rust/viewer/src/lib.rs`: `convert()` now extracts a small `ViewerMetadata` (version, units, stats, layers, camera, pages) from `parse_skp()` and drops the full `SkpModel` before calling `build_scene()`, avoiding holding both the DOM and the baked scene at the same time. `load()` releases the previous `OUTPUT` before parsing the next file, and `pack()` consumes the `Scene`, copying each texture / primitive and freeing its vectors as it goes, and writing loose-edge lines straight into the binary blob instead of through a temporary `Vec<f32>`. On `wasm32` this reduced measured linear-memory high-water marks from `e853025`: 216.99 -> 129.11 MB (-40.5 %, `coedge_orientation_regression.skp`), 40.96 -> 27.79 MB (-32.2 %, `gondola_v20.skp`), 4.06 -> 3.60 MB (-11.3 %, `capilla_quiroz_v17.skp`).
- Pre-sized the viewer JSON string, binary blob and line-layer string from the scene; golden-hash tests pin the exact JSON/binary output for layers, scenes and textured fixtures, and a two-load test checks the published output is replaced cleanly.

### Changed — Rust: pre-size the scene builder's buffers (#285)

- `packages/rust/src/face_groups.rs`: each group's vertex, UV, normal, triangle, back-triangle and dedupe-map buffers are reserved from the face's triangle count as it is added, and the per-loop scratch vectors from their co-edge counts, instead of growing from empty. Build-time `GroupBuilder`s carry the dedupe `HashMap` and convert to `Group` (dropping the map and shrinking spare capacity) before the scene builder allocates primitives.
- `packages/rust/src/scene_build.rs`: face groups are consumed in order and their source buffers are freed as soon as each primitive is filled, without an intermediate world-position `Vec`; primitives / child nodes / curve sets are reserved up front, each primitive takes its back-triangle buffer instead of cloning it, and the `RawParsed` is dropped as soon as the bake finishes. On `coedge_orientation_regression.skp` the native `build_scene` peak fell from 118.36 MB to 87.57 MB (-26.0 %) and cumulative allocations from 649.45 MB to 520.96 MB.

### Changed — Rust: stream VFF definition records over TLV spans and shrink RawFace (#285)

- `packages/rust/src/internal/geometry.rs`: the collectors (`collect_definitions`, `collect_geometry`, `collect_layers_with_styles`, `collect_line_styles`, `collect_material_ids`, `collect_model_attribute_dictionaries`, `find_node`, `entity_id`, `guide_drawbase`) are one generic implementation over a `TlvView` trait, implemented both by parsed `&TlvNode` nodes and by a non-allocating `SpanNode` view over the `model.dat` buffer. Top-level `7C15` definition records take the span path, so one 6.8 MB / 22,637-face definition no longer materialises a 552,814-node `TlvNode` tree (about 43 MB); the span walk keeps the `MAX_TLV_DEPTH` (64) bound of `parse_tlv_recursive`, checks record bounds overflow-safely, and `scan_vertex_positions` / `find_page_node` in `pages_dimensions.rs` are generic over the same view.
- `packages/rust/src/internal/core.rs`: `7C15` records use the span view with checked `usize` conversions, and `pages_dimensions::has_vff_annotations` skips building the vertex-position index (43,469 hex strings on the sample model) unless the model holds a `5BCC` dimension or `55F0` text record.
- `packages/rust/src/internal/mod.rs`, `legacy/mod.rs`, `internal/build_model.rs`, `face_groups.rs`: `RawFace` now groups its rare UV payload (`RawFaceUv`) and attribute payload (`RawFaceAttrs`) into one boxed option each, stores single-loop faces as `FaceLoops::Single(Vec<CoEdge>)` (promoting to `Multi` only with holes), and resolves VFF `Face::layer` from `layer_id` in `build_model` instead of allocating a layer string per face — shrinking `RawFace` from 408 to 136 bytes while keeping the public `Face` unchanged.
- Native measurements on `coedge_orientation_regression.skp` (5.5 MB, 43,623 faces): `parse_skp` peak 116.85 -> 65.70 MB (-43.8 %), `build_scene` peak 118.36 -> 87.57 MB (-26.0 %), `convert` peak 182.28 -> 87.57 MB (-52.0 %).

### Added — Rust: closer to the Python package

Rust has outgrown the C++ package it was ported from, so Python is now its reference. Checked against
Python's output on the 125 sample files of the repository.

- **`openskp` command:** `cargo install openskp`, then `openskp info model.skp` (`--json`) and
  `openskp convert model.skp out.glb` (`--textures`, `--instanced`, `--single-surface`, and
  `--latitude` / `--longitude` / `--heading` for `.kmz`), for the same ten formats as Python.
- **OpenUSD:** `to_usda` / `export_usd` for a baked scene, `to_usda_instanced` / `export_usd_instanced`
  for one that keeps its components as shared prototypes.
- **IFC element assemblies:** a named group or component that holds others becomes an
  `IfcElementAssembly` with its parts aggregated under it. `to_ifc_with_path_classifier` takes a
  classifier that also receives the element's path.
- **Single-surface scenes:** `ParseOptions::with_single_surface(true)` writes each face once,
  double-sided, with the front's paint, for path tracers.
- **Names and descriptions:** `SkpModel::name`, `SkpModel::description` and `Definition::description`,
  and `InstancedNode::definition_attribute_dictionaries`.
- **Geometry helpers (#896):** `face_uv_basis`, `compute_face_uv`, `Face::uv_projection` and
  `uv_projection_back`, `Dimension::axis`, `Instance::matrix4x4`, and the `transforms` module.

### Changed — Rust: materials in file order

- `SkpModel::materials` is in the order the file stores the materials, as in Python, instead of sorted by
  name. Code that looks a material up by its id or name is not affected.

### Added — C++: the from position of a guide point

- `ConstructionPoint::from_position` is the point the Tape Measure measured a guide point from,
  read from the `6E42` block, and `ConstructionPoint::display_as_line` is the `6F42` flag, set when
  SketchUp draws a dashed leader back to it. Points made without one, such as those Ruby's
  `add_cpoint` makes, have a zero from position and a clear flag. VFF files only; the other
  readers and the writers don't carry them yet.

### Added — Rust: the package is on crates.io

- `cargo add openskp`. 1.11.0 is its first version there; it is the same code as the other 1.11.0 packages.
  Versions 0.1 to 0.5 of that crate name were a different project, now called skpwright.

### Changed — Instanced exports leave out hidden groups and components (all 6 languages)

- **Changed results:** `instanced_glb.export` / `toInstancedGLB` / `ToInstancedGlb` / `toInstancedGlb` /
  `to_instanced_glb` (and `openskp convert --instanced`), Fragments export (`to_fragments` / `toFragments` /
  `ToFragments`), and OpenUSD instanced export (`to_usda` / `to_usda_instanced`) now leave out hidden
  `InstancedNode` placements (`hidden == true`) and everything below them by default, matching flat
  `build_scene()` / GLB export. Meshes, prototypes, materials, and textures used only by hidden nodes are no
  longer written to the output file. Files without hidden placements stay byte-for-byte identical, and
  `build_instanced_scene()` itself stays unchanged (still carrying every node with its `hidden` flag).
- Pass `include_hidden=True` (Python, C++ `InstancedGlbOptions::include_hidden` / `to_fragments(..., include_hidden=true)`,
  Rust `InstancedGlbOptions::with_include_hidden(true)` / `FragmentsExportOptions::with_include_hidden(true)` /
  `UsdOptions { include_hidden: true, .. }`), `includeHidden: true` (TypeScript, Dart), or
  `IncludeHidden = true` / `includeHidden: true` (.NET) to keep the previous output with hidden placements included.

### Fixed — TypeScript: classic files with a radial dimension stopped reading at it (#956)

- `packages/typescript/src/legacy.ts`: a `CDimensionRadial` record ("no reader for class CDimensionRadial") ended the root entity list, so everything after it was lost. The reader now walks the record, including its font and the arc edge SketchUp may write inline. Radial dimensions are not added to `dimensions`. Not yet ported to the other languages.

### Added — TypeScript: `addEdges()` in the classic writer (#957)

- `create()` and component definitions: `addEdges(points, { closed, layer, hiddenEdges, softEdges, smoothEdges })` writes straight edges with no face and no curve. Edges written before a face are reused by it in either direction and keep their layer and flags. Read back with SketchUp's own library. Not yet ported to the other languages.

### Fixed — TypeScript: classic definitions ending in a construction line (#961)

- `packages/typescript/src/legacy.ts`: when a component definition's last entity was a construction line, its relationship count could be taken for padding after the guide, and the file failed with "definition list misaligned". The reader now checks for a relationship list before guessing the next tag. Not yet ported to the other languages.

### Fixed — TypeScript: classic layers whose colour material has attributes (#962)

- `packages/typescript/src/legacy.ts`: a layer's colour material can carry its own attribute dictionary, and the reader then failed with "expected a string record". It now reads the layer's hidden flag and the material's attribute container and ID exactly, instead of scanning up to eight bytes for the material's name. Not yet ported to the other languages.

## [1.11.0] — 2026-12-16 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.10.0):
>
> - **Loose edges far from the origin are back in place.** In instanced scenes, the loose edges of a part
>   drawn more than 100 m from its own origin landed the whole distance away from its faces. All six
>   languages are fixed (#834). If you draw `curve_resources` with 1.9.0 (Python) or 1.10.0, please update.
> - **Scenes in classic files from every language.** The classic writer's `add_scene`, a saved camera with
>   hidden tags, is now in TypeScript, .NET, Dart and Rust too, byte for byte the same as Python and C++
>   (#285).
> - **Dart writes SketchUp 2021+ files.** `createVff()` covers faces and holes, solid materials, tags,
>   components and groups. Textures, curves, attributes, texts, dimensions, guides, section planes and
>   scenes follow (#285).
> - **GLB for path tracers (Python):** `single_surface=True`, or `--single-surface` on `openskp convert`,
>   writes each face once, double-sided, so that renderers such as Blender Cycles do not hit two surfaces
>   in the same place.
> - **Layer ids in Rust:** `Layer.id`, `layers_by_id()` and `layer_by_id()` turn the layer id of a face or
>   edge into its layer (@ultracat in #934). Thank you!
>
> **Upgrade notes.** Most code needs no change:
>
> - *Instanced scenes (all six languages):* the points in `curve_resources` of a definition more than
>   100 m from its own origin are now relative to the new field `origin` (`Origin` in .NET), as its mesh
>   already was. The node matrices include that offset, so code that places the points with the node's
>   matrix is right without a change. Remove any correction you added for it. Everything nearer than
>   100 m, and `build_scene()`, gives the same numbers as before.
> - *Python:* the scene thumbnail inside classic files written with `add_scene` is now the same 120 bytes
>   on every system; before, Python 3.14 on Windows wrote a shorter one.
> - *Rust:* `Layer` and `InstancedCurveResource` have a new field each; code that builds them field by
>   field has to name it. *C++ and .NET:* recompile.

### Fixed — All 6 languages: loose edges of parts drawn far from their own origin in the instanced scene (#834)

- Since 1.9.0 in Python, and 1.10.0 in the other languages, the instanced scene stores the mesh of a definition more than 100 m from its own origin relative to an offset, and the matrix of the nodes that place it includes that offset. The loose edges of the same definition are placed by the same matrix but were still stored relative to the definition's own origin, so they landed the whole offset away from the faces. Their points, and the points of their arcs, are now relative to the same offset.
- `InstancedCurveResource` has a new field `origin` (`Origin` in .NET): the offset its points are relative to, the same value as `InstancedNode.mesh_origin` on the nodes that place it, and zero for everything closer than 100 m.
- **Changed results:** `curve_resources` of definitions more than 100 m from their own origin, and of geometry loose in the model more than 100 m out. Everything else, and `build_scene()`, is unchanged.
- Added `far_loose_edges_2017.skp` and the same test in all six languages: every loose edge and arc of the instanced scene is where `build_scene()` puts it.

### Added — Rust: layer ids on the model (`Layer.id`, `layers_by_id()`, `layer_by_id()`) (#933, #896)

- `Layer` gains `id: Option<EntityId>`, the layer id that `Face::layer_id`, `Edge::layer_id` and the other entities' layer ids name, and `SkpModel` gains `layers_by_id()` and `layer_by_id(id)`, matching Python's `Layer.id` and `SkpModel.layers_by_id`. Before this a Rust caller could not turn a layer id into its layer: the table was private.
- Same rule as Python: a layer's first id is its `id`, a name that only the id table holds still becomes a layer, and on 2021+ files the reader's fallback id `1 → Layer0` does not replace the default layer's own id. Checked against Python on all 264 `.skp` fixtures of the repository: same layers, same order, same ids.

### Fixed — Python: use fixed 120-byte PNG constant for classic scene thumbnails

- Replaced runtime `zlib.compress()` in `openskp.create._scene_thumbnail_png()` with the exact fixed 120-byte 64×32 plain light-grey RGB PNG constant carried by C++, TypeScript, .NET, Dart, and Rust so classic writer scene bytes stay deterministic across zlib builds (such as zlib-ng in Python 3.14 on Windows, which previously compressed the thumbnail to 115 bytes).

### Added — TypeScript, .NET, Dart, and Rust: classic writer scenes (`addScene` / `AddScene` / `add_scene`) (#285)

- Ported classic v17 `CViewPage` scene writing (`add_scene`, camera + hidden tags + document rendering/style options + 6-byte escape refs past slot `0x7FFF`) to TypeScript (`SkpBuilder.addScene`), .NET (`SkpBuilder.AddScene`), Dart (`SkpBuilder.addScene`), and Rust (`SkpBuilder::add_scene` + `SceneOptions`), matching Python's `openskp.create` and C++'s `SkpBuilder::add_scene` options and validation errors.
- Aligned C++'s `CViewPage` placeholder thumbnail PNG (64×32 RGB PNG), 255-UTF-16-unit scene name check, and zero layer-handle rejection with Python and the four ports so all six classic writers achieve 0-byte-diff parity on scenes.
- Added the 6-language classic `scenes` scenario to Writer Parity CI (`.github/workflows/ci-writer-parity.yml`), verified with 0 non-GUID/timestamp byte differences across all six classic writers and read back with SketchUp 2025's C API (`SketchUpAPI.dll`: scene names, cameras, and hidden layers).

### Added — Dart: SketchUp 2021+ (VFF) writer core (`createVff`, `buildBlankVff`) (#285)

- Added the core native SketchUp 2021+ (VFF) writer in Dart (`createVff`, `VffBuilder`, `VffComponentDefinitionBuilder`, `VffGroupBuilder`, `buildBlankVff`, `BlankDocumentVff`, `computeIntegrityWord`, `readStoredIntegrityWord`, `checkIntegrity`), ported from `openskp.create_vff` / `_blank_document_vff` / `_vff_writer`:
  - Constructs the empty 2021+ VFF container completely in code (`packages/dart/lib/src/blank_document_vff.dart`, `packages/dart/lib/src/vff_writer/tlv.dart`, `packages/dart/lib/src/vff_writer/archive.dart`) with no bundled `.skp` blob or rendered SketchUp thumbnail, computing the SketchUp 2025/2026 header integrity word and deterministic ZIP layout.
  - Supports planar faces (with vertex/edge deduplication, holes with opposite-winding normalization, front/back materials, layers, hidden faces, soft/smooth/hidden edges, and `autoTriangulate`), solid materials (including RGBA alpha-to-opacity conversion, explicit opacity override, and SketchUp folder sanitization/truncation/collision rules), tags/layers (case-insensitive deduplication and `Layer_<name>/material.xml`), reusable component definitions (`alwaysFacesCamera`, `shadowsFaceSun`, explicit/seeded GUIDs, `#N` rename-on-collision), instances, root and nested groups, `setGuid`, `setDocumentOptions`, and extending existing 2021+ VFF templates (with untrusted ZIP size, ratio, and bounded raw-inflate guards).
  - Verified byte-for-byte parity on uncompressed ZIP entries and 69-byte headers against Python's `build_blank_vff()` and `create_vff()` across blank, basic box/components, holes/nested groups, and real SketchUp 2026 template-extension scenarios, and verified all generated files plus 27 extended 2021–2027 repository fixtures open cleanly via SketchUp 2025's C API (`SUModelCreateFromFile`). Textures, curves, attribute dictionaries, texts, dimensions, guides, section planes, scenes, and CI writer parity follow in part 2.

### Added — Python: single-surface GLB export option (`single_surface=True` and `--single-surface`)

- Added `single_surface: bool = False` to `openskp.export.glb.export()` and `openskp.export.instanced_glb.export()`, and `--single-surface` to `openskp convert ... .glb`.
- When enabled, every SketchUp face (unpainted, one-side-painted, or two-side-painted) is written once with its front side's material/colour/UVs and `doubleSided: true` instead of emitting a coplanar single-sided back copy, preventing ray self-intersection in path tracers such as Blender Cycles; where front and back have different paint or texture placement, the front side wins (and back-only materials/textures are omitted).
- When off (the default), both flat and instanced GLB output stay byte-for-byte unchanged.
- Added regression tests (`packages/python/tests/test_glb_single_surface.py`) verifying exact real triangle counts, `doubleSided: true`, front-wins material/UV/texture selection, zero coincident triangles across flat, mirrored, and instanced exports and repository fixtures, outward mirrored signed volume, default byte-for-byte invariance, and CLI validation.

## [1.10.0] — 2026-12-16 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.9.0):
>
> - **Two faults of 1.9.0 are fixed.** Some files from before 2021 failed to open or lost most of their
>   model (found and explained by @Osinvietnam in #923, all six languages), and components nested inside
>   one with geometry more than 100 m from its origin landed in the wrong place (#903, Python). If you
>   read classic files with 1.9.0, please update.
> - **Mirrored components face the right way everywhere.** `build_scene()` and every export made from it
>   now turn the triangles and normals of mirrored components outwards in all six languages.
> - **Far from the origin, millimetres stay** in all six languages; 1.9.0 had it in Python only (#834).
> - **Hidden lines stay hidden.** Loose edges hidden in SketchUp no longer show up in scenes, in all six
>   languages; hidden faces already behaved this way (#926).
> - **Section planes.** Python and Rust tell which plane cuts, for the model and for each scene, and Rust
>   reads the section planes of 2021+ files (@ultracat in #921 and #922, #920).
> - **OpenUSD export (Python):** `openskp convert model.skp out.usda`, with components as shared
>   prototypes and no `pxr` needed (#731).
> - **For machine learning and generated models (Python, #731):** a face adjacency graph, seeded labelled
>   point clouds, and `openskp evaluate`, which measures a generated model by itself or against a
>   reference.
> - **Python public API:** texture coordinates and projection vectors of faces, tags by id, the axis of a
>   dimension, and 4×4 instance matrices (#896).
> - **More files read right:** 2019 and 2020 files with more than 32,766 objects and line styles (#514),
>   and classic faces that carry several texture positions.
> - **Faster writers:** tens of thousands of separate lines take about a second in Python instead of
>   minutes, and the other languages gain too.
> - **Web viewer:** "Check & Clean" looks for damage and unused content in 2021+ files up to 50 MB, in the
>   browser, and faces painted on one side only show the right paint.
> - A Spanish README by @Cdddo (#913), and a smaller public surface of the Rust crate by @vantruong-dang
>   (#887). Thank you all!
>
> **Upgrade notes.** Reading code rarely has to change, but results differ:
>
> - *Mirrored and unevenly scaled components (Python, TypeScript, .NET, Dart):* `build_scene()` gives
>   mirrored ones the opposite triangle order, and both corrected normals. Remove any workaround that
>   flipped them.
> - *Far from the origin (TypeScript, .NET, Dart, C++, Rust):* meshes more than 100 m away store positions
>   relative to `origin`; add it back, or use the `worldPositions` / `WorldPositions` / `world_positions`
>   helper. Instanced scenes already carry it in the node matrices. Models nearer than 100 m give the same
>   GLB bytes as before.
> - *Hidden loose edges (all six languages):* left out of `curve_sets`, `curve_resources` and IFC export
>   unless you ask for hidden things with `include_hidden` / `includeHidden` / `IncludeHidden`.
> - *Classic faces with several texture records:* the first one counts, as in SketchUp.
> - *Python without `mapbox_earcut`:* concave faces and faces with holes are now filled correctly.
> - *Rust:* modules that were hidden from the documentation are private now; structs built field by field
>   have new fields. *C++ and .NET:* recompile.

### Fixed — All six languages: eliminate O(N²) edge-table copy in `add_polyline` / `add_curve_edges` (2021+ VFF and classic writers)

- Removed the per-call full copy of the existing edge table (`simulated` / `sim_edges`) in VFF `add_curve_edges` (Python, TypeScript, .NET, Rust) and classic `write_edge_chain` (Python, TypeScript, .NET, Dart, C++, Rust), tracking only edges added within the current call while querying the existing edge map directly (plus a fast path for single-segment 2-point polylines, which cannot form a curve run).
- Python VFF 44,700 2-point polylines dropped from ~346 s to 1.18 s (4,900 lines: 2.39 s → 0.11 s); TypeScript VFF 4,900 lines dropped from 0.72 s to 0.10 s, .NET VFF from 0.43 s to 0.038 s, Rust VFF from 0.21 s to 0.039 s, and classic multi-segment polylines sped up 5x–51x across all six languages, with byte-identical `.skp` output verified before and after.

### Fixed — Python, .NET, and Dart: mirrored-component triangle winding and inverse-transpose normals in `build_scene()`

- Fixed `build_scene()` in Python (`packages/python/src/openskp/scene.py`), .NET (`packages/dotnet/OpenSkp/Scene.cs`), and Dart (`packages/dart/lib/src/scene.dart`) to flip baked triangle winding (`indices[1] <-> indices[2]`) when the accumulated instance transform has negative determinant (`det < 0`) and to transform vertex normals by the signed cofactor matrix (inverse-transpose), matching C++ (`scene.cpp`), Rust (`scene_build.rs`), and TypeScript (#915).
- Verified every baked exporter (STL ASCII/binary, OBJ, PLY ASCII/binary, GLB, DAE, KMZ, IFC4/IFC2x3, DXF polyface/3dface, plus baked USD in Python) emits outward-wound faces and outward normals for mirrored components without double-flipping, while loose edges, UVs, and `build_instanced_scene()` stay unchanged.
- Added regression tests covering plain, mirrored-X, mirrored-Z, stretched, mirrored-and-stretched (including sloped-wedge inverse-transpose checks), double-mirrored through a parent, and single-mirrored through a parent placements plus all baked exporters in Python (`test_mirrored_component_winding.py`), .NET (`MirroredComponentWindingTests.cs`), and Dart (`mirrored_component_winding_test.dart`), and updated the instanced-scene test flatten helpers (`test_instanced_scene.py`, `InstancedSceneTests.cs`, `instanced_scene_test.dart`) to match glTF's mirrored winding convention.
- **Changed results:** `build_scene()` (and all baked exporters reading it) in Python, .NET, and Dart now emit outward-wound triangles (positive signed volume) and cofactor-transformed normals on mirrored (`det < 0`) and non-uniformly scaled instances, bringing all six languages into agreement; unmirrored uniform-scale meshes, loose edges, UVs, and `build_instanced_scene()` are unchanged.

### Fixed — All six languages: accept object back-references in classic top-level definition lists (#923)

- Updated `_definition_starts_at` / `definitionStartsAt` / `DefinitionStartsAt` / `definition_starts_at` across Python (`legacy.py`), TypeScript (`legacy.ts`), .NET (`Legacy.cs`), Dart (`legacy.dart`), C++ (`legacy.cpp`), and Rust (`legacy/archive.rs`) to also accept an MFC object back-reference (`u16` in `1..0x7FFE`, or `0x7FFF` followed by a `u32` with its high bit clear, translated through burn bands) whose store-map slot already holds a `CComponentDefinition` object.
- Prevents the #853 overstated-definition-count guard from breaking out early when a pre-2021 file lists a previously serialized nested component definition as a back-reference in the top-level definition list (which previously caused `implausible root entity count` failures or silently truncated root entities), while preserving overstated-count handling (#853) and leaving all existing fixtures unchanged.
- Added SketchUp 7 back-reference (`legacy_v7_def_backref.skp`) and overstated-count (`legacy_v7_def_overcount_r12.skp`) fixtures and regression tests (including the `0x7FFF + u32` big-index form) across all six languages.

### Fixed — All six languages: omit hidden loose edges from scenes by default

- Gave hidden loose edges (edges carrying SketchUp's `Hide` flag, bit `0x01`) the same visibility rule as hidden faces in `build_scene` (`curve_sets`) and `build_instanced_scene` (`curve_resources`) across Python, TypeScript, .NET, Dart, C++, and Rust: omitted by default and included when `include_hidden` / `includeHidden` / `IncludeHidden` is set (and downstream IFC export and the Rust WASM viewer follow automatically via `curve_sets`; visible, soft, and smooth non-hidden loose edges are unchanged, and TypeScript's opt-in `respectEdgeVisibility` continues to filter `soft`/`smooth` as well).
- **Changed results:** `Scene.curve_sets`, `InstancedScene.curve_resources`, and IFC `IfcAnnotation` exports omit hidden loose edges by default (`gondola_v20.skp`: 371 of 4,105 definition-level loose edges and 5,130 of 57,250 baked runs; `capilla_quiroz_v17.skp`: 19 of 20); pass `include_hidden=True` / `includeHidden: true` / `IncludeHidden = true` to include them. Visible loose edges are unchanged.

### Fixed — All six languages: use the first `CFaceTextureCoords` record on classic faces

- Stopped after the first `CFaceTextureCoords` child in a classic (pre-2021) face's attribute container across Python, TypeScript, .NET, Dart, C++, and Rust (`legacy.*`), matching SketchUp's C library and our 2021+ VFF reader instead of overwriting with trailing duplicate texture coordinate records.
- **Changed results:** texture positions (`uv_transform`, `uv_transform_back`, `uv_projected`, `uv_projected_back`, and in Python `uv_projection`/`uv_projection_back`) change for pre-2021 faces that carry more than one `CFaceTextureCoords` record.

### Added — Python: public UV, projection vector, tag-by-id, dimension axis/unresolved, and 4x4 instance-matrix APIs (#896)

- Exported `face_uv_basis`, `compute_face_uv`, and `instance_matrix_to_4x4` from `openskp` and `openskp.transforms` (alongside `UV_VERTICAL_TOLERANCE`), plus `Instance.matrix4x4` to convert SketchUp's 13-element instance matrix into a 16-element column-major 4×4 matrix compatible with `openskp.transforms.{transform_point, multiply_matrices}`.
- Added `Face.uv_projection` and `Face.uv_projection_back` (3-D projection direction vectors for projected/draped textures) and populated `Face.uv_projected` / `Face.uv_projected_back` for both 2021+ VFF (`DC05 -> ... -> 1027 -> 1127/1227 -> 1327 -> 1427/1627`) and classic pre-2021 (`CFaceTextureCoords` floats `[9:12]` / `[21:24]`) files.
- Added `Layer.id` and `SkpModel.layers_by_id` (mirroring `Material.id` and `SkpModel.materials_by_id`) so `Face.layer` and `Edge.layer` integer IDs resolve directly through the public typed model.
- Added `Dimension.axis` (linear-dimension axis constraint: VFF tag `5BD1` and classic `CDimensionLinear` axis word — `0` unconstrained, `1` plane X, `2` plane Y) and `Definition.unresolved_dimension_count` / `SkpModel.unresolved_dimension_count` tracking linear dimensions whose endpoints could not be resolved.
- Kept all existing private helper symbols and `SkpFile._parsed` keys working unchanged for backwards compatibility with downstream add-ons.

### Added — Python: which section plane cuts, for the model and for each scene (#920)

- Added `SectionPlane.id`, the plane's persistent entity id: 2021+ VFF files keep it in the plane's `5C44` record (`D007 > DC05 > DE05`), classic files as the plane's persistent id. `Page.hidden_entity_ids` lists it when a scene hides the plane.
- Added `Definition.active_section_plane_id`, the plane that cuts these entities, read from tag `1394` next to the `1393` plane pool (what the VFF writer writes as `T_ACTIVE_SECTION`). `None` in classic files for now.
- Added `Page.active_section_plane_id`, the plane a scene makes the active cut, read from tag `7151` of the scene's `7148` record in the same (u8 length, var-int id) runs as `714B`; `None` when the scene turns on no plane, and in classic files for now.
- Checked on SketchUp's own `genuine_annotations_2025.skp` ("Section A" active) and `genuine_scenes_2025.skp` (empty `7151`), and on a user's SketchUp 2027 file with one scene per floor, each turning on its own plane.

### Fixed — Python: prune empty subtrees and cycle-memoise DAG walks in `openskp.evaluate_model` (#731)

- `_extract_world_triangles`, `_compute_world_bounds`, `_count_placed_instances_and_reuse`, `openskp.sample_point_cloud`, and `openskp.quantities` now prune subtrees with zero visible faces/triangles/vertices via `O(|defs| + |insts|)` reverse-graph reachability and memoise cyclic/diamond subgraphs cleanly (retaining `desc_visited` ancestor guards whenever any loop was blocked below a definition), preventing exponential slowdowns on deeply nested empty/hidden doubling chains while preserving exact ancestor-guarded results on looped component graphs.

### Added — Rust: 2021+ section planes, and which plane cuts for the model and for each scene (#920)

- The Rust reader read no 2021+ section plane: the `9313` plane pool and its `5C44` planes were not parsed as containers, so `Definition::section_planes` was empty for every VFF file (the Python reader has read them since the start). `packages/rust/src/internal/bytes.rs` now descends into both, and `collect_geometry` reads each plane's `5D44` plane, `5E44` name, `5F44` symbol, hidden flag and layer, as Python does.
- Added `SectionPlane::id` (VFF `5C44 > D007 > DC05 > DE05`; classic: the plane's persistent id), `Definition::active_section_plane_id` (VFF tag `1394`, the writer's `T_ACTIVE_SECTION`) and `Page::active_section_plane_id` (VFF tag `7151` of the scene's `7148` record, in the same runs as `714B`; `None` when the scene turns on no plane). Classic active planes are not read yet.
- Checked against the Python reader (#921) on `genuine_annotations_2025.skp`, `genuine_scenes_2025.skp`, `legacy_annotations.skp`, two more VFF annotation fixtures and a user's SketchUp 2027 file with one scene per floor: planes, ids, the model's active plane and each scene's active plane are the same.
- **Changed results:** `Definition::section_planes` in 2021+ files now lists the file's section planes where it was empty.

### Fixed — Web viewer & TypeScript: single-sided material culling and mirrored component winding

- Updated `examples/web-viewer/viewer.js` to respect each glTF material's `doubleSided` flag (`doubleSided ? THREE.DoubleSide : THREE.FrontSide`) instead of forcing `THREE.DoubleSide` on every material, so the unpainted back-side primitive of a front-painted face no longer covers the front paint (matching `packages/rust/viewer`).
- Fixed `buildScene()` in `packages/typescript/src/model.ts` to flip triangle winding (`indices[1] <-> indices[2]`) and transform normals with the signed cofactor matrix (inverse-transpose, matching C++ `scene.cpp` and Rust `scene_build.rs`) when a placed instance's accumulated transform has negative determinant (mirrored components), so mirrored painted components show their front paint and outward lighting instead of grey back faces under single-sided culling. Added regression test `packages/typescript/tests/mirrored-component-winding.test.ts` and updated `tests/helpers/flatten-instanced.ts` to match glTF's mirrored winding convention.
- Fixed a gender typo in `README.es.md` (`una [buen primer issue]` -> `un [buen primer issue]`).
- **Changed results:** the web viewer now displays front paint cleanly on single-sided faces (including mirrored components), and TypeScript's `buildScene()` emits outward-wound triangles and cofactor-transformed normals on mirrored (`det < 0`) and non-uniformly scaled instances; unmirrored uniform-scale meshes are unchanged.

### Added — Python: generated-model evaluation kit (`openskp.evaluate_model` and `openskp evaluate`) (#731)

- Added `openskp.evaluate_model(candidate, reference=None, *, num_points=2048, seed=0, include_hidden=False, units="m", f_score_threshold=None)` (`EvaluationReport`, `ModelMetrics`, `ComponentReuseSummary`, `ReferenceComparison`) and CLI `openskp evaluate <file> [--reference <ref>] [--json] [--units m|in] [--points N] [--seed S] [--f-threshold FLOAT] [--include-hidden]`.
- Reports whether OpenSKP can open the candidate (returning `opens=False` and `error` on corrupt/missing files instead of raising), `unread_root_entities` on both candidate and reference to flag partial reads of classic files, closed solid vs. non-solid instance counts and reasons, surface area, solid volume (sum of closed solid instance volumes, matching `openskp.quantities()`), world bounding box, and component reuse (`reused_definition_count`, `reused_instance_share`, `dedup_savings_ratio`, `top_reused_definitions`, and `loose_root_face_count`), scaling over the definition DAG so deeply nested repeating assemblies stay fast.
- When a reference model is given, reports 3-D bounding-box IoU, center distance, size delta, max corner error, area/volume absolute and relative errors, and deterministic point-to-surface distances (sampled via `openskp.sample_point_cloud` and measured to the other model's triangulated surface with AABB leaf pruning for symmetric L1/L2 Chamfer, Hausdorff, and precision/recall/F-score, falling back to a dense target point cloud with reported `distance_method` and `distance_noise_floor` above 200,000 triangles).
- Added unit tests reusing `examples/python/synthetic_dataset.py` (`packages/python/tests/test_evaluate.py`) and documentation (`docs/EVALUATION.md`).

### Added — Python: OpenUSD ASCII (`.usda`) export (`openskp.export.usd` and `openskp convert ... .usda`) (#731)

- Added `openskp.export.usd` (`to_usda`, `export`, `UsdDocument`) and `.usda` support in `openskp convert` (documented in `docs/USD.md`), writing standard `#usda 1.0` directly with no external `pxr` dependency required:
  - Emits triangulated `Mesh` prims (`metersPerUnit = 1`, `upAxis = "Y"`, vertex `normals`, `primvars:st` UVs, `doubleSided`, `extent`, `MaterialBindingAPI`, and float64 `double3 xformOp:translate` for baked meshes with non-zero per-mesh origin), `UsdPreviewSurface` shaders (linear sRGB `diffuseColor`, `metallic`, `roughness`, `opacity`, plus `UsdUVTexture` + `UsdPrimvarReader_float2` with `string inputs:varname = "st"` for textured materials and sidecar texture files), and deduplicated component prototypes under `class "_Prototypes"` placed via internal USD `prepend references` (`instanceable = true`) with float64 `matrix4d xformOp:transform` (including root-node per-mesh origin transforms).
  - Verified with Blender 5.3.0's USD importer (`bpy.ops.wm.usd_import`) on writer-made instanced/translucent models, far-from-origin models (1 km nested/root and 3,000 km baked), and repository fixtures (`chair_and_table.skp`, `capilla_quiroz_v17.skp`, `SU_File.skp`), matching evaluated triangle counts (`72`, `24`, `12`, `704`, `939`, `104`), world bounds, collection instances, textures, and `UsdPreviewSurface` materials.

### Added — TypeScript, .NET, Dart, C++, and Rust: per-mesh origin for far-from-origin meshes (#285)

- Ported Python's per-mesh origin support (#897, #834) and the #903/#904 nested-component fix to TypeScript, .NET, Dart, C++, and Rust, bringing all six languages to full parity (`docs/LANGUAGE_PARITY.md`):
  - Baked and instanced scene builders now compute a rounded float64 metre `origin` (ties-to-even, zeroing `-0.0`) whenever a mesh or definition's geometry bounds center exceeds 100 m (`MESH_ORIGIN_THRESHOLD_M` / `MeshOriginThresholdM` / `meshOriginThresholdM` / `kMeshOriginThresholdM`), shifting `float32` vertex positions into that local frame so millimetre-scale features survive at 3,000+ km.
  - Instanced scene builders store `origin` on `InstancedMeshResource` and `meshOrigin`/`mesh_origin` on `InstancedNode`, right-multiply the placing node's matrix by `T(origin)`, pre-multiply every direct child's matrix by `T(-origin)` (including on `ROOT` when loose root geometry exceeds 100 m) so nested components stay at their true world coordinates across `buildInstancedScene`, instanced GLB, and Fragments (#903), and compute scene `bounds` without double-counting `origin`.
  - Baked GLB export groups primitives by origin in encounter order and sets a float64 glTF node `translation` when non-zero; near-origin models emit the exact same single untranslated node and byte-identical GLB output (verified 259/259 baked and 259/259 instanced repository fixtures in TypeScript and Dart).
  - Baked OBJ, STL, PLY, DAE, DXF, and IFC4 exporters add `origin` back in float64 world coordinates; added `worldPositions` / `WorldPositions` / `world_positions` helpers across all five languages.
  - Updated the browser web viewer (`examples/web-viewer/viewer.js`), the Rust WASM viewer (`packages/rust/viewer`), and `examples/python/plan_svg.py` (with regression tests in `test_plan_svg_example.py`) to apply per-mesh `origin` so far-from-origin meshes render in their true world positions instead of overlapping at the origin.
  - Added regression test suites in TypeScript (`per-mesh-origin.test.ts`), .NET (`PerMeshOriginTests.cs`, `PerMeshOriginFragmentsTests.cs`), Dart (`per_mesh_origin_test.dart`, `per_mesh_origin_fragments_test.dart`), C++ (`per_mesh_origin_test.cpp`), and Rust (`per_mesh_origin_test.rs`) covering 3,000 km precision, all seven exporters, the #903 nested-component repro (scene, GLB, and Fragments), root far loose geometry, two-level far nesting, rotated/scaled far definitions, and near-origin byte-identity.
  - Public API additions: `origin` on `GlbPrimitive`, `MeshMetadata`, and `InstancedMeshResource`, and `meshOrigin`/`mesh_origin` on `InstancedNode` (Rust struct literals constructed field-by-field and C++ callers should supply or default-initialize the new field).
- **Changed results:** models in TypeScript, .NET, Dart, C++, and Rust with geometry further than 100 m from the origin now preserve millimetre precision across baked/instanced scenes, GLB, Fragments, OBJ, STL, PLY, DAE, DXF, and IFC4, with `positions` stored relative to `origin` and baked GLB nodes carrying `translation`; models within 100 m of the origin produce byte-identical GLB output.

### Added — Python example: synthetic `.skp` dataset generator and notebook (#731)

- Added `examples/python/synthetic_dataset.py`, a deterministic script that writes varied parametric models across four categories (`box`, `stairs`, `frame`, and `room`) in classic and 2021+ VFF formats with OpenSKP's writer, together with `labels.csv` and `manifest.jsonl` (categories, stratified train/val/test splits, parameters, and analytical solid volumes; `expected_solid_volume_cu_in` is the sum of each solid instance's volume matching `openskp.quantities()`, not the geometric union volume, so overlapping members such as frame diagonal braces meeting columns and beams are counted twice). Generated `.skp` files stay out of git; generating and verifying 200 models runs in a few seconds.
- Added `examples/python/synthetic_dataset.ipynb`, a runnable notebook that generates the synthetic dataset in a temporary directory and loads it with `openskp.quantities`, `openskp.build_face_graph`, and `openskp.sample_point_cloud` (verifying measured solid volumes against analytical ground truth, face-graph dihedral angles, point-cloud label alignment, and deterministic `.npz` round-trip).
- Added fast CI test coverage in `packages/python/tests/test_synthetic_dataset_example.py` covering 200-model generation, determinism, and end-to-end execution of every notebook code cell.

### Changed — Rust: hide internal modules and move white-box tests into the crate (#285)

- `packages/rust/src/lib.rs` now declares the eight implementation modules (`curves`, `earcut`, `face_groups`, `glb_textures`, `instanced_scene_build`, `internal`, `legacy`, `scene_build`) as `pub(crate) mod` instead of `#[doc(hidden)] pub mod`, so none of them leaks into `openskp::*`.
- Moved 23 white-box test files from `packages/rust/tests/` into `packages/rust/src/unit_tests/` (`#[cfg(test)] mod unit_tests;`), keeping `tests/` for public-API integration tests only and linking those unit tests once instead of as separate test binaries. `tests/public_api_surface_test.rs` verifies all eight module names stay private.
- `Cargo.toml` excludes `src/unit_tests/` from the published crate; `cargo package --allow-dirty` verified the 143-file package builds without them. Internal re-exports needed only by tests are `#[cfg(test)]`-gated, and dead test-only helpers were removed.

### Added — Python: face adjacency graph and seeded labelled point clouds (`openskp.build_face_graph`, `openskp.sample_point_cloud`) (#731)

- Added `openskp.build_face_graph(src, *, include_hidden=False, units="m", max_faces=500_000)` (`FaceGraph`, `FaceNode`, `FaceEdge`): builds a deterministic face-adjacency graph with placed faces as nodes (world-space centroid, unit normal, area, hole count, and definition/material/tag labels) and shared edges as links (dihedral angle in radians/degrees, edge length, and SketchUp's `soft`/`smooth`/`hidden` flags), plus GNN-ready `edge_index()`, `node_features()`, `edge_features()`, `to_arrays()`, and `to_dict()`.
- Added `openskp.sample_point_cloud(src, num_points=1024, *, seed=0, include_hidden=False, units="m")` (`LabelledPointCloud`): deterministic, seeded, area-weighted surface point sampling over the component definition DAG (triangulating each definition once with concave-polygon and overlapping-hole support, and respecting non-uniform/sheared/mirrored transforms and deeply nested repeating hierarchies), returning `points`, `normals`, `face_indices` (aligned 1-to-1 with `build_face_graph`), and per-point `definition`/`material`/`tag` labels with deterministic `save_npz()`, `to_arrays()`, and `to_dict()`.
- Added unit tests (`packages/python/tests/test_face_graph_and_point_cloud.py`) and documentation with a runnable example (`docs/FACE_GRAPH_AND_POINT_CLOUDS.md`).

### Fixed — Legacy 2019/2020: 32-bit escaped (`0x7FFF`) `CCustomLineStyle`, `CLayer`, and drawbase layer refs past slot 32,766 in all six languages (#514)

- Fixed `read_clayer_line_style` across Python, TypeScript, C++, Rust, .NET, and Dart to decode 32-bit escaped (`0x7FFF` + `u32`) `CCustomLineStyle` class-refs and object back-refs in large (>32,766-slot) SketchUp 2019/2020 classic files instead of treating `0x7FFF` as absent (which failed with `definition-list anchor is CCustomLineStyle, not a layer`).
- Fixed the single-/no-material slot-base probe (`probe_layer_anchor_bases`) so 3rd+ distinct line styles no longer double-shift `class_slot["CCustomLineStyle"]` after the 2nd style learns the real class slot, and recognized `0x7FFF` escaped class-refs in `clayer_record_at`, the `walk_model` layer loop, `bootstrap_two_materials`, and `is_class_ref` (`slot < 0x7FFF`).
- Fixed `drawbase` across all six languages to preserve escaped `0x7FFF` layer-table back-refs (keeping every face/edge/instance on its own tag when layer slots exceed `0x7FFE`) and accept escaped `CLayer` class-refs while keeping inline by-object layers on the default layer.
- Added an SDK-saved neutral SketchUp 2020 fixture (`packages/cpp/tests/fixtures/sdk_saved_tag_line_styles_over32k_2020.skp`, 1 material with >32,766 store-map slots and 3 distinct + 1 shared tag line styles) and regression tests in all six languages.

### Fixed — Python: pure-Python Mapbox Earcut fallback when `mapbox_earcut` is absent (#285)

- Added a dependency-free pure-Python port of Mapbox Earcut (`packages/python/src/openskp/_earcut.py`, ISC License), mirroring the C++ (`earcut.cpp`) and Rust (`earcut.rs`) ports, and wired `openskp._core.triangulate_face_3d` to use it whenever the compiled `mapbox_earcut` extension is not installed.
- Previously, hosts without `mapbox_earcut` silently fell back to naive fan triangulation of the outer loop alone (dropping inner holes and folding concave outlines over themselves), causing the Python scene to over-cover `gondola_v20.skp` by +23.3% (+23.1% deduplicated), `capilla_quiroz_v17.skp` by +11.6% (+10.2% deduplicated), and `Untitled.skp` by +4.4%. With the pure-Python fallback, all 121 comparable repository fixtures match compiled `mapbox_earcut` in triangle count (0 diffs) and front-face area (max relative diff `4.68e-9`), and agree with `openskp.quantities()` / SketchUp face areas within 0.005%.
- Updated `packages/python/tests/test_optional_earcut.py` and `packages/python/tests/test_concave_holed_triangulation.py` to verify concave outlines, multi-hole faces, Z-order spatial hashing (>80 vertices), and the three real fixtures without `mapbox_earcut`.
- **Changed results:** environments without `mapbox_earcut` now triangulate concave and holed faces accurately instead of degrading to a convex-only triangle fan; environments with `mapbox_earcut` installed are unchanged.

### Fixed — Python: nested components stay in place under a far definition (#903)

- Fixed a 1.9.0 regression from #897 in `openskp.instanced_scene.build_instanced_scene()`: when a definition's own geometry (or root loose geometry) sits more than 100 m from its origin, its placing node carries the per-mesh origin on `node.matrix`, and every direct child inherited that translation, shifting nested components by the parent's origin (for example by 1 km instead of staying at 0).
- Direct children of any node with a non-zero `mesh_origin` (including the root node) now have `T(-mesh_origin)` pre-multiplied onto `child.matrix`, cancelling the parent's mesh-origin shift before the child's own transform so every consumer walking `node.matrix` (instanced GLB, Fragments, and downstream importers) places nested components accurately without changes. Also stopped `build_instanced_scene()`'s `bounds` calculation from adding `res.origin` a second time on top of `node.matrix`.
- Added regression tests in `packages/python/tests/test_per_mesh_origin.py` covering the #903 repro across `build_instanced_scene()`, instanced GLB export, and Fragments export, plus root far loose geometry with top-level children, two-level nested far definitions, rotated and scaled far definitions, and byte-identical near-origin GLB output.
- **Changed results:** affects models opened via `build_instanced_scene()`, `instanced_glb.export()`, or `fragments.to_fragments()` that contain geometry drawn further than 100 m from a definition's (or root's) origin with nested child instances, which now land at their true world positions and bounds; near-origin models write identical matrices and GLB bytes.

### Added — Web viewer: "Check & Clean" for small damaged or bloated 2021+ `.skp` files (#828, #731)

- Added a **Check & Clean** modal (`examples/web-viewer/index.html`, `style.css`, `viewer.js`, `check-clean.js`) to the browser web viewer running 100% client-side with zero uploads:
  - Inspects any loaded or dropped SketchUp 2021+ (VFF) `.skp` file up to **50 MiB** (clearly stating the browser limit in the UI and directing larger files — including >4 GiB models — to the `openskp purge` / `openskp repair` CLI).
  - Shows a plain verdict (`Fine`, `Purge saves ...`, `Needs repair`, or `Needs repair (not automatic)`), archive entry health, repairable fixes, unrepaired issues, and unused definition/material/tag/folder/style counts and model data savings.
  - Lets users click **Repair & Download** or **Purge & Download** to save the cleaned copy and immediately view the result in the 3D viewport; automatically offers Check & Clean when a dropped 2021+ file fails to parse directly.
  - Added automated Vitest coverage (`packages/typescript/tests/web-viewer-check-clean.test.ts`) using writer-built models and damaged copies of them.

## [1.9.0] — 2026-12-14 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.8.0):
>
> - **Clean up and fix files (#731).** `openskp purge` removes unused components, materials, tags,
>   tag folders, styles and thumbnails without loading the model whole, and writes ZIP64 output
>   past 4 GiB (#825). `openskp repair` rebuilds a damaged archive directory, wrong container sizes
>   and the integrity word, and says plainly what it cannot fix (#827). Both are in Python and in
>   TypeScript (`purge()`, `repair()`, `npx openskp purge|repair`), give the same bytes, and work on
>   files saved by SketchUp 2021.0 and 2021.1.
> - **Understand a model (Python, #731):** `openskp info --health` reports what takes the space, damage
>   and broken references, with a verdict (#826); `openskp diff` lists what changed between two files;
>   `openskp quantities` gives areas, volumes, lengths and counts per tag, component or material as
>   CSV or JSON, with face areas that match SketchUp's own.
> - **Write SketchUp 2021+ files in four languages.** .NET (`SkpCreate.NewVffFile()`) and Rust
>   (`create_vff()`, @vantruong-dang in #877 and #880) join Python and TypeScript.
> - **COLLADA (`.dae`) and Google Earth KMZ export** in all six languages (#285).
> - **More files open.** SketchUp 3, 4 and 5 files with component thumbnails (#831), classic files with
>   images from before 2014 (#853), scenes of classic files saved by SketchUp 2025 (#836), classic
>   dimensions attached inside components (#840), and the right colour image for 2021+ PBR materials.
> - **Models look as they do in SketchUp.** Hard edges keep sharp normals in every language
>   (@jay23606 in #859); C++ and Rust fill faces with several holes completely (#893); meshes far from
>   the origin keep their millimetres in Python (@Mohith-Kumar28 in #897, closes #834).
> - **Python reads more:** face attribute dictionaries in 2021+ files, `Face.layer_name` and
>   `Edge.layer_name` (@jseiden12 in #818), `Edge.casts_shadows` (@0M-46 in #814; all six since
>   #835), a definition's attribute dictionaries in the instanced scene (@moominot in #874).
> - **Writers:** an RGBA alpha becomes the material's opacity, a hole wound opposite to its face is
>   saved, and NaN, infinite coordinates and non-positive radii are refused before anything is written
>   (@aksbhaskar in #841, #846, #856 and #857; carried to all six writers).
> - `openskp info` escapes control characters in names (@Mohith-Kumar28 in #889).
> - New examples by @rudraparmar76 (#809), @andretorresdg (#810), @s1reyash (#812), @jseiden12 (#813,
>   #819, #822, #823, #829, #830) and @aksbhaskar (#847), and a Japanese README (@Ryuto-dev in #869).
>   Thank you all!
>
> **Upgrade notes.** Code that only reads a model rarely has to change, but results differ:
>
> - *Normals:* scenes and every export split vertices at hard edges, so a plain box gives 24 vertices
>   instead of 19.
> - *C++ and Rust scenes:* faces with several holes get all their triangles, faces the triangulator
>   could not handle get a fan instead of disappearing, and instanced scenes list meshes, materials and
>   nodes in Python's order.
> - *Classic material alpha:* all six readers ignore the unused fourth colour byte of a classic
>   material, as SketchUp does. Files from other tools that set it read opaque unless their opacity
>   flag is on.
> - *Writers:* an RGBA colour with alpha below 255 now sets the material's opacity. Non-finite values,
>   and in Python a zero or negative `add_circle`/`add_arc` radius, raise an error instead of writing a
>   broken file.
> - *Far from the origin (Python):* meshes more than 100 m away store positions relative to
>   `GlbPrimitive.origin` / `MeshMetadata.origin`, and GLB nodes carry it as their translation.
> - *More fields are filled:* face and material attribute dictionaries of 2021+ files (Python), classic
>   dimension end points that were `None`, scenes of SketchUp 2025 classic files.
> - *Python `.dae`:* the asset carries created and modified dates, empty libraries are left out, and
>   names are made valid, so files validate against the COLLADA schema.
> - *Dart:* classes that **implement** the model interfaces need the new members (`Edge.castsShadows`).
>   *.NET:* recompile. *C++:* recompile, public structs have new fields. *Rust:* structs built field by
>   field have new fields.

### Added — TypeScript: repair damaged 2021+ `.skp` files (`repair`, `repairFile`, `npx openskp repair`) (#827, #731)

- Ported `openskp.repair` for SketchUp 2021+ (VFF) `.skp` files to TypeScript (`packages/typescript/src/repair.ts`, `docs/REPAIR.md`), working directly on `Uint8Array` / `ArrayBuffer` in both browsers and Node.js without native dependencies or mutating the input:
  - Rebuilds missing, cut, or damaged ZIP archive directories from verified intact local `PK\x03\x04` entries (supporting 32-bit and ZIP64 local headers), omitting damaged non-essential entries with explicit reporting.
  - Walks actual top-level TLV records inside `F401` and `7C15` definitions inside `F901 > 7017 > 7117` without trusting stored sizes, recomputing wrong 32-bit length words and optional `0063` upper-32-bit size words on `F401`, `F901`, `7017`, and `7117` without inventing `0063` records on SketchUp 2021.0/2021.1 files that omit them.
  - Recomputes the SketchUp 2021–2026 VFF header integrity word (`vffIntegrityWordFromCrcs`).
  - Explicitly reports unrepairable damage (cut/corrupt `model.dat` or `meta/meta.dat`, inner definition TLV overrun, missing styles, dangling definition/material references, missing `material.xml`) in `RepairResult.unrepaired` and refuses to emit broken output instead of guessing.
  - Added `repair()`, `repairFile()` (Node.js atomic `.repair-tmp` write with same-file overwrite refusal), `formatRepairResult()`, and `npx openskp repair FILE [OUTPUT] [--dry-run] [--json]` in `packages/typescript/src/cli.ts`.
- Verified 55/55 exact dry-run parity with Python `openskp.repair` and 165/165 repaired outputs across 55 repository 2021+ VFF fixtures damaged three ways (cut directory, half-cut directory, flipped integrity word), plus 59/59 clean dry-run and damaged-copy repairs on SketchUp 2021.0/2021.1 models (`{21.0.339}`: 52, `{21.0.0}`: 6, `{21.1.332}`: 1) opening cleanly in SketchUp 2025's `SketchUpAPI.dll` with matching counts.

### Fixed — Python: meshes far from the origin keep their millimetres (#834)

- `build_scene()` stored every vertex as a float32 in metres, so a mesh far from the world origin lost its size: at 3,000 km the spacing between representable float32 values is about 0.25 m, and a 254 mm edge came back as 250 mm. Each mesh is now stored relative to a per-mesh origin once its bounds centre is further than 100 m from the world origin: the origin is that centre rounded to whole metres, carried as float64 metres on `GlbPrimitive.origin` and `MeshMetadata.origin`, with the stored positions being world space minus the origin.
- The GLB writer puts the origin on the node's translation (float64, scaled with the export units), so the file opens in the right place at full precision. Every other exporter adds it back through `openskp.scene.world_positions()`, so OBJ, STL, PLY, DAE, DXF and IFC output is unchanged in world space.
- `build_instanced_scene()` does the same for a definition whose own geometry sits far from its origin: `InstancedMeshResource.origin` and `InstancedNode.mesh_origin` carry it, and the placing node's matrix already includes it, so placement is unchanged.
- Added `packages/python/tests/test_per_mesh_origin.py`, covering the 3,000 km box in the baked scene, in the GLB and in the instanced scene, plus the zero-origin case that keeps near-origin files byte-identical.
- **Changed results:** for a model whose meshes sit further than 100 m from the world origin, `GlbPrimitive.positions` are now relative to `GlbPrimitive.origin` and the GLB node carries that origin as its translation; the world-space geometry a viewer shows is unchanged apart from the millimetres it used to lose. `MeshMetadata.position_mm` is unchanged, and models nearer than 100 m write exactly the same vertex data and GLB bytes as before.

### Added — Python: quantity takeoff to CSV and JSON (`openskp.quantities` and `openskp quantities`) (#731)

- Added `openskp.quantities(src, *, by="component", include_hidden=False)` (`QuantitiesReport`, `QuantityRow`, `SkippedNonSolid`, `GROUP_BY_CHOICES`) and the `openskp quantities file.skp --by tag|component|material [--json] [-o PATH] [--include-hidden]` CLI command (documented in `docs/QUANTITIES.md`):
  - Caches each definition's local totals once and walks the definition DAG by merging equal transforms and placement multiplicities (scaling uniform transforms by `s`/`s²`/`s³`, scaling solid volumes by `|det|`, and evaluating non-uniform shapes once per distinct transform), computing exact world-space face areas (including concave polygons, holes, and non-uniform/mirrored placements), closed manifold solid volumes via the divergence theorem, instance counts, and edge lengths in both native inches and SI metres.
  - Explicitly reports every skipped non-solid placement and its exact reason (`open edges`, `stray edges`, `non-manifold edges`, `contains nested instances`, `no faces`, or `non-orientable surface`) in `skipped_non_solids` and the CSV `skipped_non_solid_reasons` column.
  - Verified against SketchUp 2025's C API (`SUFaceGetAreaWithTransform`, `SUEdgeGetLengthWithTransform`, `SUComponentInstanceComputeVolume`, and entity counts) on writer-made classic/VFF files and repository fixtures (`chair_and_table.skp`, `SU_File.skp`, `capilla_quiroz_v17.skp`, `gondola_v20.skp`, `Untitled.skp`) with identical entity counts and relative differences `<= 3.4e-10`, and verified `vff_doubling_chain.skp` completes in milliseconds with exact instance counts (`8,388,606`).

### Fixed — C++ and Rust: full Mapbox Earcut triangulation for multi-hole faces, plus 6-language concave/holed area checks (#285)

- Replaced the hand-rolled ear-clipper in C++ (`packages/cpp/src/earcut.cpp`) and Rust (`packages/rust/src/earcut.rs`) with arena-indexed, dependency-free ports of Mapbox Earcut matching `.NET`'s `Earcut.cs` and Dart's `earcut.dart` (retaining the overlapping-hole filter path): holes are now sorted monotonically in X, bridge vertices are selected with ray-cast visibility checks, and Earcut's Z-order spatial indexing plus cure/split fallback passes are included.
- Added end-to-end writer-to-scene concave and multi-hole face-area tests (`L`, `U`, 5-tooth comb, rectangle with 3 holes, `L` with 3 holes, `U` with 3 holes, and a tilted 3D `U` with a hole) across all six languages (`packages/python/tests/test_concave_holed_triangulation.py`, `packages/typescript/tests/concave-holed-triangulation.test.ts`, `packages/dotnet/OpenSkp.Tests/TriangulatorTests.cs`, `packages/dart/test/triangulator_test.dart`, `packages/cpp/tests/triangulator_test.cpp`, and `packages/rust/tests/triangulator_test.rs`).
- **Changed results:** in C++ and Rust, multi-hole faces that previously under-covered now match exact face area (e.g., `Rect_3holes` moves from 10 triangles / 2,230.00 in² to 20 triangles / 5,160.00 in², and `fixtures/Untitled.skp` moves from 16,883 surface triangles / 89.7256 m² to 18,636 surface triangles / 92.7858 m², matching TypeScript, .NET, and Dart). Python (`mapbox-earcut`), TypeScript (`earcut`), .NET (`Earcut.cs`), and Dart (`earcut.dart`) are unchanged and already covered 100% of every tested shape.

### Fixed — Python: `openskp info` escapes control characters in tag and material names

- `openskp info`'s text output printed tag and material names exactly as the file stored them, so a downloaded `.skp` whose tag name holds a newline forged an extra row in the summary table, and one whose material name holds an ANSI escape sequence drove the terminal. Both lists now go through the same control-character escaping `openskp diff` already applies to the names it prints: `\n`, `\r`, `\t`, other `Cc`/`Zl`/`Zp` characters and `0x7F` are escaped, and a name with leading or trailing whitespace is quoted so its padding stays visible. `--json` output is unchanged, since JSON escapes on its own.
- **Changed results:** `openskp info` text output only, and only for a name that holds a control character or edge whitespace; every other name prints exactly as before.

### Fixed — Python: support SketchUp 2021.0/2021.1 files without `0063` container size words in `purge` and `repair`, and strip removed entity IDs from scene `714B` lists (#825, #827, #731)

- Fixed `openskp.purge` (`packages/python/src/openskp/purge.py`) and `openskp.repair` (`packages/python/src/openskp/repair.py`) so SketchUp 2021.0 and 2021.1 VFF files—whose `F401`, `F901`, `7017`, and `7117` containers omit the 10-byte `0063` high-size word—purge and repair cleanly without inventing `0063` records on containers that do not have them.
- Fixed `openskp.purge` to also strip entity IDs belonging to removed unused `7C15` definitions from scene hidden-entity lists (`0702 > 6D60 > 6D61 > 7148 > 714B`), preventing SketchUp from rejecting purged files whose scenes hid an entity inside a deleted unused component.
- Added unit tests in `packages/python/tests/test_purge.py` and `packages/python/tests/test_repair.py` covering no-`0063` purging, no-`0063` clean dry-run and damaged-copy repair, and `714B` hidden-entity cleanup; verified all 59 real SketchUp 2021.0/2021.1 models (`{21.0.339}`: 52, `{21.0.0}`: 6, `{21.1.332}`: 1) open cleanly in SketchUp 2025's C API (`SketchUpAPI.dll`) after both purge and damaged-copy repair with matching counts.

### Added — TypeScript: purge unused definitions, materials, tags, tag folders, styles, and thumbnails (`purge`, `purgeFile`, `npx openskp purge`) (#825, #731)

- Ported `openskp.purge` for SketchUp 2021+ (VFF) `.skp` files to TypeScript (`packages/typescript/src/purge.ts`, `docs/PURGE.md`), working directly on `Uint8Array` / `ArrayBuffer` in both browsers and Node.js without native dependencies or modifying the input:
  - Removes unreachable component/group definitions (including nested unused definitions, stripping entity IDs inside removed definitions from scene `714B` hidden-entities lists), unused paint materials and their archive files (preserving `30D6` selected material, `CA32 != 0` layer/image materials, and shared textures), unused tags (never removing `Layer0`, resetting an unused active `3A9A` tag to `Layer0`, stripping removed IDs from scene `7150` lists, and removing unreferenced `materials/Layer_*` folders), empty tag folders recursively (stripping removed IDs from scene `7159` lists), unused styles (keeping active `697A`, working-copy `697B`, scene `714C` styles, and shared style assets), and orphaned definition thumbnails.
  - Copies untouched archive entries' raw compressed payloads verbatim, handles SketchUp 2021.0/2021.1 files that omit `0063` container size words without inventing them, recomputes the SketchUp 2021–2026 VFF header integrity word (`vffIntegrityWordFromCrcs`), and rejects `>= 4 GiB` `model.dat` buffers with a clear `SkpParseError` directing users to the streaming Python CLI.
  - Added `purge()`, `purgeFile()` (Node.js atomic `.purge-tmp` write with same-file overwrite protection), `formatPurgeResult()`, and `npx openskp purge FILE [OUTPUT] [--dry-run] [--json]` in `packages/typescript/src/cli.ts`.
- Verified 100% exact count/size parity against Python's `openskp.purge` across all 33 TypeScript 2021+ VFF test fixtures and 59 SketchUp 2021.0/2021.1 real models (`{21.0.339}`: 52, `{21.0.0}`: 6, `{21.1.332}`: 1), with all outputs opening cleanly in SketchUp 2025's `SketchUpAPI.dll` (`rc=0`, `status=0`).

### Added — Writer Parity CI: multi-dictionary `attribute_dicts` parity across all six classic writers and all four 2021+ VFF writers (#285)

- Added the 6-way classic `multi_attr_dicts` parity scenario to `.github/workflows/ci-writer-parity.yml` covering model, solid material, textured material (including an empty dictionary), layer, component definition, definition face and circle, nested instance and group instance, root group and instance, and root face and circle with caller-ordered non-alphabetical dictionaries, verifying both parsed dictionary order/values and 0-byte-difference parity across Python, TypeScript, .NET, Dart, C++, and Rust.
- Upgraded the 2021+ VFF `03_curves_and_attributes.skp` parity scenario across all four VFF writers (Python, TypeScript, .NET, and Rust `packages/rust/examples/vff_parity_driver.rs`) to write multiple dictionaries on layers, circles, component definitions, instances, and groups in addition to model, materials, and faces, verified for 0-byte seeded parity and read back via SketchUp 2025's C API (`SketchUpAPI.dll`: `SUModelCreateFromFileWithStatus == 0`, `SUModelFixErrors == 0`, `SUEntityGetNumAttributeDictionaries` / `SUAttributeDictionaryGetKeys`).
- **Changed results:** none (CI and parity-driver coverage only; all six classic writers and all four 2021+ VFF writers already support multi-dictionary `attribute_dicts`).

### Fixed — C++: host-build warnings (`/W4` / `-Wshadow`), unity-build clashes, and optional glTF/Fragments CMake options (#833)

- Resolved all host-build issues from #833 so `packages/cpp` builds cleanly inside external build systems (such as Unreal Engine UBT) with strict warnings, single-translation-unit unity builds, and reader-only dependency footprints:
  - Fixed MSVC `/W4` and GCC/Clang `-Wshadow`, `-Wsign-compare`, and `-Wunused-function` warnings across `legacy.cpp`, `geometry.cpp`, `create.cpp`, `ifc_attr_counts.hpp`, `ifc_export.cpp`, `instanced_scene.cpp`, `kmz_export.cpp`, and `obj_export.cpp`.
  - Deduplicated `is_generic_definition_name` and `omitted_from_scene` into `internal.hpp`, shared a single `TINYGLTF_IMPLEMENTATION` between `glb.cpp` and `instanced_glb.cpp`, and isolated per-file anonymous helpers so all C++ library sources compile cleanly in a single unity translation unit (`CMAKE_UNITY_BUILD=ON`, `CMAKE_UNITY_BUILD_BATCH_SIZE=0`).
  - Vendored `stb_image.h` and `stb_image_write.h` under `packages/cpp/third_party/stb/` and added `OPENSKP_ENABLE_GLTF` and `OPENSKP_ENABLE_FRAGMENTS` CMake options (both default `ON`) so disabling both builds the reader, writer, scene builders, and remaining exporters with only `miniz` (without fetching `tinygltf` or `flatbuffers`).
  - Added `OPENSKP_WARNINGS_AS_ERRORS` CMake option plus `minimal` (both options `OFF`) and single-TU `unity` jobs in `.github/workflows/ci-cpp.yml`.
- **Changed results:** none (no behaviour change; build-system, compiler-warning, and unity-build hygiene only).

### Added — Python: semantic diff between two `.skp` files (`openskp.diff` and `openskp diff`) (#731)

- Added `openskp.diff(before, after, *, tolerance=1e-6)` (`DiffReport`, `Bounds`, `DefinitionSummary`, `DefinitionChange`, `InstanceSummary`, `InstanceChange`, `MaterialSummary`, `MaterialChange`, `TagSummary`, `TagChange`) and the `openskp diff a.skp b.skp [--json] [--tolerance T]` CLI command (documented in `docs/DIFF.md`):
  - Matches definitions, instances, materials, and tags by content rather than internal numeric slot/entity IDs (supporting classic SketchUp 3–2020, 2021+ VFF, and classic-vs-VFF pairs with zero spurious diffs).
  - Reports definitions added, removed, or changed (face count, edge count, local bounding box, geometry, or rename), root loose geometry changes, instances added, removed, or moved/changed per matched parent scope (4×4 transform, translation delta, rotation/scale change, tag, material, visibility), and materials/tags added, removed, or recoloured/changed, in deterministic human-readable text (`format_text()`) and JSON (`to_dict()`).

### Added — Python: a definition's attribute dictionaries in the instanced scene

- `InstancedNode.definition_attribute_dictionaries` gives every node of `build_instanced_scene()` the dictionaries of the definition it places, as `InstanceNode.definition_attribute_dictionaries` already does for `build_scene()`: stringified like `properties`, once per definition, and shared by all its placements. The root node's stays empty. `properties` and `attribute_dictionaries` are unchanged.

### Added — Python: repair damaged 2021+ `.skp` files (`openskp.repair` and `openskp repair`) (#827, #731)

- Added `openskp.repair(src, dst=None, *, dry_run=False)` (`RepairResult`) and the `openskp repair INPUT [OUTPUT] [--dry-run] [--json]` CLI subcommand for SketchUp 2021+ (VFF) `.skp` files (`packages/python/src/openskp/repair.py`, `docs/REPAIR.md`), never modifying the input file and writing atomically via a temporary sibling file:
  - **Rebuild cut or missing ZIP archive directory**: scans intact local `PK\x03\x04` headers (supporting both 32-bit and ZIP64 local headers), verifies each entry's DEFLATE stream, CRC-32, and uncompressed length, omits damaged non-essential entries with explicit reporting, and writes a clean Central Directory and End of Central Directory record (including ZIP64 EOCD/Locator when needed).
  - **Recompute outer container sizes in `model.dat`**: walks actual top-level TLV records inside `F401` and `7C15` definition records inside `F901 > 7017 > 7117` from offset 0 through end-of-stream without trusting stored sizes, and recomputes wrong 32-bit length words and `0063` upper-32-bit size words on `F401`, `F901`, `7017`, and `7117`.
  - **Recompute VFF header integrity word**: recomputes the 4-byte SketchUp 2021–2026 header integrity word from the output archive's entry CRCs.
  - **Explicit unrepaired reporting**: never guesses over corrupted record interiors; refuses to write broken output when essential entries (`model.dat`, `meta/meta.dat`) are unreadable or when only unrepairable damage is present (inner definition TLV overrun, missing styles, dangling definition or material references, missing `material.xml`), listing every unrepaired item in `RepairResult.unrepaired`.
- Verified every supported repair (cut/missing archive directory, wrong `F401`/`F901`/`7017`/`7117` low and `0063` high size words, wrong integrity word, damaged texture entry, and combined multi-fault damage) on damaged copies of writer-built models against SketchUp 2025's C API (`SketchUpAPI.dll`: `SUModelCreateFromFileWithStatus == 0`, `SUModelFixErrors == 0`, exact entity/material/tag/scene counts preserved, and `openskp.health_report().verdict == "fine"`).

### Changed — Python: read `0063` container high-size words and stream `model.dat` without loading it whole (#824, #731)

- Updated `openskp`'s Python VFF reader (`packages/python/src/openskp/_core.py`) and health check (`packages/python/src/openskp/health.py`), and corrected `docs/BINARY_FORMAT.md`:
  - **`0063` upper-32-bit container size words**: `F401`, `F901`, `7017`, and `7117` now read their trailing `0063` (`u32`) record as the upper 32 bits of the enclosing container's 64-bit payload size (`(high << 32) | low`), keeping the `#629` wrapped-length solver as a cross-check/fallback when `0063` is zero or missing on a >= 4 GiB file.
  - **Streaming `model.dat` in `full_parse()`**: streams `model.dat` directly from `zf.open('model.dat')` one top-level record / one `7C15` definition at a time (collecting annotations, model face colours, and `color_by_tag` in the same pass, while preserving absolute `model.dat` instance offsets) instead of calling `zf.read('model.dat')`, falling back to a read-only `mmap` over a temporary file when a >= 64 MiB archive needs random-access recovery. Cuts peak committed memory on a 4.05 GiB writer-built model from 8.58 GiB to 4.56 GiB (~4.02 GiB saved, zero temporary disk writes).
  - **Container size mismatch warnings**: emits `logger.warning` whenever `F401`, `F901`, `7017`, or `7117` declares a size (including a non-zero `0063` on a < 4 GiB file) that disagrees with its content instead of silently returning empty definitions or placed entities; `health_report()` also flags non-zero `0063` overflow on < 4 GiB files as `wrong_size_words`.
  - Corrected `docs/BINARY_FORMAT.md` where `6300` (`0x0063`) was previously documented as an always-zero preamble word.

### Fixed — TypeScript, .NET, Dart, C++, and Rust writers: reject NaN and infinite coordinates, placements, curve parameters, and material opacity (#844, #857) (#285)

- Carried Python's non-finite writer input checks (#857, #844) to the other five ports (TypeScript `create.ts`, .NET `Create.cs`, Dart `create.dart`, C++ `create.cpp`, and Rust `src/create/mod.rs` + `src/create/archive.rs`), matching the 2021+ VFF writers (`create-vff.ts`, `CreateVff.cs`) which already validated finite inputs:
  - **Classic geometry and curve inputs:** `add_face` / `addFace` / `AddFace` (outer points and `holes`, including `auto_triangulate`), `add_polyline` / `addPolyline` / `AddPolyline`, `add_circle` / `addCircle` / `AddCircle` (`center`, `normal`, `radius`), and `add_arc` / `addArc` / `AddArc` (`center`, `normal`, `radius`, `start_angle`, `end_angle`) at both root and definition level now reject `NaN`, `+Inf`, and `-Inf` with a write error before mutating the builder (`-Inf` radius continues to be caught by the positive radius check from #856).
  - **Classic placements:** `add_instance`, `add_group_instance`, `add_group`, and `add_image` (root and nested definitions) now reject non-finite `translation`, `matrix3x3`, and `rotation` axis/angle before mutating the builder.
  - **Material and texture opacity:** `add_material` and `add_texture_material` / `add_texture_material_bytes` in all five classic writers reject non-finite `opacity` (`material opacity must be finite` / `texture opacity must be finite`), matching `create-vff.ts` and `CreateVff.cs` (covered by cross-writer tests for both classic and VFF).
- Added unit tests mirroring Python's `test_create_non_finite.py` in TypeScript (`create-non-finite.test.ts`), .NET (`CreateNonFiniteTests.cs`), Dart (`create_non_finite_test.dart`), C++ (`create_non_finite_test.cpp`), and Rust (`create_non_finite_test.rs`), including verifying that rejected calls leave the builder usable and byte-identical to a clean reference.
- **Changed results:** none for finite input; the bytes written for finite inputs are identical.

### Fixed — All six readers: ignore classic `CMaterial` 4th RGBA byte to match SketchUp (#837)

- All six classic MFC readers — Python (`packages/python/src/openskp/legacy.py`), TypeScript (`packages/typescript/src/legacy.ts`), .NET (`packages/dotnet/OpenSkp/Legacy.cs`), Dart (`packages/dart/lib/src/legacy.dart`), C++ (`packages/cpp/src/legacy.cpp`), and Rust (`packages/rust/src/legacy/archive.rs`) — now ignore the 4th byte of a solid `CMaterial`'s RGBA colour (`color.a` stays `255`, matching textured `CMaterial` and 2021+ VFF `material.xml`) and take material opacity solely from the `opacity` double gated by the `use_opacity` flag. Verified against SketchUp 2025's C API (`SketchUpAPI.dll`) across SketchUp 3–2020 classic files and 2021+ VFF files: SketchUp always writes `255` into `CMaterial`'s 4th RGBA byte and ignores any lower byte on read whether `use_opacity` is off or on (and VFF `material.xml` carries no colour-alpha attribute).
- Added a writer-authored classic test fixture (`packages/python/tests/fixtures/material_color_alpha_without_opacity_flag.skp`, `SUModelCreateFromFile == 0`, `SUModelFixErrors == 0`) with `AlphaNoFlag` (`a=90, use_opacity=0`), `AlphaFlagOffWithTrans` (`a=90, trans=0.5, use_opacity=0`), `AlphaWithFlag` (`a=90, trans=0.5, use_opacity=1`), and `NormalTranslucent` (`a=255, trans=0.6, use_opacity=1`), plus matching parse, scene, instanced-scene, and GLB tests across all six languages.
- **Changed results:** on classic `.skp` files written by external tools (including OpenSKP writers prior to #841/#871) that store a `CMaterial` colour alpha byte below `255`, all six readers now report `color.a == 255` instead of the raw byte, show `use_opacity == 0` materials as fully opaque (`transparency == 1.0`, `baseColorFactor[3] == 1.0`, no `alphaMode: "BLEND"`) matching SketchUp, and no longer double-multiply `color.a / 255` with `transparency` when `use_opacity == 1`. SketchUp-saved files (whose `CMaterial` 4th RGBA byte is always `255` — verified across all 189 unique repository `.skp` files and 570 private models) and all 2021+ VFF files are unchanged.

### Fixed — Python: read face attribute dictionaries in 2021+ (VFF) files (#285)

- Python's 2021+ VFF face parser (`packages/python/src/openskp/_core.py`, `AC0D > D007 > DC05`) now extracts face attribute dictionaries via `extract_attribute_dictionaries(d007)` (guarded on the `B436` tag bytes so unmarked and UV-only faces pay no extra TLV parse cost and stay compact in `PackedFaces`) and exposes them on `Face.attribute_dictionaries`, matching TypeScript, .NET, Dart, C++, and Rust (all five of which already read 2021+ face attribute dictionaries) and matching SketchUp's C library (`SUFaceToEntity` / `SUEntityGetAttributeDictionaries`).
- Added matching 2021+ VFF and classic MFC face attribute dictionary tests across all six languages (`test_face_attribute_dictionaries.py`, `face-attribute-dictionaries.test.ts`, `FaceAttributeDictionariesTests.cs`, `face_attribute_dictionaries_test.dart`, `face_attribute_dictionaries_test.cpp`, `face_attribute_dictionaries_test.rs`) along with a writer-authored VFF fixture (`face_attribute_dictionaries_vff.skp`) covering UV-positioned faces with multiple dictionaries, empty dictionaries, plain faces, and component-definition faces.
- **Changed results (Python 2021+ `Face.attribute_dictionaries`):** faces in SketchUp 2021+ files now carry their decoded attribute dictionaries instead of returning `{}`; classic (pre-2021) face attribute dictionaries and all other five languages' outputs are unchanged.

### Added — Rust: VFF template extension and integrity helpers (#862)

- Added `create_vff_with_template(VffTemplate, VffCreateOptions)` to `packages/rust`: `VffTemplate` (with `From` impls for paths and byte slices) parses an existing SketchUp 2021+ VFF document into the writer's record tree and preserves every archive entry, material-folder XML, style, thumbnail, definition and unknown section while new geometry is appended. `Template::from_bytes` returns `SkpWriteError` for non-VFF, truncated, over-deep or missing-section input instead of panicking, and `read_zip` rejects oversized or implausible-ratio template entries (decompression bombs).
- Added the public integrity helpers `compute_integrity_word()`, `read_stored_integrity_word()` and `check_integrity()` for any VFF file's embedded ZIP archive.
- Enabled Rust scenario `05_template_extension.skp` in `.github/workflows/ci-writer-parity.yml` (Rust now runs all five scenarios) and added `tests/create_vff_template_test.rs` covering the blank round-trip, extending a template that already has materials, layers, definitions and scenes, integrity helpers, corrupt/missing templates and ZIP-bomb metadata.
- No new `.expect()`/`.unwrap()` in `packages/rust/src`; the new code is LF-only and compiles cleanly for the 32-bit `wasm32-unknown-unknown` viewer target.

### Fixed — Python: `create()` rejects NaN and infinite coordinates, and both writers reject a non-finite material opacity (#844)

- `create()` saved a NaN or an infinite number passed in geometry or in a placement, and the file read back with it. These calls now raise `SkpWriteError` and write nothing, as `create_vff()` and the classic writer's own `add_construction_point`, `add_text` and `add_dimension` already did: an `add_face` point (also in `holes`), an `add_polyline` point, the `center`, `normal` and `radius` of `add_circle` and `add_arc`, the `add_arc` angles, and the `translation`, `matrix3x3` and `rotation` of `add_instance`, `add_group_instance`, `add_group` and `add_image`, at the root and inside a component definition.
- `add_material(..., opacity=nan)` was accepted by `create()` and by `create_vff()`, and `add_texture_material` / `add_texture_material_bytes` by `create()`. All of them now raise `SkpWriteError`.
- **Changed results:** none for finite input; the bytes written are the same.

### Added — Rust: SketchUp 2021+ VFF writer (`create_vff()`) (#285, #862)

- Added a native SketchUp 2021+ VFF writer to `packages/rust` (`create_vff::create_vff`, `VffBuilder`, `build_blank_vff()`, `ComponentDefinitionBuilder`) matching the Python `create_vff()` and TypeScript `createVff()` feature set: faces with holes and auto-triangulation, solid and PNG/JPEG textured materials (with pure-Rust PNG including 16-bit greyscale and baseline/extended/progressive 8-bit JPEG average-colour decoding) and attribute dictionaries, positioned front/back UVs, tags/layers, component definitions with seeded deterministic GUIDs, groups and nested placements, circles, arcs, polylines, all typed attribute values on models/definitions/instances/groups/faces/layers/materials (written into `materials/<folder>/material.xml` under `<n0:AttributeDictionaries>`), leader and screen texts, linear dimensions, construction lines/points, section planes, camera, and scenes with hidden tags.
- Builds the empty 2021+ VFF document completely in code (`build_blank_vff()`), reusing the existing in-tree `deflate`, `zip::crc32`, TLV and legacy `create` option types. No `.skp` file, rendered SketchUp thumbnail, or byte blob is shipped or read at run time; `tests/vff_package_guard_test.rs` scans `src/` for `.skp` files and long hex/base64 blobs and checks the canonical blank-document SHA-256 digests.
- Added Rust as the fourth writer in the 2021+ VFF section of `.github/workflows/ci-writer-parity.yml` for the four blank-document scenarios (05, template extension, follows with the template API in the follow-up PR): seeded output matches Python with 0 masked bytes, unseeded output differs only in model/definition/instance GUIDs and timestamps, and parsed-model summaries match.

### Added — Python: ZIP64 output for >4 GiB purged `.skp` results (`openskp.purge` and `openskp purge`) (#825, #731)

- Extended `openskp.purge` (`packages/python/src/openskp/purge.py`, documented in `docs/PURGE.md`) so purged SketchUp 2021+ (VFF) files whose `model.dat` (or compressed archive / entry count) still exceeds 4 GiB write valid ZIP64 archives with `0063 >= 1` container high-size words instead of failing:
  - Writes 20-byte ZIP64 local extra fields (`0x0001` with 64-bit uncompressed/compressed sizes and `0xFFFFFFFF` local header sentinels) and Central Directory ZIP64 extra fields (`version_made=45`, `version_needed=45`, overflowing fields in APPNOTE 4.5.3 order), matching SketchUp's >4 GiB VFF archive layout.
  - Emits ZIP64 End of Central Directory (`PK\x06\x06`) and ZIP64 EOCD Locator (`PK\x06\x07`, with offsets relative to the VFF ZIP start) when entry count, central directory size, or central directory offset reaches ZIP64 limits.
  - Streams both kept `7C15` definition payloads (`_Stream.iter_read`) and untouched ZIP entries (`_ArchiveWriter.copy_from`) in 16 MiB chunks so >4 GiB inputs and >4 GiB outputs stay in bounded memory.

### Fixed — All 6 languages: SketchUp 3, 4, and 5 definition thumbnails and unreadable root entity lists (#831)

- **SketchUp 3, 4, and 5 `CThumbnail` / `CCamera` parsing:**
  - In SketchUp 4 and 5, `CCamera`'s body tail is 8 bytes rather than 10, followed by the thumbnail's `CDib` object pointer (null `0x0000` when unrendered, or a `CDib` class-ref/record when rendered). Previously, `_read_camera` / `readCamera` / `ReadCamera` skipped 10 bytes and `_read_thumbnail` / `readThumbnail` / `ReadThumbnail` returned before reading `CDib`: on SDK-written files with a null `CDib`, those two extra bytes accidentally consumed `0x0000`, whereas on files with a rendered definition thumbnail image they swallowed the `CDib` tag (`0x8003`), leaving `subtype = 4` to be read as the root entity count and dropping the entire root entity list.
  - In SketchUp 3 (`ver < 4`), `CThumbnail` carries no entity preamble before its 129-byte inline camera block and is likewise followed by a `CDib` object pointer. Previously, calling `preamble()` before `raw(129)` cancelled out only when `eye.x` started with `0x0000` and `CDib` was null; non-zero camera coordinates threw `back-ref to unwalked slot` and rendered `CDib` thumbnails swallowed the tag and dropped the root entity list.
  - Aligned the definition GUID string-marker re-anchor in TypeScript, .NET, Dart, C++, and Rust with Python's bidirectional `(-1, +1, -2, +2, -3, +3, -4, +4)` search (previously forward-only in those five ports).
- **Refuse unreadable root entity lists instead of returning an empty model:** when a classic file declares `root_count > 0` and zero root entities can be parsed (the very first root record fails to deserialize), all six readers now raise/return a parse error (`root entity list unreadable (declared N, read 0)`) instead of swallowing the failure and returning an empty model. Genuinely empty classic models (`root_count == 0`) and partial reads where at least one root entity was read (`unread_root_entities > 0` with warning) keep their existing behavior.
- Added SketchUp 2025 C API (`SUModelSaveToFileWithVersion`) regression fixtures `legacy_v3_def_thumbnail.skp`, `legacy_v4_def_thumbnail.skp`, and `legacy_v5_def_thumbnail.skp` (component definition with rendered PNG `CDib` thumbnail and non-zero camera coordinates followed by root geometry and placement) plus unreadable-first-root-entity tests across all six languages.
- **Changed results:** SketchUp 3, 4, and 5 files whose component definitions carry rendered `CDib` thumbnails or non-zero V3 thumbnail camera coordinates now read all trailing definitions and root geometry in all six readers instead of returning an empty root or failing on `CThumbnail`, and classic files with `root_count > 0` where zero root entities can be read now raise `SkpParseError` / `SkpParseException` instead of silently returning an empty model. All 1,164 existing repository `.skp` files and 357 private regression models produce identical results.

### Added — Python example: a parametric staircase written with `create()` (#798)

- `examples/python/staircase.py` writes a straight staircase from a total rise, a step count, a run per step and a width: one `Step` component definition placed once per step, two `Stringer` instances on a `Stringers` tag, and a wood material. `python examples/python/staircase.py --rise 108 --steps 15 --output stairs.skp` gives 15 steps with 7.2 in. risers. Example and test only; no library code changes.

### Fixed — TypeScript, .NET, Dart, C++, and Rust writers: RGBA alpha as opacity (#841, #837) and positive curve radius check (#856, #845) (#285)

- Carried two writer fixes from Python to TypeScript, .NET, Dart, C++, and Rust (matching Python PRs #841 and #856 across both classic `create()` and 2021+ VFF `createVff()` / `NewVffFile()` writers):
  - **RGBA alpha without `opacity` (#841, #837):** `add_material` / `addMaterial` / `AddMaterial` in TypeScript (`create.ts`, `create-vff.ts`), .NET (`Create.cs`; `CreateVff.cs` already handled this), Dart (`create.dart`), C++ (`create.cpp`), and Rust (`src/create/mod.rs`) now writes an RGBA colour alpha below 255 without an explicit `opacity` as the material's opacity (`alpha / 255`, `use_opacity = 1`), and stores the colour's own alpha byte as `255` in classic `CMaterial` records; an explicit `opacity` still wins over the RGBA alpha while storing colour alpha `255`. Verified with SketchUp 2025's C API (`SketchUpAPI.dll`, `load_status = 0`, `SUModelFixErrors = 0`) across all six classic writers and all three 2021+ VFF writers (`use_opacity = true`, `opacity = 0.352941` for alpha `90` and `0.5` for explicit `opacity = 0.5`).
  - **Positive curve radius check (#856, #845):** `add_circle` / `addCircle` / `AddCircle`, `add_arc` / `addArc` / `AddArc` (on both root builders and component definitions), and VFF `addCircleCurve` / `AddCircleCurve` now reject zero or negative radii (`<= 0`, including `-0.0`) with a write error (`a curve radius must be positive`) before mutating the builder, leaving the builder usable for subsequent calls.
- Added an `rgba_opacity` scenario to the six-port classic Writer Parity CI check and added `RgbaGlass` / `ExplicitGlass` materials to the 2021+ VFF Writer Parity CI check in `.github/workflows/ci-writer-parity.yml` (all writers byte-identical to Python/C++), plus regenerated the Dart and Rust `create_reference` fixtures (`materials_and_layers.skp` and `layers_extra.skp`) to match Python/C++.
- **Changed results:** in TypeScript, .NET, Dart, C++, and Rust writers, passing an RGBA colour with `a < 255` to `addMaterial` / `AddMaterial` / `add_material` without `opacity` now sets SketchUp's material opacity to `a / 255` and stores colour alpha `255` (instead of leaving `use_opacity` off or dropping alpha in VFF), and calling `addCircle` / `addArc` / `addCircleCurve` with `radius <= 0` now throws/returns a write error instead of writing a flipped or zero-radius curve. RGB colours and explicit `opacity` with `a == 255` produce identical bytes.

### Added — Python: purge unused tags, empty tag folders, and unused styles (`openskp.purge` and `openskp purge`) (#825, #731)

- Extended `openskp.purge(src, dst=None, *, dry_run=False)` (`PurgeResult`) and `openskp purge` for SketchUp 2021+ (VFF) `.skp` files to also remove unused tags (layers), empty tag folders, and unused styles in the same streaming pass (`docs/PURGE.md`):
  - **Unused tags (`F801 > 3A98 > 3A99 > 3C8C`)**: keeps `Layer0` and every tag referenced (`D207`) by any root entity, hidden entity, nested entity, edge, instance, or kept definition; removes unused tags (including tags used only inside definitions removed in the same pass and tags referenced only in scene hidden-tag lists `0702 > 7150`, stripping removed IDs from `7150` and folder `3E84` lists), resets an unused active tag (`3A9A`) to `Layer0`, and removes unreferenced `materials/Layer_*` archive folders when no kept tag, material, or `material.xml` references them.
  - **Empty tag folders (`F801 > 3A98 > 3A9B > 3E80`)**: recursively prunes non-root tag folders that hold no kept tags or non-empty subfolders (including folders emptied by tag/subfolder removal) and strips removed folder IDs from scene hidden-folder lists (`0702 > 7159`), matching SketchUp's `layers.purge_unused_folders` / `SUModelPurgeEmptyLayerFolders`.
  - **Unused styles (`0602 > 6978 > 6979 > 6B6C`)**: keeps the active style (`697A`), its working-copy style (`697B`), and every style referenced by a scene (`0702 > 714C`); removes all other styles and drops their `styles/<folder>/*` archive entries when not referenced by any kept style or `style.xml`.
  - Extended `PurgeResult` (and `--dry-run`, `--json`, and `format_text()`) with `tags_before`, `tags_removed`, `tag_folders_before`, `tag_folders_removed`, `styles_before`, and `styles_removed`.

### Fixed — C++ and Rust: empty-earcut fan fallback, exact material opacity, and baked scene parity with Python (#285)

- Aligned `build_scene()` and `build_instanced_scene()` in C++ (`packages/cpp/src/triangulator.cpp`, `face_groups.{hpp,cpp}`, `scene.cpp`, `instanced_scene.cpp`) and Rust (`packages/rust/src/triangulator.rs`, `face_groups.rs`, `scene_build.rs`, `instanced_scene_build.rs`) with Python's reference behavior on three scene differences (TypeScript, .NET, and Dart already matched Python):
  - **Empty-earcut fan fallback:** when `earcut_2d` returns no triangles for a degenerate or self-touching face whose outer loop has at least three valid vertices, C++ and Rust now fall back to fan triangulation of the outer loop (`loops[0]`), matching Python's `_triangulate_face()`, instead of dropping the face.
  - **Full-precision material opacity:** removed the `uint8_t` alpha byte quantization in `FaceColorKey` / `GroupKey` and kept exact `double` / `f64` opacity (`clamp(a, 0, 255) / 255.0 * clamp(transparency, 0.0, 1.0)`) through material grouping, `GltfMaterial.pbr_metallic_roughness.base_color_factor[3]`, and instanced mesh resource keys (so e.g. `0.3` stays `0.3` instead of `77 / 255 = 0.301961`).
  - **Baked `build_scene()` front-before-back material order:** locked in the first-encounter front-before-back `build_local_face_groups()` material order (landed in #865) for baked `build_scene()` with dedicated C++ and Rust unit tests and extended the six-port scene parity step in `.github/workflows/ci-writer-parity.yml` to verify both `build_instanced_scene()` and `build_scene()` (primitive material indices, `unpainted_back`, triangle counts, material order, and exact floating-point `alpha` within `1e-6`) across 12 classic and 2021+ VFF models.
- **Changed results:** in C++ and Rust, degenerate/self-touching faces where `earcut_2d` previously returned empty now emit fan triangles instead of disappearing (recovering dropped primitives and materials on complex real-world models), `base_color_factor[3]` on translucent materials with fractional `transparency` (such as `0.3`, `0.5`, `0.7`) now emits the exact unquantized float instead of `round(alpha * 255) / 255`, baked `Scene.glb_primitives` geometry names drop the redundant quantized alpha byte suffix, and materials differing only by sub-`1/255` opacity remain distinct. Python, TypeScript, .NET, and Dart outputs are unchanged.

### Added — TypeScript, .NET, Dart, C++ and Rust: COLLADA 1.4.1 (`.dae`) and Google Earth KMZ export (#285)

- Ported COLLADA 1.4.1 (`.dae`) and Google Earth `.kmz` export (#752) from Python to TypeScript (`packages/typescript/src/dae.ts`, `kmz.ts`, and `openskp convert` `.dae`/`.kmz` CLI support with `--latitude`/`--longitude`/`--heading`), .NET (`OpenSkp/DaeExport.cs`, `KmzExport.cs`), Dart (`lib/src/dae_export.dart`, `kmz_export.dart`), C++ (`include/openskp/dae_export.hpp`, `kmz_export.hpp`, `src/dae_export.cpp`, `kmz_export.cpp`), and Rust (`src/dae_export.rs`, `kmz_export.rs`, `zip.rs`).
- All six languages share the same COLLADA 1.4.1 output: one `<geometry>` per material, Z-up in metres (`(x, y, z) -> (x, -z, y)` preserving winding), per-vertex normals, UVs and `<image>` references under `texture_dir`, Lambert effects with `A_ONE` transparency and `GOOGLEEARTH/double_sided` extras, and optional primitive filtering.
- All six languages implement Google Earth KMZ placement (`GeoLocation`, `location_from_attributes` / `location_from_model` gated on `UsesGeoReferencing`, `360 - GeoReferenceNorthAngle` heading, `default_include` skipping imported location terrain/snapshot and hidden tags, `to_kml`, `to_kmz_bytes`, `export`), writing `doc.kml` as the first ZIP entry followed by `models/model.dae` and `models/<texture>`.
- Fixed four COLLADA 1.4.1 XSD conformance issues in Python's `openskp.export.dae` (and matched across all five ports): deterministic `<created>`/`<modified>` (`1970-01-01T00:00:00Z`) in `<asset>`, omitting empty `<library_images>` / empty scene libraries, `xs:NCName`-sanitizing `name` attributes on `<material>`, `<geometry>`, `<node>`, and `<visual_scene>`, and formatting `-0` as `0`.
- **Changed results (Python `openskp.export.dae`):** `.dae` output now includes `<created>`/`<modified>` inside `<asset>`, omits empty `<library_*>` / `<scene>` elements, sanitizes non-`NCName` characters (such as spaces or brackets) in `name` attributes to `_`, and normalizes `-0` to `0` so every exported file validates against the COLLADA 1.4.1 XSD schema.

### Added — Python: streaming purge of unused definitions, materials, and thumbnails (`openskp.purge` and `openskp purge`) (#825, #731)

- Added `openskp.purge(src, dst=None, *, dry_run=False)` (`PurgeResult`) and the `openskp purge INPUT [OUTPUT] [--dry-run] [--json]` CLI subcommand for SketchUp 2021+ (VFF) `.skp` files, documented in `docs/PURGE.md`:
  - Streams `model.dat` sequentially one definition at a time and reads 64-bit container sizes via the `0063` upper-32-bit size word (`F401`, `F901`, `7017`, `7117`), allowing files whose `model.dat` exceeds 4 GiB to be purged in bounded memory while writing updated container size words (`0063 = 0` once under 4 GiB) and copying every kept record byte for byte without rebuilding the model.
  - Removes component and group definitions unreachable from `ROOT` (including definitions placed only inside other unused definitions, sharing `_reachable_definition_ids` with `openskp.health_report`), unused paint materials (`CA32 == 0`) and their embedded archive files, and definition thumbnails referenced only by removed definitions.
  - Preserves the selected material referenced by tag `30D6` (and omits `30D6` whenever its material ID is not among kept materials so SketchUp's C API never rejects the output), protects non-paint/layer materials outside `F701` and shared texture folders referenced by any kept `material.xml` (colourized and PBR materials), preserves raw UTF-8 ZIP filenames without CP437 mojibake, and recomputes the universal SketchUp 2021–2026 VFF header integrity word via `health._vff_integrity_word_from_crcs`.
  - Never modifies the input file (refusing same-file overwrites and writing atomically via a sibling `.purge-tmp` file), refuses classic pre-2021 files (`ValueError`) and damaged archives (`SkpParseError`), and supports `--dry-run` / `dst=None` reporting without writing.

### Changed — C++ and Rust: match Python's instanced-scene order for meshes, primitives, materials, and nodes (#285)

- Aligned `build_instanced_scene()` in C++ (`packages/cpp/src/internal.hpp`, `geometry.cpp`, `legacy.cpp`, `face_groups.{hpp,cpp}`, `instanced_scene.cpp`) and Rust (`packages/rust/src/internal/{mod,geometry}.rs`, `legacy/mod.rs`, `face_groups.rs`, `instanced_scene_build.rs`) with Python's reference order (which TypeScript, .NET, and Dart already matched):
  - `GeometryBuilder` now records face encounter order (`face_order`), and `build_local_face_groups()` returns face groups in first-encounter order instead of sorting by `EntityId` and `GroupKey` (RGB colour).
  - `walk()` now registers a definition's `mesh_resource_id` after recursing into its children (post-order), matching Python's `instanced_scene.py`, so `mesh_resources`, `gltf_materials`, `textures`, and node `mesh_resource_id` assignments line up identically by position across all six ports.
- Added a six-port instanced-scene order parity step to `.github/workflows/ci-writer-parity.yml` checking mesh names, per-mesh primitive material indices, material names, node names/resource IDs, and curve resources by list position across classic and 2021+ VFF models.
- **Changed results:** in C++ and Rust, `InstancedScene.mesh_resources`, per-mesh `LocalPrimitive` order, `gltf_materials`, `textures`, and node `mesh_resource_id` numbering (plus baked `Scene` per-definition face-group order) now follow Python's face-encounter and post-order traversal order instead of RGB-sorted / pre-order order. Geometry, bounds, and counts are unchanged; Python, TypeScript, .NET, and Dart outputs are unchanged.

### Fixed — all six languages: pre-2014 classic `CImage` records without a GUID and overstated classic definition counts (#853)

- All six classic (MFC) readers (`packages/python/src/openskp/legacy.py`, `packages/typescript/src/legacy.ts`, `packages/dotnet/OpenSkp/Legacy.cs`, `packages/dart/lib/src/legacy.dart`, `packages/cpp/src/legacy.cpp`, and `packages/rust/src/legacy/archive.rs`) now gate `CImage`'s trailing 16-byte GUID on archive version `>= 14` (SketchUp 2014+, matching `CComponentInstance` and `CGroup`, verified across SketchUp 3–2020 with SketchUp's C library) and gate its source-path string on `ver >= 5` (or an inline string marker), so pre-2014 classic files containing images (such as SketchUp 8 or SketchUp 4 files) no longer over-read into the following record or fail with `definition list misaligned`.
- The classic top-level definition loop now stops when the cursor no longer points at a `CComponentDefinition` record (`_definition_starts_at` / `definitionStartsAt` / `DefinitionStartsAt` / `definition_starts_at`), so older files whose declared definition count exceeds the definitions that follow (such as SketchUp 7 files declaring 4 definitions followed by 3 definitions and then the root entity count) no longer misread the root entity count as an object back-reference or fail with `implausible root entity count`.
- **Changed results:** previously rejected or truncated pre-2014 classic `.skp` files containing `CImage` entities or an overstated definition count now parse cleanly across all six languages; all previously parsing classic and 2021+ files produce identical counts.

### Added — Python: health report size breakdown, damage checks, broken references, and verdict (#826, #731)

- Extended `openskp.health_report(source)` and `openskp info --health [--json]` with four new areas across 2021+ VFF and classic SketchUp 3–2020 MFC `.skp` files (as well as in-memory `SkpModel` objects), all documented in `docs/HEALTH.md`:
  - **Size breakdown and purge savings** (`SizeBreakdown`, `DefinitionSizeItem`, `TextureSizeItem`, `AttributeDictionarySizeItem`): reports file size, `model.dat` raw/compressed bytes, heaviest definitions, unused/unreachable definitions, heaviest and unused textures (reachability-aware so textures used only inside unused definitions count as purgeable), attribute dictionary byte footprints across VFF `model.dat` (`B436`+`B536`), VFF `materials/*/material.xml` (`<n0:AttributeDictionary>`), and classic `CAttributeNamed` records, styles, thumbnails, and estimated disk bytes freed by purging (`purge_savings_bytes`).
  - **File and container damage checks** (`DamageReport`, `WrongSizeWord`, `BadCrcEntry`): checks `model.dat` over 4 GiB and 32-bit wrapped TLV container length words (`F401`, `F901`, `7017`, `7117`), overflowing or trailing TLV record size words in `model.dat` and `meta/meta.dat`, ZIP local/central/decompressed size mismatches and truncated ZIP/MFC streams, the universal SketchUp 2021–2026 VFF header integrity word, and streaming O(1)-RAM CRC-32 / DEFLATE verification of every VFF ZIP entry. Damaged `.skp` files whose full `parse()` fails with `SkpParseError` still return a structured `ModelHealthReport` carrying all container/TLV findings and `parse_error` (non-SKP files and missing paths still raise).
  - **Broken references** (`BrokenReference`): reports instances referencing missing definitions, entities or VFF `C832` catalog entries referencing missing or malformed materials, and missing/malformed styles (VFF active/listed/working-copy `style.xml`, VFF scene `0702 > 7148 > 4C71` style IDs, and SketchUp 6+ classic files with no `CSkpStyle` records).
  - **Plain verdict line** (`verdict` and plain ASCII `verdict_text`): `"fine"`, `"purge would save <size>"`, or `"needs repair (<reasons>)"`, printed first by `format_text()` and included in `to_dict()` / `--json`.

### Fixed — C++, .NET, Dart, Rust and TypeScript: hard-edge vertex normals are no longer averaged across faces (#850)

- The local face-group vertex deduplication key in C++ (`packages/cpp/src/face_groups.hpp`, `packages/cpp/src/face_groups.cpp`), .NET (`packages/dotnet/OpenSkp/FaceGroups.cs`), Dart (`packages/dart/lib/src/face_groups.dart`), Rust (`packages/rust/src/face_groups.rs`), and TypeScript (`packages/typescript/src/face-groups.ts`) now includes the face side's normal quantized to 6 decimal places (ties-to-even integer millionths, folding `-0.0` to `0`), matching Python PR #859.
- Previously, two faces meeting at a hard edge whose default UV projection landed on the same `(u, v)` coordinate (for example, any corner at the origin `(0, 0, 0)`, which projects to `(0, 0)` on every axis-aligned face) shared one output vertex and summed their face normals, shading flat corners diagonally. Coplanar faces with the same normal still share vertices.
- In TypeScript, corners joined by a smooth edge (`SMOOTH_EDGE = 0x10`, #456) continue to share their smoothed surface normal via `smooth.root`; only hard-edge corners carry the quantized side normal in their key.
- **Changed results:** baked and instanced scenes (`build_scene` / `build_instanced_scene` and downstream GLB/OBJ/PLY/Fragments exports) emit distinct vertices with single-face normals at hard-edge corners where UVs coincide (for example, a plain box at the origin emits 24 vertices instead of 19, and two 90° triangles at the origin emit 6 vertices instead of 4). Triangle counts are unchanged.

### Added — Python: model health report (`openskp.health_report` and `openskp info --health`) (#731, #826)

- Added `openskp.health_report(source)` (`ModelHealthReport`, `DefinitionHealth`, `DuplicateMaterialGroup`, `MaterialHealthItem`, `TagHealthItem`, `HealthSource`) and the `openskp info --health [--json] file.skp` CLI option across 2021+ VFF and classic SketchUp 3–2020 MFC `.skp` files (as well as parsed `SkpModel` objects), reporting plain structural facts paired with the exact binary record, TLV tag path, or ZIP entry where each item was found (`docs/HEALTH.md`):
  - Per definition (`model.root` and every component, group, and image definition in `model.definitions`) and rolled up across the model: solids (`is_solid`, where `face_count > 0` and every edge is used by two face co-edges, plus `is_manifold` with no nested placements), manifold edges (`2` face uses), open edges (`1` face use), stray edges (`0` face uses), non-manifold edges (`3+` face uses), zero-length edges, instance counts, and cycle-safe `O(|D| + |I|)` reachability from `ROOT`;
  - Unused definitions (`instance_count == 0` anywhere in the file), unreachable definitions (placed only inside unused definitions), and empty definitions;
  - Duplicate material groups (2+ user materials under distinct names sharing RGB colour, opacity, colourization mode, and raw embedded texture bytes), unused materials (across faces, placements, annotations, edges, section planes, and guides), missing-texture materials, unused non-`Layer0` tags, and classic partial-read (`unread_root_entities`) counts.

### Added — .NET: SketchUp 2021+ VFF writer (`SkpCreate.NewVffFile()`), VFF section planes, dimension text overrides, and material XML attributes (#285)

- Added a native SketchUp 2021+ VFF writer to `OpenSkp` (`SkpCreate.NewVffFile()` / `VffBuilder`, `BlankDocumentVffBuilder`, `VffWriter/{Tlv,Archive,Uv,JpegAverage,Template}.cs`, `CreateVff.cs`) matching the Python `create_vff()` and TypeScript `createVff()` feature set: faces with holes and auto-triangulation, solid and PNG/JPEG/16-bit greyscale textured materials (with RGBA alpha-to-opacity conversion and pure-C# JPEG average colour decoding), positioned front/back UVs, tags/layers, component definitions (with seeded deterministic GUIDs when `GuidSeed` is set), groups and nested placements, circles, arcs, polylines, all 9 typed attribute value kinds on models, definitions, instances, groups, faces, layers, and materials (written into `materials/<folder>/material.xml` under `<n0:AttributeDictionaries>`), leader and screen texts, linear dimensions, construction lines/points, section planes (including active section plane), camera, scenes with hidden tags, extending existing 2021+ VFF templates, and VFF integrity word helpers (`SkpCreate.CheckVffIntegrity`, `ComputeVffIntegrityWord`, `ReadStoredVffIntegrityWord`).
- Builds the empty 2021+ VFF document completely in code (`BlankDocumentVffBuilder.BuildBlankVff()`, byte-identical to Python and TypeScript's canonical SHA-256 digests) with zero `.skp` files or SketchUp-made byte blobs in the source tree or built NuGet `.nupkg` package (verified by `BlankDocumentVffTests`).
- Closed three `.NET` VFF reader gaps so `.NET` round-trips every feature it writes: VFF 2021+ section planes (`9313` -> `5C44` in `Tlv.cs` and `Geometry.cs`), VFF linear dimension text overrides (`0x59D9` inside `0x59D8` in `PagesDimensions.cs`), and VFF `material.xml` `<n0:AttributeDictionaries>` (`Geometry.cs`).
- Verified across all five 2021+ VFF Writer Parity scenarios against Python's `create_vff()` (0 masked bytes when seeded, 0 non-GUID/timestamp diffs when unseeded) and against SketchUp 2025's C library (`SketchUpAPI.dll`, `SUModelFixErrors == 0`), and added `.NET` alongside Python and TypeScript in `.github/workflows/ci-writer-parity.yml`.
- **Changed results:** `SkpFile.Open()` / `SkpFile.Parse()` in `.NET` now populates `SectionPlanes` on 2021+ VFF models, `Dimension.Text` for VFF dimension text overrides, and `Material.AttributeDictionaries` from 2021+ `material.xml` `<n0:AttributeDictionaries>`.

### Added — TypeScript, .NET, Dart, C++ and Rust: `Edge.casts_shadows` (#835)

- Ported `Edge.casts_shadows` (#814) to the remaining five languages: `Edge.castsShadows` in TypeScript (`packages/typescript/src/model.ts`) and Dart (`packages/dart/lib/src/model.dart`), `Edge.CastsShadows` in .NET (`packages/dotnet/OpenSkp/Model.cs`), `Edge::casts_shadows` in C++ (already populated in `packages/cpp`, now covered by the shared fixture tests and cross-language verification), and `Edge::casts_shadows` in Rust (`packages/rust/src/model.rs`).
- 2021+ VFF files decode bit `0x02` of the edge's `D307` draw-flags record (defaulting to `true` when absent); classic MFC files decode `CDrawBase` byte 3 (`casts_shadows`, bit `0x02`, alongside byte 4 `receives_shadows`, bit `0x04`), returning `true` for SketchUp 3 (`< V4`) and as the default when no flag record is present.

### Fixed — Python: `add_circle` and `add_arc` accept a zero or negative radius (#845)

- `add_circle` and `add_arc` in `create()` and `create_vff()`, on the builder and on a component definition or group, and `create_vff()`'s `add_circle_curve`, now raise `SkpWriteError` (`a curve radius must be positive`) for a radius of zero or below. A negative radius used to be written into the arc record as given, and the curve came out as the circle of radius `abs(radius)` turned half a turn about its normal. A zero radius was already refused for a circle and for `create_vff()`'s arc, by later checks with less direct messages (`face points are collinear or degenerate`, `a curve has a repeated adjacent point`); `create()`'s `add_arc` accepted it and wrote an arc with every point on the centre.

### Fixed — Python and C++: GLB `baseColorFactor` of a colorized texture that could not be baked is linear (#849)

- When a colorized material's texture is not baked (Python: Pillow is not installed; C++: the image is corrupt or over the decode size limit), the GLB writers keep the untinted image and multiply it by the material colour. That colour was written to `baseColorFactor` as stored, in sRGB, although glTF defines the factor as linear, so the tint rendered too light. `packages/python/src/openskp/export/glb.py`, `packages/cpp/src/glb.cpp`, and `packages/cpp/src/instanced_glb.cpp` now convert RGB with the existing sRGB-to-linear helper, as they already do for untextured materials. Alpha is unchanged.
- **Changed results:** only GLB files exported through this fallback change. Baked colorized textures (white factor), plain textures, and untextured materials are written as before.

### Fixed — all six languages: classic linear dimensions attached to geometry inside components, groups, edges, faces, and guides (#840)

- Classic (`CDimensionLinear`) endpoint resolution in Python (`packages/python/src/openskp/legacy.py`), TypeScript (`packages/typescript/src/legacy.ts`), .NET (`packages/dotnet/OpenSkp/Legacy.cs`), Dart (`packages/dart/lib/src/legacy.dart`), C++ (`packages/cpp/src/legacy.cpp`), and Rust (`packages/rust/src/legacy/archive.rs`, `packages/rust/src/legacy/mod.rs`) now preserves and follows the full connection record instead of dropping endpoints whenever the instance path is non-empty or the target is not a bare `CVertex`.
- Endpoints attached inside one or more component or group placements (`CComponentInstance` / `CGroup`, including mirrored, non-uniformly scaled, and homogeneous uniform-scale `xf[12] != 1` transforms, as well as component-owned dimensions pointing into child placements) are transformed back through the instance path in reverse order into the dimension owner's coordinate space, matching SketchUp's `SUDimensionLinearGetStartPoint` / `SUDimensionLinearGetEndPoint`.
- Supports all classic `CConnectionPoint` target types: free points (`1`), `CVertex` (`2`), `CConstructionPoint` (`3`), `CEdge` midpoint (`4`) and parametric point (`5`), `CConstructionLine` parametric point (`6`), and `CFace` UVW anchor (`7`), handling inline-serialized target and path slots, burn-band slot translation, evicted definition builders in TypeScript, and leaving multi-entity intersections (`extra` / `second` paths) or malformed/non-finite entries unresolved without leaking local coordinates.
- **Changed results:** `Dimension.a` / `Dimension.b` in classic (SketchUp 3 to 2020) files now resolve to coordinates in the dimension owner's space where they previously returned `None` / `null` (for example, `capilla_quiroz_v17.skp` goes from 2/28 unresolved to 0/28 unresolved across all six languages). 2021+ VFF files are unchanged.

### Fixed — all six languages: classic scenes saved by SketchUp 2025 (#836)

- When SketchUp 2025 saves down to the classic format (for example SketchUp 2017), each `CViewPage` record carries capture-flag bit `0x200` (`SUSceneSetUseEnvironment`, yielding `0x3FF` when every scene property is captured) with no extra bytes in the classic record layout.
- All six classic scene readers (`packages/python/src/openskp/legacy.py`, `packages/cpp/src/legacy.cpp`, `packages/typescript/src/legacy.ts`, `packages/dotnet/OpenSkp/LegacyPages.cs`, `packages/dart/lib/src/legacy_pages.dart`, and `packages/rust/src/legacy/pages.rs`) rejected capture flags with any bit above `0x1FF`, causing `read_page_list` to abort and return 0 scenes.
- Raised the accepted classic capture-flag mask to `0x3FF` across all six languages (still rejecting narrow-scan-only `0x0C00`/`0x0C20` headers) and added a scrubbed SketchUp 2025-saved-as-2017 fixture (`packages/cpp/tests/fixtures/garden_studio_su2017.skp`) with tests in every language.
- **Changed results:** classic `.skp` files saved from SketchUp 2025 with the environment capture-flag bit (`0x200`) set now return all saved scenes (`Page` names, `selected`, `capture_flags`, cameras, hidden layers, and hidden entities) instead of `0` scenes.

### Fixed — all six languages: `create()` saves a hole wound opposite to the face's outer boundary (#815)

- `add_face(..., holes=[...])` saved each hole in the order it was passed. SketchUp itself always saves a hole wound opposite to the outer boundary, and a reader that depends on it could import a hole passed wound the same way as the boundary as an invalid face. The writer now reverses such a hole, so every file it writes winds holes as SketchUp does. Pass a hole wound either way, as before; a hole already wound opposite to the boundary is written byte-for-byte as before. `create_vff()` already did this.

### Fixed — Python and TypeScript: seeded VFF component-definition GUIDs and VFF material attribute dictionaries (#285)

- `add_component_definition()` in Python (`packages/python/src/openskp/create_vff.py`) and `addComponentDefinition()` in TypeScript (`packages/typescript/src/create-vff.ts`) now pass `None` / `null` to `Template.add_definition` when no explicit `guid` is supplied instead of generating an unseeded random UUID eagerly, so `guid_seed` / `guidSeed` seeds component-definition GUIDs the same way as group, instance, and model GUIDs — writing the same scene twice with the same seed, `save_time`, and `definition_time` now produces identical bytes in both languages.
- `create_vff()` / `createVff()` (`packages/python/src/openskp/_vff_writer/template.py`, `packages/typescript/src/vff-writer/template.ts`) now write material attribute dictionaries into `materials/<folder>/material.xml` under `<n0:AttributeDictionaries>` (with `xmlns:n0="http://sketchup.google.com/schemas/1.0/types"` on `<mat:material>`) instead of inside `model.dat`'s `0x32C8` record, matching SketchUp 2021+ so `SUEntityGetAttributeDictionaries` in `SketchUpAPI` sees every dictionary and value with `SUModelFixErrors == 0`.
- Both VFF readers (`packages/python/src/openskp/_core.py`, `packages/typescript/src/geometry.ts`, `packages/typescript/src/index.ts`) now parse `<n0:AttributeDictionaries>` from `materials/*/material.xml` into `Material.attribute_dictionaries` / `Material.attributeDictionaries`.
- Documented the 1-ULP cross-runtime `sin`/`cos` difference and parity-check allowance in `docs/LANGUAGE_PARITY.md`, and corrected the `toJSON` / `Instance.properties` comments in `packages/typescript/src/index.ts` and `packages/typescript/src/model.ts`.
- **Changed results:** `Material.attribute_dictionaries` / `Material.attributeDictionaries` on 2021+ VFF files now returns custom material dictionaries stored in `material.xml` instead of `{}`; seeded `create_vff()` / `createVff()` runs with component definitions now produce deterministic definition GUIDs across runs; and `create_vff()` / `createVff()` writes material dictionaries to `material.xml` rather than `model.dat`.

### Fixed — Python: `create()` and `create_vff()` write an RGBA alpha as the material's opacity (#837)

- `add_material("Glass", (170, 205, 225, 90))` without `opacity=` gave a material SketchUp showed opaque: `create()` left the alpha only in the colour, with the opacity flag off, and `create_vff()` dropped it. Both writers now write the alpha as the opacity (`a / 255`). An explicit `opacity=` wins over the alpha, as before. `create()` stores the colour's own alpha as 255 in both cases, so OpenSKP and SketchUp read the same colour.

### Fixed — all six languages: 2021+ VFF texture image lookup order and `<mat:pbrMR>` / `thumbnail.*` exclusion (#285)

- Fixed 2021+ VFF texture image resolution across Python (`openskp._core._extract_texture`), TypeScript (`src/geometry.ts` `parseMaterialXml` / `resolveTextureBytes`), .NET (`Geometry.ExtractTexture`), Dart (`Geometry._extractTexture`), C++ (`src/core.cpp` `material_xml`), and Rust (`src/internal/core.rs` `material_xml`) to check the entry named by `textureFilename` first, then `<mat:images><mat:image path>` (with or without leading `./`, in the same folder or another material's folder, preserving dot-prefixed basenames such as `.png`), and only then the `materials/<folder>/` sibling fallback.
- Excluded `thumbnail.*` and every map file listed by `<mat:pbrMR>` (`normal_texture`, `roughness_texture`, `metallic_texture`, `occlusion_texture`, by `path` and `file_name`) from the folder fallback so SketchUp 2025 PBR materials whose colour image lives in another material's folder never pick a normal, roughness, metallic, occlusion, or thumbnail image as their colour texture.
- In Python (`openskp._core._extract_texture`), also resolved UTF-8 non-ASCII archive paths stored with ZIP General Purpose Bit 11 (`0x800`) unset (`flag_bits == 0`, decoded as CP437 by `zipfile.ZipFile`), matching the other five ports.
- Added writer-authored `writer_pbr_shared_image_2025.skp` and unit tests across all six languages.
- **Changed results:** 2021+ / 2025 VFF PBR materials whose colour texture is referenced via `<mat:images><mat:image path>` in another material's folder now resolve their colour image (matching `SUTextureGetImageRep`) instead of a sibling PBR map or thumbnail.

### Changed — all six languages: the docs say that scene colours are sRGB (#832)

- `gltf_materials` / `gltfMaterials` / `GltfMaterial::base_color_factor` of `Scene` and `InstancedScene` hold the SketchUp colour divided by 255 (sRGB, 0 to 1), not glTF's linear values; only GLB files written by the exporters are linear (#650). This is now said next to the field in every language and in `docs/API_DESIGN.md`. No behaviour changes.

### Added — Python: `Edge.casts_shadows` (#814)

- `Edge.casts_shadows` field decoded across both modern VFF (`D307` bit `0x02`) and classic MFC (`CDrawBase`) `.skp` files.

### Changed — Python and TypeScript: `openskp convert` to `.glb` opens at the right size, with see-through glass (#817)

- **Changed behaviour — Python command line:** `openskp convert model.skp model.glb` now writes metres, glTF's own unit. It wrote millimetres, so a glTF reader such as Unreal, Blender or three.js showed the model 1000 times too large. The TypeScript command line already wrote metres.
- **Python API:** `glb.export()` and `instanced_glb.export()` accept `units="m"`. The default stays `units="mm"` for now and **changes to `"m"` in a later release**; pass `units="mm"` explicitly to keep millimetres.
- **Python:** the `.glb` now carries each material's `alphaMode`, so glass and other see-through materials are no longer opaque, and textured materials are `MASK` when their images are embedded. The other five languages already wrote it.
- **Python and TypeScript command lines:** `openskp convert` takes `--textures` to embed the texture images and `--instanced` to store each component's mesh once instead of a copy for every placement. Both are off by default, as before, and only apply to `.glb` output.

### Added — Python: `Face.layer_name` and `Edge.layer_name` (#816)

- The typed model now gives a face's and an edge's tag name, `""` for the default, as the `layer` string of the other ports does. `Face.layer` and `Edge.layer` are unchanged: they stay the layer id.

### Changed — all six languages: the classic format is named as SketchUp 3 to 2020

- The error `open_existing()` gives for a 2021+ file, and the comments of the classic reader and the editor, said "SketchUp 2013-2020". They now say "SketchUp 3 to 2020", which is what the readers and `open_existing()` accept. Only the wording changes; code that matches on the old error text needs the new one.

## [1.8.0] — 2026-12-04 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.7.0):
>
> - **Write SketchUp 2021+ files.** `create_vff()` in Python (@zbyte64 in #655, #686 and #716) and
>   `createVff()` in TypeScript (#787) write the current file format: faces, materials and textures,
>   tags, components and groups, curves, attributes, texts, dimensions, guides, section planes and
>   scenes. The two writers give the same bytes.
> - **No package holds a file made by SketchUp any more (#559).** The empty document every writer
>   starts from is built in code, in all six languages, and new files start with OpenSKP's own
>   defaults: a plain white style, no geo-location, decimal units.
> - **On the command line:** `openskp info` and `openskp convert` in Python (@isyanpcr in #689) and
>   `npx openskp` in TypeScript (@andretorresdg in #760).
> - **Python, for data and privacy (#731):** `openskp dataset build` turns folders of models into
>   labelled meshes for machine learning; `openskp info --provenance` lists what a file records
>   about where it has been (user folders in paths, network shares, contributor IDs, location), and
>   `openskp scrub` writes a copy without it. Also COLLADA (`.dae`) and Google Earth KMZ export
>   (@richard-epsilla in #752).
> - **Models look as they do in SketchUp.** Textures recoloured in SketchUp are tinted in scenes and
>   GLB files (#285); hidden faces, groups and components are left out (#754; Python by
>   @richard-epsilla in #749); a face textured on both sides keeps each side's own placement (#754,
>   #750); per-face tag colours and the *Color by Tag* setting are read (#697).
> - **More files open, and more of what is in them.** SketchUp 3 files (#284); scenes of files
>   SketchUp 2018 saved, and the selected scene (#754); the styles of classic files, the material of
>   texts and dimensions, a tag's line style name, and text labels attached to a face or to a vertex
>   inside a component (#285, #559). In C++ much of this is by @thomasloockx (#739, #744 to #746,
>   #757).
> - **Writers:** in-memory textures, custom dimension text, tags on polylines and section planes in
>   all six (C++ by @sunwards-art in #762, who also added `set_camera` and `add_scene` to C++ in
>   #771); three bugs found with SketchUp's own library are fixed (#693); `open_existing()` keeps
>   every attribute dictionary and the settings of SketchUp 3 to 2020 files (#559).
> - **IFC:** `schema="IFC2X3"` writes valid files (#658), and a pip-installed Python package writes
>   the full attribute list of every entity (doors and windows were malformed in 1.3.0 to 1.7.0).
> - **Rust** (not on crates.io yet): STL files of painted models can be printed (@vantruong-dang in
>   #688). **.NET** ships its XML documentation. **TypeScript** takes a `Uint8Array` or a `Buffer`.
> - New examples by @rayw-lab (#740, #747, #748) and @andretorresdg (#671, #761, #786), and a
>   Brazilian Portuguese README (@andretorresdg in #702). Thank you all!
>
> **Upgrade notes.** Code that only reads a model rarely has to change, but results differ:
>
> - *Hidden entities:* scenes, and so every export, leave out faces and placements that carry
>   SketchUp's Hide flag. Files with hidden geometry give fewer triangles.
> - *Colorized textures:* `Scene.textures` and GLB files hold the tinted image, and the material no
>   longer carries `extras.sketchup.colorized`. Remove a tint of your own.
> - *Materials in scenes:* differently named materials with the same colour and texture stay
>   separate, and carry their SketchUp names (OBJ/MTL too). A face whose two sides have different
>   materials of the same colour, or one texture placed differently, is two single-sided triangle
>   sets.
> - *New files* written by `create()` and `create_vff()` open with OpenSKP's start view and plain
>   white style instead of SketchUp's template, and `create()` gives every file its own random GUID
>   (`set_guid(...)` for a fixed one).
> - *Text labels:* `add_text()` stores the leader as a vector, as SketchUp does. Files written by
>   earlier versions keep the old value.
> - *Strings* (attribute values and keys, names of tags, definitions and instances) keep their
>   leading and trailing spaces and line breaks, and empty keys are kept.
> - *More fields are filled:* `styles` on classic files, `material_id` on texts and dimensions,
>   `point` on face-anchored texts, `pages` and `camera` on more classic files. Code that relied on
>   them being empty changes.
> - *Dart:* classes that **implement** the model interfaces need the new members. *.NET:* recompile.
>   *C++:* recompile, public structs have new fields. *Rust:* structs built field by field have new
>   fields.

### Added — TypeScript: 2021+ VFF `.skp` writer (`createVff()` and `buildBlankVff()`) (#285)

- Ported Python's native SketchUp 2021+ VFF writer (`openskp.create_vff` and `openskp._blank_document_vff`) to TypeScript (`packages/typescript/src/create-vff.ts`, `packages/typescript/src/blank-document-vff.ts`, and `packages/typescript/src/vff-writer/{tlv,uv,archive,jpeg-average,template}.ts`):
  - `buildBlankVff()` and `buildPlainPng()` construct the empty SketchUp 2025 (`{25.0.571}`, model revision `17`) VFF `.skp` document field by field in code with named TLV tag constants and setting tables — matching all seven SHA-256 component digests of Python's `build_blank_vff()` with no `.skp` file, rendered thumbnail, or raw/hex/base64 template blob in `src/` or the npm package tarball;
  - `createVff()` (`VffBuilder`, `VffComponentDefinitionBuilder`, `VffGroupBuilder`, `VffCurveHandle`, `DEFAULT_VFF_TEMPLATE`) writes planar and holed faces, non-planar `autoTriangulate` splits, edge/face flags, solid and PNG/JPEG textured materials (`addTextureMaterial` and `addTextureMaterialBytes`, with built-in 8-/16-bit PNG and 8-bit baseline/extended/progressive JPEG floor-average RGB decoding, `appliedWidth`/`appliedHeight`, `opacity`, `filename`, `imageName`, and `averageColor`), per-side 3-pin UV placement (`frontUv`/`backUv`), tags (`color`, `hidden`, `Layer_<name>` XML), component definitions (`guid`, `alwaysFacesCamera`, `shadowsFaceSun`, `isGroup`, nested `addInstance` / `addGroupInstance` / `addGroup`), groups, analytic circles/arcs (`addCircle`, `addCircleCurve`, `addArc`) and polylines (`addPolyline` with `layer` and partial-run curve splitting), all 9 VFF typed attribute dictionary values across model/definitions/instances/groups/faces/materials/tags, leader and screen texts, linear dimensions (`offset`, `offsetVector`, `text`, `layer`, `hidden`), bounded/unbounded construction lines and points, section planes (`name`, `symbol`, `active`, `layer`, `hidden`, `locked` at root, component, and group), `setCamera`, `addScene` (`hiddenLayers`), `setGuid`, `setDocumentOptions`, existing VFF `template` extension, and `checkIntegrity` / `computeIntegrityWord` / `readStoredIntegrityWord`;
  - Extended `.github/workflows/ci-writer-parity.yml` with a 2021+ VFF cross-writer section asserting 0 differing bytes across the 69-byte VFF header (`integrityWord` included) and every uncompressed ZIP entry when seeded, and 0 differing bytes after masking random UUIDs and `u32` Unix timestamps when unseeded.
- Updated TypeScript's VFF reader (`src/parser.ts`, `src/geometry.ts`, `src/pages-dimensions.ts`) to parse 2021+ `0x445C` section planes (`plane`, `name`, `label`, `hidden`, `layer`), `0x59D9` custom dimension text overrides, and `0x05DD` attribute dictionaries on VFF faces and component/group instances.
- **Changed results:** `parseSkp()` on 2021+ VFF files in TypeScript now populates `root.sectionPlanes` and `Definition.sectionPlanes`, `Dimension.text` on custom-labelled VFF dimensions, and `Face.attributeDictionaries` / `Instance.attributeDictionaries` on attributed VFF faces and placements instead of leaving them empty.

### Fixed — all six classic writers: unified byte-identical baseline, per-builder model GUID, and shared `CSkFont` (#285)

- `create()` in Python (`openskp.create`), TypeScript (`src/create.ts`), .NET (`SkpCreate.NewFile()`), and Dart (`lib/src/create.dart`) now initializes each new `SkpBuilder` with a fresh random RFC 4122 UUIDv4 model GUID at bytes `0x34..0x43` (stable across repeated `to_bytes()` calls on the same builder and overridable with `set_guid` / `setGuid` / `SetGuid`), while `open_existing()` (`openExisting` / `SkpEdit.OpenExisting`) preserves the source file's GUID when present — matching C++, Rust, and `SUModelCreate` so importing two independent `create()`-written `.skp` files via `SUModelLoadDefinition` no longer deduplicates them onto the first definition.
- C++ (`src/create.cpp`), TypeScript (`src/create.ts`), Dart (`lib/src/create.dart`), and Rust (`src/create/mod.rs`, `src/create/archive.rs`) now propagate `dim_font_slot` from the component-definition writer into the root geometry writer so dimensions and leader/screen texts across component definitions and the root model share one `CSkFont` object per file instead of emitting a second copy at the root, matching Python, .NET, and `SketchUpAPI` (`SUDimensionGetFont` / `SUModelSaveToFileWithVersion`).
- `.github/workflows/ci-writer-parity.yml` now compares all six classic `.skp` writers (C++, Python, TypeScript, .NET, Dart, and Rust) against a single byte-identical baseline across four scenarios (adding `options_and_dims` with component and root dimensions, `add_texture_material_bytes`, `DimensionOptions.text`, `PolylineOptions.layer`, and `SectionPlaneOptions` at root and inside a component), masking only fields that are random or wall-clock-dependent by design (`0x34..0x43` model GUID, `16`-byte definition/instance UUIDs, and `u32` definition load timestamps). Updated `packages/rust/tests/fixtures/create_reference/regenerate.py` to build `oracle_driver` through CMake and regenerated `dimension_vectors.skp`.
- **Changed results:** `create()` in Python, TypeScript, .NET, and Dart now writes a unique random UUIDv4 at `0x34..0x43` per builder instead of the static blank-document GUID (`76774bbc-1cde-5fba-b9ba-6914fe7e4bda`; pass `set_guid("76774bbc-1cde-5fba-b9ba-6914fe7e4bda")` when deterministic test output is required), and classic `.skp` files written by C++, TypeScript, Dart, or Rust with dimensions or texts in both a component definition and the root model are `36` bytes smaller (`1` shared annotation `CSkFont` instead of `2`).

### Added — Python: dataset builder (`openskp.dataset.build` and `openskp dataset build`) (#731)

- Added `openskp.dataset.build(src, out_dir, *, workers=None, timeout=120.0, parquet=None, include_hidden=False, recursive=True)` (`DatasetBuildSummary`, `DatasetPartialFile`, `DatasetFailedFile`), `openskp.dataset.extract_model(...)`, and the `openskp dataset build <folder> <out> [--workers N] [--timeout SECONDS] [--parquet | --no-parquet] [--include-hidden] [--no-recursive] [--json]` CLI subcommand to turn folders of 2021+ VFF and classic SketchUp 3–2020 MFC `.skp` files into deterministic machine-learning records using OpenSKP's existing reader:
  - World-space triangle mesh (`vertices`, `normals`, `uvs`, `triangles`, `triangle_face_index` in glTF Y-up metres, with outward winding preserved on mirrored `det < 0` placements) and per-face integer label arrays (`face_tag`, `face_material`, `face_back_material`, `face_definition`, `face_instance_path`) written as pickle-free `.npy` v1.0 archives (`arrays/<model_id>.npz`) with sorted member names and fixed ZIP timestamps (`1980-01-01 00:00:00`);
  - Per-model `models.jsonl` records containing mesh counts/bounds, sorted label vocabularies, tag and material metadata, the full scene graph (`definitions`, pre-order placed `nodes`, and 4x4 local/world transforms), text/dimension/name/description fields, and model/scene cameras;
  - Optional `models.parquet` table written automatically when `pyarrow` is installed via the new `openskp[parquet]` extra (`parquet = ["pyarrow>=14.0"]`);
  - Isolated one-process-per-file parallel execution with enforced per-file timeouts and deterministic `summary.json` reporting of `unread_root_entities`, reader warnings (`partial_files`), and parse errors or timeouts (`failed_files`), documented in `docs/DATASET.md`.
- Exposed `SkpModel.name`, `SkpModel.description`, and `Definition.description` on `SkpModel` across 2021+ VFF (`meta/meta.dat` `0x006A`/`0x006B`, `0902` `ModelProperties`, and `7C15 > 7F15`) and classic MFC (`ModelProperties`, file header description, and `CComponentDefinition.description`) files.

### Changed — all six languages: colorized textures baked in scenes (`build_scene` and `build_instanced_scene`) (#285)

- `build_scene` and `build_instanced_scene` across Python (`openskp.scene`, `openskp.instanced_scene`, `openskp.export.glb`), TypeScript (`src/model.ts`, `src/instanced.ts`, `src/glb-textures.ts`), .NET (`Scene.cs`, `InstancedScene.cs`, `GlbTextures.cs`, `Observability.cs`), Dart (`lib/src/scene.dart`, `lib/src/instanced_scene.dart`, `lib/src/glb_textures.dart`, `lib/src/observability.dart`), C++ (`src/scene.cpp`, `src/instanced_scene.cpp`, `src/glb_textures.cpp`), and Rust (`src/scene_build.rs`, `src/instanced_scene_build.rs`, `src/glb_textures.rs`, `src/observability.rs`) now bake SketchUp's HLS hue-shift (`colorize_type == 0`) and monochrome tint (`colorize_type == 1`) directly into `Scene.textures` and `InstancedScene.textures` once per unique `(texture, colorize_type, target_rgb, avg_color)`, matching `SUTextureGetColorizedImageRep` within `1/255` and reusing the same built-in and optional codecs as GLB export (`Pillow` in Python; `stb_image` + `miniz` + 4:4:4 JPEG in C++; built-in PNG plus optional `SceneOptions.imageCodec` / `SkpParseOptions.ImageCodec` / `ParseOptions.imageCodec` / `ParseOptions::with_image_codec` for JPEG at quality 95 in TypeScript, .NET, Dart, and Rust).
- 2021+ VFF colorized texture baking (in both scenes and GLB export across all six languages) now reads the texture's stored 32-bit `avgColor` attribute on `<mat:texture>` (`R`, `G`, `B`, `A` from low byte to high byte) as the reference average colour instead of recomputing the decoded pixel mean, falling back to the decoded pixel mean only when `avgColor` is absent (classic MFC files and synthetic in-memory scenes).
- Baked scene materials keep their sRGB `baseColorFactor` (`[r / 255, g / 255, b / 255, opacity]`, matching `SUMaterialGetColor` and `SUMaterialGetOpacity` for single-colour exporters and `textures=False` GLB exports) and clear `extras.sketchup.colorized` (`GltfMaterial::colorized = false`), so `to_glb` / `to_instanced_glb` embed the already-baked `SceneTexture` directly with `[1, 1, 1, opacity]` without re-decoding or double-colorizing. When a colorized texture cannot be baked (colorized JPEG without an `imageCodec` in TypeScript, .NET, Dart, and Rust, Python without `Pillow`, oversize images above `178,956,970` pixels, or undecodable bytes), the untinted `SceneTexture` and `extras.sketchup.colorized` flag are retained with one warning.
- Fixed `packages/rust/viewer/src/lib.rs` multiplying plain and baked-colorized textured materials by `pbr.base_color_factor` instead of `[1.0, 1.0, 1.0, opacity]`.
- Added `SketchUpAPI`-authored classic (`sdk_colorized_textures_2018.skp`) and 2021+ VFF (`sdk_colorized_textures_2021.skp`) ground-truth fixtures plus writer-authored `writer_colorized_avgcolor_2021.skp` (where `<mat:texture avgColor>` differs from the pixel mean) and matching scene + GLB pixel tests across all six languages.
- **Changed results:** `Scene.textures` and `InstancedScene.textures` returned by `build_scene` / `build_instanced_scene` (and downstream scene consumers such as COLLADA/KMZ export and the web/WASM viewers) now hold baked colorized texture images instead of untinted source bytes, and baked materials omit `extras.sketchup.colorized` (`GltfMaterial::colorized == false`), whenever the port has a codec for that image format.

### Added — Python, TypeScript, .NET, Dart and Rust: the material of text labels and dimensions (#285)

- Added `TextEntity.material_id` and `Dimension.material_id` (`material_id` in Python and Rust, `materialId` in TypeScript and Dart, `MaterialId` in .NET) across both classic (pre-2021 MFC `CDrawingElement` material slot) and 2021+ VFF (`07D0 > 07D1` var-int material entity ID) files, matching C++ (#746) and `SUDrawingElementGetMaterial` in `SketchUpAPI`. Each ID resolves through `materials_by_id` (`materialsById` / `MaterialsById` / `material_by_id`) and `Material.id`, and stays unset (`None` / `null`) when the annotation carries no material.
- Also copied `RawDimension::material_id` onto the 2021+ VFF world-space compatibility list `SkpModel::dimensions` in C++ (`packages/cpp/src/model.cpp`), matching `Definition::dimensions` and the five newly ported readers.
- **Changed results:** `TextEntity` and `Dimension` records (including `SkpModel.dimensions`) that carry a painted material or SketchUp's default `"*"` annotation material now report its `material_id` across all six languages instead of leaving it unset in Python, TypeScript, .NET, Dart, and Rust (and on `SkpModel::dimensions` in C++).

### Added — Python, TypeScript, .NET, Dart and Rust: writer options for in-memory textures, dimension text, polyline tags and section planes (#285)

- `add_texture_material_bytes` (`addTextureMaterialBytes` in TypeScript and Dart, `AddTextureMaterialBytes` in .NET) registers a texture material directly from PNG, JPEG, or TIFF bytes in memory across the five classic `.skp` writers (`create()` in Python, TypeScript, .NET, Dart, and Rust — plus PNG and JPEG in Python's 2021+ `create_vff()`), matching C++ (#762, #766) with the same ordering checks and name deduplication as `add_texture_material`. Omitting `filename` stores `name` plus `.png`, `.jpg`, or `.tif` from the image's magic bytes.
- `DimensionOptions.text` (`text` on `add_dimension` / `addDimension` / `AddDimension`, `add_dimension_with_options` in Rust) writes a custom linear dimension label at the root model and inside component definitions across Python (`create()` and `create_vff()`, plus reading VFF `0x59D9` dimension text in `openskp._core`), TypeScript, .NET, Dart, and Rust; empty keeps SketchUp's measured length.
- `PolylineOptions.layer` (`AddPolylineOptions.layer` in TypeScript, `layer` on `add_polyline` / `addPolyline` / `AddPolyline`) assigns every newly created `CEdge` (and VFF `0x2B53` edge in `create_vff()`) of a polyline to a tag handle at the root model and inside component definitions, validated with `check_layer_handle`.
- `SectionPlaneOptions` (`layer`, `hidden`, `locked` on `add_section_plane` / `addSectionPlane` / `AddSectionPlane` / `add_section_plane_with_options`) and `ComponentDefinitionBuilder.add_section_plane` (`addSectionPlane` / `AddSectionPlane` / `add_section_plane_with_options`) place section planes with tag, visibility, and lock flags at the root model and inside component definitions across Python (`create()` and `create_vff()`), TypeScript, .NET, Dart, and Rust, and `SectionPlane.layer` (`Layer` in .NET) now resolves section plane tag names in Python, TypeScript, .NET, Dart, and Rust to match C++.

### Changed — Python: OpenSKP defaults for the 2021+ VFF blank document (#559)

- `openskp._blank_document_vff.build_blank_vff()` and `openskp.create_vff` (`packages/python/src/openskp/_blank_document_vff.py`, `packages/python/src/openskp/_vff_writer/template.py`) now construct the empty SketchUp 2025 (`{25.0.571}`, model revision `17`, canonical archive `SHA-256 = 4b59a714e863714e5479c9d848cbfc7241f05814f5f6f20e259cfd4653393429`) VFF `.skp` document with OpenSKP's own defaults, matching classic `build_blank_v17()` where shared: no geo-location (`City = ""`, `Country = ""`, `Latitude = 0.0`, `Longitude = 0.0`, `TZOffset = 0.0`, `SUModelIsGeoReferenced == False`, and empty root attribute dictionaries with no `GeoReference`, `temp`, or `GSU_ContributorsInfo`), fixed vernal-equinox shadow time (`2025-03-20T14:00:00Z`, `Light = 75`, `Dark = 35`), perspective start camera derived from integer `3-4-5` and `8-15-17` right triangles (`eye = (90, -120, 80)`, `target = (0, 0, 0)`, `up = (-24/85, 32/85, 15/17)`, `fov = 35°`, `ortho_height = 150` in, `clip = 1..2000` in), `1/10`-scale `0x1585` (`CThumbnail`) definition thumbnail camera (`eye = (9, -12, 8)`, `target = (0, 0, 0)`, `up = (-24/85, 32/85, 15/17)`, `fov = 35°`, `ortho_height = 15` in), `"Verdana"` `10` pt font across `CFontManager`, `CTextStyle`, and `CDimensionStyle`, `"OpenSKP Default"` style (`"Plain white background with neutral front and back face shading."`, pure white `(255, 255, 255)` background, sky and ground off, front face `(242, 242, 242)`, back face `(148, 166, 184)`, `Layer0` `(120, 120, 120)`), decimal inch units (`LengthFormat = 0`, `LengthPrecision = 3`, `AreaPrecision = 3`, `VolumePrecision = 3`), sequential built-in persistent entity IDs `1..16` (`initial_next_id = 17`), empty `meta/meta.dat` saved path and client banner, fixed `2000-01-01T00:00:00Z` blank save timestamp, and deterministic RFC 4122 OID-namespace UUIDv5 identifiers (with random per-file UUIDv4 in `create_vff()` unless `model_guid` or `guid_seed` is passed).
- Removed `packages/python/tests/fixtures/blank_vff.skp` and replaced its template-comparison tests in `packages/python/tests/test_blank_document_vff.py` with a source-tree guard test and pinned component digests.
- **Changed results:** 2021+ VFF `.skp` files newly created with `create_vff()` now open with OpenSKP's `35°` perspective start view at `(90, -120, 80)` and the `"OpenSKP Default"` plain white style (`(242, 242, 242)` front / `(148, 166, 184)` back face shading, `(120, 120, 120)` `Layer0` and default new-tag colour, `"Verdana"` `10` pt annotation font, decimal units, empty root attribute dictionaries, and no geo-location) instead of SketchUp's `"Boulder (CO)"` `"[Simple Style]"` template defaults; `create_vff(template=...)` preserves the supplied template's own defaults unchanged.

### Added — Python, TypeScript, .NET, Dart and Rust: the styles of a classic file (#285)

- `SkpModel.styles` (`Styles` in .NET) is now filled for classic (SketchUp 6–2020) files in Python (`openskp.legacy`), TypeScript (`src/legacy.ts`), .NET (`LegacyStyles.cs`), Dart (`lib/src/legacy_styles.dart`), and Rust (`src/legacy/styles.rs`), matching C++ (#739): `name`, `description`, `items` (`StyleItem` with option `type` and `style.xml`-spelled `value`, including item `2005` Material Transparency), `front_color` and `back_color`, empty `folder`, and the `active`, `working_copy`, and `modified` flags (`[]` on SketchUp 5 and older files without `CSkpStyle` objects).
- Extended `Style` (and added `StyleItem`) in Python, TypeScript, .NET, and Dart so 2021+ VFF files (`styles/<folder>/style.xml` and `model.dat` `0602 > 7869` style catalog `7969` / `7A69` / `7B69` / `7C69`) also populate `description`, `items`, `folder`, `active`, `working_copy`, and `modified`, matching C++ and Rust (#400). Watermarks (item `5001`) remain unread on classic files.
- **Changed results:** `SkpModel.styles` on classic SketchUp 6–2020 files now returns the model's `CSkpStyle` entries (saved styles plus the trailing working copy) instead of `[]` in Python, TypeScript, .NET, Dart, and Rust; on 2021+ VFF files in Python, TypeScript, .NET, and Dart, each `Style` additionally carries `description`, `items`, `folder`, `active`, `working_copy`, and `modified`.

### Fixed — all six classic writers: textured-material average colour and C++20 test build (#285)

- All six classic `.skp` writers (`create()` in Python, TypeScript, .NET, Dart, C++, and Rust, plus `open_existing()` and C++ `add_texture_material_bytes()`) now compute and store the image's unweighted integer-floor RGBA average `[avg_r, avg_g, avg_b, avg_a, 0, paint_r, paint_g, paint_b, 255]` in `CMaterial` using each port's existing colour-baking image decoder (`Pillow` in Python for PNG, JPEG, and TIFF; `stb_image` in C++ for PNG and JPEG; built-in PNG decoders in TypeScript, .NET, Dart, and Rust), matching `SUMaterialGetColor` and `SUTextureGetAverageColor` in `SketchUpAPI`. Formats without a built-in decoder in a given port (JPEG in TypeScript, .NET, Dart, and Rust; TIFF in TypeScript, .NET, Dart, C++, and Rust; or Python without `Pillow`), as well as undecodable or oversize (`> 178,956,970` pixels) images, keep white `(255, 255, 255, 255)`.
- C++ decodes JPEG textures with `stb_image`, so its average can differ from SketchUp's by `1` on a channel.
- Python (`create()` and `create_vff()`) now takes the high byte (`value >> 8`) for 16-bit and integer greyscale Pillow modes (`I;16`, `I;16L`, `I;16B`, `I;16N`, and `I`, plus 16-bit PNG `tRNS` transparency) before averaging instead of clipping pixel values above `255` via `convert("RGBA")` / `convert("RGB")`.
- Fixed C++ test `u8"..."` literals in `packages/cpp/tests/create_test.cpp` and `packages/cpp/tests/dxf_unicode_safety_test.cpp` so `openskp_tests` builds cleanly under both C++17 and C++20 (`char8_t`, including GCC 16's C++20 default and MSVC `/std:c++20`) while keeping the `OpenSkp` library target at C++17.
- **Changed results:** `Material.color` (`gltf_materials[].pbrMetallicRoughness.baseColorFactor` in `Scene` and `InstancedScene`) on plain textured materials written by `create()` / `open_existing()` now holds the decoded texture's floor-average RGB instead of hardcoded `(255, 255, 255)` whenever that port has a decoder for the image format.

### Fixed — Python, TypeScript, .NET, Dart and Rust: SketchUp 2018 classic scenes, `Page.selected`, nested-component vertex text labels, and `SkpModel.camera` (#754)

- Classic (pre-2021) scene list reading (`_read_page_list` / `readPageList` / `LegacyPages.ReadPageList` / `read_page_list`) in Python, TypeScript, .NET, Dart, and Rust now tries the layout implied by the `CViewPage` schema and file version first, then the other combinations of `pid` and `compact` (`{true, true}`, `{true, false}`, `{false, true}`, `{false, false}`), taking the first layout that reads every record, ends on the selected-scene ref, and (for a guessed layout) hides only `CLayer` slots — matching C++ (#744) so SketchUp 2018 saves declaring schema 12 in the compact layout return their scenes.
- `Page.selected` (`selected` / `Selected`, default `False` / `false`) is now set on classic files in Python, TypeScript, .NET, Dart, and Rust by counting archive class and object numbers from the `CViewPage` declaration to match the trailing selected-scene ref (#744), and exposed on 2021+ VFF files (`0702` `6D62` matched against `6F54 > DC05 > DE05`) in Python, TypeScript, .NET, and Dart to match C++ and Rust (#400).
- Classic `CText` labels attached to a `CVertex` inside nested component or group instances (`conn_kind == 2` with an instance path) in Python, TypeScript, .NET, Dart, and Rust now keep `(slot, walker)` path entries and compose instance transforms once the archive is read (`attached_text_point`), matching C++ (#745) and `SUTextGetPoint`.
- Added `ViewCamera` and `SkpModel.camera` (`camera` / `Camera`) in Python, TypeScript, .NET, and Dart across both 2021+ VFF (`FA01 > 34BC`) and classic pre-2021 files (the document prefix's `CCamera`), and populated `SkpModel::camera` on classic files in Rust, matching C++ (#400, #745) and `SUModelGetCamera`.
- Fixed a null-slot dereference in `.NET` (`Legacy.ReadEntityListInner`), `Dart` (`_readEntityListInner`), and `TypeScript` (`readEntityListInner`) when `ReadObject` reads a null tag (`0x0000`) while probing classic slot-base candidates (such as `classic_scenes_2018.skp`).
- **Changed results:** classic files whose `CViewPage` schema byte disagreed with their compact/pid layout now return their scenes; `.NET` and `Dart` no longer throw `SkpParseException` on `classic_scenes_2018.skp`; classic and 2021+ scenes mark the selected scene (`Page.selected`); classic text labels attached to vertices inside components resolve `point`; and `SkpModel.camera` reports the model's saved view across all six languages.

### Fixed — all six languages: `open_existing()` preserves all model and entity attribute dictionaries (#559)

- `open_existing` (`openExisting` / `SkpEdit.OpenExisting`), `extract_classic_defaults`, `build_blank_v17`, `create`, and the classic MFC reader across Python (`openskp._blank_document`, `openskp.create`, `openskp.edit`, `openskp.legacy`, `openskp.model`), TypeScript (`src/blank-document.ts`, `src/create.ts`, `src/edit.ts`, `src/legacy.ts`, `src/model.ts`), .NET (`BlankDocument.cs`, `Create.cs`, `Edit.cs`, `Legacy.cs`, `Model.cs`), Dart (`lib/src/blank_document.dart`, `lib/src/create.dart`, `lib/src/edit.dart`, `lib/src/legacy.dart`, `lib/src/model.dart`), C++ (`src/blank_document.hpp`, `src/create.cpp`, `src/edit.cpp`, `src/legacy.cpp`, `src/model.cpp`), and Rust (`src/create/blank_document.rs`, `src/create/archive.rs`, `src/create/mod.rs`, `src/edit.rs`, `src/legacy/mod.rs`, `src/model.rs`) now preserve every attribute dictionary on the model and across supported entity owners instead of keeping only `GeoReference`:
  1. **All model attribute dictionaries and all 13 classic `CAttributeNamed` value types:** extracts and writes every non-`ModelProperties` model dictionary (including empty `""` / whitespace dictionary names and 0-key dictionaries) across all 13 classic typed-value tags (`0x00` `Null`/`Empty`, `0x02` `Byte`, `0x03` `Short`, `0x04` `Int32`, `0x05` `Float`, `0x06` `Double` including whole-valued `25.0`, `0x07` `Bool`, `0x08` `Color`, `0x09` `Time`, `0x0A` `String` including `""`, `0x0B` `Array` including nested and empty arrays, `0x0C` `Length`, `0x11` `Point3d`, `0x12` `Vector3d`), handling MFC `0x7FFF` 32-bit class/object slot widening when attributes push blank-document slots past `32,766`.
  2. **Entity attribute dictionaries across definitions, instances, groups, faces, materials, and layers (`Layer0` + custom tags):** reads and replays typed attribute dictionaries on component definitions, group definitions (`is_group`), component instances, groups (`CGroup` replayed via `add_group_instance` so group classification and group/definition dictionaries survive), root and component faces (including classic per-face tag overrides), solid and textured materials (`CMaterial` early preamble), and both `Layer0` (serialized onto the built-in `Layer0` without duplicating `Layer0`) and custom tags.

### Added — Python: file provenance clean-up (`openskp.scrub` and `openskp scrub`) (#731)

- Added `openskp.scrub(src, dst, *, remove=None, keep=None, dry_run=False)` (`ScrubResult`, `ScrubActionItem`, `ArchiveEntryDiff`, `DEFAULT_SCRUB_CATEGORIES`, `OPTIONAL_SCRUB_CATEGORIES`, `ALL_SCRUB_CATEGORIES`) and the `openskp scrub in.skp out.skp [--remove ...] [--keep ...] [--dry-run] [--json]` CLI subcommand to write a copy of a 2021+ VFF or classic SketchUp 3–2020 MFC `.skp` file without selected provenance traces (never modifying the input file or rebuilding the model through `create()`, `create_vff()`, or `open_existing()`): re-encoding only modified TLV/XML records and recomputing the 4-byte VFF header integrity word while preserving untouched ZIP entries verbatim in 2021+ files, and patching strings, timestamps, GUIDs, `CShadowInfo`, `CSkpStyle` / `CWatermark` / `CSchemaZipFile` tail paths, and slot-preserving `CAttributeContainer` chains at their exact byte spans in classic files.
- Removes `contributor` (`GSU_ContributorsInfo`), directory/drive/share prefixes on `paths` (`texture_path`, `definition_path`, `image_path`, `style_path` — including `styles/*/style.xml` `screenimage/@info_filename` and classic `CWatermark.info_filename` — and `classification_path` reduced to bare filenames or emptied when directory-only, plus `model_path` emptied), and `definition-load-times` by default, with opt-in `--remove` categories `location`, `history`, `guids`, `plugin-dictionaries` (across `model.dat`, `materials/*/material.xml`, and classic `CAttributeNamed`), and `warehouse` (plus `--keep` overrides, `--dry-run`, input-overwrite refusal, and `not_removed` reporting when a record cannot be changed safely), while never touching user-typed names, descriptions, text/dimension labels, or kept attribute values.
- Extended `openskp.provenance_report` (`ProvenanceReport.classification_paths`, `DerivedPathSummary.dictionary_paths`) to report loaded classification schema paths (`model.dat > 0502 > 8467 > 8567` in VFF and `CSchemaZipFile.path` in classic), `styles/*/style.xml` `@info_filename` / `@filename` and classic `CWatermark.info_filename` watermark paths, `materials/*/material.xml` `<n0:AttributeDictionaries>`, and folder-path counts inside kept attribute dictionaries (`derived.dictionary_paths` and `ScrubActionItem.hint` — reporting dictionary name, owner, and count, never the path values), and refactored `_provenance_vff` into per-record-kind readers.

### Fixed — all six languages: `open_existing()` classic settings preservation across SketchUp 3–2020 and verbatim TIFF textures (#559)

- `open_existing` (`openExisting` / `SkpEdit.OpenExisting`) across Python (`openskp._blank_document`, `openskp.create`, `openskp.legacy`), TypeScript (`src/blank-document.ts`, `src/create.ts`, `src/legacy.ts`), .NET (`BlankDocument.cs`, `Create.cs`, `Legacy.cs`), Dart (`lib/src/blank_document.dart`, `lib/src/create.dart`, `lib/src/legacy.dart`), C++ (`src/blank_document.hpp`, `src/create.cpp`, `src/edit.cpp`, `src/legacy.cpp`), and Rust (`src/create/blank_document.rs`, `src/create/archive.rs`, `src/edit.rs`, `src/legacy/mod.rs`) now preserves five groups of classic `.skp` settings that were previously lost or rejected when re-saving a classic model:
  1. **Pre-2019.2 `AreaUnit`, `VolumeUnit`, `AreaPrecision`, and `VolumePrecision`:** when `UnitsOptions` lacks explicit area or volume entries (SketchUp 2019 and older), `extract_classic_defaults` now writes the exact values SketchUp derives on load (`AreaUnit = LengthUnit`, `VolumeUnit = LengthUnit`, `AreaPrecision = 2`, `VolumePrecision = 2`) instead of OpenSKP's blank defaults (`0`, `0`, `3`, `3`).
  2. **SketchUp 3, 4–6, and 8 classic records:** decodes SketchUp 8 `CSkpStyle` colour properties (`kind = 5`, 4-byte RGBA word) and signed integer properties (`kind = 3`) across format versions `1..5`; reads `UnitsOptions`, `PageOptions`, and `SlideshowOptions` from the document tail on SketchUp 3–6 files; handles SketchUp 4–5's 10-byte `CCamera` tail; and reads SketchUp 3's 129-byte inline model camera (`eye`, normalized `direction` -> `target`, `up`, clipping planes, `perspective`, `fov`, `ortho_height`), `CShadowInfo`, pre-style `"Style"` / `""` metadata, and `CSkFont` records.
  3. **`DisplayShadows` and full `CRenderingOptions` (`schemas 22..39`):** sequentially decodes both style-backed properties and all 16 non-style `CRenderingOptions` fields (`DisplayShadows`, `DisplayInstanceAxes`, `DrawProfilesOnly`, `InactiveFade`, `InstanceFade`, `InactiveHidden`, `InstanceHidden`, `DisplayFog`, `FogColor`, `FogUseBkColor`, `FogStartDist`, `FogEndDist`, `DisplayText`, `DisplayDims`, `crease_angle_rad`, `ShowViewName`) across SketchUp 3–2020 (`schemas 22..39`) and writes them into the rebuilt document.
  4. **Model `GeoReference` dictionary:** extracts the root model's `GeoReference` `CAttributeNamed` dictionary (`UsesGeoReferencing`, `Latitude`, `Longitude`, `GeoReferenceNorthAngle`, `LocationSource`, `ModelTranslationX/Y/Z`, etc.) and serializes it in the rebuilt model's `CAttributeContainer` so `SUModelIsGeoReferenced` is preserved.
  5. **Verbatim TIFF textures (`CDib` `subtype = 3`):** all six classic writers (`add_texture_material`, `add_image`, `C++` `add_texture_material_bytes`, and `open_existing`) now accept little-endian (`II*\x00`) and big-endian (`MM\x00*`) TIFF images alongside PNG (`subtype = 4`) and JPEG (`subtype = 1`), carrying the original TIFF bytes unchanged inside `CDib` (`subtype = 3`, `.tif` fallback extension when `filename == ""`) so `texture_tiff_2017.skp` round-trips without error.

### Added — C++: writer options for in-memory textures, dimension text, polyline tags and section planes

- `SkpBuilder::add_texture_material_bytes(name, image_bytes, options)` registers a PNG or JPEG texture material from bytes in memory, with the same rules as `add_texture_material`. An empty `TextureMaterialOptions::filename` stores the name plus `.png` or `.jpg`, from the image's own magic bytes.
- `DimensionOptions::text` writes a custom label on a linear dimension; empty keeps the measured length.
- `PolylineOptions::layer` puts every edge of an `add_polyline` call on a tag (checked like the other layer handles); unset keeps Layer0.
- `SectionPlaneOptions` (`layer`, `hidden`, `locked`) on `SkpBuilder::add_section_plane`, and the new `ComponentDefinitionBuilder::add_section_plane` for a section plane inside a component. The two-argument `add_section_plane(point, normal)` call is unchanged.

Not included: the Python, TypeScript, .NET, Dart and Rust writers.

### Changed — all six languages: OpenSKP defaults for the classic v17 blank document (#559)

- `build_blank_v17()` and `create` across Python (`openskp._blank_document`), TypeScript (`src/blank-document.ts`), .NET (`BlankDocument.cs`), Dart (`lib/src/blank_document.dart`), C++ (`src/blank_document.hpp`), and Rust (`src/create/blank_document.rs`) now construct the classic SketchUp 2017 (`{17.0.1}`, `6,068` bytes, `SHA-256 = 2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5`) blank document with OpenSKP's own defaults: no geo-location (`City = ""`, `Country = ""`, `Latitude = 0.0`, `Longitude = 0.0`, `TZOffset = 0.0`, `SUModelIsGeoReferenced == false`), fixed vernal-equinox shadow time (`2025-03-20T14:00:00Z`, `Light = 75`, `Dark = 35`), perspective start camera derived from integer `3-4-5` and `8-15-17` right triangles (`eye = (90, -120, 80)`, `target = (0, 0, 0)`, `up = (-24/85, 32/85, 15/17)`, `fov = 35°`, `ortho_height = 150` in, `clip = 1..2000` in), `"Verdana"` `10` pt font across `CDimensionStyle`, `CTextStyle`, `CFontManager`, and inline annotations, `"OpenSKP Default"` style (`"Plain white background with neutral front and back face shading."`, pure white `(255, 255, 255)` background, sky and ground off, front face `(242, 242, 242)`, back face `(148, 166, 184)`, `Layer0` `(120, 120, 120)`), decimal inch units (`LengthFormat = 0`, `LengthPrecision = 3`), `next_persistent_id = 6`, and deterministic RFC 4122 OID-namespace UUIDv5 style and blank-model identifiers (with random per-file UUIDv4 where already randomized).
- `open_existing` (`openExisting` / `OpenExisting`) across all six languages extracts and preserves the opened classic `.skp` file's own units, start camera, `Layer0` colour and visibility, geo-location and shadow settings, annotation fonts, `no_scale_mask`, and saved/working style records instead of replacing them with OpenSKP's defaults.
- Removed all six `tests/fixtures/blank_v17.skp` template copies and replaced template-comparison tests with source-tree guard tests in all six ports.
- **Changed results:** classic `.skp` files newly created with `create` now open with OpenSKP's `35°` perspective start view at `(90, -120, 80)` and the `"OpenSKP Default"` plain white style (`(242, 242, 242)` front / `(148, 166, 184)` back face shading, `(120, 120, 120)` `Layer0` colour, `"Verdana"` `10` pt annotation font, decimal units, and no geo-location) instead of SketchUp's `"Boulder (CO)"` isometric template defaults; existing files re-saved through `open_existing` keep their original defaults.

### Fixed — all six writers and five readers: text label `leader` vector (#285)

- All six classic `.skp` writers (`create()` in Python, TypeScript, .NET, Dart, C++, and Rust) and Python's 2021+ VFF writer (`create_vff()`) now write `add_text()`'s `leader` vector directly into the `CText` / `0x55F5` leader slot instead of `point + leader`, so `SUTextGetLeaderVector` in `SketchUpAPI` returns the exact `leader` argument.
- Added `TextEntity.leader` (`leader` in Python, TypeScript, Dart, and Rust; `Leader` in .NET) across classic (pre-2021) and 2021+ VFF readers, holding the stored 3-vector in inches (the vector from `point` to the label in owner-local space when `leader_type == 2`, or a camera-frame vector `x * right + y * up` with `z == 0` when `leader_type == 1`), while keeping `label_point` / `labelPoint` / `LabelPoint` unchanged with the same stored value for compatibility.
- Added `SketchUpAPI`-authored classic (`sdk_text_leaders_2017.skp`) and 2021+ (`sdk_text_leaders_2021.skp`) ground-truth fixtures covering free and vertex-attached pushpin and view-based leaders, a hidden leader (`SUTextLeaderType_None`), and screen text.
- **Changed results:** new files written with `add_text()` / `addText()` / `AddText()` now store `leader` rather than `point + leader`; files written by earlier versions of OpenSKP keep the old `point + leader` value in that slot and cannot be told apart from SketchUp-written files.

### Fixed — all six languages: skip hidden entities in scenes and preserve per-side back texture placement (#754)

- `buildScene` / `SkpFile.BuildScene` / `openskp::build_scene` in TypeScript, .NET, Dart, C++, and Rust now omit faces (`Face.hidden`) and group/component placements carrying SketchUp's *Hide* flag (along with everything under a hidden placement), matching Python (#749) and `SUDrawingElementGetHidden`. Passing `includeHidden: true` (`SkpParseOptions.IncludeHidden = true`, `ParseOptions(includeHidden: true)`, `ParseOptions::include_hidden = true`, `ParseOptions::with_include_hidden(true)`) restores them; tag visibility (`layer_hidden`) is unchanged.
- `build_instanced_scene` (`buildInstancedScene` / `SkpFile.BuildInstancedScene` / `openskp::build_instanced_scene`) across all six languages (including Python) keeps hidden placements as `InstancedNode` entries with `hidden` set while now omitting hidden faces from `InstancedMeshResource` primitives by default, controlled by the same `include_hidden` option.
- `buildScene` and `buildInstancedScene` in TypeScript, .NET, Dart, C++, and Rust now emit a face painted on both sides with the same textured material whose back UV placement differs from its front (`uv_transform_back` vs `uv_transform`) as two single-sided triangle sets with each side's own texture coordinates instead of one double-sided set with the front's UVs, while keeping identical placements as one double-sided set, matching Python (#750). Across all six languages (including Python), a face with a positioned texture on one side and no own material on the other inside an instance or group painted with that same textured material now also splits into two single-sided sets so the unpainted side receives the enclosing placement's unpositioned planar UV projection, matching `SUUVHelperGetFrontUVQ` and `SUUVHelperGetBackUVQ`.
- Added `SketchUpAPI`-authored ground-truth fixtures (`sdk_scene_hidden_back_uv_2017.skp`, `sdk_scene_hidden_back_uv_2020.skp`, `sdk_scene_hidden_back_uv_2021.skp`) and writer round-trip tests across Python, TypeScript, .NET, Dart, C++, and Rust.
- **Changed results:** `build_scene` in TypeScript, .NET, Dart, C++, and Rust no longer bakes hidden faces or hidden group/component placements by default; `build_instanced_scene` across all six languages no longer includes hidden faces inside mesh resources by default; and faces sharing one textured material across sides with differing placements (explicitly painted on both sides in TypeScript, .NET, Dart, C++, and Rust, or inherited on an unpainted side from a painted enclosing placement across all six languages) now emit two single-sided triangle sets (`front` + `back_triangles`) with each side's own UVs instead of one double-sided set using the front UVs.

### Added — all six languages: SDK 2017, 2020, 2021+ and writer ground-truth verification for scene instance paint, tag, and inherited textures (#559)

- Added `SketchUpAPI`-authored ground-truth fixtures (`sdk_scene_instance_paint_2017.skp`, `sdk_scene_instance_paint_2020.skp`, `sdk_scene_instance_paint_2021.skp`) and matching writer-built (`create()` / `create_vff()`) regression tests across Python, TypeScript, .NET, Dart, C++, and Rust verifying per-instance and per-group plain and textured paint, non-default tag resolution, unpainted-face whole-material texture and UV inheritance, own-material face preservation, and two-level nested unpainted instance inheritance in `parse`, `build_scene`, and `build_instanced_scene` against `SUDrawingElementGetMaterial`, `SUDrawingElementGetLayer`, `SUFaceGetFrontMaterial`, and `SUFaceGetBackMaterial`.
- Updated TypeScript's `Instance.layer` doc comment (`packages/typescript/src/model.ts`) to reflect that per-instance explicit tag overrides are resolved for both classic (pre-2021 MFC) and 2021+ VFF (`D007 > D207`) files.

### Fixed — Python: write valid `CThumbnail` records on 2021+ VFF definitions (#559)

- `openskp.create_vff` (`openskp._vff_writer.template._definition`) now writes the trailing `0x1585` (`8515` → `1C25` → `1D25` → `BC34`, `281` bytes) default-camera `CThumbnail` record on every newly created component and group definition (including nested components and groups), while keeping existing `0x157C` definitions and any `thumbnails/*` archive entries in user-supplied VFF templates untouched. Previously `0x1585` was omitted, causing desktop SketchUp's *Model Info → Statistics → Fix Problems* to report `"The thumbnail for CComponentDefinition (...) is not valid - fixed"`.

### Changed — Python: build the 2021+ VFF blank document in code (#559)

- `openskp.create_vff` now constructs the empty 2021+ VFF `.skp` document field by field in code via `openskp._blank_document_vff.build_blank_vff()` — including the 69-byte VFF header, `meta/meta.dat`, table-driven `materials/Layer_Layer0/material.xml` and `styles/[Simple Style]*/style.xml`, OpenSKP's own minimal placeholder PNG, all 27 top-level TLV sections of `model.dat`, and the deterministic ZIP archive — and takes every persistent ID, header offset, and folder name directly from that builder.
- Removed `packages/python/src/openskp/_scaffold/blank_vff.skp`, the `_scaffold/` directory, and its `package-data` entry in `packages/python/pyproject.toml`, so Python wheels and source distributions ship zero SketchUp-saved `.skp` files or rendered thumbnails while keeping every written non-thumbnail VFF archive entry byte-identical.
- Documented the 69-byte VFF header, empirical ZIP container requirements, `meta/meta.dat`, `material.xml` / `style.xml` setting tables, and the complete 5,282-byte VFF blank `model.dat` record by record in `docs/BINARY_FORMAT.md`.

### Added — Python: file provenance report (`openskp.provenance_report` and `openskp info --provenance`) (#731)

- Added `openskp.provenance_report(path)` (`ProvenanceReport`, `ProvenanceItem`, `ProvenanceSource`, `DerivedPathSummary`) across modern 2021+ VFF and classic SketchUp 3–2020 MFC files, reporting every stored provenance item alongside the exact binary record, TLV tag path, or ZIP entry it came from and its owning entity: container `format` and `sketchup_version` (plus VFF `meta/meta.dat` `CA00 > CB00` `save_client` history strings), `file_guid` (`SUModelGetGuid`) and 22-character IFC Base64 `definition_guid` (`SUComponentDefinitionGetGuid`), `save_time` and `definition_load_time` (`SUComponentDefinitionGetLoadTime`), `GSU_ContributorsInfo` `contributor_record` dictionaries, full `model_path`, `texture_path` (`SUTextureGetFilePath`), `definition_path` (`SUComponentDefinitionGetPath`), `image_path` (`SUImageGetFileName`), and `style_path` strings, `geolocation` (`GeoReference` and `ShadowInfo`), `3DWarehouse` `warehouse_dictionary` records, `plugin_dictionary` names and entry counts, `email_address` and `web_address` matches inside stored strings, and `model_name` / `model_description` (`SUModelGetName` / `SUModelGetDescription`).
- Added `report.derived` (`derived=True`) to extract distinct user-folder names (`C:\Users\<name>\`, `Documents and Settings`, `/Users/<name>/`, `/home/<name>/`), Windows drive letters, UNC network shares (`\\server\share`), and implied operating systems from stored paths without guessing authorship.
- Extended `openskp info` with `--provenance` and `--json` flags (`openskp info --provenance [--json] file.skp`), and documented the newly mapped `meta/meta.dat`, `0902` (`ModelProperties`), `0402 > 9065` (`ShadowInfo`), `7C15` (`7F15`/`8015`/`8115`), and classic header `@0x0044` saved-path records in `docs/BINARY_FORMAT.md` and `docs/PROVENANCE.md`.

### Added — Python, TypeScript, .NET, Dart and Rust: tag line style name on `Layer` (#285)

- `Layer` in Python (`Layer.line_style: str = ""`), TypeScript (`Layer.lineStyle: string`), .NET (`Layer.LineStyle` as `string`), Dart (`Layer.lineStyle` as `String`), and Rust (`Layer::line_style: String`) now exposes the assigned tag line style name (`"Dash"`, `"Dot"`, `"Solid Basic"`, custom copied styles, or `""` when unset) across both 2021+ VFF (`993A > 8C3C > 913C` resolved through `0802 > ... > 7640 > DC05 / 7740`) and classic 2019–2020 (`CCustomLineStyle`) files, matching `SULayerGetLineStyle` + `SULineStyleGetName`.
- Fixed C++'s VFF tag line style reader (`collect_layers` in `geometry.cpp`), which previously inspected `903C` (the 4-byte zero tail) instead of `913C` (the var-int line style persistent ID) and therefore left `Layer::line_style` empty on 2021+ VFF files.

### Fixed — all six languages: preserve whitespace, line breaks, and empty strings in attributes and entity names (#285)

- TypeScript (`packages/typescript/src/geometry.ts`) no longer strips NUL bytes or outer whitespace (`.replace(/\0/g, '').trim()`) from 2021+ VFF string attribute values (`AD38`), attribute keys (`B636`), attribute dictionary names (`B436`), instance names (`6519`), layer/tag names (`8D3C`), or component/group definition names (`7E15`), and no longer drops empty (`""`) VFF attribute keys in `extractAttributeDictionaries` / `extractDynamicProperties`, matching `SUTypedValueGetString`, `SUAttributeDictionaryGetKeys`, `SUAttributeDictionaryGetName`, `SUComponentInstanceGetName`, `SULayerGetName`, and `SUComponentDefinitionGetName`.
- C++ (`geometry.cpp`) and Rust (`internal/geometry.rs`) now track VFF `B636` attribute keys with `std::optional<std::string>` / `Option<String>` so empty (`""`) keys are preserved instead of skipped, and all six classic (pre-2021 MFC) readers (`legacy.py`, `legacy.ts`, `Legacy.cs`, `legacy.dart`, `legacy.cpp`, `legacy/mod.rs`) now keep `CAttributeNamed` dictionaries whose declared name is `""`, matching VFF and `SUAttributeDictionaryGetName`.
- 2021+ VFF `materials/<folder>/material.xml` `name` attributes across all six ports now apply XML 1.0 §2.11 end-of-line normalization (`\r\n` / `\r` -> `\n`) and entity decoding without XML §3.3.3 whitespace folding (preserving `\t` and `\n` in Python, .NET, and Dart, normalizing `\r\n` -> `\n` in TypeScript, C++, and Rust, and keeping explicit `name=""` as `""` rather than `"unknown"` in TypeScript, C++, and Rust), matching `SUMaterialGetName`.
- 2021+ VFF layer/tag resolution across all six ports now maps each `8C3C` layer record's `8F3C > C832 > CC32` material folder back to its exact `8D3C` name (falling back to `material.name[6:]` when `8F3C` is absent), so `SkpModel.layers` preserves `\r\n` and tabs identically to `SULayerGetName`, `layer_id_to_name`, and `layer_hidden`.
- **Changed results:** 2021+ VFF attribute string values, keys, dictionary names, definition names, layer names, and instance names with leading or trailing spaces, tabs, or line breaks (such as render-plugin XML values ending in `\n`) are now returned verbatim in TypeScript instead of trimmed; empty (`""`) VFF attribute keys in TypeScript/C++/Rust and empty (`""`) classic dictionary names in all six ports are preserved instead of dropped; 2021+ material names in `material.xml` keep literal tabs and `\n` (with `\r\n` normalized to `\n` and `name=""` kept as `""`); and 2021+ layer names in `SkpModel.layers` keep exact `8D3C` bytes (including `\r\n`). Outputs on all 145 existing parseable test files in the repository are unchanged.

### Added — C++: the styles of a classic file

- `SkpModel::styles` is now filled for classic (SketchUp 2020 and older) files, which returned no
  styles: name, description, every option as a style.xml item (same ids, variant types and values),
  front and back face colors, and the `active`, `working_copy` and `modified` flags. A caller can
  now tell that a style has Material Transparency (item 2005) off, in which case SketchUp draws
  every material opaque whatever its opacity. Watermarks are not read from classic files. The other
  language packages are unchanged.

### Changed — TypeScript, .NET, Dart, C++, and Rust: build the classic v17 blank document in code (#559)

- `create` in TypeScript (`src/blank-document.ts`), .NET (`BlankDocument.cs`), Dart (`lib/src/blank_document.dart`), C++ (`src/blank_document.hpp`), and Rust (`src/create/blank_document.rs`) now constructs the empty SketchUp 2017 (`{17.0.1}`, `5,796` bytes) document field by field in code and takes every splice position, option offset, length, store-map slot, and Iso camera / style patch from that builder, matching Python (`openskp._blank_document.build_blank_v17()`).
- Removed all embedded classic `.skp` template files and byte/base64 arrays from package sources (`packages/typescript/src/scaffold.ts`, `packages/dotnet/OpenSkp/_scaffold/blank_v17.skp` and its `EmbeddedResource` entry, `packages/dart/lib/src/scaffold_data.dart` and `packages/dart/lib/src/scaffold/blank_v17.skp`, `packages/cpp/src/scaffold_blank_v17.hpp`, and `packages/rust/src/create/scaffold_blank_v17.{rs,skp}`), so built packages ship no SDK-written bytes while keeping all written `.skp` output byte-identical.

### Fixed — Python: `build_scene` no longer bakes hidden faces and hidden groups/components

- `SkpFile.build_scene` / `openskp.scene.build_scene` now leave out faces and group/component placements that carry SketchUp's own *Hide* flag (`Face.hidden`, the instance's `D307` display flag), so they no longer appear in GLB, OBJ, STL, PLY, DXF, IFC or JSON exports. SketchUp does not draw them; a typical case is a large hidden reference plane the author used to line up a photo texture, which was being exported as a stray wall.
- New `include_hidden: bool = False` parameter keeps the previous behaviour when set to `True`. Tag (layer) visibility is unchanged and still reported through `Scene.layer_hidden`. `build_instanced_scene` is unchanged: it already reports `InstancedNode.hidden`.
- **Changed results:** files with hidden faces or hidden placements bake fewer triangles by default. The other ports still bake hidden entities and can follow the same rule.

### Fixed — Python: the IFC attribute-count table was missing from installed packages

- `export/ifc_attr_counts.json` is now part of the wheel and the source distribution. It was never listed as package data, so a pip-installed openskp (1.3.0 to 1.7.0) silently fell back to nine attributes for every IFC entity, and `IfcDoor` and `IfcWindow` (13 attributes in IFC4) were written malformed. A source checkout was not affected.
- **Changed results:** IFC files written by an installed package now carry the full attribute list for every entity type, as the tests always checked.
- A test now fails if any data file under `src/openskp/` is not listed as package data.

### Added — Python, .NET, Dart and C++: per-instance `InstancedNode.hidden` flag (#285, #527)

- `InstancedNode` in Python (`InstancedNode.hidden: Optional[bool] = None`), .NET (`InstancedNode.Hidden` as `bool?`), Dart (`InstancedNode.hidden` as `bool?`), and C++ (`InstancedNode::hidden` as `std::optional<bool>`) now carries each placed component instance's and group's own SketchUp *Hide* flag in `build_instanced_scene` (`BuildInstancedScene` / `buildInstancedScene`), matching TypeScript (`instanced.ts`) and Rust (`instanced_scene.rs`): `False` / `false` on the `ROOT` node, each placement's own `hidden` boolean on child nodes across classic (pre-2021) and 2021+ VFF files, and `None` / `null` / `std::nullopt` when unset or read back from `.frag` (`from_fragments` / `FromFragments` / `fromFragments`).

### Fixed — C++: scenes of a file SketchUp 2018 saved, and the selected scene of a classic file

- The classic scene reader (`read_page_list` in `legacy.cpp`) took a record's layout from the `CViewPage` schema and the file version. SketchUp 2018 declares schema 12 but writes each record with a persistent id and in the layout documented as schema 15, so such a file returned no scenes at all. The reader now tries the layout the schema and version stand for first, then the other combinations of "has a pid" and "compact", and takes the first that reads every record, ends on the selected-scene ref and, for a guessed layout, hides only layers.
- `Page::selected` is now set for classic (pre-2021) files. It was only set for 2021+ files. The selected-scene ref at the end of the list is matched by counting the archive's class and object numbers through the list from the `CViewPage` declaration.
- **Changed results:** classic files whose scene list failed to read now return their scenes with cameras and hidden layers, and classic files with a selected scene report it.
- New fixture `classic_scenes_2018.skp`: SketchUp 2027's save, as SketchUp 2018, of a box with three scenes. No private content.

### Added — TypeScript, .NET and Dart: classic `CViewPage` narrow-scan scene fallback (#285)

- When the full classic (pre-2021) scene reader (`readPageList` / `LegacyPages.ReadPageList`) gives up on a `CViewPage` list with an unrecognized schema, layout, or capture-flags word, TypeScript (`scanPages` in `legacy.ts`), .NET (`LegacyPages.ScanPages` in `LegacyPages.cs`), and Dart (`scanPages` in `legacy_pages.dart`) now fall back to the same narrow tail scan as Python (`legacy._scan_pages`), C++ (`scan_pages_for_layers`), and Rust (`scan_pages_for_layers`), recovering scene `name` and `hidden_layers` (`hiddenLayers` / `HiddenLayers`) for baseline (`0x0c00`) and hidden-layers (`0x0c20`) records while leaving `capture_flags` unset.
- `skip_typed_ref` in C++ (`legacy.cpp`) and Rust (`legacy/pages.rs`) now also learns prefix-declared `CCamera` / `CDib` class slots when scanning root-only models that carry no `CComponentDefinition` thumbnails, matching Python (`legacy._skip_typed_ref`).
- **Changed results:** classic `.skp` files whose `CViewPage` records cannot be read in full by `readPageList` now return their narrow-scan scenes (`name` and `hidden_layers`) in TypeScript, .NET, and Dart instead of an empty `pages` list.

### Added — TypeScript, .NET, Dart and C++: definition- and model-level attribute dictionaries across VFF and classic files (#285)

- Classic (pre-2021 MFC) component and group definitions (`CComponentDefinition`) in TypeScript (`Definition.attributeDictionaries`), .NET (`Definition.AttributeDictionaries`), and Dart (`Definition.attributeDictionaries`) now preserve their `CAttributeContainer` dictionaries with native value types instead of discarding the preamble container, matching Python, C++, and Rust.
- Model-level attribute dictionaries (`SkpModel.attributeDictionaries` / `SkpModel.AttributeDictionaries` / `SkpModel::attribute_dictionaries`) are now read in TypeScript, .NET, and Dart from both 2021+ VFF (`F601 > 8813 > D007`) and classic pre-2021 header `CAttributeContainer` records, and in C++ from classic pre-2021 headers as well (excluding SketchUp's internal `ModelProperties` record), and are shared on the implicit root definition (`model.root` / `model.Root` / `model.root()`) across all six languages (including VFF `root().parsed_dictionaries` in C++ and Rust).
- `build_scene` (`buildScene` / `SkpFile.BuildScene` / `openskp::build_scene`) in TypeScript, .NET, Dart, and C++ now populates `InstanceNode.definitionAttributeDictionaries` / `DefinitionAttributeDictionaries` / `definition_attribute_dictionaries` with the placed definition's stringified dictionaries (including `dynamic_attributes` formulas and option definitions; empty on `ROOT`), matching Python and Rust.

### Changed — Python: build the classic v17 blank document in code (#559)

- `openskp.create` now constructs the empty SketchUp 2017 (`{17.0.1}`) document field by field in code via `openskp._blank_document.build_blank_v17()`, computing every splice position, option offset, length, and MFC store-map slot directly rather than reading a bundled `.skp` template or scanning for offsets at run time.
- Removed `packages/python/src/openskp/_scaffold/blank_v17.skp` and the `_scaffold/*.skp` package-data rule from `packages/python/pyproject.toml`, so Python wheels ship no SketchUp-written `.skp` files while keeping written classic `.skp` output byte-identical.
- Documented the classic MFC wire primitives and the complete 5,796-byte v17 blank document field by field in `docs/BINARY_FORMAT.md`.

### Fixed — Python: a texture on both sides of a face keeps the back side's own placement

- When a face carries the same textured material on both sides but the back was positioned differently (`Face.uv_transform_back` differs from `Face.uv_transform`), `build_scene` / `build_instanced_scene` used to emit it once as a double-sided set with the front UVs only, so the back showed the front's placement (a sign mirrored, a photo shifted). Such a face is now emitted as two single-sided sets, front and back, each with its own UVs, the same way faces with different paint per side already were. A face whose two placements are identical is still emitted once, double-sided, so its output is unchanged.
- **Changed results:** only faces textured on both sides with differing placements; all existing fixtures bake identically.

### Fixed — all six languages: unnamed painted materials and instanced inherited-material variant keys (#559)

- TypeScript's `buildScene`, `buildInstancedScene`, and `parseSkp` now resolve painted materials on instances, groups, and faces when the material's name is empty (`""`) instead of treating `""` as absent and dropping the material's colour, opacity, texture, and UV tile scale (Python's `resolve_material` now checks `is not None` explicitly as well).
- `build_instanced_scene` (`buildInstancedScene`, `InstancedSceneBuilder.Build`) across all six ports now includes every inherited-material property that affects local face groups (name, RGB, opacity/transparency, colorize state, texture byte content, and tile scale) in each `InstancedMeshResource`'s variant key, so placements of one definition painted with distinct materials sharing a name and colour no longer collide onto one mesh resource.

### Added — TypeScript, .NET and Dart: `attribute_dictionaries` in JSON metadata export (#285)

- `toJSON(model, scene)` in TypeScript, `JsonExport.ToDict(model, scene)` in .NET, and `toJson(model, scene)` in Dart now include `attribute_dictionaries` alongside `properties` on every `scene_hierarchy` node and `mesh_index` entry, matching Python (`json_export.py`, `glb.py`, `instanced_glb.py`), C++ (`json_export.cpp`), and Rust (`json_export.rs`).

### Added — all six languages: face-anchored `TextEntity.point` resolution (`conn_kind == 7` / `0x5209 == 7`) (#559)

- Classic (SketchUp 3–2020) `CText` annotations anchored on a `CFace` (`conn_kind == 7`) and 2021+ VFF `0x55F0` text annotations with connection kind `0x5209 == 7` now resolve `TextEntity.point` (`point` / `Point`) across Python, TypeScript, .NET, Dart, C++, and Rust to the same 3D coordinate returned by SketchUp's `SUTextGetPoint`: `P_0 + (c0 * du_span) * u_hat + (c1 * dv_span) * v_hat + c2 * n_hat` in the target face's outer-loop frame (where `P_0` is the first outer-loop vertex, `u_hat` is the unit edge vector to the first distinct outer-loop vertex, `v_hat = n_hat x u_hat`, and `(du_span, dv_span)` are the outer loop's projected spans along `(u_hat, v_hat)`), lifted into the owning definition or model root through any component or group instance path.
- **Changed results:** face-anchored texts that previously returned `point = None` (`null` / `std::nullopt`) now carry their resolved 3D attachment point (for example `capilla_quiroz_v17.skp`'s `"4.06 m²"` resolves to `(19.346940925615975, 154.92910008345638, 112.92862002631385)`, matching `SUTextGetPoint`).

### Fixed — C++: classic text labels attached to a vertex inside components, their leaders, and the saved view

- A classic (pre-2021) text label attached to a vertex stores no point, only the vertex and the component instances it is reached through. The reader resolved the vertex only when the label and the vertex were in the same entity list, so a label attached to a vertex inside a component had no `point`. The instance path is now kept and its transforms composed once the archive is read.
- New `TextEntity::leader`, for classic and 2021+ files: the leader as SketchUp stores it. It is a vector from `point` for a pushpin leader (`leader_type` 2) and a vector in the saved camera's frame, x to the right and y up on screen, for a view-based one (`leader_type` 1). `label_point` keeps its value, which was this vector all along and not a position.
- `SkpModel::camera` is now set for classic files, from the model's own `CCamera` in the document prefix. A view-based leader needs it.
- **Changed results:** classic labels attached through component instances now have a `point`, and classic files report the view they were saved on.
- New fixtures `text_labels_2018.skp` and `text_labels_2027.skp`: one model built through SketchUp 2027's Ruby API, saved as SketchUp 2018 and in the current format. No private content.

### Fixed — all six languages: classic `CText` anchor and delimiter edge-case parity (#559)

- Classic (pre-2021) `CText` vertex anchors (`conn_kind == 2`) in Python, TypeScript, .NET, and Dart now require `connection_paths.extra` (`paths[0]`) to be null alongside empty instance path lists before resolving `point` to a local `CVertex`, matching C++, Rust, and `_read_dimlinear`.
- Classic `CText` delimiter scanning (`_text_delimiter` / `textDelimiter` / `TextDelimiter` / `_textDelimiter`) in Python, TypeScript, .NET, and Dart now requires the 11-byte arrow/leader block before `FF FE FF` to start at or after the post-font cursor (`idx >= r.pos + 11`), matching C++ and Rust, and the unanchored `ctype == 2` fallback scan across all six ports now checks `q + 34 <= idx - 63` before reading the 2-byte vertex slot so it never reads into `label_point`.

### Changed — all six languages: SketchUp material names on scenes and GLB files (#285)

- `build_scene` and `build_instanced_scene` in TypeScript (`buildScene` / `buildInstancedScene`), .NET (`SkpFile.BuildScene` / `BuildInstancedScene`), Dart (`buildScene` / `buildInstancedScene`), C++ (`openskp::build_scene` / `build_instanced_scene`), and Rust (`build_scene` / `build_instanced_scene`) now preserve each painted SketchUp material's `name` on `gltf_materials` (`gltfMaterials` / `GltfMaterials`) and include it in face-group and material deduplication keys, matching Python (`scene.py`, `instanced_scene.py`). Unpainted face materials continue to omit `name`.
- Flat and instanced GLB exports across all six languages (`openskp.export.glb` / `instanced_glb`, `toGLB` / `toInstancedGLB`, `GlbExport.ToGlb` / `InstancedGlbExport.ToInstancedGlb`, `toGlb` / `toInstancedGlb`, `openskp::to_glb` / `to_instanced_glb`, and Rust `to_glb` / `to_instanced_glb`) now write each named material's `name` into glTF `materials[]` and keep differently named materials of the same colour separate in Python's `trimesh`-backed GLB exports as well.
- **Changed results:** differently named SketchUp materials that share the same colour, opacity, and texture now stay separate primitives and materials in TypeScript, .NET, Dart, C++, and Rust scenes and GLB files (and in Python GLB files) instead of merging into one unnamed material, and OBJ/MTL exports in those five ports emit sanitized SketchUp material names on `.skp`-built scenes rather than `Material_0`, `Material_1`, …

### Added — C++: the length unit, format and precision of Model Info > Units

- New `SkpModel::units_options` (`UnitsOptions`: `length_unit`, `length_format`, `length_precision`), for classic and 2021+ files, with SketchUp's own `LengthUnit`, `LengthFormat` and `LengthPrecision` values. `SkpModel::units` gave a current file's unit and nothing for a classic one, and neither told how lengths are shown: a model set to Architectural, 1/16" reads the same as one in decimal inches.
- Classic files store the `UnitsOptions` provider as wide-string keys, each followed by a variant type byte and the value; 2021+ files store it in `model.dat` under `0002 > A861 > A961 > AA61`, each option an `AD61` key and an `A438` value.
- The tests use fixtures already in the repository. The other language packages are unchanged.

### Added — C++: the material of text labels and dimensions

- New `TextEntity::material_id` and `Dimension::material_id`, for classic and 2021+ files. SketchUp colors a label or a dimension with the material painted on it; the classic reader parsed that material and dropped it for these two kinds, and the 2021+ reader never read tag `07D1` of their drawing properties.
- New fixtures `annotation_colors_2018.skp` and `annotation_colors_2027.skp`: one model built through SketchUp 2027's Ruby API, saved as SketchUp 2018 and in the current format. No private content.

### Fixed — C++ and Rust: leading empty array elements in stringified attributes (#642)

- `ParsedAttribute::to_string` in C++ and `Display for ParsedAttribute` in Rust now emit a comma before every element after index `0` instead of checking whether the output string is non-empty, so arrays starting with `null`, `""`, or `[]` (such as `[null, "x"]` -> `",x"` and `[null, null]` -> `","`) match Python, TypeScript, .NET, and Dart in `properties` and scene `attribute_dictionaries`.

### Fixed — all six languages: valid IFC2X3 STEP export (#658)

- `to_ifc(..., schema="IFC2X3")` (`toIFC`, `IfcExport.ToIfc`, `toIfc`, `openskp::to_ifc`) now emits `IFC2X3`-valid geometry and product attributes across all six ports without changing `IFC4` output:
  - Surface meshes are written as `IfcFacetedBrep` over `IfcClosedShell` (`'Brep'` shape representation) when manifold and closed, or `IfcFaceBasedSurfaceModel` over `IfcConnectedFaceSet` (`'SurfaceModel'` shape representation) when open, using welded `IfcCartesianPoint` / `IfcPolyLoop` / `IfcFaceOuterBound` / `IfcFace` topology instead of the `IFC4`-only `IfcTriangulatedFaceSet` and `IfcCartesianPointList3D`.
  - Loose circular arcs and circles are written as `IfcTrimmedCurve` over `IfcCircle` (single arc), `IfcCircle` (full 360° circle), or `IfcCompositeCurve` of `IfcCompositeCurveSegment`s (multi-segment arc), falling back to `IfcPolyline` when degenerate, instead of the `IFC4`-only `IfcIndexedPolyCurve` and `IfcArcIndex`.
  - `IfcBuildingElementProxy`'s ninth attribute is written as `.ELEMENT.` (`CompositionType : OPTIONAL IfcElementCompositionEnum` in `IFC2X3`, rather than `IFC4`'s `.NOTDEFINED.`), and required `IFC2X3` enum ninth attributes such as `IfcRoof.ShapeType` default to `.NOTDEFINED.` instead of `$`.

### Changed — Dart: colorized textures are baked into GLB files (#285)

- `toGlb` / `exportGlb` and `toInstancedGlb` / `exportInstancedGlb` with `textures: true` bake colorized PNG textures out of the box (using the existing `package:archive` dependency, shift or tint within 1/255 of SketchUp's own result) with a white material factor, once per colour, with no new dependency.
- Colorized JPEG textures are baked at quality 95 when a synchronous `SkpImageCodec` (`decode` / `encode`, for example `package:image`) is passed via `imageCodec:`; without `imageCodec`, JPEG textures are still embedded and colorized ones keep the tinted factor, with one warning.
- JPEG textures lose their EXIF `APP1` block (orientation included) without being re-encoded, and textures above 178,956,970 pixels (read from the header before decoding) or ones that fail to decode keep their source bytes and the tinted factor, with one warning.

### Fixed — all six languages: face sides with different materials of the same colour stay separate (#697)

- `build_scene` and `build_instanced_scene` (and GLB / instanced GLB exports) merge a face's front and back into one `doubleSided` primitive only when both sides resolve to the same material, or both are unpainted with the same colour. Previously, matching RGB colours (and colorize modes) merged the two sides even when their materials differed, putting a front texture or material onto a plain or unpainted back of the same colour (and dropping a distinct back texture of the same colour).

### Added — all six languages: `Model.color_by_tag` style setting (#697)

- `SkpModel` now exposes SketchUp's *Color by Tag* (`DisplayColorByLayer`) style setting as `color_by_tag` (Python, C++, Rust), `colorByTag` (TypeScript, Dart), and `ColorByTag` (.NET), read from the active rendering options in `model.dat` (`0x01FB > 0x733C > 0x7347`) in 2021+ files and from `CRenderingOptions` after the model camera in classic SketchUp 4–2020 files (`false` when off or absent, with scene output unchanged).

### Changed — Rust: colorized textures are baked into GLB files (#285)

- `to_glb` / `export_glb` and `to_instanced_glb` / `export_instanced_glb` with `with_textures(true)` bake colorized PNG textures out of the box (using the in-tree `inflate` / `deflate` / `zip` modules, shift or tint within 1/255 of SketchUp's own result) with a white material factor, once per colour, keeping the crate dependency-free.
- Colorized JPEG textures are baked at quality 95 when a synchronous `ImageCodec` (`decode` / `encode`) is passed via `GlbOptions::with_image_codec` or `InstancedGlbOptions::with_image_codec`; without a codec, JPEG textures are still embedded and colorized ones keep the tinted factor, with one warning.
- JPEG textures lose their EXIF `APP1` block (orientation included) without being re-encoded, and textures above 178,956,970 pixels (read from the header before decoding) or ones that fail to decode keep their source bytes and the tinted factor, with one warning.

### Changed — .NET: colorized textures are baked into GLB files (#285)

- `GlbExport.ToGlb` / `ExportGlb` and `InstancedGlbExport.ToInstancedGlb` / `ExportInstancedGlb` with `Textures = true` bake colorized PNG textures out of the box (using the BCL's `DeflateStream` on `netstandard2.0`, shift or tint within 1/255 of SketchUp's own result) with a white material factor, once per colour, with no new dependency.
- Colorized JPEG textures are baked at quality 95 when a synchronous `ISkpImageCodec` (`Decode` / `Encode`, for example `StbImageSharp` + `StbImageWriteSharp`) is passed on `GlbOptions.ImageCodec` or `InstancedGlbOptions.ImageCodec`; without `ImageCodec`, JPEG textures are still embedded and colorized ones keep the tinted factor, with one warning.
- JPEG textures lose their EXIF `APP1` block (orientation included) without being re-encoded, and textures above 178,956,970 pixels (read from the header before decoding) or ones that fail to decode keep their source bytes and the tinted factor, with one warning.

### Fixed — all six readers: SketchUp 3 curves, painted instances, fonts, guide lines and zero-material headers (#284)

- SketchUp 3 (`{3.0.x}`) `CCurve` and `CArcCurve` records carry no `CAttributeContainer` preamble and open with two `CEdge` pointers (first and last edge of the curve), serializing the last edge inline when the curve is first reached from its starting edge. Reading them as post-V3 curves stopped inside the curve record and failed in face loops with `edge-use parent slot ... != current loop`.
- Painted `CComponentInstance` and `CGroup` placements in SketchUp 3 open with their `CMaterial` pointer rather than a `CAttributeContainer` (just like `CFace`), preserving `Instance.material_id` across all six ports and fixing a `MaterialRec` cast failure in Dart.
- SketchUp 3 `CSkFont` records carry no `CAttributeContainer` preamble and end with a 6-byte size/flags block rather than the 15-byte SketchUp 4+ block, fixing `CText` annotations in SketchUp 3 models (which previously failed or left root entities unread).
- SketchUp 3 `CConstructionLine` records store only `point` and `direction` (infinite guides, with no `start`/`end` parameters or trailing block), and zero-material SketchUp 3 files step back 4 bytes before the first `CLayer` class declaration rather than 8.

### Fixed — TypeScript, .NET and Dart: texture applied size on positioned faces and circles (#696)

- `addFace`/`AddFace` and `addCircle`/`AddCircle` (at the model root and inside component definitions) now solve `frontUv`/`backUv` in SketchUp's normal-derived basis (`|Z x n| < 1e-3` horizontal tolerance, `(-1, 0, 0)` downward X axis) and scale pin coordinates by the material's `(appliedWidth, appliedHeight)`, matching Python, C++ and Rust.
- `openExisting`/`OpenExisting` (including C++ and Rust) and `toTypeScriptCode`/`ToCSharpCode`/`toDartCode` preserve a textured material's real applied width and height instead of resetting `appliedHeight` to `1.0`, while keeping pinned and default-projected UVs intact.
- **Changed results:** the scenes of TypeScript, .NET and Dart now project a face's texture in SketchUp's own basis, as Python does since 1.3.0 (a nearly horizontal face counts as horizontal, and a downward face uses the downward X axis). Texture coordinates in their GLB, OBJ and other exports change for such faces and now match Python and SketchUp.

### Changed — TypeScript: colorized textures are baked into GLB files (#285)

- `toGLB` and `toInstancedGLB` with `{ textures: true }` bake colorized PNG textures out of the box (using the existing `fflate` dependency, shift or tint within 1/255 of SketchUp's own result) with a white material factor, once per colour.
- Colorized JPEG textures are baked at quality 95 when a synchronous `imageCodec` (`decode` / `encode`, for example `jpeg-js`) is passed on `GlbOptions` or `InstancedGlbOptions`; without `imageCodec`, JPEG textures are still embedded and colorized ones keep the tinted factor, with one warning.
- JPEG textures lose their EXIF `APP1` block (orientation included) without being re-encoded, and textures above 178,956,970 pixels (read from the header before decoding) or ones that fail to decode keep their source bytes and the tinted factor, with one warning.

### Fixed — all six languages: per-face tag colours with `unpainted_faces="tag"` (#697)

- With `unpainted_faces="tag"` (and in SketchUp 3 files that carry no face colours), `build_scene` and `build_instanced_scene` give each unpainted face side its own tag's colour (`Face.layer`), falling back to the enclosing placement's tag colour only when the face itself is untagged (`Layer0`), matching SketchUp's *Color by Tag* view. Previously one fallback tag colour was chosen per component definition.

### Added — Python: COLLADA (`.dae`) and Google Earth KMZ export

- `openskp.export.dae` writes a baked `Scene` as COLLADA 1.4.1: one geometry per material, Z-up metres, per-vertex normals, texture coordinates and the texture images (written to `textures/` next to the document). Double-sided materials carry Google Earth's `GOOGLEEARTH/double_sided` extra. An optional `include(primitive, mesh_metadata)` filter picks what is written.
- `openskp.export.kmz` wraps it as a KMZ placed on the globe from the model's SketchUp geo-location (`GeoReference`: latitude/longitude of the origin, and the heading derived from `GeoReferenceNorthAngle`). A model that is not geo-located raises `ValueError` unless a `GeoLocation` is passed. By default it leaves out SketchUp's imported location ground (`Location Terrain` / `Location Snapshot`, formerly `Google Earth Terrain` / `Google Earth Snapshot`) and anything on a hidden tag.
- `openskp convert` accepts `.dae` and `.kmz`, with `--latitude` / `--longitude` / `--heading` for models that are not geo-located.

### Added — TypeScript: `npx openskp info` and `npx openskp convert` on the command line (#571)

- The npm package has an `openskp` command (`bin` → `dist/cli.js`) with the same `info`, `convert`, `--version` and `openskp FILE` forms and the same output as the Python command; `convert` writes GLB, OBJ, STL, PLY, DXF, IFC or JSON, picked from the extension. Arguments are parsed with Node's `util.parseArgs`, so there is no new dependency.

### Added — Python: `openskp info` and `openskp convert` on the command line (#570)

- `openskp info FILE` prints the SketchUp version, units, counts of definitions, instances, faces, tags and materials, and the tag and material names; `openskp convert FILE OUTPUT` writes GLB, OBJ, STL, PLY, DXF, IFC or JSON, picked from the extension. `openskp FILE` still works and runs `info` (by @isyanpcr, #689).

### Fixed — all six writers: three bugs found with SketchUp's own library (#693)

- A face with both a texture placement (`front_uv`/`back_uv`) and attributes lost its attribute dictionaries in SketchUp. The dictionaries are now written before the texture coordinates, the order SketchUp itself uses.
- Python, C++ and Rust: `add_circle` scales `front_uv`/`back_uv` by the texture size, as `add_face` does, so the same pins place a texture the same way on a circle and on a face.
- A polyline, arc or circle drawn over edges that already exist no longer makes SketchUp drop the curve: the existing edges stay out of it, and each run of at least two new edges becomes its own curve. A polyline that runs back over itself writes one edge instead of overlapping copies.

### Changed — C++: colorized textures are baked into GLB files (#285)

- `to_glb` / `export_glb` and `to_instanced_glb` / `export_instanced_glb` with `textures = true` write a colorized texture with SketchUp's colour already applied (shift or tint, within 1/255 of SketchUp's own result) and a white material factor, instead of the plain texture times the colour. A JPEG stays a JPEG (quality 95, 4:4:4 without chroma subsampling), a PNG stays a PNG; each texture is baked once per colour, with no new dependency.
- JPEG textures lose their EXIF `APP1` block (orientation included) without being re-encoded: SketchUp ignores the orientation, browsers would apply it.
- A texture larger than 178,956,970 pixels (the limit Pillow uses in Python), or one that cannot be decoded, is not baked: it keeps its own bytes and the tinted factor, with one warning. A small file that declares a huge image can no longer make the export allocate gigabytes.

### Fixed — Rust: STL exports of painted models can be printed (#601)

- A face painted differently on its two sides was written twice, once per side, so the solid had no volume. STL holds one copy of each face now, as in the other five languages (by @vantruong-dang, #688).
- `GlbPrimitive` and `LocalPrimitive` have a new field, `back_triangles` (the back copies); code that builds them field by field needs it.

### Changed — Python: colorized textures are baked into GLB files (#285)

- `export_glb(..., textures=True)` and the instanced GLB export write a colorized texture with SketchUp's colour already applied (shift or tint, within 1/255 of SketchUp's own result) and a white material factor, instead of the plain texture times the colour. A JPEG stays a JPEG (quality 95, no chroma subsampling), a PNG stays a PNG; each texture is baked once per colour.
- JPEG textures lose their EXIF block (orientation included) without being re-encoded: SketchUp ignores the orientation, browsers would apply it.
- Without Pillow, PNG and JPEG textures are still embedded; colorized ones then keep the tinted factor, with one warning.

### Added — .NET: XML documentation in the packages

- `OpenSkp` and `OpenSkp.Fragments` ship their XML documentation, so IDEs show the comments of the public API.

### Changed — Rust: package metadata

- `Cargo.toml` names the readme, homepage, repository and documentation, and the published crate leaves out the test fixtures.

### Added — TypeScript: `Uint8Array` and Node.js `Buffer` input

- `parseSkp`, `buildScene`, `buildInstancedScene`, `openExisting`, `extractThumbnail`, `SkpFile.fromBuffer` and `fromFragments` take any `Uint8Array` (also a Node.js `Buffer`) besides an `ArrayBuffer`, without a copy.

### Added — Python: VFF annotations, guides, section planes and scenes

- `create_vff()` now writes leader/screen texts, free linear dimensions, construction lines/points, named/symboled section planes (with active section) and scenes, plus a VFF-only `set_camera` for the model start camera. Its shared methods follow `create.py`'s signatures and error messages; texts/dimensions/guides/section planes work at the root and inside component/group definitions.
- The 2021+ reader gains section-plane extraction (plane, name, label, hidden) for root and definition entities, alongside its existing text/dimension/guide reading.

### Added — Python: native VFF (SketchUp 2021+) writer core

- New `openskp.create_vff` module: builds modern VFF files by extending a SketchUp-written template's `model.dat` record tree, recomputing the archive CRCs and header integrity word and giving the document a fresh GUID/save time. The bundled template is an empty SketchUp 2025 document.
- Core scope: faces (holes, edge hidden/soft/smooth flags and `auto_triangulate`), solid-colour materials, tags, component definitions (including always-faces-camera/shadows-face-sun and explicit GUIDs), instances, and (nested) groups. Shared methods follow `create()`'s names, argument order, defaults and `SkpWriteError` cases; `set_guid` and default `set_document_options` are supported.
- Material and tag archive folder names follow SketchUp's own sanitising, `_N` collision suffixes (with its drive-prefix fallback for names like `a:b`), case-insensitive collision matching and long-name truncation. Case-variant material names get SketchUp's bare-counter rename (`wood1`) and case-variant tags resolve to the existing tag.
- Texture materials (PNG/JPEG, applied size, opacity, average colour), per-face `front_uv`/`back_uv` placement, attribute dictionaries on entities and the model, and polyline/circle/arc curves. `add_texture_material` keeps `create()`'s signature; bytes, `image_name` and `average_color` are VFF-only keyword extras.
- Texts/dimensions/guides/section planes and scenes are follow-up work; `open_existing()` and `add_image` do not yet extend VFF sources.

## [1.7.0] — 2026-11-25 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.6.0):
>
> - **Privacy: `open_existing()` no longer writes your temporary folder, with your user name, into
>   the files you save (#667).** Files saved by earlier versions still hold that path.
> - **Models look as they do in SketchUp.** Unpainted faces take the model's own front and back face
>   colours instead of their tag's colour (#533); GLB files hold plain colours in linear light
>   (#650) and plain textures without darkening (#657); a component's own paint, tag and inherited
>   texture are used in classic files too (#596, #634); two different textures of equal size are no
>   longer mixed up (#645).
> - **More files open, and more of what is in them.** SketchUp 2019 and 2020 files whose tags carry a
>   line style open in every language (#514); scenes of SketchUp 2015 to 2020 files are no longer
>   lost (#632, #661); texts, dimensions and guides keep their tag, visibility and owner (#618 to
>   #623); damaged files fail with one clean error (#588), and a classic file that could only be
>   read in part says so (#552).
> - **Scenes** (SketchUp's tabs): they are on `Scene` and `InstancedScene` (#593), with the entities
>   each scene hides (#472) and the properties it saves (@ultracat in #660).
> - **npm:** `SkpFile.open`, `save` and the file exports work in Node.js with `import` too; they threw
>   `Dynamic require of "fs" is not supported`.
> - **STL files of painted models can be printed** (#601; Python by @rayw-lab in #627; not in Rust
>   yet), and **IFC and DXF** exports are stricter and more complete: curves as annotations, names
>   with any character, real units (#285).
> - **TypeScript, .NET, Dart and C++ catch up with Python:** face and edge tags, loose edges as
>   curves and arcs, several attribute dictionaries per entity, 2021+ boolean and time values
>   (time: @zbyte64 in #652), document options in the writers.
> - **Python** ships type hints (`py.typed`, by @tridev-tej in #580). **Rust** (not on crates.io yet)
>   has scale-handle masks, the Hide flag and the dictionaries of classic files, by
>   @francisreboucas in #656.
> - Examples: a bill of materials in Python (@rayw-lab in #595) and a page with three.js
>   (@kupkoXD in #649). Thank you all!
>
> **Upgrade notes.** Code that only reads a model rarely has to change, but results differ:
>
> - *Colours in scenes and GLB.* For the old colours of unpainted faces pass
>   `unpainted_faces="tag"` (`unpaintedFaces`, `UnpaintedFaces`, `ParseOptions::unpainted_faces`).
>   Where a model's front and back colours differ, an unpainted face is two single-sided triangle
>   sets; `Scene.surface_primitives` gives one copy of each face. Remove any sRGB-to-linear
>   conversion you did after loading an openskp GLB. This is for GLB files only: colours read
>   from a scene object (`gltf_materials`) are still sRGB and still need your conversion.
> - *IFC in TypeScript, .NET and Dart:* the default scale is millimetres, the unit the file declares
>   (it was inches). Remove a conversion of your own.
> - *Tags in scenes:* an untagged placement takes its faces' tag only when all of them have the same
>   one; a placement with its own or an inherited tag keeps it.
> - *GUIDs* (`Definition.guid`, `Instance.guid`) in Python, TypeScript, .NET, Dart and Rust are in the
>   order SketchUp shows; strings stored from earlier versions differ. C++ had this already.
> - *Materials* of 2021+ files no longer include tag colours (`Layer_<tag>`).
> - *Errors:* damaged files raise `SkpParseError` (`SkpParseException`); `BadZipFile`, `KeyError` and
>   the like no longer escape. NaN and infinite coordinates are refused by the IFC and DXF exports.
>   Warnings go to the log only, never to the console.
> - *Scene `properties`* of 2021+ files in TypeScript, .NET and Dart hold the dynamic attributes,
>   numbers included, instead of the text of every dictionary.
> - *Python DXF* always uses the built-in writer, also when `ezdxf` is installed.
> - *Dart:* classes that **implement** `Edge`, `Face`, `Definition` or `GeometryHost` need the new
>   members. *.NET:* recompile, some methods have new optional parameters. *C++:* recompile, public
>   structs have new fields. *Rust:* `to_ifc` returns a `Result`, `ImageOptions` is no longer `Copy`,
>   and structs built field by field have new fields.

### Fixed — TypeScript: reading and writing files failed in Node.js with `import`

- `SkpFile.open`, `openExisting` with a path, `SkpBuilder.save`, `exportDXF`, `exportIFC`, `exportOBJ`, `exportPLY` and `exportSTL` threw `Dynamic require of "fs" is not supported` when the package was loaded with `import` (the ES module build); `require` worked. CI runs the built package both ways now.

### Fixed — C++: `export_dxf` and `export_fragments` threw for a path without a folder

- `export_dxf(scene, "model.dxf")` failed with `create_directories`.

### Changed — packages

- The Python, npm and C++ packages contain the licence. The pub.dev package no longer contains the tests (3 MB), the Python source distribution no longer contains tests without their fixtures, and `cmake --install` no longer installs the private FlatBuffers header.

### Fixed — Python: `openskp --help` looked for a file of that name

- It prints the usage now, and `openskp --version` the version.

### Fixed — All 6 languages and the web viewer: textures came out too dark in GLB files (#657)

- A GLB with embedded textures multiplied every image by the material's colour, which for a plain textured material is the average of the image. It is white now (`[1, 1, 1, opacity]`), as in SketchUp 2025's own export. **Exported GLB files and the web viewer look brighter**; the scenes' `gltf_materials` are unchanged, so Fragments, DXF, IFC, OBJ, PLY and GLB without textures keep the average colour.
- TypeScript, .NET, Dart, C++ and Rust mark a colorized texture in their scenes and GLB files as Python does (`extras: {"sketchup": {"colorized": true, "colorize_type": 0 | 1}}`; in C++ and Rust `colorized` and `colorize_type` on `GltfMaterial`). Colorized textures keep their tint. A plain and a colorized material with the same colour and image stay two, and a face painted with one of each on its sides stays two-sided.

### Fixed — Python, TypeScript, .NET, Dart & C++: STL exports of painted models can be printed (#601)

- A face painted differently on its two sides was written twice, once per side, so the solid had no volume. STL holds one copy of each face now (Python by @rayw-lab, #627). The scenes carry the triangle offsets of the second copies (`backTriangles` / `BackTriangles` / `back_triangles`); exports with colours are unchanged. Rust follows.

### Fixed — All 6 languages: 2019 and 2020 files with a line style on a textured tag failed to open (#514)

- The line style is read after a textured tag too. C++ has `Layer::line_style` for classic 2019 and 2020 files, as for 2021+.

### Fixed — Python, TypeScript, .NET, Dart, C++ & Rust: `open_existing()` and generated code wrote the local temporary path into the file (#667)

- Opening a file with `open_existing()` and saving it replaced each texture's file name by the path of a temporary file, **with the user name of the person who saved it**; code made by `to_python_code` and its counterparts did the same. The names are kept now (TypeScript only lost an empty one). **Files saved by earlier versions still hold that path**: open and save them from the original again if that matters to you.
- `add_texture_material` and `add_image` take an optional stored file name (`filename`) in Python, .NET, Dart and C++; in Rust `add_texture_material_with_options` and `ImageOptions::filename` (`ImageOptions` is no longer `Copy`).

### Fixed — All 6 languages: scenes of 2015 to 2020 files that save shadows or axes alone (#661)

- A scene that saves the shadows without the axes, or the axes without the shadows, made the reader lose **all** scenes of the file. The two sections had the wrong length, and the errors cancelled out only when both were saved. 2015 and 2016 files written through SketchUp's C API lost their scenes too (they have no persistent ids).

### Added — All 6 languages: face and edge tags, loose-edge curves and arcs, IFC4 conformance and DXF safety (#285)

- **Tags of faces and edges** (`layer`) in TypeScript, .NET and Dart, as in Python, C++ and Rust. An untagged placement takes its definition's face tag only when every face has the same tag; a placement with its own or an inherited tag keeps it. Dart classes that **implement** `Edge`, `Face` or `Definition` must add the new members.
- **Loose edges as curves** in the scenes of TypeScript, .NET, Dart and C++: `curve_sets` (baked) and `curve_resources` (instanced), with real arcs where the edges are one (also in mirrored placements; Python and Rust too), and `include_curve_sets` to leave them out. All six languages round coordinates alike.
- **IFC**: curves as annotations, names with any character (control characters and line breaks too), proper GlobalIds, attribute counts per schema, and the `Closed` flag of meshes in TypeScript, .NET, Dart and C++. NaN and infinite values raise an error before a file is made; in Rust `to_ifc` returns a `Result`. **The default scale of TypeScript, .NET and Dart changes from inches to millimetres**, the unit the file declares; tag visibility, plugin attributes and element names are ported to them. .NET: `ToIfc`, `ExportIfc` and `ClassifyElement` have new optional parameters (recompile).
- **DXF** (Python, TypeScript, .NET, Dart): layer names with any character, no two layers merged, meshes over 32,767 vertices or faces written as single faces; NaN, infinite values and malformed meshes are refused.

### Added — All 6 languages: which properties a scene saves

- `Page.capture_flags` is the u32 a scene stores for the boxes ticked under "Properties to save": tag `7149` of the `7148` record in 2021+ files, and the u32 after the description in classic files. It is `None` when the reader found none, or when the classic fallback scan read a word with bits above `0x1FF`. `use_camera`, `use_rendering_options`, `use_shadow_info`, `use_axes`, `use_hidden_layers`, `use_section_planes`, `use_hidden_geometry` and `use_hidden_objects` read its bits.
- This tells apart the two meanings of an empty `hidden_entity_ids`: a scene that hides nothing (`use_hidden_objects` is `True`: picking it shows every object) and one that doesn't save hidden objects (`False`: picking it leaves them alone).
- Before SketchUp 2020.1, one bit (`0x010`) covered hidden geometry and hidden objects together. When neither of the split bits (`0x080`, `0x100`) is set, it answers for both.
- The same in TypeScript, .NET, Dart, C++ and Rust (`captureFlags` / `CaptureFlags` / `capture_flags`, the `use…` properties and the `PAGE_USE_*` bits; in TypeScript they are plain properties of `Page`, and `pageCaptureFlags()` makes them from a number). C++ and Rust: code that builds a `Page` field by field has one more field.

### Added — Rust: scale-handle masks, an instance's Hide flag, and definition and classic attribute dictionaries (#285)

- `Definition::no_scale_mask`, SketchUp's scale-grip suppression mask (bits 0-6: X, Y, Z, XZ, YZ, XY, XYZ; unknown bits kept), on definitions and on the root (the model's own), read from classic and 2021+ files, written through `DefinitionOptions::no_scale_mask` and `DocumentOptions::no_scale_mask`, and kept by `open_existing` and `to_rust_code` (C++ #519). Code that builds `DocumentOptions` or `DefinitionOptions` with every field listed needs `..Default::default()`.
- `InstancedNode::hidden`, the placement's own Hide flag: `Some(false)` on the root, `None` on a scene read back from Fragments (TypeScript #527).
- `InstanceNode::definition_attribute_dictionaries`: the placed definition's dictionaries, stringified once per definition (Python #530).
- Classic (pre-2021) files keep their definitions' attribute dictionaries and the model's own (read from the header region, without `ModelProperties`), so `Definition::parsed_dictionaries`, `SkpModel::attribute_dictionaries` and the scene's definition dictionaries are no longer empty for them (Python #532). On the 125 Rust and Python fixtures the dictionary names and key counts match Python's for the model and every definition.

### Fixed — All 6 languages: time values in 2021+ attribute dictionaries (#652)

- `AC38` values (Unix seconds) are read as unsigned integers, as the time type of classic files; they were null. Rust gives `ParsedAttribute::Time`, .NET a `uint`.

### Fixed — All 6 languages: GLB exports write plain colours in linear light (#650)

- glTF wants `baseColorFactor` in linear light; both GLB exporters wrote the sRGB numbers, so viewers showed plain colours washed out. **Exported GLB files look different (darker, as in SketchUp).** For materials with an embedded texture see #657 above; `gltf_materials` of the scenes stays sRGB. Remove any sRGB-to-linear conversion you did after loading an openskp GLB.

### Added — Python, TypeScript, .NET & Dart: guides inside component definitions, guide tags and hidden guides (#618, #619)

- The writers take construction lines and points inside a component definition, and `open_existing` replays them. A definition whose only guides can't be replayed (half-bounded or zero length) is skipped instead of failing, in all six languages. Guides with NaN or infinite values are rejected.
- `ConstructionLine` and `ConstructionPoint` have `layer` and `hidden`, read and written.

### Added — Python, TypeScript, .NET & Dart: where a linear dimension's line lies (#621)

- `plane_x`, `normal`, `offset` and `offset_vector` on linear dimensions, and `offset_vector` on `add_dimension`.
- Dart: `GeometryHost` has two new methods (`addConstructionLine`, `addConstructionPoint`); classes that **implement** it must add them, classes that extend it don't.

### Fixed — Python, TypeScript, .NET, Dart & Rust: component GUIDs read as SketchUp shows them (#622)

- `Definition.guid` and `Instance.guid` use the canonical byte order, as SketchUp and C++ do. **GUID strings change** for anyone who stored them, also in JSON and Fragments output.
- The writers give each definition its own random GUID and accept an explicit `guid`; Rust also writes a random file GUID.
- 2021+ component definitions have their attribute dictionaries.
- Python, TypeScript, .NET and Dart decode 2021+ boolean attribute values (they were null), in the dictionaries of definitions, instances and the model. As text they are `1` and `0`, as in classic files, C++ and Rust.

### Fixed — Python, TypeScript, .NET, Dart & Rust: tags, visibility and owner of dimensions and texts (#623)

- Dimensions and texts keep `layer` and `hidden`. Those of 2021+ files that lie inside a component belong to its definition, in its own coordinates, instead of to the model.
- Texts have their leader and screen placement (`screen_position`, `leader_type`, `arrow_type`, `display_leader`), read and written. Screen texts of classic files give `label_point=(0, 0, 0)`, as in C++.
- Text and dimension calls are checked completely before anything is written, so a rejected call leaves the builder usable.

### Added — TypeScript, .NET, Dart, C++ & Rust: a warning for textures a scene can't carry, and an option to keep them (#635)

- A texture that is neither PNG nor JPEG is reported once through the log callback instead of vanishing. `originalTextures` / `OriginalTextures` / `original_textures` keeps it in `scene.textures` in its own format; the GLB exporters leave such an image out.

### Fixed — All 6 languages: two different textures of equal size were mixed up in scenes (#645)

- Images were told apart by their length and first 16 bytes, which are the same in every PNG. Now the whole content counts.

### Fixed — TypeScript, .NET & Dart: scene `properties` of 2021+ files (#642)

- They hold the instance's dynamic attributes, numbers included, instead of the text entries of every dictionary.

### Fixed — Python, TypeScript, .NET, Dart & C++: damaged files raise the parse error (#588)

- Damaged containers and records no longer escape as `BadZipFile`, `KeyError`, `InvalidDataException`, `RangeError`, `std::out_of_range` and the like; missing or unreadable files keep their own errors. The original error is the cause.
- Python: a classic file cut inside its layer list no longer hangs. A classic file cut inside its entities is read in part, with `unread_root_entities`.

### Added — Python, TypeScript, .NET, Dart & Rust: entities hidden by scenes and persistent entity ids (#472, #501, #521)

- `Page.hidden_entity_ids` (`hiddenEntityIds`, `HiddenEntityIds`) lists what each scene hides, as persistent ids; match them with `Instance.id` and the new `Edge`/`Face` `persistent_id` (`persistentId`, `PersistentId`). Both work for 2021+ files and for SketchUp 2017-2020; older files have no such ids (`0`, or no `Instance.id`). C++ had them already.

### Fixed — Python, TypeScript, .NET, Dart & Rust: classic files lost all scenes when one hides objects without saving the axes (#632)

- The byte that ends the axes section was read as the start of the hidden-objects section.

### Fixed — C++ & Rust: unpainted faces inside a textured component or group inherit its texture (#634)

- `build_scene` and `build_instanced_scene` passed only the instance's colour down, which lost the texture image, the tile size and the `MASK` alpha mode. They now pass the whole material, as the other ports do. `InstancedMeshResource::variant_key` ends with the inherited material's name.

### Fixed — Python, TypeScript, .NET & Dart: classic instances keep their attribute dictionaries and display names in scenes (#633)

- `build_scene` and `build_instanced_scene` now fill `attribute_dictionaries` for pre-2021 instances (and files the writers produce) and apply the `name` / `label` / `code` display-name override, as C++ and Rust do. `mesh_index` names match the hierarchy in TypeScript, .NET and Dart.
- Python: the override now uses the stored value's text in both scene builders, so `0` and `False` count as names (as in the other ports) and an empty string still doesn't.

### Added — Python, TypeScript, .NET & Dart: writer `set_document_options`, 8-byte persistent-id counter, and collinear `auto_triangulate` fan handling (#477, #285)

- Ports C++ and Rust's `DocumentOptions` / `set_document_options` (`setDocumentOptions`, `SetDocumentOptions`, `#477`) across Python, TypeScript, .NET and Dart: sets decimal length/area/volume display units (`0..5`), display precision (`0..6`), current rendering options, and working/saved style item tables in the v17 scaffold without scaling model geometry.
- Widens the header persistent-id counter at offset `1987` to the full 8-byte `uint64` field across Python, TypeScript, .NET and Dart, and skips degenerate collinear fan wedges (after validating finite coordinates upfront) in `auto_triangulate` face triangulation so partial writes cannot desynchronize entity counts.

### Fixed — Python, TypeScript, .NET, Dart & Rust: `model.dat` of 4 GiB or more recovers wrapped 32-bit container lengths (#285)

- Ports C++'s 4 GiB VFF `model.dat` container-length wrap recovery (#520, #535) to Python (`tlv_headers` / `wrapped_model_records` in `openskp._core`), TypeScript (`tlvHeaders` / `wrappedModelRecords` in `parser.ts`), .NET (`Tlv.TlvHeaders` / `Tlv.WrappedModelRecords`), Dart (`Tlv.tlvHeaders` / `Tlv.wrappedModelRecords`), and Rust (`tlv_headers` / `wrapped_model_records` / `model_records` in `openskp::internal`).
- Ranges shorter than $2^{32}$ bytes continue to use the zero-allocation linear scan unchanged. Ranges of 4 GiB or more resolve 32-bit container length wrap-arounds (`size + k * 2^32`) with run-compressed record-chain views (`attempts = 256`, `MAX_TLV_DEPTH = 64`), and disambiguate wrapped `F401` top-level models via `F901 -> 7017 -> 7117 -> 7C15` catalog wrapper agreement when child records cross the stored 32-bit parent end.

### Fixed — Python, TypeScript, .NET & Dart: align classic writer persistent ID start (`18`) and opaque textured-material alpha (`255`) with SketchUp SDK, C++ & Rust (#285)

- Verified against SketchUp's C library (`SketchUpAPI`): `CDocument`'s 64-bit persistent-ID field at offset `1987` holds the *next* free persistent ID (`18` in `blank_v17.skp`, so the first created entity receives `SUEntityGetPersistentID == 18`), and opaque textured `CMaterial` records store `255` (`0xFF`) in both RGBA alpha slots.
- Python, TypeScript, .NET, and Dart now start entity persistent IDs at `18`, write the 64-bit `next_pid` counter at offset `1987`, and emit `255` alpha on opaque textured materials — eliminating all entity-PID and material-alpha byte differences against C++ and Rust.

### Fixed — Python, TypeScript, .NET, Dart & Rust: classic writer preserves long Unicode strings and classic reader replaces malformed UTF-16 surrogates (#500, #285)

- Ports C++ PR #500 (`write_str` 16-bit and 32-bit `AfxWriteStringLength` headers for strings of 255 UTF-16 units or more, plus bounded `U+FFFD` replacement for lone UTF-16 surrogates in classic archive strings) across Python, TypeScript, .NET, Dart and Rust. Previously all five writers rejected strings of 255 UTF-16 units or more, and Dart's classic reader preserved raw unpaired UTF-16 surrogates instead of replacing them with `U+FFFD`.

### Added — TypeScript, .NET, Dart, C++ & Rust: multiple attribute dictionaries per entity in `create` (#285)

- Ports Python's `attribute_dicts` writer parameter (#256) to TypeScript (`attributeDicts` on
  `AddFaceOptions`, `AddCircleOptions`, `AddInstanceOptions`, `AddGroupInstanceOptions`,
  `AddComponentDefinitionOptions` and `AddGroupOptions`), .NET (`attributeDicts` on `AddFace`,
  `AddCircle`, `AddInstance`, `AddGroupInstance`, `AddComponentDefinition` and `AddGroup`), Dart
  (`attributeDicts` on `addFace`, `addCircle`, `addInstance`, `addGroupInstance`,
  `addComponentDefinition` and `addGroup`), C++ (`attribute_dicts` on `FaceOptions`,
  `CircleOptions`, `PolylineOptions`, `DefinitionOptions`, `InstanceOptions`, `GroupOptions` and
  `GroupInstanceOptions`) and Rust (`attribute_dicts` on `FaceOptions`, `CircleOptions`,
  `DefinitionOptions`, `InstanceOptions`, `GroupOptions` and `GroupInstanceOptions`), preserving
  exact caller-supplied dictionary order and rejecting calls that pass both `attributes` and
  `attribute_dicts`.

### Changed — Rust: scenes show unpainted faces in SketchUp's face colours (#533)

- `build_scene()`, `build_instanced_scene()`, `to_glb()` and `to_instanced_glb()` now give a face side with no paint the colour SketchUp shows: the model's front face colour on the front and its back face colour on the back (`SkpModel::face_front_color` / `face_back_color`). Set `ParseOptions::unpainted_faces` (`ParseOptions::with_unpainted_faces("tag")`) for the previous tag-colour fallback; SketchUp 3 files without face colours still use the tag colour.
- Where the two colours differ, a face with no paint on either side becomes two single-sided primitives, with the back copy marked `unpainted_back` on `GlbPrimitive` and `LocalPrimitive`. `Scene::surface_primitives()` leaves those out; the STL, OBJ, PLY, DXF, IFC and Fragments exports emit one copy of each such face in the front colour.
- An unpainted component placed on several tags is now one instanced mesh resource instead of one per tag colour.

### Changed — C++: scenes show unpainted faces in SketchUp's face colours (#533)

- `build_scene()`, `build_instanced_scene()`, `to_glb()` and `to_instanced_glb()` now give a face side with no paint the colour SketchUp shows: the model's front face colour on the front and its back face colour on the back (`SkpModel::face_front_color` / `face_back_color`). Set `ParseOptions::unpainted_faces = "tag"` for the previous tag-colour fallback; SketchUp 3 files without face colours still use the tag colour.
- Where the two colours differ, a face with no paint on either side becomes two single-sided primitives, with the back copy marked `unpainted_back` on `GlbPrimitive` and `LocalPrimitive`. `Scene::surface_primitives()` leaves those out; the STL, OBJ, PLY, DXF, IFC and Fragments exports emit one copy of each such face in the front colour.
- An unpainted component placed on several tags is now one instanced mesh resource instead of one per tag colour.

### Changed — Dart: scenes show unpainted faces in SketchUp's face colours (#533)

- `SkpFile.buildScene()`, `SkpFile.buildInstancedScene()`, `toGlb()` and `toInstancedGlb()` now give a face side with no paint the colour SketchUp shows: the model's front face colour on the front and its back face colour on the back (`SkpModel.faceFrontColor` / `faceBackColor`). Pass `const ParseOptions(unpaintedFaces: 'tag')` for the previous tag-colour fallback; SketchUp 3 files without face colours still use the tag colour.
- Where the two colours differ, a face with no paint on either side becomes two single-sided primitives, with the back copy marked `unpaintedBack` on `GlbPrimitive` and `LocalPrimitive`. `Scene.surfacePrimitives` leaves those out; the STL, OBJ, PLY, DXF, IFC and Fragments exports emit one copy of each such face in the front colour.
- An unpainted component placed on several tags is now one instanced mesh resource instead of one per tag colour.

### Changed — .NET: scenes show unpainted faces in SketchUp's face colours (#533)

- `SkpFile.BuildScene()`, `SkpFile.BuildInstancedScene()`, `GlbExport.ToGlb()` and `InstancedGlbExport.ToInstancedGlb()` now give a face side with no paint the colour SketchUp shows: the model's front face colour on the front and its back face colour on the back (`SkpModel.FaceFrontColor` / `FaceBackColor`). Pass `new SkpParseOptions { UnpaintedFaces = "tag" }` for the previous tag-colour fallback; SketchUp 3 files without face colours still use the tag colour.
- Where the two colours differ, a face with no paint on either side becomes two single-sided primitives, with the back copy marked `UnpaintedBack` on `GlbPrimitive` and `LocalPrimitive`. `Scene.SurfacePrimitives` leaves those out; the STL, OBJ, PLY, DXF, IFC and Fragments exports emit one copy of each such face in the front colour.
- An unpainted component placed on several tags is now one instanced mesh resource instead of one per tag colour.

### Changed — TypeScript: scenes show unpainted faces in SketchUp's face colours (#533)

- `buildScene()`, `buildInstancedScene()`, `toGLB()` and `toInstancedGLB()` now give a face side with no paint the colour SketchUp shows: the model's front face colour on the front and its back face colour on the back (`SkpModel.faceFrontColor` / `faceBackColor`). Pass `{ unpaintedFaces: 'tag' }` for the previous tag-colour fallback; SketchUp 3 files without face colours still use the tag colour.
- Where the two colours differ, a face with no paint on either side becomes two single-sided primitives, with the back copy marked `unpaintedBack` on `GlbPrimitive` and `LocalPrimitive`. `SkpScene.surfacePrimitives` (and `getSurfacePrimitives(scene)`) leaves those out; the STL, OBJ, PLY, DXF, IFC and Fragments exports emit one copy of each such face in the front colour.
- An unpainted component placed on several tags is now one instanced mesh resource instead of one per tag colour.

### Added — TypeScript, .NET, Dart, C++ & Rust: the model's face colours (`face_front_color` / `face_back_color`) (#533)

- Ports Python's #550 model rendering-options face-colour reader to TypeScript (`SkpModel.faceFrontColor` / `faceBackColor`), .NET (`SkpModel.FaceFrontColor` / `FaceBackColor`), Dart (`SkpModel.faceFrontColor` / `faceBackColor`), C++ (`SkpModel::face_front_color` / `face_back_color`), and Rust (`SkpModel::face_front_color` / `face_back_color`): read from 2021+ `model.dat` items `0x735C` / `0x735D` and from classic SketchUp 4–2020 rendering options after the model camera (`None` / `null` / unset for SketchUp 3).

### Added — All 6 languages: saved scenes (`pages`) on `Scene` and `InstancedScene` (#593)

- `build_scene()` and `build_instanced_scene()` (`buildScene` / `buildInstancedScene` / `BuildScene` / `BuildInstancedScene`) now carry the model's saved scenes (`Scene.pages` / `InstancedScene.pages` in Python, Dart, C++ and Rust; optional `SkpScene.pages` / `InstancedScene.pages` in TypeScript; `Scene.Pages` / `InstancedScene.Pages` in .NET), matching `SkpModel.pages` in SketchUp's native Z-up axes and inches (`[]` when a scene is read back from `.frag`), so consumers that build a scene and import cameras do not need a second `parse()` pass.

### Fixed — All 6 languages: leaderless classic `CText` records and non-vertex `CEdge` references (#592)

- Classic (pre-2021 MFC) `CText` records end their placement block with a boolean `display_leader`
  byte (`0` for screen or leaderless text, `1` when a leader is shown). Previously Python,
  TypeScript, .NET, Dart and Rust required that byte to be `1`, so a leaderless `CText` failed to
  match its own string delimiter — or, when another `CText` sat within the 512-byte scan window,
  swallowed the second `CText` without allocating its MFC store-map slot and shifted every later
  back-reference by one slot.
- Classic `CEdge` reading and geometry building in Python, TypeScript, .NET, Dart, C++ and Rust now
  validate that both endpoint references resolve to `CVertex` objects (and wrap root geometry
  building consistently with definitions), reporting a damaged root edge as a partial read (#552) or
  a damaged definition edge as `SkpParseError` / `SkpParseException` instead of raising a raw
  `KeyError`, `TypeError` or `InvalidCastException`.

### Fixed — Python, .NET & Dart: scenes use a component instance's own paint and tag in classic files (#596)

- `build_scene()` / `BuildScene()` / `buildScene()` and `build_instanced_scene()` / `BuildInstancedScene()` / `buildInstancedScene()` read an instance's paint and tag from its 2021+ `D007` record only. In classic (pre-2021) files a painted component came out in its tag's colour, and every instance sat on its parent's tag. Both now come from the instance itself, and nested components inherit the paint (including translucency). Cross-port regression tests cover all six ports.

### Changed — Python: scenes show unpainted faces in SketchUp's face colours (#533)

- `build_scene()`, `build_instanced_scene()` and the GLB exports now give a face side with no paint the colour SketchUp shows: the model's front face colour on the front and its back face colour on the back (`SkpModel.face_front_color` / `face_back_color`). Before, both sides took the colour of the face's tag. Pass `unpainted_faces="tag"` for the old colours. A SketchUp 3 file, whose face colours aren't read, still uses the tag colour.
- Where the two colours differ, as in SketchUp's default styles, a face with no paint on either side becomes two single-sided sets instead of one double-sided one. The back one is marked `unpainted_back` on `GlbPrimitive` and `LocalPrimitive`. The new `Scene.surface_primitives` leaves those out; the STL, OBJ, PLY, DXF, IFC and Fragments exports use one copy of each such face, as before, in the front colour.
- A component placed on several tags is one instanced mesh now instead of one per tag colour.

### Added — All 6 languages: `unread_root_entities` on `Scene` and `InstancedScene` (#552)

- Exposes the classic partial-read count directly on baked and instanced scenes across every port
  (`Scene.unread_root_entities` / `InstancedScene.unread_root_entities` in Python, C++ and Rust;
  `SkpScene.unreadRootEntities` / `InstancedScene.unreadRootEntities` in TypeScript;
  `Scene.UnreadRootEntities` / `InstancedScene.UnreadRootEntities` in .NET;
  `Scene.unreadRootEntities` / `InstancedScene.unreadRootEntities` in Dart), always `0` for
  complete classic files, VFF files and scenes loaded from `.frag`, so downstream scene consumers
  and add-ons do not need to parse warning log text.

### Added — Python: a `py.typed` marker (#572)

- The wheel now ships `openskp/py.typed` and carries the `Typing :: Typed` classifier, so mypy
  and pyright read openskp's type hints instead of treating the package as untyped.

### Fixed — TypeScript, .NET, Dart, C++ & Rust: SketchUp 2019 and 2020 files whose tags carry a line style (#514, #285)

- Ports Python's `CCustomLineStyle` reader (#515) to TypeScript, .NET, Dart, C++ and Rust. Since
  SketchUp 2019 a tag can carry a line style (`"Dash"`, `"Dot"`, `"Solid Basic"`, …), written inline
  at the first tag that uses it (a new-class record, a class-ref on a second style, and a back-ref
  when a later tag reuses it, with a single entity preamble in SketchUp 2020 and a double preamble
  in SketchUp 2019). Previously all five ports failed with `no reader for class CCustomLineStyle`.
- Each inline `CCustomLineStyle` is read and counted in the archive store map — including during the
  slot-base probe for zero- and single-material files — so every tag and face keeps its right slot.

### Fixed — All 6 languages: 2021+ files no longer list tag colour records (`Layer_<tag>`) as materials (#551)

- SketchUp 2021+ (`.skp` ZIP/VFF) stores each tag's display colour under `materials/Layer_<tag>/`
  without a corresponding `C832` material-manager entry in `model.dat`. Previously every port
  included those records in `SkpModel.materials` (`Materials`), inflating material counts by the
  number of tags and overwriting any real user material named `Layer_<name>`.
- Python, TypeScript, .NET, Dart, C++ and Rust now exclude tag colour records from `materials`
  while keeping tag colours on `layers` and preserving any genuine user material whose name starts
  with `Layer_`.

### Fixed — All 6 languages: library no longer writes warnings to stderr or console (#556)

- Python now attaches `logging.NullHandler()` to the `openskp` logger in `openskp/__init__.py` so unconfigured `logger.warning(...)` calls no longer fall through to Python's last-resort stderr handler, and `openskp.export.fragments.from_fragments` logs unsupported-representation warnings via `logging` instead of `warnings.warn`.
- TypeScript (`fromFragments`), .NET (`FragmentsExport.FromFragments` / `ReadFragments`), Dart (`fromFragments` / `readFragments` in `openskp_fragments`), C++ (`from_fragments` / `read_fragments`) and Rust (`from_fragments` / `from_fragments_with_options` / `read_fragments_with_options`) now route unsupported-representation warnings through each port's `ParseOptions` / `SkpParseOptions` log callback instead of `console.warn`, `Console.Error`, `stderr`, `std::cerr` or `eprintln!`.

### Fixed — All 6 languages: classic (pre-2021) `.skp` readers cap recursion at 64 levels (#557)

- All six classic MFC archive readers now reject nested archive object chains and nested `CAttributeNamed` array values deeper than 64 levels (matching the 2021+ TLV depth limit from #512; real classic files reach at most 6) with `SkpParseError` / `SkpParseException` (`stage="legacy_walk"`), including inside the root entity list so deep hostile nesting is never masked as a partial root read.

### Fixed — All 6 languages: partial reads of classic `.skp` files are reported (#552)

- The classic (pre-2021 MFC) root entity reader stops at the first top-level record it cannot
  parse and keeps what came before it. Previously only C++ exposed `unread_root_entities` (#522),
  and no language logged a warning, so missing geometry, components or annotations went unnoticed.
- Python (`SkpModel.unread_root_entities`), TypeScript (`SkpModel.unreadRootEntities`), .NET
  (`SkpModel.UnreadRootEntities`), Dart (`SkpModel.unreadRootEntities`) and Rust
  (`SkpModel::unread_root_entities`) now expose the same count as C++ (always `0` for VFF files,
  with burned phantom connection-point slots subtracted), and all six ports emit a warning through
  their logging hook (`openskp.legacy` in Python, `ParseOptions` / `SkpParseOptions` log callback
  at the new `warn` / `Warning` / `warning` level in the other five) whenever
  `unread_root_entities` is nonzero.

### Fixed — TypeScript, .NET, Dart, C++, Rust: classic files whose definition count matches a tag's slot read again (#285)

- Ports Python's #534 fix to the other five classic (pre-2021 MFC) readers: `skip_clayer_parent_ref`
  (`skipClayerParentRef` / `SkipClayerParentRef`) no longer consumes the definition-list anchor as a
  SketchUp 2018 parent back-ref when a `CComponentDefinition` already starts right after
  `<anchor u16><def_count u32>`, fixing `class-ref to non-class slot N (CLayer)` on files written
  with one or two tags and 11–13 component definitions.

### Added — Python: the model's face colours (`SkpModel.face_front_color` / `face_back_color`)

- The colours SketchUp shows on the front and the back side of a face with no paint on that side,
  `(r, g, b)`: the first step of #533, which needs them to colour unpainted faces the way SketchUp
  does (today they take their tag's colour on both sides). They are the model's current rendering
  options, which is what SketchUp displays even when the style was changed and not saved, so they
  can differ from every entry in `styles`.
- Read from 2021+ files (items 0x735C / 0x735D of `model.dat`) and from classic files of SketchUp 4
  to 2020 (two RGBA values at a version-dependent distance after the model's camera); `None` for
  SketchUp 3. Checked against SketchUp's own `FaceFrontColor` / `FaceBackColor` on every file of
  the test corpus (82 files, SketchUp 4 to 2025), and on files written by SketchUp's library with
  changed colours in every version it saves. Fixtures `face_colors_<version>.skp`.
- The scenes use them, and the other languages have them too; see the entries above.

## [1.6.0] — 2026-11-22 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.5.0):
>
> - **Files that failed now read.** Python reads SketchUp 2019 and 2020 models whose tags have a
>   line style (#514, reported by @mschache) and classic files whose definition count happens to
>   match a tag's slot. Damaged or hostile input now fails the same clean way in all five
>   languages: very deep nesting, deeply nested `meta.dat` wrappers and a truncated `model.dat`
>   (#496, #497, #498) no longer crash a process or parse as an empty model.
> - **Python scenes are closer to what SketchUp shows.** A painted group or component passes its
>   whole material (texture, transparency) to the faces inside it, materials keep their SketchUp
>   names, colorized textures are flagged, and a definition's and the model's own attribute
>   dictionaries (the Dynamic Components formulas and options) are read, in classic files too.
>   A texture a scene cannot carry (TIFF, TGA, GIF) is now reported, and kept in its own format
>   with `original_textures=True`.
> - **All five:** a concave four-sided face is no longer triangulated across its outside (#493).
> - **Writers:** files from the TypeScript, .NET and Dart writers can be saved by SketchUp for
>   Web (#492, found by Aleksei Gurianov), and the .NET writer's large-file marker is right.
> - **C++ (contributed by @modraup):** component GUIDs, annotation tags and visibility, DXF layer
>   names and long attribute strings; C++ also reads the entities a scene hides (#472).
> - **TypeScript:** GLB files with non-ASCII names are aligned again (@Goodsmileduck), and the
>   instanced scene keeps an instance's Hide flag.
> - **Rust:** a sixth package, in `packages/rust` (not published yet), contributed by
>   @francisreboucas.
>
> Upgrade notes: in C++, definition and instance GUID strings are now in canonical UUID byte order
> (a behaviour change; anything that stored the old strings has to normalise them). In Python
> scenes, an unpainted face inside a painted group now takes the group's material, and two
> differently named materials of one colour stay two materials, so a scene can have more
> `gltf_materials` than before. A texture kept with `original_textures=True` can be any image
> type, so a consumer that assumes PNG or JPEG should leave the option off (it is off by default).
> The other four languages have not been checked against the Python and C++ changes listed here;
> they are in the porting backlog (#285).

### Added — Rust: the sixth package, `packages/rust` (not published yet)

- A pure Rust port of the C++ package with no external crates (DEFLATE, ZIP and FlatBuffers are
  implemented in the tree), contributed by @francisreboucas in four parts (#506, #507, #508, #509)
  and accepted as a sixth language. It reads both containers (VFF, SketchUp 2021+, and the classic
  2013-2020 one), writes and edits (`create()`, `open_existing()`, `to_rust_code()`), and converts to
  GLB (flat and instanced), OBJ/MTL, STL, PLY, DXF, IFC4, JSON and Fragments. It is not on crates.io
  yet; depend on it by path or by git. Its version follows the other five.

### Added — Python: a texture can stay in its own format (`original_textures=True`)

- `SkpFile.build_scene`, `SkpFile.build_instanced_scene` and the two module-level builders take
  `original_textures=False`. SketchUp keeps a TIFF, TGA or GIF texture as the file it was imported from (it
  converts BMP to PNG), and a scene holds only PNG and JPEG, so such a texture was left out (with the warning of
  #538). With `original_textures=True` it stays in `scene.textures` with its real `mime_type` (`image/tiff`,
  `image/gif`, `image/x-tga`, also BMP, WebP, PSD, DDS and JPEG 2000 when one is stored that way), exactly the bytes
  SketchUp stored, and the material's `baseColorTexture` points at it. Off by default, so a consumer that assumes
  every texture is PNG or JPEG is not affected; a format that is not one of the known ones is still left out with
  the warning, which now names the option when it would help.
- The two GLB exporters pass `textures` on as `original_textures`: embedding textures decodes them with Pillow, which
  reads those formats, so a TIFF, TGA or GIF texture now reaches the GLB (re-encoded as PNG) where it used to be
  dropped. Without `textures=True` nothing changes. Fixtures `texture_tga_2021.skp` and `texture_gif_2021.skp`
  join the two TIFF ones. That is the second item of #511, for Python; the other ports are on #285.

### Added — Python: a texture a scene cannot carry is reported

- `build_scene` and `build_instanced_scene` leave out a texture that is not PNG or JPEG, because a scene is
  glTF-shaped and glTF holds only those two. They did it silently: the material came out untextured with no
  hint why (a TIFF-textured material, blender-openskp#17). They now log a warning on the `openskp.scene` or
  `openskp.instanced_scene` logger, once per material and format, naming the material, the format and the image's
  file name (not its path): `Texture of material 'Tex_TIF' (tex.tif) is TIFF, which a scene cannot carry (only
  PNG and JPEG): the material is built without its texture`. The format is read from the image's own bytes, else
  from the file name's extension. Nothing else changes: the scene is the same as before.
- Checked with SketchUp's own library, one model per format: SketchUp keeps a texture in the format it was
  imported in (TIFF, TGA and GIF stay as they are, and `parse()` still returns them with the material), except
  BMP, which it converts to PNG, so a BMP-textured material needs no warning. Carrying the original bytes through
  the scene is the entry above (`original_textures=True`). Fixtures:
  `texture_tiff_2017.skp`, `texture_tiff_2021.skp`, `texture_bmp_2021.skp`.

### Fixed — TypeScript: GLB files with non-ASCII names are 4-byte aligned again

- `toGLB` and `toInstancedGLB` padded the JSON chunk by the JavaScript string's length instead of
  its UTF-8 byte length. A node, mesh or material name with characters outside ASCII ("Kursi ñ 椅子")
  then left the JSON chunk's length off a multiple of 4 and the BIN chunk misaligned, which glTF
  2.0 does not allow and strict loaders and validators reject. The JSON is now encoded first and
  padded with spaces to a multiple of 4 bytes. The other ports already padded by bytes.

### Fixed — Python

- **A classic file whose definition count matches a tag's slot reads again.** After the last
  tag the reader took the definition-list anchor for a SketchUp 2018 "parent" back-ref whenever
  the low half of the definition count equalled a tag's object slot, landed two bytes early and
  failed with `class-ref to non-class slot N (CLayer)`. Files written by `openskp.create` with one
  or two tags and 11 to 13 component definitions hit it. The bytes are now left in place when a
  definition already starts right after the anchor and the count.
- **A classic (pre-2021) file keeps its definitions' and its model's own attribute
  dictionaries.** `Definition.attribute_dictionaries`, `SkpModel.attribute_dictionaries` and
  `InstanceNode.definition_attribute_dictionaries` (#530) came back empty for every file saved
  before 2021: the definition's attribute container was read and discarded, and the model's sits
  in the header region the object walk never visits. A dynamic component saved as a file keeps
  its top level (`dynamic_attributes` with the formulas and options its parts refer to as
  `Name!Attr`) there, so it reached a reader without them. The region is now read for the
  model's dictionaries. Checked against 92 real SketchUp 8 to 2018 component files: none read worse,
  9 gain model dictionaries and 17 gain definition ones.
- **A painted group or component passes its whole material to the faces inside it**, in
  `build_scene` and `build_instanced_scene`: an unpainted face now gets the group's texture and
  transparency, not only its colour, as SketchUp draws it. A group painted with a wood floor
  texture or a translucent glass came out as a flat, opaque average colour before (seen on a
  real 2026 studio model: `[Wood_ Floor]`, `[Suede Green]` and a 59%-opaque glass).
- **Scene materials keep their SketchUp names.** Each glTF material in `gltf_materials` carries
  the SketchUp material's `name`, and two differently named materials that share a colour stay
  two materials instead of being merged into one. On that model, 82 of 87 scene materials now
  have a name (the other 5 are unpainted faces drawn in their layer's colour); before, none
  had one.
- **A colorized texture is flagged** in its glTF material, as
  `extras: {"sketchup": {"colorized": true, "colorize_type": 0 | 1}}`, so a viewer can re-tint
  the shared image toward `baseColorFactor` (`0` shifts hue, `1` greyscales then tints). The
  Blender add-on drew SketchUp's darkened "[Wood Veneer 01]1" with the untinted, much lighter
  image.

Porting note: same behaviour expected in the other four languages (inherit the painted
instance's material, not its colour; material name in the scene-material identity; colorize
flag on the scene material).

### Added — Python: a definition's and the model's own attribute dictionaries (2021+ files)

- SketchUp's Dynamic Components keep a component's attributes, formulas and option definitions
  (labels, `_access`, `_options`, units) on its **definition**, and only the current values on each
  instance. Python read the instance's dictionaries alone, so a placed dynamic component came without
  its options: on a real model with four dynamic components, about a third of the formulas and every
  top-level option were missing. The C++ port already reads them (`Definition::parsed_dictionaries`,
  #478).
- `Definition.attribute_dictionaries` holds a definition's own dictionaries by name, values in their
  real types; only the definition's direct entity base (`8813` → `D007`) is read, never the
  dictionaries of the instances, faces or edges inside it. `SkpModel.attribute_dictionaries` (and
  `SkpModel.root.attribute_dictionaries`) hold the model entity's own, where a component saved as its
  own file keeps its Dynamic Components attributes.
- `InstanceNode.definition_attribute_dictionaries` gives every node of `build_scene()` the
  dictionaries of the definition it places, stringified like `properties`; `properties` itself is
  unchanged. Checked against SketchUp's Ruby API on that model: all 11,400 attribute values of its
  209 placements match.
- Classic (pre-2021) files are read too, see the entry "A classic (pre-2021) file keeps its definitions' and its
  model's own attribute dictionaries" above (#532). Fixture: `definition_attribute_dictionaries_2026.skp`
  (synthetic, saved by SketchUp 2026).

### Added — C++: the entities a scene hides (#472)

- `Page::hidden_entity_ids` lists the persistent ids of the entities a scene hides (SketchUp's
  "Hidden Objects" and "Hidden Geometry" scene properties): groups and component instances, and the
  edges or faces a scene hides as geometry, nested placements included. The ids resolve through
  `Instance::id` and the entities' `persistent_id`, the same name in both containers. 2021+ files
  store them as tag `714B` of the scene's `7148` record, in the runs `7150` uses; classic files as
  the capture-flag `0x10` section, whose archive references are resolved to the persistent ids
  their entities carry (2017+ files; a 2016 or older file lists none). The list is empty when the
  scene saves no hidden objects. SketchUp 2017 to 2019 files keep only the model-level entities a
  scene hides; SketchUp's own library reads no more from them.
- Fixed with it: a classic scene that saves hidden objects but not the axes made the scene reader
  give up on the file's whole scene list, so such a file came with no scenes at all (one written
  through SketchUp's C API, as every one of the new fixtures is). The byte the reader took as the
  start of the `0x10` section closes the axes section instead; files that save both, or neither,
  read as before.
- Fixtures `scene_hidden_entities_2017/2019/2020/2024.skp`, built and saved through SketchUp
  2024's library with `SUSceneSetDrawingElementHidden`; `SUSceneGetHiddenEntities` reads the same
  sets back from each.

### Fixed — Python: SketchUp 2019 and 2020 models whose tags have a line style (#514)

- A SketchUp 2019 or 2020 file in which a tag carries a line style ("Dash", "Dot", ...) failed to
  open with `no reader for class CCustomLineStyle`. The style is stored inline where a tag first
  uses it, takes an object slot between the tags, and is pointed at again by later tags that share
  it; the reader now reads it and counts the slot, so every face stays on its own tag. Models
  without tag line styles are unchanged (all 200+ sample files parse to identical results).
  Reported by @mschache. The other readers do not handle the class either (TypeScript fails on the same models) and are tracked in #285.

### Fixed and added — C++ (contributed by @modraup, #478, #488, #499, #500)

- **Component identity and definition attributes (#478).** Every exported definition used to get a
  new GUID, and independent files shared the blank scaffold's model GUID. `DefinitionOptions::guid`
  now keeps a component's UUID (an empty value generates one), `SkpBuilder::set_guid()` sets the
  file's, and each builder gets its own default that stays the same across repeated writes. Compact
  and hyphenated UUID strings are accepted and checked before anything is written.
  `Definition::parsed_dictionaries` exposes a VFF definition's own attribute dictionaries (empty for
  classic files).
  **Behaviour change:** definition and instance GUID strings are now in canonical UUID byte order
  (uppercase, no hyphens) in classic and VFF files alike; before, they were in Windows storage byte
  order. The same `Shelf` component in the 2017, 2020 and 2021 fixtures now has one GUID in all
  three formats. Anything that stored the old strings has to normalise them before comparing.
- **Annotation tags and visibility (#488).** Dimensions and text keep their own tag and hidden state
  in classic and VFF files (the reader used to show them all on the default layer), along with their
  anchors, label positions, screen fractions and leader types. Annotations belong to the definition
  that owns them and are read in its coordinates; the model-level list of VFF dimensions stays for
  compatibility. `DimensionOptions` and `TextOptions` write tags, hidden state, component text and
  screen placement, and the existing overloads are unchanged. Leaderless model text is written as
  model text with a hidden leader. The default tag is reported as `""`, as for faces and guides.
- **DXF export (#499).** Layer names with characters outside ASCII were written as UTF-8 into an
  ANSI file and came out wrong. They are now written as `\U+XXXX` escapes, cut at 255 UTF-16 units
  without splitting a character, and kept unique after sanitising. A polyface whose counts exceed
  the signed 16-bit limit is written as `3DFACE`s, and malformed mesh input is rejected. Numbers are
  formatted the same way in every locale.
- **Long attribute strings (#500).** An attribute value of 255 UTF-16 units or more was rejected, so
  plugin JSON and other long metadata could not be saved. The writer now emits the 16-bit and 32-bit
  MFC length forms. The classic reader joins UTF-16 surrogate pairs into valid UTF-8, and a
  malformed surrogate reads as U+FFFD instead of ending the string.

The other four languages have not been checked against these four changes; they are listed in #285.

### Fixed — hostile files: deep nesting, deep `meta.dat` wrappers and truncated `model.dat` (#496, #497, #498)

All five readers handled three kinds of damaged or hostile input badly. They now behave the same way.

- **Deeply nested `model.dat` (#496).** The TLV parser descended into every container with no depth
  limit. A 157 KB file nesting containers 100,000 deep killed the C++ process (SIGSEGV) and aborted
  the .NET process ("Stack overflow", which no `catch` can intercept), and gave `RangeError`,
  `RecursionError` or `StackOverflowError` in TypeScript, Python and Dart. Containers now nest at
  most 64 levels, and deeper input raises the library's own parse error (stage `tlv_walk`, with the
  tag and offset). Real files nest about a dozen levels at most: the deepest of the 53 modern-format
  files checked (the repository's fixtures and other real files) reaches 11. The same limit applies to nested attribute dictionaries (C++ walked those with its own
  recursion) and to nested definition-list wrappers (`F901`, TypeScript).
- **Nested `6400` records in `meta/meta.dat` (#497).** `read_meta_units` called itself on every
  `6400` wrapper, so the stack grew with the depth (and C++, .NET and Python copied nearly the whole
  payload at every level: 3.4 s and 5.9 GB in .NET for 100,000 levels). The wrappers are now
  followed in a loop over offsets, with no copies, and more than 64 of them gives unknown units
  (`units` is `None`/`null`) instead of an error: the units are optional information, so a bad
  `meta.dat` does not reject an otherwise valid model. TypeScript used to fail the whole parse here.
- **Truncated `model.dat` (#498).** A `model.dat` cut short anywhere inside its single top-level
  `F401` record used to parse as a model with no geometry and no error. It now raises a parse error
  saying the record declares more bytes than the data holds. Only the top-level record is checked:
  in real files some container payloads end with bytes that are not records (text that parses as
  headers whose lengths overrun the container, found at the same depth in all 53 files checked), so the nested records stay lenient. Every real file ends exactly on its top-level record.

### Fixed — files the TypeScript, .NET and Dart writers produced could not be saved by SketchUp for Web (#492)

The Python and C++ writers already gave every entity in a file its own persistent id. The other
three did not: each section (materials, layers, definitions, root geometry) numbered its ids from 1
again, and the header's id counter stayed at the blank scaffold's 18 unless the file had materials
or layers. A model with two groups therefore had a definition and a root instance with the same id,
and ids up to 20 against a counter of 18. SketchUp for Web opens such a file but cannot save it
("Save Failed"): it renumbers the repeated ids starting at the counter, and the new numbers clash
with ids already in use. Ids now run in one sequence across the sections, continuing from the
scaffold's counter, and the counter holds the last id handed out, as Python's does (it is a 32-bit
field; these three treated it as 16-bit). The three writers now produce the same ids as Python: the
Dart reference files under `test/fixtures/create_reference` were regenerated with the current
Python writer (they carried the old numbering), and the Dart, TypeScript and .NET writers produce
those eight files byte for byte. Found by Aleksei Gurianov, who traced the repeated ids and tested
a corrected counter in SketchUp for Web.

### Fixed — .NET writer: a large file used the wrong escape marker for a renumbered reference

When a model is big enough that a reference in the blank scaffold lands at or past slot 32,767,
the .NET writer widened it to the long form with the marker `0xFFFF`, which is the "new class
declaration" tag. Our readers load such a file, but SketchUp's own library refuses it
(`SU_ERROR_SERIALIZATION` on load; a 3,200-face model is enough). The marker is `0x7FFF`, as in the
other four writers; the 3,200-face file the Dart suite compares is now byte-identical from .NET and
loads in SketchUp's library.

### Fixed — all five ports: a concave four-sided face is no longer triangulated across its outside (#493)

- `triangulate_face_3d` split every single-loop quad along its 0-2 diagonal without checking
  that the quad is convex. When the reflex corner is 1 or 3, that diagonal runs outside the
  face and the mesh covered area the face does not have (a dart of area 4 came out as 12).
  Such a quad is now split along its 1-3 diagonal. A convex quad is split exactly as before,
  and so is a self-intersecting or warped quad unless the 1-3 split covers less area. On
  `coedge_orientation_regression.skp` this corrects 45 quads; the sum over all faces of the
  difference between triangle area and loop area drops from 1.58 in² to 0.23 in².

### Fixed — TypeScript: the instanced scene keeps an instance's Hide flag

- `buildInstancedScene` / `buildInstancedSceneFromParsed` now set `InstancedNode.hidden` from the
  instance's own SketchUp "Hide" flag, as `Instance.hidden` already reports it for `parseSkp`.
  Before, the flag was dropped, so a consumer of the instanced scene could not tell a hidden
  placement from a visible one. The field is optional: a scene read back with `fromFragments` has
  none, because the format carries no per-instance visibility.

## [1.5.0] — 2026-11-03 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.4.0):
>
> - **Files that failed, or read wrong, now read, in all five languages:** a SketchUp 2016
>   model with a dimension attached to a vertex written in full lost all 148 of its root
>   entities (#474); a legacy text label anchored to an entity no longer throws off the rest of
>   the file, so four more room-acoustics benchmark models open (#473); a saved blank SketchUp
>   2020 template opens as an empty model (#486).
> - **Textured materials in classic (pre-2021) files:** Python, TypeScript, .NET and Dart read
>   every plain textured material as colorized, and took the colour's alpha from the image
>   average, which is `0` in some files. That is why the Blender add-on drew such faces as if
>   they had no material (blender-openskp#9). They now read the material type, the colorize
>   mode (new field `colorize_type`) and the paint colour the way C++ does, checked against
>   SketchUp's own library on all 117 textured materials of the test files.
> - **Writing:** all five writers store a face's plane with the sign SketchUp uses. C++ (from
>   @modraup) also keeps a guide's layer and hidden flag, sets document options, adds
>   dimensions with an offset vector, and writes files closer to what SketchUp itself writes.
> - **Dart:** `fromFragments` reads uncompressed `.frag` files again with `archive` 4.6, which
>   had also broken every Dart CI run.
>
> Upgrade notes: in a classic file `colorized` is now `false` for a plain textured material
> and a material's colour has alpha 255 (it was `0`, or `254`, in some files), so code that
> used `colorized` to tell whether a material has a texture should look at the texture
> itself. Files the Python, TypeScript, .NET and Dart writers made before this release store
> the face plane constant with the opposite sign; every reader ignores it, so they still open
> everywhere. C++ has writer options the other four do not (guide options, document options),
> tracked in the porting backlog (#285).

### Fixed and added — C++ (contributed by @modraup, #475, #477, #481)

- **Guides.** A construction line or point keeps its layer and its hidden flag when read, written
  (`GuideOptions{layer, hidden}` on `add_construction_line` / `add_construction_point`) and replayed
  by `open_existing()` (#475).
- **Files the writer produces are closer to what SketchUp itself writes (#477).** A face's stored
  plane constant had the wrong sign (SketchUp stores `n·p + d = 0`; every face of two real files
  checked agrees); the persistent-id counter is now the 8-byte field it is, instead of wrapping at
  16 bits; the texture average colour block is the one SketchUp writes. A fan triangulation is
  validated before anything is written, so a degenerate polygon throws instead of corrupting the
  entities after it. New `set_document_options(DocumentOptions)` sets the length unit and
  precision and a few style items (e.g. the background colour) without scaling geometry; the
  bundled `tools/check_native_skp.py` re-opens a file with SketchUp's own library to check them.
- **Legacy texture materials.** The paint colour is read from the material colour, not the image
  average, `colorized` is `true` only for a colorized texture (it was also `true` for every plain
  textured material), and `colorize_type` distinguishes tint from shift. Checked against materials
  written by SketchUp's library; the other four ports read it the same way now (next entry).
- **Dimensions (#481).** A legacy dimension whose end vertex is written inline no longer stops the
  rest of the entity list from being read, so annotation-only components are no longer empty. The
  endpoints and plane offset are recovered for legacy dimensions (34 of 34 on the Vigors models,
  equal to SketchUp's own values), `Dimension::offset_vector` gives the side of the dimension line
  independently of the order of the endpoints, and VFF dimensions decode the constrained axis
  (`5BD1`). `5BCF` is the plane **normal** (SketchUp's `SUDimensionLinearGetNormal` equals it) and
  `5BD0` its X axis, the other way round from what the earlier notes said. New
  `add_dimension(p1, p2, offset_vector)` on root and component builders; rewriting the real
  dimensions through it reproduces SketchUp's own world bounding boxes.

### Fixed — all five ports: a SketchUp 2020 model with nothing in it opens (#486)

- A model saved by SketchUp 2020 with no entities and no component definitions (a blank template)
  was rejected with "implausible definition count". SketchUp 2020 writes an empty string record and
  zero padding where the definition count would be, and with nothing in the model the only count
  behind it is the root entity count, which is 0; the search for that count skipped it. It now
  reads as an empty model. Files that already opened read exactly as before: nothing changes
  unless that search found no count at all and the filler is followed only by zeros.

### Fixed — Python, TypeScript, .NET, Dart: classic textured materials are no longer all "colorized"

In a classic (pre-2021) file a textured material's record holds the image's average colour and the
material's paint colour side by side, and two words: the material type (1 textured, 2 colorized) and
the colorize mode (0 shift, 1 tint). The readers took any material whose alpha byte was `0xFF` as
colorized and always reported tint, so every plain textured material read as colorized: 96 of the 117
textured materials in the repository's sample files and the differential-test files disagreed with
SketchUp's own `SUMaterialGetType`. They now read `colorized` from the material type, `colorize_type` from the mode,
and the colour from the paint colour (its alpha is 255, as C++ reads it since #477; a plain texture
used to report 254 in one file). Against SketchUp's library the type, mode and colour of all 117
agree, including the colorized ones; a fixture written by that library (plain, tint, shift and a
half-opaque tint) is read the same by all five ports.

### Fixed — Python, TypeScript, .NET, Dart: a dimension whose connection point is a vertex written in full no longer ends the entity list (#474)

MFC writes an object in full the first time anything references it, and a dimension comes before the
geometry it is attached to in its entity list, so a dimension's connection point can be a whole
`CVertex` (class declaration included). The readers took that for the end of the list: a SketchUp
2016 file kept all 15 of its definitions and none of its 148 root entities, so nothing was placed and
the scene had no bounds. The connection points are read like path entries now, which reads and
registers such an object. C++ was fixed by #481. Each port tests it with a small synthetic file that
fails without the fix; every existing test still passes, and Python reads 63 differential-test files
(every legacy version from 2013 to V8, and 2021+) to the same model as before.

Also corrected, in the documentation of the four ports: `5BCF` is the dimension plane's **normal**
and `5BD0` its X axis (the `planeX` / `normal` fields keep their old names).

### Fixed — Python, TypeScript, .NET, Dart writers: a face's stored plane has the sign SketchUp uses

SketchUp stores a face's plane as `n·p + d = 0` (every face of two real files agrees); the writers
stored `d` with the opposite sign (`+n·centroid`), the defect @modraup found in the C++ writer in #477.
openskp's readers only use the plane's normal and SketchUp's own API recomputes the plane, so nothing
noticed. Each writer now stores `-d`, with a test on the raw record that fails without the change. The
Dart `create_reference` files (written by an older Python writer) get the same change to each face's
plane constant (3,210 faces), and nothing else in them changes.

### Fixed — Dart: `fromFragments` reads uncompressed `.frag` files again with `archive` 4.6

`fromFragments` told a zlib stream from raw FlatBuffers by letting `ZLibDecoder.decodeBytes` throw
on bytes that are not zlib. `archive` 4.6.0 returns an empty list instead, so every uncompressed
file reached the FlatBuffers reader empty (five tests failed, and so did every pull request that
touched Dart). Both outcomes now mean "not zlib" (#482).

### Fixed — all five ports: a legacy text label anchored to an entity no longer throws off the rest of the file

A text label anchored to an entity (connection types 2, 4, 5 and 7 seen; types 0 and 1 anchor to
nothing) carries, after its connection block, the anchored entity's reference and its instance
paths, as a dimension does (openskp#412). MFC writes a path instance in full the first time anything
references it, with its class declaration when it is the file's first instance. Every reader skipped
those bytes, so the instance got no store-map slots and every later reference was off by them: a
file whose labels come before the components they are anchored to stopped with "class-ref to
non-class slot … (CText)", or silently lost the rest of its root entity list. The block is read now.
An instance written in a label that its entity list never lists again is kept as one of that list's
entities: the list's declared count holds it, but SketchUp does not always list it again.

Measured on the 25 SketchUp 2015 models of the BRAS room-acoustics benchmark:

- the four auditorium (CR4) models open; they failed before;
- two coupled-room (CR1) models read their whole root entity list: 5 of 318 and 361 of 370
  entities before; Python's scene has 11,626 and 18,928 triangles now (460 and 1,216 before);
- a loudspeaker-setup model reads all 12 of its root instances: Python, TypeScript and C++ read
  11, and .NET and Dart stopped on it;
- every entity list in these models and in the sample files reads exactly its declared count
  (counted in Python).

The other 18 models, and the 48 sample files in this repository, parse to the same faces, edges,
instances, dimensions and texts as before. Each port changes on the same 7 models, in the same way,
and the five ports now read the same faces, edges, instances, dimensions and texts from all 73
files, per definition and in the root.

## [1.4.0] — 2026-10-27 — all 5 languages

> What most readers will notice, from the entries below (everything since 1.3.0):
>
> - **Reading, now in all five languages:** a classic (pre-2021) file's scenes with their
>   cameras and hidden layers; `Definition.is_group`, which says whether SketchUp made a
>   definition for a group or a component; `Definition.arcs`, the exact centre, radius and
>   angles of every arc and circle (including ones that bound a face, and from 2021+ files,
>   where they were stored but never read), with `Edge.curveId` to join them to their edges.
> - **Fixes that change what a model looks like:** an instance scaled through the matrix's
>   scale term is placed and sized correctly (it came out 100x too big), and a 2021+ scene
>   that saves no camera is kept. TypeScript, .NET, Dart and C++ now read every legacy save
>   of a real multi-version project (SketchUp 4 through 2020); they stopped on it before.
> - **Writing:** the writers mark a group's definition as a group (SketchUp counted written
>   groups as components); Python writes scenes into legacy files.
> - Much faster 2021+ parsing in Python, and a long list of smaller fixes below.
>
> Not identical capability: Python still has a few things the other four do not (writing
> scenes, the per-edge and per-face layer ids, loose-edge curve scene support), tracked in
> [docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md) and
> [issue #285](https://github.com/iamahsanmehmood/openskp/issues/285).
>
> **Upgrade notes:** in TypeScript, `Edge.curveId` is optional but `Definition.isGroup` and
> `Definition.arcs` are required, so code that builds `Definition` objects by hand needs the
> two new fields (parsed models already carry them). A file written by an earlier version keeps
> the old group flag on its definitions and reads back with `is_group` false for its groups.

### Fixed — all five ports: a group the writer makes is a group to SketchUp (#446)

A file written by `openskp.create` (or the TypeScript, .NET, Dart and C++ writers) placed a group
with a `CGroup` record but wrote its definition as a component's: the flag in the definition record
that SketchUp's own API reports as a group (`SUComponentType_Group`) was 0, so SketchUp counted
every such group as a component and `Definition.is_group` read back false. The writers now set it
for the definition `add_group` makes and for the definition `add_group_instance` places, which is
the way to write a group nested inside a component (the first version of this fix covered only
`add_group`, so a nested group still read back as a component, #467). A definition placed both as a
group and as a component instance reads as a group. Checked with SketchUp 2025's own library: a file
with one group and one component, and one with a group nested in a component, each report one group
definition and one component definition, and OpenSKP reads the same;
an existing test that asked SketchUp to count the definitions of a file with 20 components and 10
groups used to expect 30 components and now expects 20 components and 10 groups. Each port tests it.

### Added — TypeScript, .NET, Dart, C++: scenes in classic files, with their cameras (#445)

The Python reader (#454, #460) ported: `SkpModel.pages` is filled from a classic (pre-2021)
file's scene list in these four ports as well, with each scene's name, camera (eye, target, up,
field of view, projection, parallel height) and the layers it hides. They returned no scenes before
(C++ found names and hidden layers only, with a narrow scan that still runs when the full reader
gives up on a record). SketchUp 2015 to 2020 desktop saves (record schema 12 and 13) and files saved
through SketchUp's C API as 2017 to 2020 (schema 15) are read; a scene that captures everything
(flags `0x1FF`) is read to its last byte.

Checked by comparing all four against the Python reader on 78 files (every fixture of the five
ports, the older models, the SketchUp-library saves and the VFF scene files; 29 scenes in 11 files):
name, eye, target, up, field of view, projection, parallel height and hidden layers are identical
in every scene, and the files that fail to parse fail in all of them. The files saved through the C
API as 2019 and 2020 surfaced a second thing: .NET and Dart crashed opening them at all, on the null
entry such a file has in its layer list that #459 fixed in Python; TypeScript and C++ were not
affected. Both are fixed here. New tests in each port read `gondola_v20.skp`'s scene and the four
`sdk_saved_*` fixtures (three scenes, one without a camera, one hiding a layer, and a scene
capturing every property followed by a plain one).

Not ported: Python's narrow scan fallback (scene names and hidden layers only, for records the full
reader gives up on) in TypeScript, .NET and Dart, which return no scenes there. This is the
reading half of #445; writing scenes into a file (`SkpBuilder.add_scene`) stays Python-only.

### Fixed — TypeScript, .NET, Dart, C++: the real multi-version project reads in every legacy version (#442)

On the real multi-version project from the #284 sweep (a 5 MB, 146-definition, textured model
saved from SketchUp V3 through 2025) these four readers failed every legacy save. Two causes,
both already handled in Python:

- A `CText` is found by an 11-byte block just before its string, `01 00 00 00 ?? 00 <arrow type>
  00 00 00 01`, and the four readers required arrow type 3. The type is 0 to 8 (a dot, a closed
  or open arrow, a slash, none); one text with another stopped the walk (`text delimiter not
  found` on V4 to 2016).
- The text font (`CSkFont`) reads its pid as a mask byte plus the bytes the mask declares; the four
  readers read only the mask byte. A pid above 255 takes two bytes, and the real project's 2017 to
  2020 saves have one on the font, which threw every later field off (`expected a string record`).

All four now parse every save of the project from V4 through 2020, 2021 and 2025, with
identical totals: 32,982 vertices, 40,925 edges, 9,652 faces and 150 instances in each,
the same as the 2021 and 2025 saves. V3 stays a failure in every reader (#284), and V5 is a
corrupted 0-byte save. A new fixture, `legacy_text_arrows_2017.skp`, covers both causes in
every port (three leader texts with arrow types 1, 2 and 4 and a two-byte font pid, from
`openskp.create` plus two documented byte edits; SketchUp 2025 opens it and reports the same
texts and arrow types), and its test fails on the old code (in TypeScript the old code did not
even raise: the file parsed with no texts at all).

### Added — TypeScript, .NET, Dart, C++: `Definition.arcs` and `Edge.curveId` (#462)

The Python entry below, ported: `Definition.arcs` (`arcs`, `Arcs`) maps a curve id
to an `ArcCurve` - centre, normal, x and y axis, start and end angle, plus
`radius` and `isFullCircle` - for every arc and circle, including ones that bound
a face, from classic and 2021+ files. These four ports did not expose which
curve an edge belongs to at all, so `Edge.curveId` (`CurveId`, `curve_id`) comes
with it: the id of the curve, or null/none, the same grouping Python's
`Edge.curve_id` carries, and the key into `arcs`.

2021+ files store the arc in a 128-byte `2D4C` record beside each curve's record;
classic files in the `CArcCurve` the readers already stepped over. Checked in each
port against the fixtures the Python entry used (a loose arc, a disc and a half disc
saved as SketchUp 2017, 2020 and 2021, read back identically) and on the 368
circles of `Untitled.skp`, each joined to the 24 edges SketchUp reports.

### Added — Python: `Definition.arcs`, the analytic arc of every arc and circle (#462)

A curve SketchUp drew as an arc or a circle is a run of straight edges and
also an exact description: centre, plane, axes, radius and start and end
angle. `Definition.arcs` maps a curve id (the `Edge.curve_id` of the edges
that form it) to an `ArcCurve` with those, from classic and 2021+ files alike.
It covers every arc, including a circle or an arc that bounds a face, which the
scene's `curve_sets[].arc` (loose curves only) never reached.

Classic files already carried the arc inside the reader; 2021+ files store it
as a 128-byte record (`2D4C`: 16 doubles - centre, normal, a plane constant,
x axis, y axis, radius, start and end angle) beside each curve's record
(`384A`), and the reader skipped it. It is read now. Checked against SketchUp
2025's own `SUArcCurve` getters: a loose arc, a circle and an arc closed by its
chord (the last two bounding faces), saved as SketchUp 2017, 2020 and 2021,
read back identically in all three; and the 368 arcs of `Untitled.skp`
(24-edge circles) agree to 5e-6 inches, each joined to the 24 edges SketchUp
reports.

One visible change: `curve_sets[].arc` is now filled for loose arcs in 2021+
files too, as it already was in classic ones, so a loose arc in a 2021+ file
reaches a scene consumer as an arc and not only as segments. The scene output of every other
fixture and of 26 older models is unchanged.

### Added — all five ports: `Definition.is_group` tells a group from a component (#446)

Groups and component instances are both an `Instance` of a `Definition`, and
nothing in the model said which SketchUp made, so a reader that wanted
SketchUp's own tree had to guess ("a definition placed once is a group" files a
component placed once as a group). `Definition.is_group` (`isGroup`, `IsGroup`)
is `True` for the definition SketchUp made for a group, which is what its API
reports as `SUComponentType_Group`. It is read from the file, not inferred from
how often a definition is placed: the definition kind (`8315`: 0 component, 1
group, 2 image) in a 2021+ file, and in a classic file the last `u32` of the
definition record before its thumbnail (1 for a group, 0 for a component). The
placing record is not the signal there: `CGroup` over a definition SketchUp
calls a component is what `openskp.create` writes, and what SketchUp reports
for those files is "component".

Checked against SketchUp 2025's own `SUModelGetNumGroupDefinitions` on 50
files: the 36 repository fixtures and older models that SketchUp opens (14
groups and 6 components on `gondola_v20.skp`, 46 groups on `Untitled.skp`), and
14 saves of one model with 144 groups and 1 component, SketchUp 4 to 2025. The
counts agree on every one. New fixtures `nesting_v6/2013/2017/2020/2021.skp` (a group holding a
component holding a group, built through the library) test each port.

Files written by `openskp.create` read back with `is_group` false for their
groups in this entry's release, because the writer put the group flag in no
definition (SketchUp reported those as components too); the next entry fixes it.

### Fixed — Python: scenes in a legacy file saved through SketchUp's C API are read (#445)

A model saved through the SketchUp library (`SUModelSaveToFileWithVersion`) as
2017 to 2020 declares its `CViewPage` class at schema 15, and the scene
reader only knew 12 and 13, so such a file came back with no scenes. Schema 15
is read now: name, camera, hidden layers. Measured on files built and saved
through SketchUp 2025's library, which reads the same names, cameras and
hidden layers back: the camera is only there when its capture flag is, there
is no thumbnail, the trailer is a byte shorter, the rendering options are 3
bytes longer, and the style options use two more value types. A scene that
captures everything (flags `0x1FF`) is read to its last byte, so the layout of
every section is measured rather than assumed. Scenes of other schemas read as
before: the scene output of every fixture and of 26 older models is
unchanged. Files saved through the C API as SketchUp 2016 or older still fall
back to the narrow scan, as before.

### Added — Python: write scenes into legacy files, and read legacy scenes with their cameras

`SkpBuilder.add_scene(name, eye, target, up=None, *, perspective, fov,
ortho_height, hidden_layers)` adds a scene: a named camera plus the layers it
hides, one click apart in SketchUp's Scenes tabs. Each scene is written the
way SketchUp writes a new scene: `CViewPage` schema 13 (SketchUp 2016+; the
version map still says 12), capturing everything (flags `0x7F`). The model's
style moves into the first scene and the style manager refers back to it, as
in SketchUp's own files. Scenes take pids from the shared sequence and slots
from where the scaffold's font manager started; references past `0x7FFF` use
the escape form. The ground truth is SketchUp's own 3D Warehouse model with
eight scenes in its SketchUp 2017 format, plus SketchUp 2015 saves (neither
redistributable, so not committed). Files written this way open in SketchUp
Free (web) with working scenes. A file whose scenes left the style section
out was rejected, which is why every scene captures everything.

The legacy reader now reads whole scene records (`_read_page_list`) for
schema 12 and 13: name, camera (eye, target, up, fov, parallel, ortho height)
and hidden layers, the fields `Page` already had. That includes the common
case the narrow scan skipped, a scene that saves its camera and style
(#445 is only partly covered here: files saved through SketchUp's C API are
the next entry). The `gondola_v20.skp` fixture (SketchUp 2020, flags `0x1FF`) now comes
back with its scene, as do SketchUp's eight-scene sample, SketchUp 2015 saves
and openskp's own output. The rendering options a scene carries grow with the
file version (206 bytes up to SketchUp 2017, 211, 212 and 213 for 2018-2020,
measured on the fixtures), so files from SketchUp 2014 to 2020 are covered;
for other versions the reader gives up. The hidden-layer list is a `u32`
count followed by the refs; the narrow scan's "refs, then a `u32` 1" reading
takes a count of 1 for its end marker, so a scene hiding one layer came back
with none. A record the new reader can't fully read (for example one with an
attribute dictionary, or capture flags beyond `0x1FF`) falls back to the
narrow scan.

### Fixed — TypeScript: curved surfaces shade smoothly across smooth edges

SketchUp draws the faces either side of an edge flagged smooth (Soften/Smooth
Edges) as one continuous surface, but `buildScene`/`buildInstancedScene` gave
every face its own flat normal, so cylinders, terrain and other curved models
came out faceted in GLB and every other mesh export. Corners joined through a
smooth edge between two faces that face the same way now share one vertex
normal, the normalised sum of their faces' normals; hard edges keep their
crease, and a definition without smooth edges is unchanged.

### Added — TypeScript: `InstancedScene.layerColors` and `InstancedNode.ownLayer`

`buildInstancedScene` already reports each node's effective layer and each
layer's visibility (`layerHidden`), but not the layers' colours, so a consumer
rebuilding the file's tag list had to run a second, full `parseSkp` (about as
long as the scene build itself on a large model). The colours come from the
same raw parse, so the scene now carries them too, for every layer the file
defines whether a placement uses it or not. Optional in the type: a scene read
back with `fromFragments` has none.

Each node's `layer` is the effective one, inherited from its parent when the
instance has none, so it cannot tell an inherited layer from an explicit
assignment of the same layer. `ownLayer` is the layer the instance carries
itself, absent when it inherits.

### Fixed — all five ports: a VFF (2021+) scene that doesn't save its camera is kept (#447)

SketchUp lets a scene leave "Camera Location" unticked. Such a scene saves no
camera, but it still has a name and the layers it hides. All five ports dropped
a scene unless they had found a camera for it, so those scenes disappeared (on
a real 2024 model, 13 of 35). The Python port went further: a scene with no
camera record at all made `parse()` raise a `TypeError`. A scene without a
camera now comes back with its name and hidden layers and `eye`, `target` and
`up` unset (`None`, `null`, or an empty optional). Fixture:
`scene_without_camera_2021.skp`, three scenes built through SketchUp's own
library (one with a camera, one without that hides a layer, one plain), which
SketchUp reads back as the same three. Reported by @JFrancu.

### Added — TypeScript: `SceneOptions.frontSideOnly`

A face whose front and back resolve to different colours is emitted as a front
plus a reversed back-side copy, which is right for a viewer. A modeler or CAD
tool that rebuilds faces from the mesh reads that copy as a second, coincident
face: the shared edges turn non-manifold and the two z-fight. With
`frontSideOnly`, `buildScene` and `buildInstancedScene` emit every face once,
double-sided with its front material. Off by default.

### Fixed — all five ports: an instance scaled through the matrix's scale term is placed and sized correctly (#444)

SketchUp can keep a uniform scale in the homogeneous term of an instance's
transformation instead of in the 3x3: the 3x3 stays as it is, the translation
is in the scaled units, and the 16th value `w` is the divisor (SketchUp's own
library reports a 100 in cube placed with `w = 100` and a translation of 2000
in as a 1 in cube at x = 20 in). The 13-value matrix stores `1/w` at index 12.
The parse read it correctly, but `build_scene` / `build_instanced_scene` and
every export built on them ignored it, so such an instance came out 100x its
size and 100x its distance from its parent (a SpaceClaim export of a staircase
landed about 76 m from the stair). The point transform, the matrix product and
the glTF node-matrix conversion now fold the scale term into the rotation and
translation first, so a composed matrix always has index 12 equal to 1.
`Instance.matrix` itself still reports the raw 13 values. Checked against SketchUp's own bounding boxes
for the same file saved in the SketchUp 6 and 2021 formats, and against 126
local legacy and VFF files, none of which carries a scale term other than 1:
their scene output is unchanged.

### Fixed — Python: a file saved through SketchUp's C API as 2019 or 2020 parses

Such a file has a null entry in its layer list. The probe that works out the
archive's slot base subtracted from that entry's missing slot and raised
`TypeError: unsupported operand type(s) for -: 'NoneType' and 'int'`, so
`parse()` failed on every one of them that had a layer besides the default. The
null entry is now skipped. The TypeScript port already read these files.
Fixtures: `sdk_saved_2019.skp` and `sdk_saved_2020.skp` (a layer, a face and
three scenes, built and saved through the installed SketchUp library).

### Fixed — TypeScript, .NET, Dart, C++: legacy SketchUp 4, 5 and 2019 files parse correctly, and a 2020 model with no definitions keeps its root entities (#284)

The four other readers now carry the fixes the Python reader got in #440: the
bare inline texture image, the 7-byte (V4) and 8-byte (V5) draw block, the 19-
and 20-byte definition headers, the shorter camera tail and the thumbnail
without a trailing image pointer, no instance names in SketchUp 3 and 4,
dimensions without the font object and trailing u32, the separator null after
the last layer of a 2019 definition, and the 2020 root-count recovery.
TypeScript, .NET and Dart also report the slot-base failure that got furthest
into the file instead of the last candidate's (C++ gets the same through the
reader position it reached). Each port is checked against the same
SketchUp-written fixtures as Python, with tests that fail on the old code,
and against a richer model with 47 definitions, 14 layers
and 13 dimensions saved at V4 and V5; the real V4 sample parses to its cube
(8 vertices, 12 edges, 6 faces) instead of nothing.

Confirmed on the real multi-version project since #442: the four readers now
parse its V4 and 2019 saves with the same totals as its V6 and 2018 saves.

### Fixed — .NET: OBJ, MTL, ASCII PLY and ASCII STL exports use LF line endings on every platform (#424, #434)

The four text exporters built their output with `StringBuilder.AppendLine()`,
which writes CRLF on Windows and LF on Linux and macOS, so the same model
produced different bytes depending on where it was exported - unlike the
other four ports, which always write LF. All 56 calls now append an explicit
`\n`, and the tests assert that no `\r` appears. **Behaviour change:** text
exports written on Windows by this package now contain LF instead of CRLF.

### Added — TypeScript, .NET, Dart: construction lines and points are read from VFF (2021+) files (#285, #435, #436, #437)

These three readers already surfaced construction lines and points from
legacy files but treated the VFF records as opaque. They now decode them the
way Python and C++ do: the guide containers are traversed, a `6A42` record
gives a line's point, direction and start/end parameters (an end whose
distance is at or beyond the `1e20` sentinel is reported as unbounded),
and a `6D42` record gives a point's position; truncated payloads are
ignored. Covered by synthetic-record tests in each port, mirroring Python's.

### Fixed — Python: legacy SketchUp 4, 5 and 2019 files now parse correctly, and two silent data losses are gone (#284)

Three of the signatures still open on #284 are fixed in the Python legacy
reader, found by byte-tracing each failure against the same model saved at a
neighbouring version:

- **SketchUp 4 and 5** (`texture object is not a dib`, and a longer chain behind
  it). Everything below the CDib-object era differs in small fixed ways:
  textures are a bare inline image (no object, no store-map slot) before
  version 6; the draw block is 7 bytes in V4 and 8 from V5; the definition
  header is 19 bytes in V4 and 20 from V5; the camera tail and thumbnail
  are shorter and the thumbnail has no trailing image pointer before 6;
  SketchUp 3 and 4 store no instance names; and linear dimensions have no
  font object and a shorter lead-in and tail before 6. A real 5 MB, 146-
  definition textured project saved at SketchUp 4 now parses identically to
  its SketchUp 6 save (geometry, materials, texture bytes, layers, dimensions,
  instance transforms - only the instance names, which a V4 file does not
  carry, differ).
- **SketchUp 2019** (`implausible def entity count`). 2019 follows the last
  layer in a definition with a separator null, which shifted the entity count
  by two bytes. The same real project saved at 2019 now parses identically to
  its 2018 save.
- **Silent data loss, no error raised:** the real SketchUp 4 sample used to parse
  to an empty model instead of its 8 vertices, 12 edges and 6 faces, and a
  SketchUp 2020 model with no component definitions lost every root entity
  (they were read as "definitions"); both now come out complete.

When none of the slot-base candidates parses, the error now comes from the
candidate that got furthest into the file rather than the last one tried. The
last one is the earliest to fail, so it used to point at the layer list for
files that actually broke much later.

A 1 MB model with 47 definitions, 14 layers and 13 dimensions, saved at
SketchUp 4 and 5, also parses identically to its SketchUp 6 save.

Not covered: the real SketchUp 3 project from the same sweep still fails
(`edge-use parent slot None != current loop`; the synthetic V3 fixtures from
#407 are fine), and the project's own SketchUp 5 save is a 0-byte file, so V5
has only been checked on SketchUp-written synthetic files. The other four
readers are not changed by this entry.

### Changed — Python: `full_parse` is about 1.8× faster on large VFF models (#431)

`full_parse` used to walk every top-level record's TLV tree six separate times
(layers, materials, component definitions, vertex positions, instance
transforms, scenes node). It now does all of that in one pass, reads node
fields as attributes instead of through `__getitem__`, decodes each record
header with a single `struct` call, and shares one string per tag. The parsed
result is unchanged: the full output was compared against the previous code,
including dictionary order, on six real production models (13 to 359 MB) and a
98-file local corpus, and was identical in every case. On those six models
parse time drops from 17.7 / 56 / 64 / 185 / 271 / 256 s to 9.6 / 32 / 36 /
101 / 156 / 138 s. Peak memory is essentially unchanged, since it is dominated
by the parsed result rather than the traversal.

### Changed — TypeScript: minimum `earcut` is now 3.1.0, and the `@types/earcut` dev dependency is gone

`earcut` ships its own type definitions from 3.1.0 on (3.0.x did not), and
`@types/earcut` is now a deprecated empty stub that points there. The package
declared `earcut ^3.0.0` and carried `@types/earcut` for the types, so the
dev dependency is removed and the minimum `earcut` is raised to `^3.1.0`, which
guarantees the bundled types. The lockfile already resolved 3.2.4, so installs
from the lockfile are unchanged. Anyone who had pinned `earcut` to 3.0.x
alongside this package will get a second, newer copy.

### Fixed — all five ports: OBJ material identifiers remain distinct after sanitization (#423)

OBJ/MTL export now reserves sanitized source names before assigning unique
material identifiers. A colliding name gains `_<1-based material index>`,
with an additional `_<n>` when that identifier is already used or reserved.
Both `newmtl` and `usemtl` use the same resolved names. Non-conflicting
names stay unchanged; comparisons remain case-sensitive. Blank names after
trimming fall back to `default_material`, while punctuation is replaced with
underscores as before.

### Fixed — Python, TypeScript, Dart, .NET: PLY export preserves glTF material colors (#421)

PLY exporters in these four ports previously read `baseColorFactor` from the
material's top level rather than `pbrMetallicRoughness.baseColorFactor`.
Consequently, colored geometry exported as the default gray RGBA in both ASCII
and binary PLY. The exporters now read the nested glTF PBR color while retaining
the fallback for materials without a usable color. C++ was already correct.

### Changed — TypeScript: builder edges are stored in flat typed arrays (openskp#201)

Both readers kept each definition's edges as `Map<id, [v1, v2]>`: a JS array
plus a Map entry per edge, ~112 bytes for two vertex ids. They now go into an
`EdgeStore` (`src/edge-store.ts`), the same move #208 made for vertices:
endpoints in one `Uint32Array`, ids in insertion order, and an `Int32Array`
index over the id span. Three id -> index choices were benchmarked
(`npm run bench:edge-store`); the dense index is both the smallest at the id
densities real files show (35-49 bytes per edge, 20% density on legacy files,
50% on 2021+) and the fastest on the loop-reconstruction hot path (9.9 ns per
endpoint read, against 16.3 ns for the Map of pairs). It falls back to a Map
when ids are too sparse for a span-sized array to pay off. `reconstructLoopVertices`
reads the one endpoint it needs (`v1(id)`/`v2(id)`) instead of allocating a
tuple per edge use, and still accepts a plain Map. Output is unchanged: the
hash of `parseSkp` and of `buildInstancedScene` is identical on 40 real files.
On the 411 MB legacy file the walk ends with 122 MB less live heap, and the
smallest heap that parses it drops from 2304 to 2048 MB.

### Changed — tests: the legacy v3 / v7 / 2014 fixtures shrink from 1.6 MB to 8-12 KB and drop SketchUp's default-template images

The three fixtures added with the pre-2014 fixes were real SketchUp saves, so each
carried SketchUp's default template along with our test model: ~35 materials, 10
with embedded JPEG textures (15 JPEG signatures in total), 1.6 MB apiece, copied
into every language's test folder. Third-party image assets have no business in a
test fixture. They are now re-saved from the lean `legacy_v6_synthetic.skp` (11 KB,
no textures) at SketchUp 3, 7 and 2014 through the installed SketchUp library, so
they hold only our own geometry plus the format's structural bytes. Nothing the
tests prove is lost: against the pre-fix readers the lean files fail exactly as the
old ones did (v7 "definition list misaligned", v3 "expected a string record"; 11 of 14
TypeScript tests fail on the old reader either way). V3's inline-image path is now
covered by `legacy_v3_textured.skp`, whose image is an 8x8 PNG this project
generated. The model behind the three files now has 4 definitions and an
`fbd-info` dictionary where the old v7/2014 pair had 3 definitions and `test-info`;
expectations were updated to match. Note: removing the files from the tree does not
remove them from git history.

### Fixed — .NET: OBJ/MTL export retains SceneBuilder material colors and alpha (#422)

The .NET SceneBuilder stores glTF `baseColorFactor` values as `double[]`,
but the OBJ/MTL exporter only read `List<float>` and `List<object>`.
As a result, exported materials were gray (`Kd 0.8 0.8 0.8`) and
transparency was lost (`d 1.0`). The exporter now reads numeric
channels from arrays and compatible lists, including `double[]` and
`float[]`, while preserving the existing defaults for unsupported
string values and colors with fewer than three channels. RGB-only
factors remain opaque unless an alpha channel is supplied.

### Fixed — all five legacy readers: SketchUp 3 files with fewer than two materials now parse

A legacy file with zero or one material can't use the two-material bootstrap for
its slot numbering, so the readers fall back to a probe that walks the model
prefix with a throwaway base. That probe still read a layer count - which
SketchUp 3 does not write (its layer records simply run until the
definition-list anchor) - so it consumed the first layer record and rejected
every such file with `implausible layer count in base probe`. The #407 fix had
called this path "untouched and unverified"; a single-material V3 file saved
by the installed SketchUp library now shows it was broken. V3 skips the count in
the probe the same way the main walk does. New 4 KB fixture
(`legacy_v3_textured.skp`): one face painted with a single material whose image
is an 8x8 PNG generated by this project, so it also exercises V3's inline image
in a file with no default-template content. The new test fails on the previous
code in Python, TypeScript, .NET and Dart (C++ not rebuilt against the old code).

### Fixed — TypeScript, .NET, Dart, C++: legacy dimensions anchored inside components no longer cut the root entity list short (openskp#412)

A legacy (pre-2021) linear dimension stores, after each connection ref, a second
entity ref and two ref lists - the instance paths of the anchored entity, i.e. the
groups/components it lives in. On loose geometry those are ten zero bytes; anchored
to geometry inside components they carry a ref per component. The four readers
still skipped them as fixed 42/82-byte blocks (the Python reader got the real
layout in #384), so the first path-carrying dimension left the cursor mid-record
and the root entity list stopped there - with no error, because the root reader
treats an unreadable item as the end of an over-declared list.

Reported against a real SketchUp 2017 cabinet whose imports into the web viewer
and FreeCAD were "missing random components": 75 of 96 root instances read, 1,338
of 2,354 faces, 66 dimensions read as 1. All four readers now match SketchUp's own
Model Info counts exactly on that file (96 root instances, 175 instances including
nested, 2,354 faces, 5,671 edges, 66 dimensions). Tests use synthetic bytes - the
real file is private - covering loose geometry, paths through nested components,
and a path entry that is a whole newly serialized object (MFC writes an object in
full the first time anything points at it). The parsed output of every existing
TypeScript fixture is byte-identical before and after. Note for the FreeCAD
add-on: its vendored copy of openskp predates #384, so it needs re-vendoring from
a release that contains this fix.

### Fixed — TypeScript, .NET, Dart, C++: the legacy readers get the pre-2014 fixes the Python reader already had (openskp#410)

Three layout fixes found while chasing openskp#284 had only landed in Python;
each port has its own independently written parser, so none of them benefited.
Now ported, gated on the file's own version exactly as in Python:

- **Instance GUID (#310)**: the trailing 16-byte GUID on `CComponentInstance` /
  `CGroup` is read only for files at version 14 or later, not by the class's
  reported schema (a v7 `CComponentInstance` reports schema 6 yet has none, and
  `CGroup` reports schema 1 everywhere). The schema gate silently ate bytes from
  the next sibling and could truncate a root scene to one instance without
  raising. TypeScript, .NET and Dart; C++ already had it.
- **`CAttributeNamed` trailer (#385)**: the trailing `u32` exists from v7; a
  SketchUp 6 file has none, and reading it surfaced much later as
  `back-ref to unwalked slot`. TypeScript, .NET and Dart; C++ already had it.
- **SketchUp 3 layout (#407)**: all five readers now parse SketchUp 3 files
  (see the Python entry below for the full list of layout differences).

Each language gets the same synthetic fixtures and structural tests (parsed
definitions, root-instance placement, face material, textures), with V3
cross-checked against V6 from the same source; the new tests fail against the
previous TypeScript, .NET and Dart readers. In TypeScript, whose full parsed
output was hashed before and after, every existing fixture is byte-identical;
the other ports' existing suites pass unchanged. Same honest limits as the Python entry:
calibrated on one V3 file, and single-material V3 files are unverified.

### Fixed — TypeScript: the legacy (pre-2021) reader no longer holds the whole model's entities until the end

The legacy walk kept every face, loop, edge-use, edge and vertex of the
model alive until it finished, and only then built each definition's
geometry. A real 411 MB SketchUp 2020 file held 11.4 million slots (~3.5
GB of live heap) before the first builder existed, and could not be parsed
with a 4 GB heap. Each `CComponentDefinition` is now built as its record
completes, and its entity objects are released right away (their slots
keep a shared, value-less placeholder so later back-refs still resolve).
On that file the parse fits in 2.5 GB and runs about three times faster;
the parsed model and the instanced scene are identical on all 25 real
files tested.

### Fixed — Python: SketchUp 3 files parse (openskp#284's V3 signature)

A SketchUp 3 `.skp` died on its very first material (`expected a string record`).
Unlike the V6/V7 signatures, this wasn't one wrong field: V3's layout differs from
every later era in about a dozen small ways, found by byte-tracing a real V3 file
(a synthetic model saved down through SketchUp's own version export). All are gated
on the header version being below 4: no attribute-container pointer on vertex /
loop / edge-use / material / layer records; a 5-byte draw block; a 4-byte-shorter
layer tail and a 13-byte definition base block; textures stored as a bare inline
image (no preamble, no store-map slot); a fixed 129-byte thumbnail; no layer count
before the layer records; no name string on instances. In V3 a face's leading
pointer is its *front material*, not an attribute container, so painted faces now
resolve their material. Not decoded: the draw-block flags (hidden/soft/smooth are
reported unset) and anything SketchUp 3 can't store (attribute dictionaries,
instance names).

The first working parse was misleadingly *successful* - one definition of four, a
phantom layer, zero root instances - so the new tests assert the parsed structure
and cross-check it against the V6 fixture built from the same source, rather than
only that nothing raises. Honest limits: calibrated on one file; V4 needs none of
this (a real V4 file already parses); V3 files with a single material (the
slot-base probe path) are untouched and unverified. The other four ports are
updated in the entry below.

### Fixed — Python: `import openskp` no longer fails where `mapbox_earcut` can't be installed (freecad-openskp#3)

`mapbox_earcut` is a compiled dependency, and `_core` imported it at module
top level, so `import openskp` itself died with `ModuleNotFoundError` in
interpreters that can't install it - FreeCAD's bundled Python, for one, where
two users hit it immediately on opening any `.skp`. Only `triangulate_face_3d`
(the scene/mesh path) needs it; parsing, loops/edges, the writer and the editor
don't. The import is now optional: that one path falls back to fan
triangulation - only correct for convex outlines - and logs a one-time warning
saying so, instead of the whole package failing to import. `pip install
openskp` still installs `mapbox_earcut` as before, so normal installs are
unchanged. Tests block the module in a fresh interpreter to reproduce the real
import failure, and check the fallback and the warn-once behaviour.

### Fixed — TypeScript: parsing a large SketchUp 2021+ file no longer builds the whole definitions tree at once

`iterTopLevelLazy` streamed top-level records one at a time, but in real
files the component definitions are not top-level: they sit under one
`F901` > `7017` > `7117` chain, which held 100% of a 297 MB model.dat
(1,203 `7C15` definitions, the largest 0.8 MB). That single record was
built whole, so parsing a 70 MB `.skp` needed more than 3 GB of heap and
crashed browser tabs. The three wrapper tags are now passed through, and
each definition is its own streamed record. No consumer matches those
tags, so the parsed model and the instanced scene are identical; on that
file the parse now fits in 1-1.5 GB of heap and runs about twice as fast.

### Added — C++: the model's saved view and the selected scene

SketchUp reopens a file at the view it was saved with, whichever scene is
selected and even when that scene was not updated. `SkpModel::camera` now
carries that view (model.dat `FA01` > `34BC`, laid out like a scene camera:
eye, target, up, field of view, parallel flag, visible height), and
`Page::selected` marks the scene selected at save time (`6D62` beside the
page list names it by the entity id each page carries in `6F54` > `DC05` >
`DE05`). Verified against SketchUp 2026's own `active_view.camera` and
`pages.selected_page` on a three-scene model; the `Untitled.skp` fixture and
a synthetic page list cover them.

### Added — C++: every style.xml item, the style description, watermarks, and the current style

`Style` only carried the two face colors. It now also has `description`
(the style's `desc` attribute) and `items`: every `<sty:item>` kept raw as
`StyleItem {type, value}`, keyed by item id, so a caller can read the rest
of a style's display settings (edge widths, X-ray opacity, section and
selection colors, ...). Face colors also accept variant type 5, which
older files use. `watermarks` lists the style's watermarks (item 5001)
with their raw attributes and the image bytes from the SKP ZIP, whether
the style names the image relative to its folder or from the ZIP root; a
new `style_watermark.skp` fixture covers both. `folder`, `active`,
`working_copy` and `modified` come from model.dat's style catalog, so a
caller can tell the model's current style (and its "_1" working copy with
edits not yet updated into it) from the other styles in the file. `docs/API_DESIGN.md` documents the shape for the other
languages and the item id → `RenderingOptions` key table, confirmed
against SketchUp 2026.

### Fixed — all five ports: legacy textures that carry an attribute dictionary failed to parse (#396)

A texture is an entity in its own right, so right after a material's
"has texture" flag it opens with the standard entity preamble: an
attribute-container reference and, from v17 on, the persistent-id mask.
`texture_block` skipped a fixed 1/2-byte pad there, which is only right
when the reference is null. Render plugins (Rayscaper, per the report)
store a dictionary on the texture itself, so those files died with
`texture size block misaligned` (C++) / `texture object is not a dib`
(Python) - the same error text as the still-open V4/V5 signature in #284,
though that one remains uninvestigated. All five readers now step back over
the flag's high byte and call the existing preamble reader; for a texture
without attributes this consumes exactly the same bytes as before.
New Python regression test (`test_legacy_texture_attributes.py`) patches the
writer to emit a real container on a texture - the byte shape of the
reporter's private files - and fails with the reported error on the previous
code.

### Fixed — All languages: style face colors read from the wrong items, with R and B swapped

`styles[].front_color` / `back_color` came from style.xml items 4000/4001,
which are the background and sky colors, not face colors; the face colors
are items 2002 (front) and 2003 (back). The values were also decoded as
ARGB, but SketchUp stores them as signed-int32 ABGR (R in the low byte),
so R and B came out swapped. Verified against SketchUp 2026's own
`rendering_options` on a model with a custom style; the `Untitled.skp`
fixture's back color now decodes to SketchUp's default (164, 178, 187).
The synthetic Python test pins literal colors and adds 4000/4001 decoys.

### Fixed — TypeScript: `EdgeFlagStore` could abort the process on descending edge ids (#393)

`ensureSlot`'s re-base path (for an edge id below the current base) sized
its backing array from the *current capacity* and always doubled it, even
for a shift of 1. Edge ids aren't guaranteed ascending, and a descending
run of ids each triggers a re-base - ~24 of them reached 512 MB and V8
hard-aborted the process (`change_in_bytes < kMaxReasonableBytes`), which
a caller can't catch. Now sizes from the span actually in use (tracked via
a new `highSlot` high-water mark) and leaves proportional headroom below
the new id, so a descending run re-bases `O(log n)` times instead of on
every write and memory stays proportional to the id span. New tests cover
100,000 descending ids, a single far jump below, and interleaved
ascending/descending runs cross-checked against a plain `Map`.

### Added — C++: model attribute dictionaries, instance entity IDs, and face layers (VFF)

Three things a renderer importing `.skp` files needs to match what the
SketchUp SDK reports, all read from records the VFF reader already walks:

- `SkpModel::attribute_dictionaries` - the dictionaries attached to the
  model itself (Ruby's `Sketchup::Model#attribute_dictionaries`), where
  SketchUp (`GeoReference`, ...) and extensions keep model-wide settings.
  Read from the model record's `F601 -> 8813 -> D007 -> DC05` container,
  with the same decoder `Instance::attribute_dictionaries` uses, so values
  keep their native types.
- `Instance::id` - the placement's own TLV entity ID, i.e. the ID SketchUp
  persists across sessions (`Sketchup::Entity#persistent_id`). Extensions
  key per-instance data on it; checked against real files where it matches
  the persistent IDs a SketchUp extension saved for those instances.
- `Face::layer` - the name of the layer (tag) a face is on, resolved from
  its `D207` layer reference the same way instance layers already are.
  Faces on the default layer (Layer0) carry no reference and stay `""`.

All three are VFF-only for now; legacy (pre-2021 MFC) files leave them
empty/unset. New `parser_test.cpp` tests cover the model dictionaries on
`SU_File.skp` (typed `GeoReference`, `GSU_ContributorsInfo`, `IfcGUIDs`
values), unique instance IDs on `Untitled.skp`, and the legacy fallbacks.
Face layers are verified on real files outside the fixture set - none of
the current VFF fixtures has a face on a non-default layer.

### Fixed — C++: legacy reader ports of two Python fixes (openskp#284, #390, #391)

Two bugs in `legacy.cpp` that Python's `legacy.py` already had fixed
(#310, #385), never ported:

- `CAttributeNamed`'s trailing `u32` is a v7+ addition - a real SketchUp 6
  file ends the record at the empty-key terminator with nothing after it.
  Reading it unconditionally ate 4 bytes belonging to the next sibling's
  own tag. Gated on `ver >= 7`, same as the Python fix.
- The instance/group GUID read (`legacy_instance_has_guid`) was still
  gated on the class's own reported schema number - `CGroup` reports
  schema 1 on every version tested (v3 through 2025), so that gate was
  always true and forced a phantom 16-byte read on *every* `CGroup` in
  *every* pre-2014 file. Replaced with the same file-version gate
  (`ver >= 14`) Python's #310 fix established; the now-dead
  `class_schema` bookkeeping this schema check was the only reader of is
  removed.

Found while porting #385 to C++: the new `legacy_v6_synthetic.skp`
fixture (a nested `CGroup` carrying an attribute dictionary, reused
as-is from #385) tripped both bugs at once, since either one alone
corrupts the same record. Full C++ suite (263 tests) passes with both
fixes; `lowlevel_test.cpp`'s `legacy_instance_has_guid` unit test
updated to assert the version gate instead of the disproven schema gate.

### Fixed — C++: boolean and Length attribute values keep their types through write and read

The C++ writer's `AttributeValue` only had `std::string` / `std::int32_t` /
`double`, so a SketchUp boolean had to go out as an int32 and a `Length` as
a plain double - Python's writer already emits both natively (`bool` →
type 7, `create.Length` → type 12). Added `AttributeBool` and
`AttributeLength` alternatives (wrapped, so a string literal or an integer
can never convert into them) and write them as types 7 / 12.

Reading kept neither: legacy type 7 decoded as `Integer`, type 12 and VFF
`AF38` as `Float`, and VFF `AA38` - a native boolean the VFF decoder did not
know - as `Null`. `AA38` is real: a SketchUp 2024 file with
`face.set_attribute("d", "is_a_face", true)` stores `A438 { AA38 01 }`.
`ParsedAttribute` gains `Kind::Boolean` (`integer` = 1/0) and
`Kind::Length` (`number` = inches); `A938` / type 6 stay `Float`. Both new
kinds stringify exactly as the integer / float they used to decode to, so
`properties`, scene, JSON and IFC output are unchanged. Python, TypeScript,
.NET and Dart readers are not touched here.

### Fixed — Python: legacy definition names could fail to anchor when the GUID prefix runs shorter than expected

`_read_definition` reads a 16-byte GUID immediately followed by the name
string's marker; some files skew that fixed width. SketchUp 2020 files
carrying 2 extra bytes ahead of the GUID were already handled by scanning
forward. Reported (openskp#377, with an excellent, self-diagnosed writeup
and a verified fix from the reporter): a definition imported from DWG in a
SketchUp 2018 file skews the *other* way - the prefix runs shorter, so the
marker sits a few bytes *before* the assumed position, which the
forward-only scan couldn't find, aborting the whole parse. The scan is now
symmetric (nearest offset first, in both directions), extracted into a
directly unit-tested `_reanchor_on_string_marker` helper. Verified by the
reporter against the real SketchUp SDK's own output (glTF bounding boxes
matched on every axis) and their own real-file regression corpus, which is
unaffected since the fallback only ever runs where the strict read would
otherwise raise.

TypeScript/.NET/Dart carry the identical forward-only scan (confirmed by
inspection) and would hit the same failure mode on an equivalently-skewed
file - not yet ported, tracked in openskp#285. C++'s legacy reader has no
equivalent mechanism at all; unclear yet whether it needs one or already
handles both files' layout some other way - needs its own look.

### Fixed — Python: legacy V6 files with attribute dictionaries failed to parse

Part of openskp#284's version-compatibility sweep: a SketchUp 6 file's
`CAttributeNamed` record has no trailing field, unlike v7+ - but
`_read_attr_named` read one unconditionally. On a file with any attribute
dictionary (e.g. a nested group's custom attributes), that phantom
4-byte read silently ate into the next sibling's own tag, which didn't
raise there - it surfaced many reads later, deep in the object graph, as
an unrelated `back-ref to unwalked slot N` error (the same
misleading-error-site pattern as the V7/V8/2013 GUID bug fixed in #310,
but a distinct cause: `CAttributeNamed`'s class is always learned from
the unwalked pre-model region, so its schema is never observed and can't
gate this the way the instance-GUID fix did). Gated the trailing read on
`ar.ver >= 7` instead, confirmed against a real SketchUp-6-downgraded
fixture and cross-checked for no regression on the existing v7/2014
fixtures.

### Changed — TypeScript: dropped Node 20 from CI/release after the vitest 5 bump

Following up on the vitest 4→5 Dependabot bump (#366): vitest 5 requires
Node `^22.12.0 || ^24.0.0 || >=26.0.0` and does not support Node 20 at
all - `npm ci` on Node 20 already showed `npm warn EBADENGINE` for
`vitest@5.0.1`, silently tolerated only because npm treats `engines`
mismatches as non-fatal by default, not because it actually works by
design. Node 20 itself [reached end-of-life on 2026-04-30](https://nodejs.org/en/about/previous-releases),
so there's no real reason to keep it as a declared/tested target going
forward. Removed `'20'` from `ci-typescript.yml`'s test matrix, bumped
`deploy-pages.yml`/`release-typescript.yml` from Node 20 to 22 (both run
`npm ci`, so they'd hit the same warning), and updated
`packages/typescript/package.json`'s `engines.node` from `>=20` to
`>=22.12.0` to match reality. Checked the actual test suite first: no
`test.sequential`/`describe.sequential` usage, no mocking at all (so
vitest 5's `clearMocks: true` default doesn't change anything here), and
no separate vitest/vite config file (so the parent-directory config
search change doesn't apply either) - the whole suite (446 tests) passes
unchanged against vitest 5.0.1.

### Added — Python: `add_text`/`add_construction_point` now work inside a component definition or group

Requested (openskp#380): SketchUp's own Text and Construction Point tools
can be used while editing a component/group in place, so the resulting
entity belongs to that definition - `ComponentDefinitionBuilder` (the
`with builder.add_component_definition(...)`/`add_group(...)` context)
had no equivalent, only the root `SkpBuilder`. `add_text`/
`add_construction_point` are now also available on
`ComponentDefinitionBuilder`, writing into the definition's own entity
stream (matching `add_face`'s existing per-definition scoping) rather
than the root model's. The `CSkFont` record `add_text` needs is cached
on the shared builder either way, so a definition-level and a root-level
text still reuse one font record rather than writing (and
back-referencing) a redundant second one. Verified against real
SketchUp 2025 (Ruby console): a definition written with both an inline
text and a construction point opens cleanly, with both entities correctly
parented under that component/group, never leaking onto the root model.

### Fixed — C++: VFF/legacy attribute dictionaries keep native types

Python's `Instance.attribute_dictionaries` already returns the types
SketchUp stored (`int`/`float`/`None`/3-tuple/nested list) and only
stringifies for `properties` and the baked scene. The C++ reader decoded
the same VFF tags (`A738` int32, `A938`/`AF38` float64, `B438`/`B538`
point/vector, `AE38` array) then immediately formatted them as strings,
so a file that saved `angle = -7` came back as `"-7"`. Legacy
`CAttributeNamed` did the same, and never copied non-DC dictionaries onto
the instance at all. `Instance::attribute_dictionaries` is now
`ParsedAttrDictionaries` (a breaking C++ type change for callers that
treated every value as a string — use `to_string()` / `kind`);
scene/JSON/IFC still stringify every named dictionary (the reader does
not skip dictionaries by name). Regression tests lock VFF
integer/float/point/array decode and a writer round-trip of
int32/double/string.

### Fixed — `pip install -e ".[dev]"` and the web viewer's "Upload SKP" both broken on a fresh clone

Reported (openskp#375): following this project's own documented setup
steps failed twice. `pip install -e ".[dev]"` didn't pull in `flatbuffers`/
`pillow`, so `pytest` hard-failed with `ModuleNotFoundError`/`ImportError`
instead of running (or skipping) - `dev` now installs the same specifiers
as the `fragments`/`textures` extras, so the documented one-line setup
actually works. Separately, `examples/web-viewer`'s "Upload SKP" was
completely non-functional on a clean checkout: `npm run build` never
populated the (gitignored) `examples/web-viewer/dist/` the viewer loads
from - `copy-dist.js` existed but had to be run as a second, undocumented
manual step (only `deploy-pages.yml`'s own CI knew to call it) - fixed via
a `postbuild` npm script. Even after that, the browser threw
`Uncaught TypeError: Failed to resolve module specifier "flatbuffers"`:
the viewer's `index.html` import map (added for `fflate`/`earcut`) was
never updated when `flatbuffers` became a real dependency for Fragments
export/import - added the missing entry. Verified all three fixes
together in a real browser: the viewer now loads a sample file and
renders it with zero console errors.

### Fixed — legacy: zero-material v18 files with a custom layer ahead of Layer0

Legacy files with fewer than two materials bootstrap the slot base by walking
the layer list and treating the next object as a back-ref to the active layer.
Some SketchUp 2018 saves list a custom tag first (`layer_count` = 1) and write
Layer0 after a 16-byte colour-layer extension (12 zero bytes + u32). The
reader consumed only the 21-byte colour tail, so the probe landed on padding
and failed with `base probe: anchor resolved to` before any geometry. Colour
`CLayer` records now skip that extension when it precedes another `CLayer`,
and both the probe and the model walk keep reading `CLayer` records past the
declared count (same trailing skip the walk already used for v20 separators).
Python, TypeScript, .NET, Dart, and C++.

### Added — C++: write construction lines/points inside component definitions

`ComponentDefinitionBuilder` now has `add_construction_point` /
`add_construction_line` with the same signatures as `SkpBuilder` (Python's
writer is still root-level only). `open_existing()` replays both, including
inside nested definitions that previously counted as "no replayable
geometry" when they had no faces. Half-bounded lines (one end unset) are
skipped with a warning — the public writer API is still fully finite or
fully infinite.

### Fixed — construction-line trailer calibration when the guide is last in a definition

A `CConstructionLine` that is the last entity in a `CComponentDefinition`
is followed by `nrel=0`, which looks like a null MFC tag. The v17
calibrator preferred a 7-byte trailer on that weak match, swallowed three
bytes of the definition tail, and then cached that 7 for every later
guide in the file (this project's writer, and real SketchUp 2025, use 4).
The strong-tag pass is unchanged; the null pass now prefers 4. Same
change in Python's `legacy._read_constructionline`.

### Added — Read VFF (2021+) construction lines/points (Python + C++)

VFF files store guide lines under definition list `9113` → `6942` / `6A42`
(same 8 doubles as classic `CConstructionLine`) and guide points under
`9213` → `6C42` / `6D42`. Those tags are now containers in the TLV walker
(`_core.CONTAINER_TAGS` / `tlv.cpp`), and the geometry collectors fill
`Definition.construction_lines` / `.construction_points`. Ground-truthed
against a SketchUp-authored VFF layout; tests lock the tag layout with
synthetic TLV so the fixture does not have to carry a real document path
or template.

### Fixed — C++: face UV basis and pin scale now match Python / real SketchUp

Python's writer already parameterized a face's texture matrix in SketchUp's
normal-derived basis (`U = normalize(Z × n)`, `V = n × U`; horizontal `(X, Y)`,
downward `(−X, +Y)`; tilt sine below `1e-3` stays on the world axes) and scaled
`front_uv`/`back_uv` pins from tiles into texture-inches using the material's
applied size before the fit. The C++ port still solved the matrix in a
first-edge basis (`points[1] − points[0]`), which agreed with SketchUp only
when that edge happened to run along `Z × n` and otherwise turned the mapping
90° or 180° (a square listed from a different corner, every underside, a
faceted curve of small quads). Its reader copies (`face_groups` / `edit` /
`codegen`) used a `1e-9` snap and the `(X, −Y)` downward mirror, so a
near-horizontal normal's float noise flipped the basis and every downward face
read back upside-down. Pins were also left in tiles, so a material applied at
anything other than 1 in per tile came out that many times too big. C++ now
matches Python on all four copies of the basis, stores applied size per
textured-material slot, and scales pins in both `SkpBuilder::add_face` and
`ComponentDefinitionBuilder::add_face`. Regression tests lock the vertex-order
matrix, the downward `(−X, +Y)` matrix, and a 10-inch tile's 5× scale.

### Added — C++: named dictionaries on `CLayer`

`SkpBuilder::add_layer` now accepts `LayerOptions::extra_dictionaries` and
writes them as `CAttributeNamed` records on the layer. `parse()` copies
every named dictionary on a legacy `CLayer` onto
`Layer::attribute_dictionaries` (string maps, same contract as
`Instance::attribute_dictionaries`). The reader does not special-case
dictionary names. VFF layers still have no attribute slot, so this is
empty there. `edit()` replays the dictionaries so a round-trip through
the writer keeps them.

### Added — Read a `.frag` file back (TypeScript, .NET, Dart, C++) - all 5 languages now

Ports Python's `from_fragments()`/`read()` to TypeScript (`fromFragments()`,
#362), .NET (`FragmentsExport.FromFragments()`/`ReadFragments()`, #363),
Dart (`fromFragments()`/`readFragments()`, same package as the writer, #364),
and C++ (`openskp::from_fragments()`/`read_fragments()`, #365) - closing out
the last remaining cross-language gap tracked since the 1.3.0 synchronized
release. Materials, shell/big-shell geometry (including the multi-shell case
for oversized primitives), per-item name/guid/layer, and the
spatial-structure tree - matching Python's own known gaps exactly
(`positionMm`/`properties`/`attributeDictionaries` left at defaults, no
UVs/stored normals, only `RepresentationClass.SHELL` read), not
independently improved on. Verified via self-round-trip for all four (basic
scene, both wire formats, real guids/`layer_hidden`, the multi-shell read
path) - not yet tested against a real externally-produced `.frag` file the
way Python's own read side was. See
[docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md).

### Fixed — Dart: odd material counts silently corrupted the Fragments materials vector

Found while adding Dart's Fragments reader above - nothing previously read
the materials vector back, so this went undetected. `Material` (6 bytes:
r/g/b/a + renderedFaces + stroke) is the only struct in the Fragments schema
whose size isn't a multiple of 4 bytes; `package:flat_buffers`'s
`writeListOfStructs`+`endStructVector` writes struct elements first and the
length-prefix uint32 last, so aligning that final uint32 write can insert
padding between the length prefix and element 0 - invisible for every other
struct type in this schema (all already 4-byte multiples regardless of
count), but a real, silent corruption whenever the material count was odd
- any real file with an odd number of distinct materials would have been
affected, though export-only consumers (the only ones that existed before
this fix) never noticed since nothing decoded the bytes back to check.
Fixed by pre-padding to the correct alignment before the elements are
written, closing the gap; regression test confirmed to fail without the fix
and pass with it.

### Fixed — C++: dangling-reference bug in the new Fragments JSON parser

Found while writing C++'s Fragments reader above, in the new code itself
rather than something pre-existing: `MinimalJsonParser` (a small
dependency-free JSON reader, needed since this package takes on no JSON
library beyond FlatBuffers/miniz) stored its input as a `const
std::string&` member. The metadata-parsing call site passed
`model->metadata()->str()` directly - a temporary `std::string` returned
by value - which is destroyed at the end of that full expression, the
instant the constructor returns; a reference *member* (unlike a local
`const std::string&` variable) does nothing to extend a temporary's
lifetime. Every subsequent read through that dangling reference was
undefined behavior, which manifested here as `layer_hidden` silently
coming back empty instead of crashing outright - exactly the kind of UB
that doesn't reliably announce itself. Caught by the real round-trip
test for that exact field, not by inspection. Fixed by having the parser
own a copy (`std::string`, constructed by value and moved in) instead of
referencing the caller's.

## [1.3.0] — 2026-09-18 — synchronized release, all 5 languages

> **Same version number across all 5 languages, not identical capability.**
> This release folds `preview-python-v1.3.2` and `preview-cpp-v1.3.1` into
> real, published `python-v1.3.0`/`cpp-v1.3.0` releases as-is — Python and
> C++ carry real capability (Fragments reading, loose-edge/curve support,
> IFC curve annotations, legacy pages/scenes reading) that TypeScript,
> .NET, and Dart do not yet have. Rather than hold that already-tested work
> back purely to keep every language byte-for-byte equal, it ships now,
> honestly tracked as still-open in
> [docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md) and
> [issue #285](https://github.com/iamahsanmehmood/openskp/issues/285)
> rather than silently implied as closed by the shared version number.
> Everything below the sections tagged Python-only/C++-only IS aligned
> across all 5 languages, verified directly against each language's
> current `main` source (not just commit messages) before release.

### Fixed — Fragments export crash on shells with more than 65535 triangles (all 5 languages)

A single Fragments "shell" (triangulated mesh) can't exceed 65,535
triangles in the real format - none of the 5 exporters split an oversized
one, so a sufficiently large, densely-triangulated mesh crashed the
export outright (Python: a loud `TypeError`; C++/TypeScript/.NET/Dart:
silent index truncation/wrap, a worse failure mode with no error at all).
Fixed identically across all 5 by splitting an oversized primitive's
triangles into multiple shells, each an additional Fragments Sample
referencing the same item/material/transform. Python #355, .NET #356,
TypeScript #357, Dart #358, C++ #359.

### Added — Writer support for section planes, dimensions, and leader text (all 5 languages)

Section planes, linear dimensions with leader text, and construction
lines/points are now writable from all 5 languages, not just readable.
C++ #351, TypeScript #349, .NET #348, Dart #350.

### Fixed — Construction line/point reader discarding parsed geometry (TypeScript, .NET, Dart)

TypeScript #353, .NET #352, Dart #354.

### Fixed — Overlapping face holes triangulated to an arbitrary, undefined triangle count (all 5 languages, #285)

See the detailed root-cause writeup below (Python/.NET sections) - a real
fixture with two overlapping circular holes had no well-defined
triangulation; each independent earcut implementation now detects real
hole-hole overlap and resolves it to a well-defined boundary before
triangulating. C++ #343, TypeScript #340, Dart #341.

### Added — Multiple attribute dictionaries, VFF per-layer-hidden flag, real per-instance GUID/name-resolution Fragments export (all 5 languages)

Every attribute dictionary an instance carries is now exposed (not just
SketchUp's own `dynamic_attributes`), the real per-layer visibility flag
is read from VFF (2021+) files, and Fragments export uses real
per-instance GUIDs/name-resolution/layer-hidden state at full
cross-language parity. TypeScript #329/#332/#335/#338, .NET
#328/#331/#334/#337, Dart #330/#333/#336/#339, C++ (folded into its own
preview cycle, see below).

### Added — Loose-edge grouping/layer on the public typed model (`Edge.layer`, `Edge.curve_id`, `Face.layer`, `loose_edge_runs()`)

**Python-only.** TypeScript/.NET/Dart don't have this on the typed model,
or the underlying edge-layer/curve-grouping read at all. C++ doesn't
either, outside its own preview cycle. Tracked in
[#285](https://github.com/iamahsanmehmood/openskp/issues/285). (`Edge.layer`, `Edge.curve_id`, `Face.layer`, `loose_edge_runs()`)

`SkpFile.parse()`'s typed `Definition`/`Edge`/`Face` model had no way to read a face's or edge's own layer, or SketchUp's own `Edge#curve` grouping - only `build_scene()`/`build_instanced_scene()` could reach that data, and only internally, since both bake it straight into triangulated mesh output. A consumer building real B-rep geometry rather than a render mesh (exactly what the FreeCAD addon needs for loose-edge/structural-framing import) had no way to get there at all.

Added `Edge.layer`/`Edge.curve_id` and `Face.layer` (all `Optional[int]`, `None` when the file has no override), and a new public `openskp.loose_edge_runs(definition)` function that groups a definition's loose edges (edges no face uses) into ordered `(edge_ids, vertex_ids, closed)` runs - the same file-driven grouping `build_scene()`'s `curve_sets` and `build_instanced_scene()`'s `curve_resources` already use, now exposed for typed-model consumers directly, returning raw ids rather than baked/triangulated coordinates.

Also exports `InstancedCurveResource`/`LocalCurve` from the package's top level (`import openskp`) - added alongside `build_instanced_scene()`'s curve-resource support earlier but never actually added to `__init__.py`'s public exports.

Verified by cross-validating against `build_instanced_scene()`'s own (already-tested) `curve_resources` on every fixture on hand: the same run count, in the same order, with matching coordinates, comes out of both the baked-mesh path and this new raw-typed-model path for the same definition.

Python-only. TypeScript/.NET/Dart/C++ don't have this on the typed model, or the underlying edge-layer/curve-grouping read at all - tracked with the rest in [#285](https://github.com/iamahsanmehmood/openskp/issues/285).

### Added — Loose-edge/curve support in `build_instanced_scene()` (structural framing, light-gauge steel)

`build_scene()` gained loose-edge curve sets in the entry below (openskp#316) - `build_instanced_scene()` had no equivalent at all, so a definition made entirely of loose edges (a light-gauge-steel or timber-framing member drawn as a construction line rather than a solid - exactly how a structural model routinely represents studs, king studs, header jack studs) contributed nothing to the instanced scene whatsoever. Found by a real user testing the [Blender addon](https://github.com/iamahsanmehmood/blender-openskp) against a real structural-framing file: 93 of the file's 145 definitions were entirely or partly loose-edge, invisible on import.

Two new types mirror the existing mesh-resource shape: `InstancedCurveResource` (a definition's loose-edge runs, local space, built once) and `LocalCurve` (one run's points/closed flag/layer/arc), referenced from `InstancedNode.curve_resource_id` the same way `mesh_resource_id` already works. The underlying curve-chaining and analytic-arc-recovery logic (`_order_curve`/`_chain_loose_edges`/`_solve_run_arc`) was extracted from `scene.py` into a new internal `_curves.py` module rather than duplicated - both paths need the exact same math, none of it baked-vs-instanced-specific.

Verified against real fixture files by cross-validating both code paths against each other: flattening the instanced output (composing node transforms) has to reproduce `build_scene()`'s own `curve_sets` exactly, on every fixture on hand (`test_reproduces_build_scenes_curve_sets`), the same strategy the existing triangle-equivalence test already uses. That cross-check caught a real bug before it shipped: a definition with BOTH faces and loose edges resolved the loose edges' fallback layer from the *calling instance's* inherited layer instead of the definition's own dominant face layer (scene.py's `instantiate()` reassigns its local `parent_layer` from the definition's own faces before its loose-edge block runs - a step this port initially missed). Confirmed on `gondola_v20.skp`: run 12 onward resolved `'Layer0'` where the baked path correctly resolved `'Gondulas Laterais'`, fixed, then re-verified point-for-point across all fixtures.

Python-only. TypeScript/.NET/Dart/C++ have neither `build_instanced_scene()`'s curve support nor `build_scene()`'s (from #316) - tracked in [#285](https://github.com/iamahsanmehmood/openskp/issues/285).

### Added — Curve-only models reach the IFC: loose-edge runs as `IfcAnnotation`, proven arcs as `IfcIndexedPolyCurve`

A drawing-style model - a facade elevation, a section outline - is loose edges only, with no faces anywhere. `build_scene()` had nothing to bake, so the IFC export came out as a spatial skeleton with no elements in it at all: real line work, present in the file, absent from the output.

Both places the information was dropped are fixed. `legacy.py` and `_core.py` now surface four values they were reading and then discarding: the edge's own layer (VFF `D207`, the classic drawbase - the *only* layer signal a curve-only model carries, since it has no faces to carry one), the file's own `Edge#curve` grouping (`BB0B`, the classic `CCurve` pointer), the 14 doubles of a classic `CArcCurve` (center, normal, x-axis, start, end, y-axis), and each face's own layer - the classic walker parsed the face drawbase and copied only material/hidden out of it, so every face arrived on whichever layer it happened to inherit. `scene.py` chains loose edges into world-space runs along the file's own curves rather than by a vertex-adjacency heuristic, and `export/ifc.py` writes each run as an `IfcAnnotation` holding an `IfcGeometricCurveSet` in an `Annotation` sub-context, with the layer assignment carrying the curve, so the layer the author drew on survives into the file.

A run that is provably one whole circular arc stays an arc instead of its tessellation. Three things have to hold before a run is called one - it is the entire curve, its frame is a circle and not an ellipse (`|normal × x_axis - y_axis|` within tolerance), and every vertex lies on that circle - and the result goes out as an `IfcIndexedPolyCurve` with `IfcArcIndex` segments. A run that fails any of the three keeps the chords the file stores; the real case is gondola's 16 non-uniformly-scaled arc frames out of 30, which are genuinely elliptical. That is a floor rather than a gap: IFC4 has no elliptical-arc expression in this shape, so the chords are the file's own evidence, and inventing something else would be worse than keeping them.

The extra geometry is opt-out via `build_scene(include_curve_sets=False)`, measured at +5.7% of the IFC on one model carrying both solids and curves. On a curve-only model there is nothing to opt out of - the curve sets are the entire content.

Known limit, asserted in the tests rather than left implicit: a closed full turn goes out as two half-turn segments, and a run whose arc cannot be closed that way is conservatively left as chords rather than guessed at.

Python-only. TypeScript/.NET/Dart/C++ have neither these reads nor the annotation path - no `IfcAnnotation`, no `IfcArcIndex`, no edge-layer surfacing in any of the four - tracked with the rest in [#285](https://github.com/iamahsanmehmood/openskp/issues/285).

### Fixed — Python: the IFC4 writer emitted STEP that a conforming reader rejects (360 problems across 10 files → 0)

Four independent defects, each found by reading what a real reader said about a real export rather than by guessing, and each verified afterwards against `ifcopenshell` 0.8.5 `validate(express_rules=True)`, which type-checks every attribute against the schema. Re-exporting the same ten files with the four fixes reverted and then in place gives 360 problems → 0.

- **Non-ASCII text went out as raw UTF-8.** ISO 10303-21's default character set is ISO 8859-1, so anything outside it has to be escaped as `\X2\<UTF-16BE uppercase hex>\X0\`. A real model with Chinese element names (楼梯间, 楼板, 外墙…) exported 35 raw non-ASCII characters and 0 escapes before, 0 and 19 after. The trap is that nothing complains: `ifcopenshell` opens the file happily and silently drops the characters, so the names come back missing their text and no diagnostic anywhere says so.
- **`.TRUE.`/`.FALSE.` are IFC2x spellings** - IFC4 is `.T.`/`.F.`. Same class of error in two more places: `.READWRITE.` is not a valid `IfcChangeActionEnum` (`NOCHANGE` is), and `.STERADIANUNIT.` is not a valid `IfcUnitEnum` (`SOLIDANGLEUNIT` is - the *unit name* stays `.STERADIAN.`). These two spellings put at least two problems into every one of the ten files.
- **Every product line was written with 9 attributes.** IFC entity types do not share one attribute count - `IfcDoor` declares 13, `IfcWall` 9 - so shorter types were over-long and longer ones lost their trailing attributes. `export/ifc_attr_counts.json` now carries the count per type, generated from the schema rather than typed by hand.
- **`IfcTriangulatedFaceSet.Closed` was a hardcoded claim.** It is now computed: coordinates welded at 6dp, then every undirected edge has to be used by exactly two triangles. A mesh with a boundary is reported open, as is one with an edge used three times; the previous value asserted closure about meshes that were not closed.

The same class of silent failure bit the arc work above, and is worth recording because it is exactly how a writer's bug survives: `IfcArcIndex` is a *defined type*, not an entity, so a standalone `#n=IFCARCINDEX(...)` line is a syntax error - and `ifcopenshell` 0.8.5 answers a syntax error by truncating the file at that line without a word, its `validate()` still reporting "0 problems", because the entities it never read cannot be wrong. The segment is therefore emitted inline, and a test opens the file with an actual reader and counts what came back.

Python-only, and all four are worth checking in the other four ports' IFC writers - tracked in [#285](https://github.com/iamahsanmehmood/openskp/issues/285).

### Fixed — Overlapping face holes triangulated to an arbitrary, undefined triangle count (#285)

Root-caused the ".NET vs Python triangle/vertex-count divergence on a real file" item: a real fixture (`Untitled.skp`) has faces with two circular holes close enough together (centers 0.33" apart, radius 0.69" each — evidently one slotted/oval cutout recorded as two overlapping full circles) that they genuinely overlap. Feeding two overlapping rings to a hole-based earcut triangulator is undefined - there's no single well-defined triangulation of self-intersecting boundary input, so this project's own `mapbox_earcut` call and the independently-implemented .NET port each picked *some* triangle count for it, never the same one. It was never a case of one implementation needing to copy the other's number; neither was computing anything well-defined.

**Python**: `build_scene()`/`buildInstancedScene()` now detect real hole-hole overlap (a shared boundary edge/point - a normal, common pattern - does not count; only genuine shared area does) and replace the overlapping holes with the boundary of their `shapely` union before triangulating, restoring a normal, well-defined hole shape. Verified against the geometric invariant that a valid triangulation of a polygon with h holes and n total boundary vertices always has exactly n - 2 + 2h triangles, and independently against the closed-form circle-circle intersection area formula. A no-op for the overwhelming common case of genuinely disjoint holes (confirmed: every other real fixture's scene-bake output is byte-for-byte unchanged).

A first version of this fix computed the merged hole boundary correctly but added its new (synthetic, intersection-derived) vertices to a local copy of the vertex lookup instead of the shared dict the mesh-builder actually reads positions from - every triangle touching the merged hole boundary was silently dropped downstream (masked on the real fixture by an ID collision that let stale, unrelated vertex data through instead of erroring outright, which is what made this so easy to miss - a topology-only invariant check on the triangle *count* alone still passed, since 0 triangles trivially satisfies `n - 2 + 2h` for n=0). Caught by adding an independent closed-form area check and fixed before publishing this note.

**.NET**: ported separately (`Triangulator.cs`), using a different strategy to avoid adding this package's first-ever external dependency - only when real hole overlap is detected, triangulates the outer boundary alone and discards any resulting triangle whose centroid falls inside any hole (the same "triangulate then filter" approach this project's own Python port used before its earcut migration). Produces a topologically-correct but not byte-identical result to Python's clean union-boundary approach (a coarser cut exactly at the hole boundary) - verified independently against the same closed-form area formula, not against Python's specific triangle count, since there's no single "correct" triangle-for-triangle answer for degenerate input, only a correct *area*.

TypeScript/Dart/C++ not yet ported - each has its own independent earcut wrapper needing the same overlap-detection treatment; tracked in [issue #285](https://github.com/iamahsanmehmood/openskp/issues/285).

### Fixed — Python: pre-2014 legacy files could silently drop most of the root scene, or crash deep in a nested definition (#284)

`_read_instance`'s trailing-GUID read for `CComponentInstance`/`CGroup` was gated on the class's own reported `schema` number (`schema >= 5` implies a GUID), which doesn't hold: a v7 file's `CComponentInstance` reports schema 6 - well above that threshold - yet has no GUID at all. Forcing the 16-byte read anyway silently consumed bytes belonging to the start of the next sibling entity's own tag. Two symptoms turned out to share this one cause: a `"class-ref to non-class slot N (CAttributeNamed)"` crash deep inside a nested `CComponentDefinition` (the originally-reported bug), and - more dangerous, since it never raised - the root-level entity list's own over-declared-count tolerance silently swallowing the resulting corruption and truncating a real scene from 10+ root instances down to 1 with no error at all. Root-caused with a byte-level trace on a real V7 file (not committed, private project content) and fixed by gating the GUID read on the file's own version number instead of schema, then re-verified byte-for-byte against V7/V8/2013 real files and a clean synthetic fixture pair. `is_legacy` detection, `expected a string record` (v3), `texture object is not a dib` (v4), and `definition list misaligned` (v6) remain separate, unrelated pre-existing bugs, still open.

### Added — Web viewer: WASM fast-preview path for files too large for the pure-JS parser

`examples/web-viewer` bundles the C++ engine's WASM build (`wasm/openskp.js`/`openskp.wasm`) and offers it as an additional option on the existing large-file warning dialog - "Load fast preview (WASM)" alongside "Load anyway" and "Cancel". It hands the raw bytes to the native parser and renders the GLB it returns via Three.js's `GLTFLoader`, trading away layers, the properties inspector, and every export format (`parseSkpToGLB()`'s return value carries none of that metadata) for a load that actually finishes instead of freezing the tab.

Verified on a real 41MB production file that the existing pure-JS path cannot load at all (`Array buffer allocation failed` partway through parsing, a real, reproducible failure - not a synthetic edge case): the WASM path loaded it successfully in 14.9s (1,497,547 faces, 2,696 mesh resources, 32 materials), rendered correctly. Confirmed the existing full-featured path is unaffected for files under the warning threshold.

### Fixed — Web viewer: zooming out on a large model could clip the whole scene into nothing

The camera's near/far clipping planes (`0.1`/`1000`) and OrbitControls' zoom distance were fixed constants sized for the small default sample model, with no `maxDistance` limit at all. A real building-scale model comfortably exceeds a 1000-unit far plane, so zooming out past that distance clipped the entire scene - it just vanished, with nothing to indicate why. `zoomToFit()` now computes near/far and `controls.minDistance`/`maxDistance` fresh from the loaded model's own bounding box on every load (also rescales fog density along with the far plane, so a large model doesn't fog out immediately either). Verified across a wide zoom range on a real 165MB production model: no clipping artifacts zoomed in close, and zooming out to the new (bounded) maximum keeps the model visible - small, correctly, at that distance - rather than clipped away. Confirmed the small default sample model's appearance is unaffected.

### Fixed — `to_instanced_glb()` was accidentally quadratic in mesh-resource count (not a WASM-specific issue)

`make_model()`'s shared binary buffer was grown via `append_values()`
calling `buffer.reserve(buffer.size() + delta)` once per primitive per
attribute array (positions/normals/uvs/indices) - `std::vector::reserve()`
has no obligation to over-allocate beyond what's asked, so a size that only
ever grows by "just enough" forces a full reallocation-and-copy of
everything appended so far, every single call. On a scene with many mesh
resources this turned amortized-O(1) appends into O(resource count²)
copying - **39,016ms → 485ms (an 80x speedup) at 10,000 resources, and
713s → 12.6s (56.6x) at 65,000**, real numbers from a synthetic 125MB file,
fixed by reserving the true final buffer size once, upfront (byte-identical
output, confirmed on the same file before/after).

This corrects a wrong conclusion from the memory-ceiling fix entry just
below: profiling (not just black-box timing) found the real hot path was
`to_instanced_glb()` itself, not the legacy parser - the earlier "WASM is
12-13x slower than native" claim compared WASM's full parse+build+GLB
pipeline against a native benchmark that never called `to_instanced_glb()`
at all. Once compared correctly, this bug affected native and WASM
equally; there was no WASM-specific slowdown. See
[issue #305](https://github.com/iamahsanmehmood/openskp/issues/305) for
the full corrected investigation.

### Fixed — C++ WASM build hit an internal memory ceiling well below what a browser tab actually allows

The `OPENSKP_BUILD_WASM` target set `-sALLOW_MEMORY_GROWTH=1` with no explicit
`-sMAXIMUM_MEMORY`. Without one, the WASM heap hit an internal allocation
failure - caught generically and surfaced as a misleading `legacy .skp parse
failed` error, with the real exception type lost - well before a browser's
own ~4GB ceiling would actually be reached. Confirmed directly: a synthetic
125MB file with 65,000 component definitions failed outright under the old
config; adding an explicit `-sMAXIMUM_MEMORY=4GB` (plus a 256MB
`-sINITIAL_MEMORY` to avoid repeated grow-and-copy on real files) removed the
failure. See [issue #305](https://github.com/iamahsanmehmood/openskp/issues/305)
for the fuller investigation, including a separate, still-open WASM-vs-native
performance gap this fix does not address.

### Fixed — Cross-language codegen textured material round-trip

`to_*_code()` now preserves both `applied_width` and material `opacity` when regenerating textured materials across all 5 language ports (Python, TypeScript, .NET, Dart, C++).

### Changed — TypeScript writer memory

`ArchiveWriter` keeps the archive in a growable `Uint8Array` instead of a
`number[]`, and `SkpBuilder.toBytes()` assembles the file into one exact-size
buffer instead of a second `number[]` plus a final copy. A `number[]` costs
about 9 bytes of heap per file byte, so a 62 MB write peaked at ~2.1 GB of
transient heap and took a browser tab down; it now peaks at ~0.2 GB. Output is
byte-identical. No public API change (`_internal.GrowableBytes` is exposed for
tests).

## [preview-cpp-v1.3.0] — 2026-09-10 — C++ only, GitHub-only pre-release

> **Folded into the real [1.3.0](#130--2026-09-18--synchronized-release-all-5-languages)
> release above** (2026-09-18), as-is - not held back for cross-language
> parity, which is instead tracked honestly in
> [docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md) and
> [issue #285](https://github.com/iamahsanmehmood/openskp/issues/285).

### Added — C++: Direct SketchUp → Fragments (.frag) export

New `openskp::to_fragments()` / `openskp::export_fragments()`
(`fragments_export.cpp`), porting Python's `openskp.export.fragments`
line-for-line: real nested spatial hierarchy, per-item GUIDs (the source
file's real per-instance SketchUp GUID on VFF/2021+ files, a stable
synthetic one otherwise), non-unit scale/mirrored instances baked into
geometry. Verified against the real `@thatopen/fragments` runtime, not just
this project's own reader — including two real production files (2,239 and
14,694 items), both with every GUID confirmed distinct and non-empty and
`mesh_resources` counts matching Python's own output on the same files
exactly (987/987 and 9,614/9,614).

Roughly 5-9x faster end to end than the equivalent Python pipeline on the
same real files (parse + scene build + export): ~9.6s vs ~84s on a 14MB
file, ~97s vs ~500s on a 173MB file.

**Known gaps, stated honestly:**
- Attribute dictionary values decode as strings only — no `Point3d`/
  `Vector3d`/`Length`/nested-list support, matching this port's existing
  string-only property handling elsewhere. See
  [LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md).
- Same Fragments-format caveats as Python's own implementation: no native
  per-layer visibility field (carried via a `Model.metadata` JSON sidecar
  instead), `Model.guid` unpopulated.

### Added — C++: multiple attribute dictionaries per entity

`Instance::attribute_dictionaries` / `InstancedNode::attribute_dictionaries`
now expose every attribute dictionary an instance carries, keyed by the
dictionary's own declared name — not just SketchUp's own
`dynamic_attributes`. Fixes a real bug found while building the Fragments
port: the previous single-dictionary attribute reader flattened every
dictionary's entries into one map regardless of source, so a third-party
plugin's own dictionary (e.g. a steel-detailing tool's own named
dictionary) silently mixed into `Instance::properties`, and the baked
(`build_scene`) name-resolution path had no attribute-dict-override
fallback at all. Both `instanced_scene.cpp` and `scene.cpp` now resolve
display names the same way Python's `instanced_scene.py`/`scene.py` do:
attribute-dict override → instance's own name → definition's own name
(unless auto-generated) → internal index fallback.

### Fixed — C++: 4 correctness issues in IFC export

Ports Python's `1.3.0` IFC fixes to `ifc_export.cpp`, verified against a
real production file (steel-detailing plugin data included) as well as
new unit tests mirroring Python's own (`packages/python/tests/test_ifc.py`).

- **Units and axis convention** — `to_ifc()`/`export_ifc()` always declared
  the length unit as millimetres but defaulted their coordinate scale to
  `METRES_TO_INCHES` — every coordinate was written inch-scaled but
  labeled millimetre, off by ~25.4x in any IFC consumer that respects the
  unit declaration. Default scale is now `METRES_TO_MM` (1000.0). Vertex
  positions (baked in glTF's Y-up convention for GLB export) are now
  converted back to IFC/SketchUp's Z-up convention instead of being
  written through raw — the previous behavior exported buildings rotated
  ~90 degrees and mirrored.
- **Real instance names and layer visibility** — elements were named
  after `GlbPrimitive::geom_name` (an internal mesh-lookup key, e.g.
  `"mesh_3115_ROOT__Component_6205261_Layer0"`) instead of the real
  SketchUp instance name. Now uses `MeshMetadata::name`. Also switches
  the IFC layer assignment from `IFCPRESENTATIONLAYERASSIGNMENT` to
  `IFCPRESENTATIONLAYERWITHSTYLE`, which can actually carry a layer's
  on/off state (`LayerOn`) — new `Scene::layer_hidden` field, threaded
  through from the parser's existing per-layer hidden state (legacy
  pre-2021 files only; VFF files always read visible here, a separate,
  open gap — see [LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md)).
- **Plugin attribute dictionaries surfaced as element names and IFC
  properties** — `build_scene()` (`scene.cpp`) gained the same
  attribute-dict-override name-resolution fallback `instanced_scene.cpp`
  already had, plus a deferred mesh backfill mechanism (mirroring
  Python's `path_updates`) so each mesh's real per-instance name,
  properties, and attribute dictionaries are known by the time `to_ifc()`
  reads them — new `MeshMetadata::attribute_dictionaries` /
  `InstanceNode::attribute_dictionaries` fields. Each dictionary becomes
  its own `Pset_<dict-name>` in IFC output, separate from
  `Pset_CustomProperties`. This also closes a pre-existing, previously
  documented gap: `mesh_index[...].properties` was never populated at
  all in the C++ baked path before this fix.
- **Opt-in full-path keyword classification** — `classify_element()`/
  `to_ifc()`/`export_ifc()` gain `classify_using_full_path` (default
  `false`, so existing callers see no behavior change): when a name/layer
  match both miss, fall back to matching the full ancestor-path string.

Also fixes a latent bug this work surfaced: `dxf_export.hpp` and
`ifc_export.hpp` each declared their own `METRES_TO_INCHES` constant in
the same `openskp` namespace — a redefinition error in any translation
unit including both. Moved to a single definition in `model.hpp`. The
`openskp.hpp` umbrella header was also missing `fragments_export.hpp`
and `ifc_export.hpp` entirely — both now included.

### Added — C++: read the real per-layer hidden flag from VFF (2021+) files

Ports Python's VFF layer-hidden fix to `geometry.cpp`'s `collect_layers()`.
VFF-format files previously derived a layer's visibility only from
`Layer_<name>`-prefixed materials, which carry no hidden/visible bit of
their own — every VFF layer's hidden state silently defaulted to visible
regardless of the file's actual Tags panel state, which also meant the
IFC exporter's `IFCPRESENTATIONLAYERWITHSTYLE.LayerOn` (above) always
reported visible for VFF files.

The real flag lives right alongside the already-parsed layer id/name:
each layer's `8C3C` node carries an `8E3C` single-byte sibling (`1` =
hidden, `0` = visible). Verified against two real production files: the
same cladding/sheeting-layer + label-layer hidden pattern Python found
on its own file showed up independently on a different file here (5 of
30 layers correctly flagged hidden, all cladding/sheeting/label layers).
3 new unit tests exercise `collect_layers()` directly against hand-built
TLV node trees.

### Fixed — C++: `model.layers` now in source-file order, not alphabetical

`RawParsed::layer_colors` is a `std::map` (sorted by key), so every
consumer of `model.layers` previously saw layers alphabetized rather
than in the order they actually appear in the source file (material.xml
archive-entry order for VFF, slot-scan order for legacy) - Python's own
`layer_colors` is a plain dict, which preserves insertion order
natively, so this was C++-only behavior, not a cross-language
difference in the underlying data. New `RawParsed::layer_order`
(a `std::vector<std::string>`, populated at every layer-insertion site
in `core.cpp`/`legacy.cpp`) is what `model.cpp`'s layer-building loop
now iterates. Verified byte-for-byte identical order to Python's own
output on the same real production file (30 layers, non-alphabetical).

### Added — C++: read pages/scenes for legacy (pre-2021) files

Ports Python's `legacy._scan_pages` (narrow scope) to `legacy.cpp`'s new
`scan_pages_for_layers`. Legacy (pre-2021 MFC) `.skp` files had no page/
scene reading code at all in C++ - `SkpModel.pages` was only ever
populated for the VFF path, matching a gap Python itself only closed
recently.

CViewPage's full record also embeds a camera, an optional thumbnail, a
font, and (for any of several independently-optional capture flags
beyond hidden-layers) an entire Style sub-object of undocumented size.
Scoped down deliberately, matching Python exactly: only the flag
combination capturing nothing, or only hidden-layers, is supported;
anything else is silently skipped rather than guessed at, so an
unsupported page is simply absent from `model.pages` instead of
producing wrong data. Runs as an independent scan over the file tail
(from where the main entity walk stops) rather than part of the
sequential archive read, to avoid needing to fully bound each page's
opaque tail.

Also exposes `LegacySlotEntry`/`LegacySlotTable`/`scan_pages_for_layers`
via `internal.hpp` (`struct V` moved out of `legacy.cpp`'s own anonymous
namespace to make this possible without duplicating it) so this feature
is unit-testable the same way VFF's `parse_pages`/`parse_dimensions`
already are - previously, legacy.cpp's internals were only reachable
through real fixture files. 2 new unit tests exercise
`scan_pages_for_layers` directly against hand-built byte records
mirroring Python's own `test_scan_pages_legacy_synthetic` test exactly
(three candidate pages, one with an unsupported flag combination
correctly rejected).

**Known gap, stated honestly:** not exercised against a real file that
actually contains a legacy scene - none of the committed fixtures or
the real production files available while building this had one (5
real files smoke-tested: no crash, no false positives, all correctly
report zero pages since none of them have any). Ground truth for the
byte layout itself was already established by Python's own
implementation, ground-truthed against real v17-native SketchUp saves;
this port carries that over faithfully rather than re-deriving it.

### Added — C++: read construction lines/points (legacy only)

Ports Python's `legacy._read_constructionline`/`_read_constructionpoint`
reading side to `legacy.cpp` (writer/`create.py`'s side is out of scope
here, per this round's own priority - see `docs/LANGUAGE_PARITY.md`'s
still-open "Writer: construction lines/points" row). Both entity types
were already being parsed (needed for archive slot-sync) but their
fields were read and immediately discarded - new `ConstructionLine`/
`ConstructionPoint` model types and `Definition::construction_lines`/
`.construction_points` fields now surface them, matching Python's own
`ConstructionLine`/`ConstructionPoint` dataclasses field-for-field.

A bounded `CConstructionLine` stores a point + normalized direction +
two signed distance parameters along that direction marking the
segment's start/end - translated into the same start/end/direction
shape `Sketchup::ConstructionLine`'s own Ruby API exposes. An unbounded
line uses a large-magnitude sentinel (start/end come back unset,
matching the real API returning `nil`). A `CConstructionPoint` stores
its position plus a second, always-zero 3-double block and a trailing
byte with no corresponding Ruby property - left unexposed, matching
Python exactly.

Verified against a real committed fixture (`capilla_quiroz_v17.skp`): 7
real construction points, every coordinate byte-for-byte identical to
Python's own parse of the same file. No construction lines were
available in any fixture or real production file to verify against -
stated honestly in `docs/LANGUAGE_PARITY.md` rather than glossed over.

### Fixed — `attribute_dictionaries` missing from GLB/JSON metadata export

`json_export.cpp`'s `instance_node_to_json`/`mesh_metadata_to_json`
already had access to `attribute_dictionaries` (correctly resolved by
`build_scene()`, added earlier in this same GitHub-only phase) but never
wrote it into the JSON output — only the IFC exporter surfaced this data
(as `Pset_<dict-name>` properties). Both functions now include an
`attribute_dictionaries` key alongside `properties`, matching the same
fix ported to Python's `export/glb.py`, `export/json_export.py`, and
`export/instanced_glb.py` - see
[§ 1.3.0](#130--2026-09-09--python-only-github-only-pre-release).
Verified against real plugin data on `Untitled.skp` (`steelframer-dict`,
45 entries); full suite green (217/217).

## [preview-python-v1.3.0] — 2026-09-09 — Python only, GitHub-only pre-release

> **Folded into the real [1.3.0](#130--2026-09-18--synchronized-release-all-5-languages)
> release above** (2026-09-18), as-is - not held back for cross-language
> parity, which is instead tracked honestly in
> [docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md). Everything in this
> section is Python-only unless stated otherwise.

### Added — Direct SketchUp → Fragments (.frag) export

New `openskp.export.fragments` module (`to_fragments(scene, *, raw=False)` /
`export(scene, output_path, *, raw=False)`) writes ThatOpen's public
Fragments/FlatBuffers format straight from an `InstancedScene`, with no IFC
intermediate — real nested spatial hierarchy (matching the source file's own
component nesting, not a flat list), IfcImporter-compatible display names,
per-item GUIDs (the source file's real per-instance SketchUp GUID on VFF/2021+
files, a stable synthetic one on legacy files), and non-unit scale/mirrored
instances baked correctly into geometry (Fragments' own `Transform` struct has
no scale field). New optional dependency group: `pip install openskp[fragments]`
(`flatbuffers>=24.0`), vendored FlatBuffers bindings under `_fragments_fb/`.
Verified against the real `@thatopen/fragments` runtime, not just this
project's own reader, including a production-scale real file (12,338 items).

**Known gaps, stated honestly:**
- No other language has this yet. A community TypeScript port is open as
  [PR #276](https://github.com/iamahsanmehmood/openskp/pull/276) but its
  required lint check is currently failing — not mergeable as-is. .NET, Dart,
  and C++ have no Fragments work started at all.
- The Fragments format itself has no native visibility field. Per-layer
  hidden state is carried via a `Model.metadata` JSON sidecar — a convention
  this project defined, not part of the public ThatOpen schema. Any other
  consumer of the `.frag` file needs to know to read it.
- `Model.guid` (the single model-level identifier, distinct from each item's
  own per-instance guid) is still an unpopulated placeholder.

### Changed — Face triangulation: Shapely replaced with earcut

Two-part performance and correctness change to `triangulate_face_3d`:
a convex, hole-free face now triangulates via a direct fan (zero fidelity
change, 10–44% faster on real fixtures); every other face now triangulates
via `mapbox_earcut` instead of Shapely's Delaunay-plus-centroid-containment-
filter approach (42–73% faster on top of the fan fast path). This is also a
real correctness fix, not just speed: Shapely's centroid-containment filter
was found under-covering a real concave 27-vertex face by roughly 10.5% of
its area, confirmed against an independent shoelace-formula ground truth.
New mandatory dependency: `mapbox_earcut>=1.0`.

### Fixed — 4 correctness issues in IFC export

- **Units and axis convention** — coordinates were written inch-scaled but
  labeled as millimetres (~25.4× off), and the axis convention reused
  glTF's Y-up values directly instead of converting to IFC/SketchUp's Z-up
  — a real export came out rotated ~90° and mirrored. Found by diffing
  against SketchUp's own native IFC export.
- **Real instance names and layer visibility** — `to_ifc()` previously named
  elements after internal mesh-lookup keys instead of the real instance
  name, and used `IfcPresentationLayerAssignment` (no on/off state) instead
  of `IfcPresentationLayerWithStyle` (carries `LayerOn`). New
  `Scene.layer_hidden` field. Legacy files now get correct on/off state in
  IFC output; VFF (2021+) files still always report visible in this
  specific export path — the VFF hidden-flag read added below was not yet
  wired into the IFC exporter, tracked as an open follow-up.
- **Plugin attribute dictionaries surfaced as element names and IFC
  properties** — `build_scene`/`build_instanced_scene` now extract every
  attribute dictionary an instance carries (not just `dynamic_attributes`),
  and use `name`/`label`/`code` (priority order) for the display name when
  present. Each dictionary becomes its own `Pset_<dict-name>` in IFC output.
  Targets real steel-detailing plugin data (`fbd-einfo`/`fbd-profile`/
  `fbd-profile-cords`) that previously had no way to reach the exported
  model at all.
- **Opt-in full-path keyword classification** — `classify_element()`/
  `to_ifc()` gain `classify_using_full_path` (default `False`, so existing
  callers see no behavior change): when a name/layer match both miss, fall
  back to matching the full ancestor-path string.

### Added — Read the real per-layer hidden flag from VFF (2021+) files

New `8E3C` single-byte sibling tag read on each layer's `8C3C` node.
Previously VFF layer visibility was inferred only from `Layer_<name>`-
prefixed materials, which carry no hidden bit at all — every VFF layer
always read as visible regardless of its real state in the source file.

### Added — `layer_hidden` in both GLB exporters' metadata sidecars

`export/glb.py` and `export/instanced_glb.py` now surface
`Scene.layer_hidden` / `InstancedScene.layer_hidden` in their `_metadata.json`
output, so a consumer can apply the source file's real default layer
visibility without re-deriving it.

### Added — Read pages/scenes for legacy (pre-2021) files

`legacy._scan_pages` populates `Page.name`/`.hidden_layers` for legacy MFC
files — previously only the VFF (2021+) reader path populated `SkpModel.pages`
at all. Scoped narrowly and deliberately: only pages whose capture flags are
"nothing" or "hidden layers only" are supported; a page with a fuller capture
(camera, style, shadow info — the common case for a hand-arranged scene) is
silently skipped rather than guessed at, so it's simply absent from
`model.pages` instead of producing wrong data.

### Added — Write section planes

`SkpBuilder.add_section_plane(point, normal)`, ground-truthed against real
v17-native SketchUp saves and verified by opening the written file in live
SketchUp (correct plane readback and visual render).

### Added — Read and write construction lines/points

`legacy._read_constructionline`/`_read_constructionpoint` now retain their
fields instead of discarding them (`Definition.construction_lines`/
`.construction_points`); writer gains `add_construction_line`/
`add_construction_point` (root-level only). Ground-truthed against real
SketchUp saves; a missing 4-byte trailer bug (previously rejected by real
SketchUp as "unexpected file format") was found and fixed during that
verification.

### Fixed — large real files could exhaust all available memory or stall for 16+ minutes

Two independent bugs, both confirmed against a real 359MB/95,363-definition
production file that had crashed a 40GB development machine:
- The TLV parser's `iter_top_level_lazy` already streamed ordinary top-level
  records one at a time, but a file whose definitions are nearly all nested
  under one dominant `F901`→`7017`→`7117` wrapper (rather than spread across
  many top-level records) forced the *entire* wrapper's subtree to be
  materialized in memory before any of it could be processed and released.
  Extended the same streaming principle one level deeper via a new
  `_unwrap_definitions_container()` helper.
- `triangulate_face_3d`'s fallback path did an O(V) linear nearest-vertex
  scan per triangle corner, making triangulation of any large, non-trivial
  face effectively O(V²). Replaced with an O(1) reverse-coordinate-lookup
  dict built once per face.

Combined, the real trigger file now completes in ~773s at a peak of ~12.5GB
RSS instead of crashing outright. Fixes
[#264](https://github.com/iamahsanmehmood/openskp/issues/264).

### Fixed — files the writer produced could not be SAVED by SketchUp (Python writer)

Every section's writer (materials, layers, definitions, root geometry) handed out persistent IDs
from 1 again, so a material, a definition and a root instance could all carry pid 1, and the header's
pid counter — a 32-bit field the writer treated as 16-bit — only grew by the material and layer count.
SketchUp loads such a file, renumbers the duplicates, and then `SUModelSaveToFile` fails with
`SU_ERROR_SERIALIZATION` once the model is big enough or a definition happens to come first: a real
7 MB export opened fine in SketchUp Web and every attempt to save it ended in "Save failed". Measured
with the SDK: a 1-face definition followed by a 3-face one is enough. Pids now run in one sequence
across sections, continuing from the scaffold's counter, and the counter is written as the u32 it is,
with the last pid handed out. Real exports of 7 MB and 27 MB re-save through the SDK.

### Added — face-me components in the writer (Python)

`add_component_definition(name, always_faces_camera=True, shadows_face_sun=True)` sets SketchUp's
component-behavior byte the reader already decoded (bit 0 / bit 1 of byte −9 in the definition's
43-byte gap), so a 2D person or cut-out tree written with openskp turns toward the camera in
SketchUp instead of standing still. `openskp.edit` replays a source file's flags when re-saving.

### Fixed — `front_uv`/`back_uv` pins land where SketchUp draws them, on any face and at any applied size (Python writer)

Two defects in the writer's texture positioning, invisible to its own reader tests because every
test square happened to be axis-aligned and every test material 1 inch per tile:

- **Basis.** The per-face matrix was solved in a basis built from the face's *first edge*
  (`points[1] - points[0]`, and the normal crossed with it). Real SketchUp — and this project's own
  reader, calibrated against SDK-authored files — express and invert it in a basis derived from the
  **normal alone** (`U = normalize(Z × n)`, `W = n × U`; `(X, ±Y)` for a horizontal face). The two agree
  exactly when the first edge runs along `Z × n`, which every existing test face did; otherwise the
  texture came out turned by the angle between them. A horizontal face listed from another corner
  arrived in SketchUp rotated 90° or 180°; a curved surface of many small quads, each with its own
  first edge, shattered. `_uv_matrix_for_face` now uses `_face_groups.face_uv_basis`.
- **Scale.** SketchUp stores the matrix in *inches of texture space* and divides by the material's
  applied width/height when it reads a face's UV back (`compute_face_uv` already did the same). The
  pins a caller gives are in tiles of the image, and were fitted as-is, so a material applied at
  2 m per tile (78.74 in) came out 78.74× too big on every positioned face. `add_face` (root and
  definition builders) now scales pins by the applied size recorded at `add_texture_material` time;
  `openskp.edit` and `to_python_code` write the source's real applied size again instead of forcing
  `applied_height=1.0` to dodge the double division.

- **Vertical tolerance and the downward basis (reader and writer).** `face_uv_basis` treated a
  normal as vertical only within 1e-9 of it, and gave a face looking down the basis `(X, −Y)`. Real
  SketchUp, measured with the SDK on faces tilted from 1e-10 to 1e-2 looking up and down, keeps the
  world axes while the sine of the tilt is below 1e-3, and turns the basis 180° for a downward face:
  `(−X, +Y)`. A horizontal face whose stored normal carries float noise, and every underside of a
  model, read back (and were written) turned. `VERTICAL_TOLERANCE = 1e-3` in `_face_groups`.

Measured through the SDK's own `SUMeshHelperGetFrontSTQCoords` (skp2dae) on 11 orientations before and
after; new tests pin the invariant — what you pin is what the reader hands back at that point, on
six orientations and vertex orders, and at applied size 10 — plus a real-SketchUp oracle test for the
rotated vertex order (`TestRealSketchUpOracle`, needs the SDK DLL).

### Fixed — `attribute_dictionaries` missing from GLB/JSON metadata export

Every attribute dictionary an instance carries (not just SketchUp's own
`dynamic_attributes`, which `properties` is scoped to exclusively per
[#254](https://github.com/iamahsanmehmood/openskp/issues/254)) was already
correctly resolved by `build_scene()`/`build_instanced_scene()`, but was
never written into `export/glb.py`, `export/json_export.py`, or
`export/instanced_glb.py`. Only the IFC exporter surfaced this data (as
`Pset_<dict-name>` properties) — a consumer reading GLB/JSON metadata
instead of the derived `.ifc` (e.g. a third-party plugin's own named
dictionary, such as a steel-detailing tool's `steelframer-dict`) silently
never saw it. `_instance_node_to_dict`/`mesh_index` in all three export
modules now include an `attribute_dictionaries` key alongside the existing
`properties` key, keyed by each dictionary's own declared name. Verified
against real plugin data on `Untitled.skp` (`steelframer-dict`, 45
entries); no output shape change for models with no extra dictionaries
(`attribute_dictionaries` is simply `{}`). Same fix ported to C++, see
[§ preview-cpp-v1.3.0](#preview-cpp-v130--2026-09-10--c-only-github-only-pre-release).

### Added — Read a `.frag` file back (`openskp.export.fragments.read`/`from_fragments`)

The mirror of this release's own `to_fragments`/`export`: parses a real
`.frag` file straight into an `InstancedScene`, OpenSKP's 6th input format
alongside `.skp`. Any file works, not just this project's own encoder's
output — ThatOpen's real `IfcImporter` output, or anyone else's — and
rides every other export this project already has (GLB, OBJ, STL, PLY,
DXF, IFC4, JSON, `.skp` itself via the writer) for free, once parsed.

Verified three ways: round-trips this project's own output exactly (world-
space vertex positions across a real `.skp`-derived scene match to the
last bit, not just object/vertex counts); reads a real ThatOpen-produced
production file cleanly (a genuine IFC-derived building, 5,751 nodes /
100,332 vertices, not a synthetic fixture) — re-exporting that file
through this same module and loading the result back through the actual
`@thatopen/fragments` runtime preserves real IFC GUIDs and category
names; and, independently of any pre-existing fixture, converts real IFC
source files (a Revit-exported wall, and a real ~8.6 MB structural model)
through ThatOpen's own actual `IfcImporter` and reads the freshly-produced
`.frag` output straight into an `InstancedScene` — correct spatial
hierarchy, GUIDs, and geometry counts, with `CIRCLE_EXTRUSION` samples
(present in the structural model) skipped with a warning as documented.
A smaller real ThatOpen fixture (MIT-licensed, from their own
`resources/frags/`) is committed at
`tests/fixtures/thatopen_small_test.frag` for CI.

**Known gaps, stated honestly:**
- No UVs or stored vertex normals anywhere in the schema — every
  reconstructed primitive gets an all-zero UV band, and normals are
  rebuilt as flat per-face (correct for a hard-edged shell, not the
  original smooth-shading groups). Not a gap in this reader — the format
  itself never had anywhere to keep either.
- A purely organizational (non-geometry) node's own local transform was
  never serialized on export — only geometry-bearing items' full WORLD
  transforms survive. Reconstructed wrapper nodes get an identity matrix;
  since every geometry leaf's own matrix is its full world transform
  directly, the composed placement is still exactly correct, it just
  can't recover the original per-level transform split.
- `RepresentationClass.CIRCLE_EXTRUSION` (round profiles — rebar, pipes)
  has no reader yet, only `SHELL`. A real `IfcImporter`-produced file can
  contain these; such samples are skipped with a warning, not silently
  misread as shells.

### Fixed — `.frag` reader crashed on real ThatOpen-produced files (wrong shell lookup)

`from_fragments` resolved each sample's geometry via `Representation`'s
own position in the `Representations` vector, treating that position as
the index into `Meshes.Shells`. That's only true of this project's own
writer, which happens to always keep the two equal — `Representation.Id()`
is the actual `Shells` index, and a real ThatOpen `IfcImporter`-produced
file does not keep it equal to the representation's vector position.
Surfaced as an `IndexError` reading a `.frag` file freshly converted from
a real structural IFC model via ThatOpen's own `IfcImporter` (not caught
by any prior test, since every previous fixture — including this
project's own writer's output — happened not to exercise the divergence).
Fixed by following `Representation.Id()`, matching the real reader's own
`meshes.shells(repr.id!, ...)` (`Utils/edit/fetch-functions.ts` in
`@thatopen/fragments`). Regression test patches a representation's
`Id()` in place to diverge from its vector position and confirms the
correct (not merely non-crashing) shell comes back.

## [1.2.0] — 2026-09-04

### Added — Full attribute-dictionary support in the writer, Python; groups gain attributes, all 5 languages

The writer's custom attribute dictionaries (`attributes`/`attribute_dict_name` on
`add_component_definition`, `add_instance`, and `add_face`) previously only accepted `str`/`int`/
`float` values, silently rejected `bool`, and were unavailable on groups at all. Python's writer
now supports every value type the reader already decoded: `None`, `bool`, `int`, `float`, `str`,
new `Point3d`/`Vector3d` wrapper types (a position/direction, distinct from a plain 3-element
array), `Length` (a distance, written distinctly from a plain float), `Timestamp`, and nestable
lists of any of these. An entity can now also carry **multiple** named attribute dictionaries at
once via a new `attribute_dicts=[(name, entries), ...]` parameter alongside the existing
single-dict shorthand. Dictionary names are no longer discarded on read, on both the legacy and
modern (VFF) parsing paths — `Instance.attribute_dictionaries` exposes every dictionary by name
and real (non-stringified) value type, while `Instance.properties` keeps its existing
`dynamic_attributes`-only, stringified view for backward compatibility. A new explicit
`with builder.definitions():` / `with builder.instances():` phase API also improves the error
message when geometry is added in the wrong order relative to material/layer/definition setup.

**Groups can now carry attributes too, in all 5 languages** (`add_group`/`add_group_instance`
gain the same `attributes`/`attribute_dict_name` parameters `add_instance` already had) — a group
only gets a real attribute container when one is actually given, matching how faces already work,
rather than always writing a null pointer as before. Real production files routinely have
attributed groups (SketchUp's own Dynamic Components, and third-party tools that build assemblies
as groups rather than component instances), and previously any attributes attached to a group were
silently discarded on write. TypeScript/.NET/Dart/C++ get this same group-attribute support at
parity with what `add_instance` already offered there (a single dictionary at a time) — the
multi-dictionary `attribute_dicts` list above stays Python-only for now.

### Added — Applied texture size and material opacity, all 5 languages

`add_texture_material`/`write_textured_material` gained `applied_width` (alongside the existing
`applied_height`) — real SketchUp writes a texture's tile size in both axes, and a texture applied
without explicit positioning now carries a real mapping in both dimensions instead of just one.
`add_material`/`add_texture_material` also gained `opacity` (`0.0` fully transparent, `1.0` fully
opaque), round-tripping correctly through the reader's own `Material.transparency` field.
Originally contributed for Python; ported to TypeScript, .NET, Dart, and C++ with matching
behavior in every language.

### Added — SketchUp Image entity writer support (`add_image`), all 5 languages

Places a genuine `CImage` entity — the object SketchUp creates via File → Import → Image — rather
than just a textured face; consumers that give images special billboard/cutout treatment can now
tell the two apart via `Definition.is_image`. Also fixes a matching legacy-reader gap: `CImage`
records were already parsed but never surfaced as placed instances, and `is_image` was hardcoded
`false` for every legacy (pre-2021) file. Along the way, found and fixed a real texture-corruption
bug: `write_textured_material`'s applied-height defaulted to a corrupted internal sentinel value
whenever a caller omitted it, which the read-side UV formula divides by even for an explicitly
pinned mapping — not just default-projected faces as first assumed. The default now correctly
resolves to `1.0` in every language, matching applied width's existing default.

### Added — Writer support for linear dimensions and leader text (Python); VFF scene/dimension parsing ported to all 5 languages

`add_dimension` writes a "free" linear dimension between two explicit points (anchoring a
dimension to specific geometry is not yet supported — tracked as a known follow-up). `add_text`
writes a leader text label anchored at a point, with the label and connecting leader line
positioned in world space, matching how real, human-drawn leader texts are structured (SketchUp's
own SDK-generated texts are screen-space only). Both are Python-only for now. Separately, parsing
of VFF (2021+) scenes ("pages" — name, camera, projection, hidden-layer overrides, surfaced as
`SkpModel.pages`) and linear dimensions (world-space endpoints, resolved through a placed
instance's transform when a dimension is anchored to geometry inside one) is ported from Python to
TypeScript, .NET, Dart, and C++.

### Added — Instancing-preserving scene output, all 5 languages

**Instancing-preserving scene output.** A new `buildInstancedScene()` /
`build_instanced_scene()` / `BuildInstancedScene()` keeps the instancing
SketchUp already recorded, instead of baking it out the way
`buildScene()` does. Each distinct definition is triangulated once, in its
own local space, and every placement becomes a node carrying the transform
that puts it there — so output scales with `unique geometry + instance
transforms` rather than `definition geometry x placement count`. A
companion `toInstancedGLB()` / `to_instanced_glb()` / `ToInstancedGlb()`
writes glTF 2.0/GLB in which many nodes reference one mesh, so a
definition's vertex and index buffers are written once rather than once
per placement — Python's `openskp.export.instanced_glb`, TypeScript's
`toInstancedGLB`, .NET's `InstancedGlbExport.ToInstancedGlb` /
`.ExportInstancedGlb`, Dart's `toInstancedGlb`, and C++'s
`to_instanced_glb` all share the same shape. It landed in TypeScript
first, then was ported to Python, .NET, Dart, and C++ — each cross-checked
against TypeScript's own already-verified output the same way the
SKP-to-code generator below was.

This is lossless instancing preservation, not mesh decimation: no
vertices are removed, merged, quantised or approximated, and no new
dependencies are introduced. The triangles are exactly the ones
`buildScene()` produces. The test suite asserts that directly, by
flattening the instanced result and comparing it against the baked one on
the repository's real `.skp` fixtures, in every language.

On a synthetic scene of one 24-face component repeated 1,000 times
(TypeScript benchmark; the underlying algorithm is identical across
languages), the geometry buffers are 1,000x smaller (3,562 KB to 3.6 KB),
the exported GLB is 48x smaller, and the build is 46x faster. Run
`npm run bench:instanced` in `packages/typescript` to reproduce.

`parseSkp()`/`parse()`, `buildScene()`/`build_scene()` and
`toGLB()`/`export_glb` are unchanged in behaviour, return type and output
in every language. See
[Choosing an API](packages/typescript/README.md#choosing-an-api).

### Added — SKP-to-code generator, all 5 languages

`openskp.to_python_code()` / `toTypeScriptCode()` / `Codegen.ToCSharpCode()`
/ `toDartCode()` / `to_cpp_code()` walks a parsed `SkpModel` and emits
human-readable, re-runnable source that calls that same language's own
writer API to rebuild an equivalent file — a faithful transcript of API
calls, not a serialized dump. Handles materials (solid and textured, with
explicit `front_uv`/`back_uv` pins computed for every textured face, even
ones that originally used default projection), layers, component/group
definitions built in dependency order, faces (holes, auto-triangulation
for near-planar real-world faces), and instances (transform,
instance-level paint, instance-level name — including a genuinely empty
name, which is different from an omitted one). See
[Generating code from a file](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file).

Building and testing this against a real, large file (`jeff.skp`: 2713
definitions, 113643 faces, 2581/2713 painted instances) surfaced three
pre-existing bugs shared by every language's existing
`open_existing`/`edit.*` replay path, fixed there too:

- **Instance-level paint silently dropped.** SketchUp lets you paint a
  whole component/group instance once instead of every internal face;
  every language's replay path never passed the instance's own `material`
  option when rebuilding.
- **Instance names silently replaced.** A genuinely empty stored instance
  name was converted to the writer's "omitted" sentinel before calling
  `add_instance`, defeating the writer's own correct
  name-defaults-to-definition-name fallback and baking in the wrong name.
- **Textured materials replayed corrupted.** Every replay path called
  `add_texture_material` without `applied_height`, leaving in place the
  library's internal corrupted-sentinel default (already fixed in the
  writer itself for `add_image`, but the replay callers were never
  updated).

A fourth bug, found while building the new codegen and then also present
in the existing replay logic: blindly sampling the first 3 vertices for a
UV correspondence can pick a collinear triple on real "flat" geometry,
which the writer's UV solver correctly rejects — fixed via a
non-collinear-triple search helper in both the new codegen and the
existing replay logic.

### Added — TypeScript performance and API surface improvements

- Vertex coordinates now stored in a flat `Float64Array` with an id→index
  mapping instead of `Map<number, [x, y, z]>` — 1.6x lower memory on real
  files, chosen after benchmarking against a sorted-array alternative that
  saved more memory but cost ~35% on the hot lookup path.
- Edge display flags (hidden/soft/smooth) now stored in a `Uint8Array`
  instead of `Map<number, number>` — roughly 30x less memory per edge.
- `isDrawableEdge(edge)` and an opt-in `respectEdgeVisibility` option on
  the scene builders, for consumers who want SketchUp's own
  hidden/soft/smooth edge semantics respected rather than every edge
  drawn.
- GLB export narrows glTF indices to `UNSIGNED_SHORT` where a primitive's
  vertex count allows it (all 266 primitives across this repo's fixtures
  qualify today), instead of always writing 4-byte `UNSIGNED_INT` — about
  8% smaller GLB files, 13% smaller for the instanced exporter. Purely an
  encoding choice at the export boundary; in-memory arrays are unchanged.
- `extractThumbnail(buffer)` returns the preview image already embedded in
  a `.skp` file without parsing geometry; `SkpScene.bounds`/
  `InstancedScene.bounds` expose the model's axis-aligned extent
  (`min`/`max`/`size`/`center`) without sweeping every position by hand.

### Fixed — Six legacy MFC reader gaps found sweeping real engineering files, ported to all 5 languages

Found by a contributor sweeping a round-trip harness over real projects (Python first, then
ported to TypeScript, .NET, Dart, and C++): textured colour-by-layer (`CLayer` can carry a full
texture, not just flat RGBA); `CDimensionLinear`'s trailer read structurally instead of as a fixed
165-byte skip, since each connection-point reference is 2 or 6 bytes depending on where the
archive crosses its own big-tag-escape boundary; forward-tolerant references for `CRelationship`
and text-leader attachments, since annotations routinely serialize before the geometry they label;
a `CImage` reader (previously missing entirely — any legacy file with a dropped-in image was
rejected outright); attribute value types `0x11` (Point3d) and `0x0C` (Length); and the
"burned" store-map-index mechanism itself — SketchUp maps some connection points into the archive's
object table without serializing bytes for them, silently offsetting every later back-reference,
now translated through a dedicated burn-band mechanism rather than shifting already-registered
slots in place (an earlier fix attempt could strand a slot value captured earlier in the same
read). Also includes a self-calibrating trailer width for `CConstructionLine` (varies by SketchUp's
writing build, not cleanly by version) and a v20 layer-list null-separator fix — a real,
previously-miscounted fixture file gained its second layer as a result. Verified on a 186-file real
corpus (up from 0/2 passing on the two originally-failing repro files) and cross-checked
per-language against Python's own parse output on large real files.

### Fixed

- **`CoEdge.orientation` was inverted in several readers.** Documented
  everywhere as `+1` = same direction as the edge, `-1` = reversed, but
  Python, TypeScript, .NET, and Dart passed SketchUp's raw storage bit
  straight through instead (`0`/`1`, the opposite sense) in at least one
  of their two parsing paths. Any consumer following the documented
  contract got backwards orientation. C++ already had this fixed.
- **Legacy Dynamic Component attributes were silently never found.** The
  lookup compared each attribute container's *class name* (always the
  same string) against the dictionary's own name instead of comparing the
  dictionary's actual declared name — the comparison could never succeed,
  so `Instance.properties` silently came back empty on every legacy
  (pre-2021) file that genuinely had Dynamic Component data. Fixed in
  Python, TypeScript, .NET, and Dart; C++ already did this correctly.
- **Material transparency was dropped from glTF/GLB scene export**, in
  every language — exported materials were hardcoded fully opaque with no
  `alphaMode` declared. Translucent materials now export with `BLEND`;
  textured cutout materials (foliage, fences, signage) with `MASK`. .NET's
  fix goes one layer deeper: the legacy binary reader itself was
  discarding the color record's alpha byte during parsing.
- **XML entity decoding in material/style names** (TypeScript, C++) — a
  name containing `&amp;`/`&lt;`/etc. from the file's internal XML
  metadata came through un-decoded.
- **A TLV header-scan off-by-one silently dropped a record whose 6-byte
  header exactly filled the remaining buffer space** — a real, valid
  record, not corrupt data. Present in both the general recursive parser
  and the flat top-level scanner behind lazy iteration over large files,
  in Python, Dart, and .NET (TypeScript and C++ already had the correct
  comparison). Could drop a trailing top-level definition on a real file,
  not just a nested child node.
- **A SketchUp-2020 filler-recovery heuristic ignored its caller's
  plausibility limit** (Python) — every call site shared one hardcoded
  ceiling instead of the tighter, call-site-specific limit every other
  language already used, so byte-garbage could occasionally win the
  search over the correct candidate on a real v20 file.
- **An empty component/group definition name was fabricated into a
  placeholder** (`"Definition123"`/`"Def123"`) on `open_existing()`/
  `to_*_code()` replay, in all 5 languages — SketchUp Groups are
  internally unnamed component definitions, so this is common in real
  files, not an edge case. The definition's real (empty) name now
  survives the round trip unchanged.
- **`classify_element()`'s IFC export only matched keywords against a
  component's own name**, so real files whose components keep SketchUp's
  default names (`Component#109415`) exported as almost entirely generic
  `IfcBuildingElementProxy`, losing semantic typing. Now falls back to the
  layer/tag name when the component name doesn't match anything, and
  accepts an optional custom classifier callback for callers who want
  full control. All 5 languages.
- **Every entry in `Scene.mesh_index` got the same, wrong `name`** — the
  outermost ancestor instance's own name, cascading down to every mesh
  beneath it — instead of each mesh's own, correctly-nested name. Caused
  by matching an instance's properties/name onto `mesh_index` by a
  *substring* of its path rather than an exact match; since a shallow
  instance's path is always a string prefix of every descendant's path
  too, the shallowest instance's write always "won" for its entire
  subtree. Fixed in Python, TypeScript, .NET, and Dart (also a genuine
  performance win for .NET, replacing an O(instances × meshes) scan with
  an O(1)-per-instance lookup — measured at ~73 minutes on a real
  323,856-instance file). C++ never had this bug.
- **A SketchUp-2020 filler-recovery heuristic that only checked a byte's
  low bit could misdetect a value that happened to be a multiple of
  256** — ported from an existing TypeScript fix to .NET, Dart, and C++
  (Python was independently already correct, via a differently-shaped
  fix).
- **GLB export silently merged differently-textured materials that
  happened to average to the same flat color**, and none of Python's,
  .NET's, Dart's, or C++'s GLB writers embedded texture images at all
  (`toGLB()` exported color-only materials even for a textured source
  file) — ported from an existing TypeScript fix to all four.

### Performance

- Python's TLV parser (`_core.parse_tlv_recursive`) no longer builds a
  `dict` per record or copies a leaf's payload bytes eagerly — tag bytes
  are read via a lookup table instead of `.hex().upper()`, and a leaf's
  payload is resolved lazily (only when actually read) and cached. Was
  measured consuming 98% of parse time on a real 305 MB/1644-material
  production file.

### Security

- Bumped `vitest` (1.6.1 → 3.2.7) and `vite-node` (1.6.1 → 6.0.0) in the
  TypeScript package, resolving 6 flagged vulnerabilities (1 critical: the
  Vitest UI server allowed arbitrary file read/execute).

### Changed

- **Python now requires 3.10+** (was 3.9+); 3.9 reached its own upstream
  end-of-life. Existing 3.9 installations are unaffected — `pip`'s
  resolver caps them at the last version that declared 3.9 support; only
  future releases require 3.10+.
- The writer now validates every `material`/`back_material`/`layer`
  argument against handles the same builder actually issued, in all 5
  languages, and raises immediately on a mismatch (e.g. a layer handle
  passed where a material was expected) instead of silently accepting it.
  Found via a real user bug report: a plain argument-order slip produced
  a `.skp` file that round-tripped fine through this library's own reader
  but real SketchUp rejected outright as corrupt.
- Routine dependency maintenance (numpy, Pillow, pytest-cov,
  `typescript-eslint`, eslint).

### Removed

- Dead `packages/python/src/openskp/geometry.py` module — its entire
  geometry-extraction pipeline had zero live callers; the actual live
  path has always been `_core.py`'s separately-named equivalent.

## [1.1.0] — 2026-08-20

**Write support, now in all five languages.** OpenSKP can *create* new
`.skp` files from scratch, not just parse existing ones — a genuine,
from-scratch binary writer for the legacy MFC `CArchive` format (SketchUp
2013–2020), built by inverting the existing reader's own decoding logic
rather than wrapping any SDK. Landed in Python first (previously the
`[Unreleased]` entry on this file); this release ports the identical
feature set — geometry, materials, layers, component definitions and
groups (including nesting), circular/arc curves, freeform polylines,
faces with holes, auto-triangulation, custom attributes, and the
`open_existing()`/edit path — to TypeScript, .NET, Dart, and C++.
TypeScript, .NET, and Dart are each verified byte-identical to Python's
own already-SDK-validated output on the same input; C++ (no local
compiler available in this project's environment) is verified structurally
- every embedded byte constant cross-checked against Python's real
values - plus its own full test suite passing in CI across GCC, Clang,
and MSVC. See [Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) in
the Developer Guide for the full picture and the naming convention each
language follows.

The entry point per language:

| Language | Start building | Edit an existing file |
|---|---|---|
| Python | `openskp.create()` | `openskp.open_existing()` |
| TypeScript | `create()` | `openExisting()` |
| .NET | `SkpCreate.NewFile()` | `SkpEdit.OpenExisting()` |
| Dart | `create()` | `openExisting()` |
| C++ | `openskp::create()` | `openskp::open_existing()` |

Every other method follows each language's own naming convention on top
of the same underlying API shape (`add_face`/`addFace`/`AddFace`,
`add_material`/`addMaterial`/`AddMaterial`, and so on) — see the table in
[Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) for the
complete mapping, including where component-definition scoping differs
(Python's `with` context manager vs. TypeScript/Dart's callback-based
`addComponentDefinition(name, (def) => {...})` vs. .NET's `using`
block vs. C++'s explicit `.close()`).

### Added — writer, ported to TypeScript/.NET/Dart/C++

- `openskp.create()` / `SkpBuilder` — build faces (planar, including
  concave polygons and non-manifold shared edges) directly from vertex
  coordinates, with automatic vertex/edge sharing wherever coordinates
  coincide exactly.
- Solid-color and image-textured materials (`add_material`,
  `add_texture_material` — PNG and JPEG, detected from the file's own
  magic bytes), assignable independently to a face's front and back side.
- Named layers (`add_layer`).
- Reusable component definitions with multiple independently-positioned
  instances (`add_component_definition`, `add_instance`), and groups
  (`add_group`, which place themselves automatically on close rather than
  needing a separate placement call).
- Nested definitions — a component definition can contain instances of
  another, already-built definition inside its own body
  (`ComponentDefinitionBuilder.add_instance`), the same assembly-of-parts
  nesting real SketchUp supports, to any depth. A nested placement can
  also be a *group* rather than a component instance
  (`ComponentDefinitionBuilder.add_group_instance`) — this format has no
  way to declare one definition's body inside another's, so the group's
  own geometry still has to be built with a normal
  `add_component_definition` first, then placed here.
- Explicit texture positioning (`add_face`'s `front_uv`/`back_uv`) —
  scale, rotate, shear, and offset a face's texture independently per
  side instead of the default planar projection, given 3 world-point/UV
  correspondences. Works on a face of any orientation, tilted or not.
- Per-face/per-edge hidden, soft, and smooth flags.
- Custom key/value attribute dictionaries (`attributes` on
  `add_component_definition`, `add_instance`, and `add_face`) — the same
  mechanism SketchUp's own "dynamic component" attributes use. Values may
  be `str`, `int`, or `float`; not yet supported on groups, since ground
  truth shows a group's own attribute pointer is always null unlike a
  component instance's.
- Circular faces (`add_circle` on `SkpBuilder`/`ComponentDefinitionBuilder`)
  — a genuine, editable-by-radius SketchUp arc/circle entity (`CArcCurve`),
  not `num_segments` disconnected straight edges that merely trace that
  shape. Every edge in the tessellation shares one real curve backref,
  confirmed via the SDK's own `SUEdgeGetCurve`/`SUCurveGetType` to resolve
  to a single, correctly-typed arc entity.
- Partial (open) arcs (`add_arc`) — the same genuine `CArcCurve` entity as
  `add_circle`, but a chain of edges with no face, swept between
  caller-given `start_angle`/`end_angle` (radians). Confirmed via the SDK
  that the written endpoint coordinates land exactly where the requested
  sweep says they should, not just that "some curve object" exists.
- Freeform polyline curves (`add_polyline`) — an arbitrary chain of
  straight edges (open or `closed`) grouped into one genuine `CCurve`
  entity, distinct from `CArcCurve`'s own geometric frame: just a type
  tag and an edge count, ground-truth-derived from SDK-authored open and
  closed polylines of several edge counts. Confirmed via the SDK that
  every edge shares the same curve object, typed as `SUCurveType_Simple`
  (not `ArcCurve`), with the correct edge count.
- Every file now opens to the standard "Iso" view (parallel projection,
  looking at the origin) instead of the blank scaffold's own arbitrary
  default camera.
- No SketchUp SDK dependency at import, write, or any other runtime path.
  The bundled blank-document scaffold this module splices geometry into
  is disclosed plainly as SDK-authored boilerplate (Trimble's own
  built-in empty-document bytes, not anyone's creative work) in the
  module's own docstring — the writer logic itself (the entity encoding,
  the object-graph protocol, the tail-reference renumbering) is 100%
  independently reverse-engineered.
- `openskp.open_existing()` (`openskp.edit` module) — load an *existing*
  legacy-format `.skp` file and rebuild it as a new `SkpBuilder`, so more
  geometry can be added before saving. Real SketchUp itself never patches
  a file in place (it fully re-serializes on every save), so this works
  by fully parsing the source with this project's own reader and
  replaying everything it understood — materials, layers, every
  component definition, all root-level geometry/instances — back through
  the writer's own API, rather than touching the original bytes at all.
  Round-trip-validated against real, non-writer-authored architectural
  models (not just files this project's own writer produced), confirming
  face/instance/definition counts and the real SDK's own acceptance of
  the rebuilt file. Returns a list of warnings for anything the source
  file had that couldn't be faithfully reproduced (a projected texture,
  a colorized material's tint, and several others — see the module's
  own docstring for the complete, itemized list) rather than silently
  dropping it.
- `rotation=(axis, angle_radians)` on `add_instance`/`add_group`/
  `add_group_instance` — a convenience alternative to hand-deriving a
  `matrix3x3` rotation matrix for the common case of a pure rotation
  (Rodrigues' rotation formula). Confirmed against the real SDK's own
  `SUComponentInstanceGetTransform` to match SketchUp's transform
  convention exactly, not just "some rotation was applied."
- `add_face(..., auto_triangulate=True)` — a non-coplanar polygon (a
  tessellated curved surface's warped "quad," the case that previously
  had to be hand-split into triangles before calling `add_face` at all)
  is now fan-triangulated into real, always-planar faces automatically
  instead of raising, the same silent fallback real SketchUp's own UI
  applies when you draw a not-quite-flat face. Off by default — existing
  strict-planarity behavior is unchanged unless opted into.
- `add_face(..., holes=[...])` — cut one or more independent closed
  polygons out of a face (a window opening in a wall, say) as real
  additional loops in the same `CFace` record, not a separate,
  unconnected geometry hack. Ground-truth-derived from an SDK-authored
  window-in-a-wall face: a hole loop is structurally identical to the
  boundary loop except one flag byte, and its winding direction doesn't
  matter (confirmed via the SDK's own geometry-input API accepting
  either, and independently by writing raw bytes both ways). Confirmed
  against the real SDK that the hole's area is genuinely subtracted
  (`SUFaceGetArea`), not just structurally present.
  `openskp.open_existing()` now replays a multi-loop face faithfully
  instead of skipping it.
- `SkpBuilder.materials_by_name`/`layers_by_name` — every material/layer
  registered so far, by name, always kept up to date as a side effect of
  `add_material`/`add_texture_material`/`add_layer` (previously a private,
  undocumented implementation detail). `openskp.open_existing()` now
  also returns a third value, `definitions` (component definition name →
  its builder), so a caller can reuse the source file's own materials,
  layers, and component definitions on new geometry — e.g.
  `builder.add_face(pts, material=builder.materials_by_name["Walnut"])`
  or `builder.add_instance(definitions["Wheel"], translation=...)` —
  without reaching into a private attribute. Registering a genuinely NEW
  material/layer/definition/group on the returned builder still isn't
  possible (the file format's own ordering requirement is already
  satisfied by the time replay finishes writing root-level geometry);
  that limitation is now documented and tested rather than just
  discovered by trial and error.
- `hidden=True` on `add_instance`/`add_group`/`add_group_instance` — hides
  that specific placement (its contents still exist in the file), the
  same drawbase bit `add_face`'s own `hidden` already used. `color=`/
  `hidden=` on `add_layer` — the layer's own color and default
  visibility, both already exposed on the read side as `Layer.color_r/g/
  b`/`Layer.hidden` but previously fixed at a hardcoded default on write.
  All three confirmed against the real SDK (`SUDrawingElementGetHidden`,
  `SULayerGetVisibility`). `openskp.open_existing()` now replays both
  faithfully instead of warning that they were dropped.

### Fixed

- Calling `add_face`/`add_instance` on the root builder while a component
  definition was still open (its `with` block not yet exited) silently
  produced a corrupted file instead of raising — found while testing
  group nesting, unrelated to it otherwise. Now raises immediately.
- `write_face` validated texture-positioning correspondences and
  attribute values only partway through writing a face's bytes - a
  caller that caught the resulting `SkpWriteError` and kept building
  (exactly what `open_existing()`'s replay does when skipping one
  unsupported face) was left with orphaned, uncounted edges silently
  corrupting everything written afterward, with no error surfaced until
  the file failed to fully parse. Both checks now run before any bytes
  are written.
- `write_textured_material`'s placeholder average-color always had a
  fully-opaque alpha byte, which `legacy.py`'s reader treats as one of
  its two signals that a material is a colorized (tinted) variant - every
  plain (non-colorized) texture this writer created was silently
  misreported as colorized when read back. Found via `open_existing()`
  round-tripping the writer's own output.
- **A large model (total archive-slot count crossing 32,767) produced a
  corrupted file real SketchUp rejected outright.** An archive slot of
  exactly `0x7FFF` (32767) is unrepresentable in the format's short
  2-byte reference form no matter which encoding would otherwise apply -
  it's byte-identical to either the big-tag escape marker or the
  new-class-declaration marker, both of which `legacy.py`'s reader
  checks before it ever considers "this is just a normal reference" -
  confirmed by tracing the actual read dispatch order, not just the
  protocol table. `_backref`/`_new_of_known_class` used an off-by-one
  `<= 0x7FFF` boundary that let slot 32767 through in the ambiguous short
  form; `_shift_ref` (used to renumber a handful of fixed pointers in the
  blank scaffold's tail region when new slots are inserted) additionally
  had no escape-widening at all, silently wrapping any shifted reference
  past that boundary back into the wrong slot. Reverting the fix
  reproduces the exact reported symptom: real SketchUp's SDK rejects the
  file outright (`SUModelCreateFromFile` error), and — more seriously —
  this project's own reader doesn't error either, it silently drops
  roughly 40% of a 5,000-face reproduction's faces with no error
  surfaced at all. Found while reviewing a large-model (31,966-face)
  export failure report from a downstream project (IngeTrazo) building a
  `.skp` exporter on this writer; independently re-derived and verified
  rather than taken on faith, including a before/after real-SketchUp-SDK
  comparison on the exact failure shape.

### Validation

Every capability above is verified against the real SketchUp SDK
(`SketchUpAPI.dll` used strictly as a local, offline validation oracle —
never a runtime dependency), not just against OpenSKP's own reader —
several silent-failure fields (drawbase padding, loop flags, attribute
container requirements) only show up as `SU_ERROR_MODEL_INVALID` in real
SketchUp despite parsing cleanly through this project's own code. A
combined "kitchen sink" test exercises every feature together in one
file (materials, layers, textures, definitions, instances, groups,
concave/non-manifold geometry) and is checked at scale (hundreds of
entities) as a regression guard.

### Explicitly out of scope for this first pass

- Declaring a group's geometry inline nested inside another definition's
  own body, the way `add_group` self-places at the root level - this
  format has no mechanism for one definition's declaration to live inside
  another's, so a nested group's geometry has to be built separately
  first (see `add_group_instance` above).
- Writing the modern VFF (2021+) container - every language's writer
  only ever produces the legacy MFC format, the same restriction
  `open_existing()` places on its own source file.

### Fixed — TypeScript

- `retryCountAfterV20Filler`'s byte-at-a-time zero-padding scan
  misidentified a v20 filler-record count that was an exact multiple of
  256 (its own low byte is `0x00`, indistinguishable from padding to
  that scan), misaligning every read after it. Rewritten to probe whole
  u32s at 4-byte strides instead of inspecting individual bytes, which
  can't be fooled by a zero low byte the same way. Follow-up to a review
  note on #155; thanks to [Marco Sumari](https://github.com/tuxiasumari)
  for tracking it down. (#192)

### Added — TypeScript

- `toGLB(scene, { textures: true })` — embed the scene's texture images
  in the GLB export and point each textured material's
  `baseColorTexture` at them, opt-in since it can multiply the exported
  file's size. Off by default, output byte-identical to before. Also
  fixes material identity: materials were previously deduplicated by
  colour alone, silently merging two different textures that happened to
  average to the same RGB - the texture is now part of the dedup key too.
  Thanks to [Thomaz Yuji Baba](https://github.com/thomazyujibaba). (#193)

## [1.0.0] — 2026-08-13

First stable release. All five language ports (Python, TypeScript, Dart,
C# / .NET, C++) now carry full feature parity: parsing (geometry,
materials, layers, dynamic properties, metadata) and native, dependency-light
export to GLB, JSON, Wavefront OBJ/MTL, STL, PLY, DXF (3DFACE and AutoCAD
Polyface Mesh), and IFC4 (BIM) — verified against real-world `.skp` fixtures
and, for DXF specifically, against real desktop AutoCAD rather than lenient
readers alone.

### Added

- **All 5 languages**: native Wavefront OBJ exporter (`to_obj`/`toOBJ`/
  `toObj`/`ToObj`, plus a file-writing counterpart in each language —
  Python's is `openskp.export.obj.export()`, the other four are
  `exportOBJ`/`exportObj`/`ExportObj`). InvariantCulture/classic-C-locale
  formatting is enforced everywhere to guarantee dot decimal separators
  regardless of the host OS locale.
- **All 5 languages**: native STL exporter, both ASCII (`.stl`) and
  little-endian binary (`_bin.stl`), with an optional `scale` multiplier
  (default 1.0 for metres, 1000.0 for mm, matching what slicers like Cura/
  PrusaSlicer/Bambu Studio expect). Verified byte-identical output (9,368,084
  bytes, 187,360 triangles) across languages on the same real fixture.
- **All 5 languages**: native PLY exporter (Polygon File Format), both ASCII
  and little-endian binary, carrying vertex positions, normals, UV
  coordinates, and RGBA vertex colors. C++'s binary writer uses
  architecture-independent bitwise shifts rather than relying on host
  endianness. Verified byte-identical output (9,316,015 bytes, 187,360
  triangles) across languages on the same real fixture.
- **All 5 languages**: rich Wavefront OBJ/MTL extension — a companion
  `.mtl` material-library writer (`to_mtl`/`toMTL`/`toMtl`/`ToMtl`) emitting
  `newmtl`/`Ka`/`Kd`/`Ks`/`Ns`/`d`/`illum` records plus `map_Kd` texture
  references, with `to_obj` gaining an optional `mtl_filename` parameter to
  link the two via `mtllib`. The `.obj` writer itself gained `vt` (UV) and
  `vn` (normal) records, upgrading it from a positions-only debug dump to a
  properly textured/shaded mesh format.
- **All 5 languages**: native 3D DXF exporter, targeting AutoCAD R2000
  (`AC1015`) compliance — full HEADER/CLASSES/TABLES/BLOCKS/OBJECTS
  scaffold, `LAYER` table entries with ACI color codes, and entity output in
  either `3DFACE` mode or AutoCAD Polyface Mesh mode (`POLYLINE` type 64 +
  `VERTEX` + `SEQEND`). Polyface is now the default mode (previously
  `3dface`), since it's the form AutoCAD itself generates for triangulated
  meshes. See Fixed below — the exporter's real-world compatibility with
  desktop AutoCAD required a second, much deeper pass beyond what made
  lenient DXF readers (`ezdxf`) accept it.
- **All 5 languages**: native IFC4 (BIM) exporter — ISO-10303-21 STEP ASCII
  output with a full `IfcProject → IfcSite → IfcBuilding → IfcBuildingStorey
  → IfcProduct` spatial hierarchy, `IfcTriangulatedFaceSet` tessellated
  geometry, best-effort element classification (walls/doors/windows/slabs/
  columns/beams/roofs, defaulting to `IfcBuildingElementProxy`), dynamic
  properties via `IfcPropertySet`/`IfcRelDefinesByProperties`, material
  colors via `IfcColourRgb`/`IfcSurfaceStyleRendering`, and layer
  preservation via `IfcPresentationLayerAssignment`. Validated with
  `IfcOpenShell` against two real-world files, including a 26.94 MB / 101,692-
  property export.
- **Web viewer**: the single "Export GLB" button is now an "Export Model"
  dropdown covering every format the library supports — JSON, IFC4, DXF
  (both Polyface Mesh and 3DFACE), PLY, STL, GLB, and OBJ. All formats share
  one `downloadFile()` helper (Blob + object URL, revoked after use), and
  exported filenames now derive from the uploaded `.skp`'s own name instead
  of a fixed stem.

- **Dart**: `toGlb(Scene)`/`exportGlb(Scene, path)` - binary glTF 2.0
  (GLB) export, matching Python's and C++'s `to_glb`/`export_glb` pair
  (same scope as the .NET entry below). A from-scratch writer with no new
  dependency - `dart:convert`'s built-in `jsonEncode` covers the JSON
  chunk directly, no custom serializer needed (simpler than .NET's port,
  which had to hand-roll one since `netstandard2.0` has no built-in JSON
  support). Same TEXCOORD_0 correction as .NET's port relative to the
  TypeScript reference. `exportGlb` doesn't create missing parent
  directories, matching C++/.NET's `export_glb`/`ExportGlb`. One
  Dart-specific wrinkle: `GlbPrimitive`'s fields are `List<double>`
  (64-bit) here, but the binary accessor data is float32 - min/max
  bounds are now read back from the already-written float32 buffer
  rather than computed from the raw doubles, so they match what's
  actually in the accessor. Verified against the real fixture: chunk
  headers, mesh/material counts, and decoded UV values all confirmed
  correct, byte-for-byte identical (after accounting for float32
  rounding) to the already cross-verified Python/TypeScript/C#/.NET
  output on the same file.
- **.NET**: `GlbExport.ToGlb(Scene)`/`GlbExport.ExportGlb(Scene, path)` -
  binary glTF 2.0 (GLB) export, matching Python's and C++'s
  `to_glb`/`export_glb` pair (TypeScript only has the bytes-returning
  variant). A from-scratch writer with no new dependency, matching how
  this project has stayed dependency-light everywhere except C++'s
  bundled TinyGLTF - `netstandard2.0` has no built-in JSON support, so
  this also adds a small internal `MiniJson` serializer (reflection-based,
  just enough to cover the object graphs this writer builds; not a
  general-purpose JSON library). Ported from the TypeScript reference
  implementation's `toGLB()`, with one correction: TS's own `toGLB()`
  still doesn't write `TEXCOORD_0` despite `GlbPrimitive.uvs` existing
  there too (tracked as a separate follow-up) - .NET's writer includes it
  from the start. `ExportGlb` doesn't create missing parent directories,
  matching C++'s `export_glb` (the other language with this same pair).
  Verified against a real fixture: magic/chunk headers, mesh/material
  counts, and decoded UV values all confirmed correct, with the UV values
  byte-for-byte identical to the already cross-verified Python/TypeScript/
  C#/Dart output on the same file.
- **Python**: `export.json_export.to_dict()`'s output gained a top-level
  `root` key with the model's implicit top-level definition (matching
  `SkpModel.root`) - previously only `definitions` (the numeric-ID-keyed
  component/group definitions) was included, so the JSON export silently
  omitted any geometry/instances placed directly in the model rather than
  inside a component.

- **TypeScript**: `Face` gained `uvProjected`/`uvProjectedBack` fields.
  The legacy MFC reader already decoded these bits internally
  (`front_projected`/`back_projected` on the `CFaceTextureCoords` record)
  but discarded them instead of exposing them, same gap Python closed in
  #61. A PROJECTED texture (e.g. the Add Location terrain drape) has UVs
  that run in the projection plane's frame, not the face frame - callers
  need to know this to render it correctly. VFF/modern files don't carry
  this flag at all, so it correctly defaults to `false` there, matching
  Python's precedent.
- **Dart**: `Face` gained `uvProjected`/`uvProjectedBack` fields, same fix
  and same rationale as the TypeScript entry above.
- **.NET**: `Face` gained `UvProjected`/`UvProjectedBack` properties, same
  fix and same rationale as the TypeScript/Dart entries above.
- **C++**: `Face` gained `uv_projected`/`uv_projected_back` fields, same
  rationale as the TypeScript/Dart/.NET entries above. See the Fixed
  section for why this needed more than exposing two bits.

- **Python**: `scene.GlbPrimitive` gained a `uvs` field with real per-vertex
  texture coordinates, computed from each source face's `uv_transform` (or
  the default face-plane projection when a face has none) — see
  `Face.uv_transform`'s docstring for the formula. Vertices are now split
  where two faces sharing a position disagree on UV, since indexed glTF
  meshes need position/normal/uv aligned per vertex. Fixes #62 for Python;
  other languages exposing the same `GlbPrimitive` shape are being ported
  separately. Faces with `uv_projected` set (terrain-drape textures) still
  use the face-plane formula, since the real projection-plane basis isn't
  captured anywhere in the parsed data yet — their UVs are approximate.
- **.NET**: `Scene.GlbPrimitive` gained a `Uvs` field, same fix as the
  Python entry above and the exact issue #62 was filed against (its
  `GlbPrimitive` snippet). Verified numerically identical to Python's
  output (to float precision) on the same real fixture.
- **TypeScript**: `GlbPrimitive` gained a `uvs` field, same fix as the
  Python/.NET entries above. Verified numerically identical to both on the
  same real fixture.
- **C++**: `GlbPrimitive` gained a `uvs` field, same fix as the other three
  ports. Unlike those, C++'s `to_glb`/`export_glb` write real `.glb` files
  directly from this struct, so this PR also wires a `TEXCOORD_0` accessor
  into the actual glTF output - exported files now carry real texture
  coordinates, not just the in-memory struct. C++ also uniquely models
  front/back materials as separate primitives; the back-side primitive
  (when present) uses `uv_transform_back` with the same face-plane basis
  as the front, per the documented recipe - this path has no cross-language
  reference to verify against, since no other port models back materials
  at all.
- **Dart**: `GlbPrimitive` gained a `uvs` field, same fix as the other
  ports. This closes out #62 across every language whose scene-baking
  layer exposes `GlbPrimitive` - Python, .NET, TypeScript, C++, and now
  Dart all compute numerically identical UV values (to float precision) on
  the same real fixture. Dart has no `.glb` file writer yet (tracked
  separately), so this reaches the `GlbPrimitive` data shape only, same as
  the Python/.NET/TypeScript entries above.
- **Python**: `export.glb.export()` - the actual `.glb` file writer, a
  separate legacy pipeline from `scene.py`'s `build_scene()` - now writes
  real per-vertex UV coordinates too, closing the same gap as above for
  Python's literal exported files (matching what C++'s PR already did for
  its own file writer). Faces are now grouped into one mesh per resolved
  color per definition, same as `scene.py`, since a single trimesh mesh
  can only carry one material - previously this pipeline put every face
  of a definition into one mesh with a flat per-face color array,
  regardless of how many distinct materials were mixed in (confirmed on a
  real fixture: 2 of 3 definitions mix colors). Verified numerically
  identical UV output to `scene.py`'s on three real files (both legacy
  MFC and modern VFF format).

- **C++**: public `to_glb(const Scene&)` and `export_glb(const Scene&, path)`
  APIs for in-memory and file-based binary glTF 2.0 export. The implementation
  uses privately bundled TinyGLTF 2.9.7, validates scene geometry and PBR data,
  and keeps TinyGLTF out of installed headers and consumer link interfaces.

### Fixed

- **All 5 languages**: the DXF exporter produced files that `ezdxf.readfile()`
  (and even `ezdxf`'s own `.audit()`) accepted without complaint, but real
  desktop AutoCAD rejected outright — first with "Invalid or incomplete DXF
  input", later with "Did not receive PlotStyleName" once the more obvious
  problems were fixed. `ezdxf` is too lenient to catch what AutoCAD enforces
  internally, and there's no public, comprehensive list of those rules, so
  this was tracked down using real desktop AutoCAD as the only reliable
  oracle, then cross-checked against what real `ezdxf` itself emits for
  equivalent structures. Five distinct root causes, byte-verified against a
  real `ezdxf`-generated file confirmed to open cleanly in AutoCAD:
  1. An incomplete HEADER/CLASSES/TABLES/BLOCKS/OBJECTS scaffold — a
     near-empty `CLASSES` table, a fabricated `VPORT` record, and a stripped
     `OBJECTS` dictionary tree missing `MATERIAL`/`MLINESTYLE`/
     `MLEADERSTYLE` records and a second `LAYOUT` record — all boilerplate
     AutoCAD requires but lenient readers never check.
  2. Every dynamically-generated `LAYER` record was missing group `370`
     (lineweight) and `390` (PlotStyleName handle); AutoCAD rejects the
     whole `TABLES` section without them once a drawing uses a Named plot
     style table. Also dropped group `420` (24-bit true color), an R2004+
     field real `ezdxf` never emits for R2000/AC1015 — ACI (`62`) is the
     only color mechanism R2000 supports.
  3. Polyface `POLYLINE`/`VERTEX`/`SEQEND` structure had three mismatches
     against real `ezdxf`'s own polyface output: face-record `VERTEX`
     entries were missing color (`62`) and dummy `0/0/0` coordinates while
     carrying a subclass marker they shouldn't have, and `SEQEND`'s owner
     (`330`) pointed at Model_Space instead of its parent `POLYLINE`'s own
     handle. This is exactly why `3dface` mode opened fine while `polyface`
     mode was rejected, despite sharing the same scaffold.
  4. TypeScript, Dart, C#, and C++ never substituted the `$HANDSEED`
     placeholder — every file these four exporters ever produced shipped
     the literal text `__HANDSEED__` instead of a real hex value.
  5. Unbounded layer names could exceed AutoCAD's documented limits; added a
     defensive 255-character cap with a collision-safe hash suffix on
     truncation.

  Dynamic handles now start at `0x691`, matching the reference file's own
  first entity handle, keeping every handle in an export globally unique.
  Both `3dface` and `polyface` output confirmed opening cleanly in real
  desktop AutoCAD after this fix (C++ mirrors the same verified structure
  but could not be locally compiled/run in the environment this was fixed
  in — CI is the correctness gate there).
- **Python**: `export.dxf.export()` didn't set `newline=''` when opening the
  output file on Windows, so `open()`'s universal-newline translation turned
  every `\r\n` the writer emitted into `\r\r\n` (double carriage returns),
  which CAD viewers rejected. Explicit 3DFACE output was affected before the
  fix above even applied.
- **TypeScript**: `toGLB()` never wrote a `TEXCOORD_0` accessor, despite
  `GlbPrimitive.uvs` existing on its data model since #65 - real UV data
  was computed but the actual exported `.glb` bytes never carried it.
  Found while using `toGLB()` as the structural reference for porting GLB
  export to .NET and Dart (both new writers included `TEXCOORD_0` from
  the start rather than reproducing this gap). Same shape as the gap
  already fixed for Python's `export/glb.py` (#68) and C++'s `glb.cpp`
  (#66). No test coverage existed for `toGLB()` before now, which is how
  this went unnoticed - added real coverage, including a real-fixture
  round-trip test that decodes every primitive's `TEXCOORD_0` back out of
  the binary chunk and confirms it matches the source `GlbPrimitive.uvs`
  exactly.
- **C++**: `Face.uv_transform`/`uv_transform_back` were never populated for
  *any* legacy MFC (SketchUp 2013–2020) file - every legacy face's UV
  silently fell back to the default (non-positioned) face-plane
  projection, even when the SketchUp author had explicitly positioned or
  photo-fitted a texture. Root cause: `CFace`'s attribute container (the
  MFC record that holds its `CFaceTextureCoords` mapping, alongside any
  other attribute dictionaries) was being read - correctly advancing the
  archive cursor - and then discarded, never linked back to the face.
  Found while investigating a smaller, originally-scoped task (exposing
  the already-decoded PROJECTED-texture bit); turned out the bit lived in
  a record that was never reachable at all. Fixed by capturing the
  attribute container's slot on `CFace`, capturing attribute-container
  children as they're read (previously discarded there too), and
  resolving both when building each face. Verified against a real fixture
  the count of faces with a real `uv_transform` now matches Python's
  independently-verified count exactly (32) - previously this would have
  been 0 for every legacy file, always.
- **Python**: `export.glb.export()` crashed on any file with a textured
  material - the metadata JSON sidecar it writes tried to embed each
  material's raw texture image bytes directly, which was never
  JSON-serializable, so `json.dump` raised `TypeError`. There was no
  existing test coverage for this function, which is how this went
  uncaught. Now stripped before serialization - the `.glb` file itself
  carries the actual texture data, a JSON metadata file was never the
  right place for it.
- **Python, TypeScript, Dart, C++**: `Material.color`'s alpha channel was
  silently discarded when parsing legacy MFC (SketchUp 2013–2020) files —
  each language read the material's real 4-byte RGBA record but only kept
  the first three bytes, always reporting a hardcoded alpha regardless of
  what the file actually stored. .NET already read the real byte correctly;
  the other four now match it. Verified empirically across 2,060 materials
  in 13 real production files that this byte is always 255 in practice, but
  reading the real value is more correct than assuming a constant. The VFF
  (2021+) material record has no alpha attribute at all in any language —
  that path correctly continues to default to 255, since there's no real
  data to read there.

### Changed

- **Python**: `SkpModel.definitions` no longer contains an entry keyed by
  the string `"ROOT"`. The implicit top-level model (the file's directly
  placed, non-componentized geometry and instances) now has its own
  dedicated `SkpModel.root` field, matching TypeScript/.NET/Dart/C++'s
  `root`/`Root` exactly. Previously `definitions` was typed
  `Dict[int, Definition]` but silently held one non-`int` key at
  runtime — any code iterating `model.definitions.values()` to sum
  geometry across the whole file (not just named components) needs to
  also include `model.root` now, the same way the other four languages'
  own callers already do. `len(model.definitions)` is now the count of
  real named component/group definitions only, one lower than before.

### Removed

- **Python**: `SkpModel.scene_hierarchy` and `SkpModel.mesh_index` —
  dead fields that `parse()` never populated (always empty). Leftover
  from an earlier design; the real, populated versions of both concepts
  live on the separate `Scene` class returned by `build_scene()`, which
  is the pattern this project uses consistently everywhere else (a plain
  `parse()` stays light; a scene bake is opt-in and heavier). Any code
  reading these two fields was always seeing an empty list/dict — this
  removal cannot change observed behavior for a correctly-written
  caller, only surface a clear `AttributeError` instead of silently
  succeeding with fake-empty data for one that assumed they were real.

## [0.3.0] — C++ only — 2026-08-07

### Added

- **C++ package** — new independent C++17 port covering both modern
  VFF/ZIP (2021+) and legacy MFC (SketchUp 2013–2020) containers, at
  parity with the other four languages: geometry, components, layers,
  materials/textures, styles, dynamic properties, image entities,
  `parse()`/`build_scene()` scene baking, and observability hooks
  (progress/log callbacks). Installable CMake package with static and
  shared library builds, cross-platform CI (Linux/macOS/Windows,
  GCC/Clang/MSVC), and a test suite cross-validated against the same
  real fixture files already used by the Python/TypeScript/.NET/Dart
  ports. GLB export was not yet included in this initial release — see
  `[Unreleased]` above. Contributed by
  [Thomas Loockx](https://github.com/thomasloockx). Closes #29.

## [0.3.1] — TypeScript only — 2026-07-30

### Fixed

- **TypeScript**: `packages/typescript/README.md` — the published npm page
  was still showing the pre-implementation placeholder README ("Under
  active development... coming soon", planned-features list, no working
  examples), unchanged since before the TypeScript port was actually
  written. Rewritten to describe the real, working package: accurate
  `parse()`/`buildScene()`/`toGLB()`/`toJSON()` quick start, observability
  options, and the known large-file memory limitation — each snippet
  checked against the actual exported types. Python, .NET, and Dart's
  READMEs were audited at the same time and found already accurate; only
  TypeScript needed this fix, which is why this release doesn't bump the
  other three languages' versions.

## [0.3.0] — 2026-07-29

All additions below are backwards-compatible (new defaulted dataclass
fields only; no existing field or behaviour removed) unless noted under
"Changed".

### Added

- **.NET package** — built from scratch: full VFF (2021+) parsing at
  parity with the other three languages (geometry, components, layers,
  materials/textures, styles, dynamic properties, image entities), plus
  full legacy MFC (SketchUp 2013–2020) support. Not yet released to
  NuGet.
- **Dart package** — built from scratch: same full VFF + legacy MFC
  parity as .NET. Not yet released to pub.dev.
- **All four languages**: opt-in scene baking — `build_scene()` /
  `buildScene()` / `BuildScene()` — resolves the *entire* placed
  instance tree to world-space, triangulates every face, and groups
  results into GLB-ready mesh primitives (`Scene`/`GlbPrimitive`).
  Deliberately kept separate from `parse()`/`Open()` (which stays light —
  raw per-definition geometry, no scene-graph resolution) since baking a
  file that reuses a handful of definitions across many instances can
  produce far more data than the file's raw geometry. TypeScript already
  had this; ported to Python, .NET, and Dart this round, each re-parsing
  independently rather than sharing a prior `parse()` call's data. .NET
  and Dart's triangulation uses a faithful port of
  [earcut](https://github.com/mapbox/earcut) (the same algorithm
  TypeScript already used) rather than a from-scratch alternative.
- **All four languages**: **memory fix for large real-world files.**
  Files with 100,000+ component definitions previously required
  materializing the *entire* file's TLV tree in memory before extraction
  could begin; peak memory now scales with the size of the single
  largest top-level record instead of the whole file, via a lazy,
  streaming top-level iterator
  (`iter_top_level_lazy`/`iterTopLevelLazy`/`IterTopLevelLazy`) built on
  a cheap flat-header pre-scan. No change to any tag's decoding logic —
  purely an orchestration change. Verified against real production files
  up to 620 MB. .NET additionally needed `ChunkedBuffer` (a
  multi-segment buffer) plus widening TLV offsets from `int` to `long`,
  since the CLR's array/`MemoryStream` types have a hard ~2.1 GB ceiling
  that a decompressed `model.dat` can exceed. See
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#memory-architecture) for
  the full explanation, and
  [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md#performance) for
  verified per-language numbers — including TypeScript's remaining,
  currently-open memory ceiling on very large files, documented honestly
  rather than glossed over.
- **All four languages**: **observability** — opt-in progress reporting
  and structured, location-carrying parse errors, silent by default.
  Python uses the standard `logging` module
  (`logging.getLogger("openskp")`); TypeScript/.NET/Dart use an explicit
  options object with `onProgress`/`onLog` callbacks
  (`IProgress<T>`-based in .NET). A new `SkpParseError`/`SkpParseException`
  in every language carries `stage`/`recordIndex`/`totalRecords`/`tag`/
  `definitionId`, with the original failure always preserved (`__cause__`
  / `.cause` / `InnerException`). Full reference:
  [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md).
- **TypeScript**: `model.root` — the implicit top-level definition
  (geometry/instances placed directly in the model, not inside any
  component/group) is now exposed on `parse()`'s result, matching .NET
  and Dart's `Root`/`root`. Previously dropped entirely from `parseSkp()`
  — the only way to reach it was the much heavier `buildScene()` call.
  Purely additive; `model.definitions` is unchanged.
- **Documentation**: [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md)
  (new) and [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) (new) —
  detailed, cross-language, verified against actual source and real
  files rather than aspirational. `docs/ARCHITECTURE.md` and
  `docs/API_DESIGN.md` rewritten to match current reality (all four
  languages available, not "planned"). README rewritten: accurate
  per-language quick starts (the previous Python example referenced
  methods — `model.export_glb()`, `openskp.binary.VffReader` — that
  don't exist in the current package).

### Fixed

- **`examples/web-viewer`**: the web viewer called `parseSkp()` and read
  triangulated mesh data (`_glbPrimitives`/`meshIndex`/`_gltfMaterials`)
  directly off the result — the shape `parseSkp()` returned before the
  scene-baking split above. Every model would parse "successfully" but
  silently render zero meshes. Fixed to call the new `buildScene()`
  alongside `parseSkp()`.
- **Python**: `openskp.export.obj.export()` and
  `openskp.export.json_export`'s `scene_hierarchy` output both silently
  depended on `SkpModel.mesh_index`/`SkpModel.scene_hierarchy` — dataclass
  fields `parse()` never populates, always empty. `obj.export()` always
  wrote a near-empty `.obj` file; `json_export`'s `scene_hierarchy` key
  always serialized as `[]`, even though the rest of the JSON output was
  correct. Fixed: `obj.export()` now takes a built `Scene` (from
  `build_scene()`) and writes real geometry from its `glb_primitives`;
  `json_export.to_dict()`/`.export()` now accept an optional `scene=`
  parameter and use `Scene.scene_hierarchy`'s real, resolved instance tree
  when provided (`scene_hierarchy` is `None`, not a misleading `[]`, when
  omitted). This is a breaking signature change for `obj.export()`
  (previously `export(model, output_path)`, now
  `export(scene, output_path)`).

### Known limitations (not yet fixed)

- **Python**: `model.definitions` mixes real (integer-keyed) definitions
  with an implicit root entry under a `'ROOT'` **string key**, unlike
  TypeScript/.NET/Dart's separate `.root`/`.Root` property. Tracked as a
  follow-up; not changed yet since existing consumers may rely on the
  current shape.
- **TypeScript**: `parseSkp()`'s memory use scales significantly worse
  than the other three languages on very large files — see "memory fix"
  above. A 113 MB file needs 8–16 GB of Node heap; a 294 MB file fails
  even at 16 GB. Root-caused to V8's per-object overhead on millions of
  small geometry objects; a more compact internal representation is
  tracked as follow-up work.
- **GLB/OBJ/JSON export**: Python ships complete disk-writing exporters
  (`openskp.export.glb`/`obj`/`json_export`); TypeScript ships a complete
  in-memory GLB serializer (`toGLB()`) but no OBJ/JSON export yet; .NET
  and Dart expose the same triangulated scene data via `buildScene()` but
  a consumer needs to serialize it themselves.

- **Python**: `Material.id` and `SkpModel.materials_by_id` — expose the TLV
  material IDs that `Face.material_id` references, so callers can resolve a
  face's material (colour/transparency) from the public API. Previously the
  join existed only inside the internal exporter.
- **Python**: `Instance.material_id` — the material painted onto a component
  instance itself (SketchUp's "paint the component", the same `D007`/`D107`
  structure faces use). Faces with no material of their own inherit it;
  consumers can now resolve that inheritance like the official SDK does.
- **Python**: texture extraction — `Material.texture` (`Texture` dataclass:
  `filename`, tile `width`/`height` in inches, raw image `data` bytes,
  `save()` helper). Images are read from the material's folder inside the
  embedded ZIP, with a sibling fallback when the stored image name differs
  from `textureFilename`.
- **Python**: colourized materials — `Material.colorized` /
  `colorize_type`, and shared-texture resolution so a colourized copy
  (SketchUp's `[Name]1`, `type="2"`) resolves the image bytes it borrows
  from its source material's folder instead of returning `None`.
- **Python**: per-face texture mapping — `Face.uv_transform` /
  `uv_transform_back` (the 3×3 matrix a positioned / photo-fitted texture
  stores per face; SketchUp's texture pins). Includes the decoded recipe to
  turn it into UVs (plane basis from the normal, then
  `[x, y, 1] @ inv(M) / tile`), calibrated against SDK-exported ground
  truth to < 0.001 UV error, including projective (4-pin distorted)
  mappings.
- **Python**: `Face.back_material_id` — the material of a face's BACK side
  (the `AF0D` child of the face node). A face painted only on its back is
  common when the author paints the visible side of a downward-facing cap;
  without this field such faces looked unpainted.
- **Python**: `Edge.soft` / `smooth` / `hidden` — per-edge display flags
  decoded from the edge's `D307` byte, so viewers/exporters can hide facet
  lines of curved surfaces while keeping author-drawn coplanar edges.
- **Python**: styles — `SkpModel.styles` (`Style`: name, `front_color`,
  `back_color` RGB) parsed from `styles/*/style.xml` (signed-int32 ARGB
  items 4000/4001). Viewers need them to shade unpainted faces the way
  SketchUp does.
- **Python**: `Definition.always_faces_camera` — SketchUp's "always face
  camera" component behavior (2D people / tree cut-outs), decoded from the
  definition's behavior block (`581B` → sub-TLV `5D1B == 1`; its companion
  `5E1B` is "shadows face sun"). Consumers can now render such instances
  as billboards, like SketchUp does.
- **Python**: Image entities — a picture placed in the model as an object
  now parses: its placement wraps a standard instance node inside the
  image-specific `9013`/`401F` containers (previously opaque, so the image
  definition looked "never placed"), and `Definition.is_image` flags the
  single-quad definition backing it (TLV kind `8315 == 2`). Real-world
  case: photo cut-out statues/animals placed as images imported with no
  geometry at all.

### Fixed

- **Python**: entity names (materials, layers, definitions, instances,
  dynamic properties) now decode as **UTF-8** instead of ASCII-with-ignore.
  Dropping the non-ASCII bytes silently corrupted any accented name
  ("cópia" → "cpia", "Diseño" → "Diseo") and — critically — broke the
  material-name join between the TLV stream and the XML material files,
  leaving those materials unresolvable from geometry.

### Changed

- **Python** — ⚠️ **`Material.transparency` value change.** The `trans`
  attribute in `material.xml` is a *transparency* (0 = opaque, 1 = fully
  transparent), not an opacity, and only applies when `useTrans="1"`. The
  parser now exposes the resulting **opacity** as `1 - trans` (and `1.0`
  when `useTrans` is off). This corrects two prior behaviours — most
  materials previously read as 50% transparent (the parser default) and
  some as fully invisible (`trans="0"`) — but it also means
  `Material.transparency` returns **different numeric values for the same
  file** after this release: most materials move `0.5 → 1.0`, and genuinely
  translucent ones invert (e.g. SketchUp's "Translucent Glass Blue", 70%
  opacity, now reads `0.7` instead of `0.3`). **Audit any code that reads
  `Material.transparency` directly before upgrading.** Validated against
  SketchUp's own library materials.

## [0.2.0] — 2026-06-18

### Added

- SketchUp 2025 support
- Materials rendering support
- Older SKP version fixes

### Changed

- Package version bumps

## [0.1.0] — 2026-06-18

### Added

- **Python package** (`openskp`) — first public release
  - Parse SketchUp 2021+ (VFF format) binary files
  - Extract 3D geometry: vertices, edges, faces with full topology
  - Extract component definitions and instance hierarchy
  - Extract layers/tags with RGB colors
  - Extract materials with color and transparency
  - Extract dynamic component properties (key-value pairs)
  - Export to GLB (binary glTF 2.0) via `trimesh`
  - Export to Wavefront OBJ (text format)
  - Export full metadata to JSON
  - CLI entry point: `openskp model.skp`
- **TypeScript package** — type definitions and stubs (implementation coming)
- **Dart package** — placeholder (planned for future release)
- **Documentation**
  - Reverse-engineered binary format specification (`docs/BINARY_FORMAT.md`)
  - Architecture overview (`docs/ARCHITECTURE.md`)
  - Cross-platform API design (`docs/API_DESIGN.md`)
- **CI/CD**
  - GitHub Actions for Python (test matrix: 3.9–3.12 × Linux/Windows/macOS)
  - GitHub Actions for TypeScript
  - PyPI release workflow

[0.3.1]: https://github.com/iamahsanmehmood/openskp/compare/typescript-v0.3.0...typescript-v0.3.1
[0.3.0]: https://github.com/iamahsanmehmood/openskp/compare/python-v0.2.0...python-v0.3.0
[0.2.0]: https://github.com/iamahsanmehmood/openskp/compare/python-v0.1.0...python-v0.2.0
[0.1.0]: https://github.com/iamahsanmehmood/openskp/releases/tag/python-v0.1.0
