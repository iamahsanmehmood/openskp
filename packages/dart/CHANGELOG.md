# Changelog

The releases 1.3.0 to 1.6.0 and the details of every release are in the
[project changelog](https://github.com/iamahsanmehmood/openskp/blob/main/CHANGELOG.md).

## Unreleased

- **Concave and multi-hole triangulation area tests:** verified `earcut.dart`
  against exact face areas across 7 writer-built concave and multi-hole shapes
  (`L`, `U`, 5-tooth comb, rectangle/`L`/`U` with 3 holes, and a tilted 3D `U`
  with a hole) in `test/triangulator_test.dart` (**Changed results:** none;
  Dart already covered 100% of every shape) (#285).

- **Writer non-finite coordinate, placement, and opacity checks:** `create()`
  now throws `SkpWriteError` before writing anything when `NaN`, `+infinity`,
  or `-infinity` is passed to `addFace` (including `holes` and
  `autoTriangulate`), `addPolyline`, `addCircle` (`center`, `normal`,
  `radius`), `addArc` (`center`, `normal`, `radius`, `startAngle`,
  `endAngle`), `addInstance` / `addGroupInstance` / `addGroup` / `addImage`
  (`translation`, `matrix3x3`, `rotation`), or `addMaterial` /
  `addTextureMaterial` / `addTextureMaterialBytes` (`opacity`), matching
  Python (#844, #857) while leaving the builder usable on rejected calls
  (**Changed results:** none for finite inputs) (#285).

- **Classic `CMaterial` colour alpha without the opacity flag:** `Legacy` now
  ignores the unused 4th RGBA byte of a solid classic `CMaterial` (`color.a`
  stays `255`, matching textured `CMaterial`, 2021+ VFF `material.xml`, and
  SketchUp's own C API) and reads opacity solely from the `opacity` double
  gated by `use_opacity` (**Changed results:** classic files from external
  writers with `color.a < 255` and `use_opacity == 0` now read opaque instead
  of translucent, and `use_opacity == 1` materials with `color.a < 255` are no
  longer double-multiplied; SketchUp-saved and 2021+ VFF files are unchanged)
  (#837).

- **2021+ and classic face attribute dictionaries parity tests:** verified
  `Face.attributeDictionaries` against SketchUp's C library across 2021+ VFF
  and classic MFC models (multiple dictionaries, all VFF value types, empty
  dictionaries, UV-positioned faces, and component-definition faces) and added
  matching cross-language tests in `test/face_attribute_dictionaries_test.dart`
  (#285).

- **SketchUp 3, 4, and 5 definition thumbnails and unreadable root error:**
  fixed `LegacyReaders.readCamera` (`8`-byte tail instead of `10` for `ver < 6`),
  `LegacyReaders.readThumbnail` (no entity preamble in SketchUp 3; always read
  the trailing `CDib` pointer in SketchUp 3, 4, and 5), and bidirectional
  definition GUID string-marker re-anchoring (`[-1, 1, -2, 2, -3, 3, -4, 4]`)
  so SketchUp 3, 4, and 5 files with rendered definition thumbnails read all
  trailing root geometry; also throws `SkpParseException` (`root entity list
  unreadable`) when a classic file declares `root_count > 0` and zero root
  entities can be read instead of silently returning an empty model (**Changed
  results:** previously empty/failing SketchUp 3/4/5 models with rendered
  definition thumbnails now read cleanly, and unreadable first root entities
  raise instead of returning empty; existing valid files are unchanged) (#831).

- **Writer RGBA alpha as opacity and positive curve radius check:** `addMaterial`
  now writes an RGBA colour with alpha below 255 and no `opacity` as the
  material's opacity (`a / 255`, `use_opacity` on) and stores colour alpha `255`
  (an explicit `opacity` wins while still storing colour alpha `255`), matching
  Python (#841, #837) and verified with SketchUp 2025's C API; `addCircle` and
  `addArc` (at root and on component definitions) now throw `SkpWriteError` for
  a zero or negative radius (`<= 0`) while leaving the builder usable (#856,
  #845) (**Changed results:** RGBA materials with `a < 255` now round-trip with
  `color.a == 255` and `transparency == a / 255`, and non-positive circle/arc
  radii are rejected) (#285).

- **COLLADA 1.4.1 (`.dae`) and Google Earth KMZ export:** added `toDae`,
  `exportDae`, `DaeDocument`, `GeoLocation`, `locationFromAttributes`,
  `locationFromModel`, `defaultKmzInclude`, `toKml`, `toKmzBytes`, and
  `exportKmz` matching Python's COLLADA 1.4.1 (Z-up metres, normals, UVs,
  textures, `GOOGLEEARTH/double_sided`) and geo-located KMZ output (#285).

- **Pre-2014 classic `CImage` records and overstated definition counts:**
  `LegacyReaders.readImage` now gates the 16-byte GUID on `ar.ver >= 14`
  (SketchUp 2014+, matching `CComponentInstance` and `CGroup`) and the
  source-path string on `ar.ver >= 5` (or an inline string marker), and the
  classic definition loop stops when `definitionStartsAt` is false so files
  whose declared definition count exceeds the following definitions do not
  misread the root entity count (**Changed results:** previously refused or
  truncated SketchUp 4/7/8 files with images or overstated definition counts
  now parse cleanly; existing files are unchanged) (#853).

- **Hard-edge vertex normals:** `buildLocalFaceGroups` now includes the
  face side's normal (quantized to 6 decimal places, ties-to-even) in the
  vertex deduplication key, so faces meeting at a hard edge whose UVs
  coincide (such as corners at the origin) split into separate output
  vertices carrying each face's own normal instead of averaging across
  the crease (**Changed results:** scene and export vertex counts increase
  at previously merged hard-edge corners, e.g. a plain box at the origin
  now emits 24 vertices instead of 19; triangle counts are unchanged)
  (#850).

- **Classic linear dimensions attached inside components/groups and on edges,
  faces, and guides:** `Dimension.a` and `Dimension.b` in classic (SketchUp 3 to
  2020) files now follow instance paths (`CComponentInstance` / `CGroup`,
  including nested, mirrored, scaled, uniform-scale, and component-owned child
  paths) into the dimension owner's coordinate space and resolve `CVertex`,
  `CConstructionPoint`, `CEdge` midpoint/parametric, `CConstructionLine`
  parametric, and `CFace` anchor connections (**Changed results:** previously
  `null` endpoints on classic component-attached or edge/face/guide dimensions
  now populate, e.g. `capilla_quiroz_v17.skp` goes from 2/28 unresolved to 0/28;
  2021+ VFF files are unchanged) (#840).

- **Classic scenes saved by SketchUp 2025:** `legacy_pages.dart` now accepts
  capture-flag bit `0x200` (`SUSceneSetUseEnvironment`, mask `0x3FF`), so
  classic `.skp` files saved down from SketchUp 2025 return all saved scenes,
  cameras, hidden layers, and hidden entities instead of `0` scenes
  (**Changed results** for SketchUp 2025 saves in classic format) (#836).

- **2021+ VFF texture image lookup order and PBR map exclusion:**
  `Geometry._extractTexture` now checks `textureFilename` first, then
  `<mat:images><mat:image path>` (with or without leading `./`, in the same
  folder or another material's folder), and only then the `materials/<folder>/`
  sibling fallback, while excluding `thumbnail.*` and any map listed by
  `<mat:pbrMR>` (`normal_texture`, `roughness_texture`, `metallic_texture`,
  `occlusion_texture`), matching `SUTextureGetImageRep` (**Changed results**
  for 2025 PBR materials sharing colour textures across folders) (#285).
- Added `Edge.castsShadows` (default `true`) for both 2021+ VFF (`D307` bit `0x02`, `true` when absent) and classic MFC (`CDrawBase` byte 3; SketchUp 3 files read `true`) files (#835).
- Classes that **implement** `Edge` need the new `castsShadows` getter.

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
