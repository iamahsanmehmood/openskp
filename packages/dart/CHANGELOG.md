# Changelog

The releases 1.3.0 to 1.6.0 and the details of every release are in the
[project changelog](https://github.com/iamahsanmehmood/openskp/blob/main/CHANGELOG.md).

## Unreleased

- **Changed: the folder of a texture is no longer stored in the file.** `addTextureMaterial` and
  `addImage` write only the image's file name, not its whole path. A `filename` you pass is stored
  unchanged.

## 1.11.0

- **SketchUp 2021+ files can be written:** `createVff()` and `buildBlankVff()` make them without any
  file from SketchUp: faces and holes, solid materials, tags, component definitions and instances,
  nested groups, and extending an existing 2021+ file. Textures, curves, attributes, texts,
  dimensions, guides, section planes and scenes follow.
- **Scenes in classic files:** `SkpBuilder.addScene` writes a camera and the layers it hides.
- **Instanced scenes:** the loose edges of parts drawn more than 100 m from their own origin are
  where their faces are again. New field: `origin` on `InstancedCurveResource`.

## 1.10.0

- **Files from before 2021 that 1.9.0 could not open, or opened with most of the
  model missing, read again** (a component list that refers back to a nested
  component).
- **Mirrored components face the right way:** `buildScene()` and every export made
  from it turn their triangles and normals outwards.
- **Far from the origin, millimetres stay:** meshes more than 100 m away store
  `positions` relative to `origin`; use `worldPositions` for world coordinates.
  New fields: `origin` on `GlbPrimitive`, `MeshMetadata` and
  `InstancedMeshResource`, and `meshOrigin` on `InstancedNode`.
- **Hidden lines stay hidden:** loose edges hidden in SketchUp are left out of scenes
  and IFC export, like hidden faces; `ParseOptions(includeHidden: true)` brings them
  back.
- 2019 and 2020 files with more than 32,766 objects and tag line styles open.
- A classic face that carries several texture positions uses the first, as
  SketchUp does.
- **Writer:** adding thousands of polylines is many times faster.

## 1.9.0

- **COLLADA and Google Earth export:** `toDae`, `toKmzBytes` and `exportKmz` write `.dae` (COLLADA
  1.4.1) and `.kmz` files.
- **More files open:** SketchUp 3, 4 and 5 files with component thumbnails;
  classic files with images from before 2014 and an overstated definition count;
  scenes of classic files saved by SketchUp 2025; classic dimensions attached
  inside components and groups and on edges, faces and guides; the right colour
  image for 2021+ PBR materials.
- `Edge.castsShadows`.
- **Writer:** an RGBA colour with alpha below 255 sets the material's opacity;
  `create()` throws `SkpWriteError` before writing anything for NaN or infinite
  coordinates, placements, curve parameters and opacity, and for a curve radius
  that is not positive.
- **Changed results:** scenes and exports split vertices at hard edges (a plain
  box gives 24 vertices instead of 19); the unused fourth colour byte of a
  classic material is ignored, as SketchUp does, so files from other tools that
  set it read opaque unless their opacity flag is on; classic dimension end
  points that were `null` are resolved.
- Classes that **implement** the model interfaces need the new members.

## 1.8.0

- **No file made by SketchUp is in the package any more.** The empty document
  `create()` starts from is built in code, and new files open with OpenSKP's
  own defaults (a plain white style, no geo-location, decimal units). Every new
  file gets its own random GUID (`setGuid()` for a fixed one).
- **Models look as they do in SketchUp:** colorized textures are tinted in
  `Scene`, `InstancedScene` and GLB files; hidden faces, groups and components
  are left out of scenes and exports; a face textured on both sides keeps each
  side's own placement; per-face tag colours and `SkpModel.colorByTag` are read;
  materials keep their SketchUp names in scenes and GLB.
- **More files open, and more of what is in them:** SketchUp 3 files; scenes of
  files SketchUp 2018 saved, `Page.selected` and `SkpModel.camera`; the styles
  of classic files; `materialId` on texts and dimensions; `Layer.lineStyle`;
  text labels attached to a face or to a vertex inside a component;
  definition- and model-level attribute dictionaries (also in the JSON
  export); `InstancedNode.hidden`.
- **Writer:** `addTextureMaterialBytes` for textures in memory, custom
  dimension `text`, a tag on polylines, section-plane options. `openExisting()`
  keeps every attribute dictionary and the settings of SketchUp 3 to 2020
  files. Three bugs found with SketchUp's own library are fixed.
- `toIfc(schema: 'IFC2X3')` writes valid files.
- **Changed results:** files with hidden geometry give fewer triangles;
  `Scene.textures` hold the tinted image of a colorized texture and the
  material no longer carries `extras.sketchup.colorized`; differently named
  materials of the same colour stay separate; `addText()` stores the leader as
  a vector; strings keep leading and trailing whitespace; `styles` on classic
  files, `materialId` and `point` on annotations are filled where they were
  empty.
- Classes that **implement** the model interfaces need the new members.

## 1.7.0

- **Privacy:** `openExisting()` and the code made by `toDartCode()` no longer
  write the path of a temporary file, with your user name, into the saved
  file. `addTextureMaterial` and `addImage` take an optional `filename`.
- **Colours as in SketchUp:** unpainted faces take the model's front and back
  face colours (`ParseOptions(unpaintedFaces: 'tag')` for the old ones), GLB
  files hold linear colours and textures that are no longer darkened, and
  colorized textures are marked.
- **More files open:** SketchUp 2019 and 2020 files whose tags carry a line
  style; scenes of 2015 to 2020 files are no longer lost. Damaged files throw
  `SkpParseError`.
- `Edge.layer`, `Face.layer`, `Definition.looseEdgeRuns()`, curve sets and arcs
  in scenes, saved scenes (`pages`) with the entities they hide and the
  properties they save, guides inside components, the line of a dimension, tags
  and visibility of texts and dimensions, several attribute dictionaries per
  entity, document options in the writer.
- STL files of painted models can be printed; IFC writes curves, names with any
  character and the visibility of tags; DXF refuses malformed meshes.
- **Changed results:** the IFC default scale is millimetres (it was inches),
  `Definition.guid` and `Instance.guid` are in the order SketchUp shows, tag
  colours are no longer listed as materials, and scene `properties` of 2021+
  files hold the dynamic attributes only.
- Classes that **implement** `Edge`, `Face`, `Definition` or `GeometryHost` need
  the new members.

## 1.2.0

- **Groups can now carry attributes.** `addGroup`/`addGroupInstance` gained
  `attributes`/`attributeDictName` parameters, matching what `addInstance`
  already offered — a group only gets a real attribute container when one
  is actually given, instead of always writing a null pointer.
- `addTextureMaterial` gained `applied_width` support (alongside the
  existing `applied_height`), and `addMaterial`/`addTextureMaterial`
  gained `opacity`.
- Added `addImage` — writes a genuine SketchUp Image entity (File →
  Import → Image), distinct from a textured face.
- Ported VFF (2021+) scene ("pages") and linear dimension parsing from
  Python — surfaced as `SkpModel.pages`/`SkpModel.dimensions`.
- Fixed `Scene.meshIndex` entries getting the same, wrong `name` cascaded
  down from the outermost ancestor instance instead of each mesh's own
  correctly-nested name.
- Fixed a TLV header-scan off-by-one that could silently drop a record
  whose 6-byte header exactly filled the remaining buffer space.
- Fixed legacy Dynamic Component attribute lookup returning empty even
  when a file genuinely had Dynamic Component data.
- Fixed `CoEdge.orientation` being inverted (raw storage bit passed
  through instead of the documented `+1`/`-1` contract).
- Fixed an empty component/group definition name being fabricated into a
  placeholder (`"Def123"`) on `openExisting()`/`toDartCode()` replay.
- Fixed GLB export silently merging differently-textured materials that
  happened to average to the same flat color, and embedded texture images
  into exported GLB files for the first time.
- Fixed a SketchUp-2020 filler-recovery heuristic that could misdetect a
  value that was a multiple of 256.
- Writer now validates every `material`/`backMaterial`/`layer` argument
  against handles the same builder actually issued, raising immediately
  on a mismatch instead of silently accepting a stray value.

## 1.1.0

- **Write support** — `create()` returns an `SkpBuilder` that assembles a
  legacy MFC `CArchive`-format `.skp` file: geometry (`addFace`,
  `addCircle`, `addArc`, `addPolyline`, including holes and
  non-coplanar auto-triangulation), solid-color and PNG/JPEG-textured
  materials, named layers, reusable component definitions with multiple
  positioned instances, groups, and custom key/value attribute
  dictionaries — then `save(path)`/`toBytes()` writes it out. No
  SketchUp SDK involved at any point.
- **Edit support** — `openExisting(path)` loads an existing legacy-format
  file, replays everything this package's own reader understood back
  through the writer API, and returns a builder more geometry can still
  be added to before saving.
- Ports the same feature set already shipped in the Python package this
  release, verified byte-identical to Python's own output on the same
  input and validated against the real SketchUp SDK.

## 1.0.0

- Added native Wavefront OBJ exporter (`toObj`/`exportObj`) plus a companion
  MTL material-library writer (`toMtl`), linked via `mtllib` and an
  `exportMtl` flag on `exportObj`.
- Added native STL exporter (`toStlAscii`/`toStlBinary`/`exportStl`), ASCII
  and little-endian binary, with an optional unit-scale multiplier.
- Added native PLY exporter (`toPlyAscii`/`toPlyBinary`/`exportPly`), ASCII
  and little-endian binary, carrying positions, normals, UVs, and RGBA
  vertex colors.
- Added native 3D DXF exporter (`toDxf`/`exportDxf`) targeting AutoCAD R2000
  (`AC1015`) compliance, in both `3dface` and AutoCAD Polyface Mesh
  (default) modes — verified opening cleanly in real desktop AutoCAD, not
  just lenient DXF readers.
- Added native IFC4 (BIM) exporter (`toIfc`/`exportIfc`) with full spatial
  hierarchy, tessellated geometry, element classification, dynamic
  properties, material colors, and layer preservation — validated with
  IfcOpenShell.

## 0.3.0

- Added `buildScene()` scene-baking API (`Scene`, `MeshIndex`, `GlbPrimitive`) for world-space, triangulated mesh outputs.
- Added binary glTF 2.0 (GLB) export functions (`toGlb`, `exportGlb`, `toGlbBytes`).
- Added canonical JSON export (`toJson`) matching cross-platform schema.
- Added `meta/meta.dat` units parsing (`model.units`).
- Added face UV transforms (`uvTransform`, `uvTransformBack`) and back-face material handling.
- Added layer, face, and instance hidden visibility flags (`hidden`).
- Added ZIP decompression-bomb size cap and recursion/cycle guard in scene baking.
- Routed internal debug/warning logs through `ParseOptions.onLog` callback.

## 0.2.0

- SketchUp 2025 support.
- Materials rendering support.
- Older SKP version fixes.
- Version bump to 0.2.0.

## 0.1.1

- Add comprehensive documentation and package installation details.

## 0.1.0

- Initial release of the OpenSKP Dart package.
