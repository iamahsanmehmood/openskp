# Changelog

The releases 1.3.0 to 1.6.0 and the details of every release are in the
[project changelog](https://github.com/iamahsanmehmood/openskp/blob/main/CHANGELOG.md).

## Unreleased

- **Unified classic writer baseline, per-builder model GUID, and shared `CSkFont`:**
  `create()` now assigns each `SkpBuilder` a fresh random UUIDv4 model GUID at
  `0x34..0x43` (stable across repeated `toBytes()` calls, replaceable via
  `setGuid()`, and preserved from the source file by `openExisting()`), matching
  C++, Rust, and `SUModelCreate`, and `_ensureGeometryWriter()` now reuses
  `_definitionWriter`'s `_dimFontSlot` so component and root dimensions/texts
  share a single `CSkFont` object per file across all six classic writers
  (**Changed results** for `0x34..0x43` on newly created files and `-36` bytes
  when both a component definition and the root model contain dimensions or
  texts) (#285).
- **Colorized textures baked in `Scene` and `InstancedScene`:** `buildScene()`
  and `buildInstancedScene()` now bake colorized PNG textures natively via
  `package:archive` (and colorized JPEG textures at quality 95 when the new
  optional `ParseOptions(imageCodec: ...)` is provided) directly into
  `Scene.textures` and `InstancedScene.textures` once per unique `(texture,
  colorizeType, color, avgColor)`, using `<mat:texture avgColor>` in 2021+ VFF
  files (falling back to the decoded pixel mean only when `avgColor` is absent),
  matching `SUTextureGetColorizedImageRep` within `1/255`, keeping sRGB
  `baseColorFactor`, and clearing `extras.sketchup.colorized` so `toGlb` /
  `toInstancedGlb` embed the baked image without re-decoding (**Changed results**
  for `Scene.textures`, `InstancedScene.textures`, and `gltfMaterials` `extras`
  on colorized materials) (#285).
- **Material of text labels and dimensions:** `TextEntity.materialId` and
  `Dimension.materialId` (`int?`) are now populated across classic (pre-2021
  MFC `CDrawingElement` material slot) and 2021+ VFF (`07D0 > 07D1`, including
  `SkpModel.dimensions`) files, resolving through `SkpModel.materialsById` and
  `Material.id` and remaining `null` when unpainted, matching C++ (#746) and
  `SUDrawingElementGetMaterial` (**Changed results** for painted and default
  `"*"`-material labels and dimensions) (#285).
- **Writer options for in-memory textures, dimension text, polyline tags, and section planes:**
  added `SkpBuilder.addTextureMaterialBytes` (PNG, JPEG, and TIFF bytes in
  memory with automatic `.png` / `.jpg` / `.tif` stored filename fallback),
  custom `text` on `addDimension`, `layer` on `addPolyline`, `layer` / `hidden` /
  `locked` on `SkpBuilder.addSectionPlane`, `ComponentDefinitionBuilder.addSectionPlane`
  for section planes inside component definitions, and `SectionPlane.layer` in
  the classic reader, matching C++ (#762, #766, #285).
- **Classic model styles and full `Style` metadata:** `SkpModel.styles` is now
  populated for classic SketchUp 6–2020 files (`lib/src/legacy_styles.dart`)
  with `name`, `description`, `frontColor`, `backColor`, `items` (`Map<int,
  StyleItem>` with `style.xml`-spelled values, including item `2005` Material
  Transparency), empty `folder`, and `active`, `workingCopy`, and `modified`
  flags, matching C++ (#739); 2021+ VFF styles (`styles/<folder>/style.xml` and
  `0602 > 7869`) now also populate `description`, `items`, `folder`, `active`,
  `workingCopy`, and `modified` (**Changed results** for `SkpModel.styles` on
  classic SketchUp 6–2020 files and additional `Style` fields on 2021+ files)
  (#285).
- **Textured-material average colour in the classic writer:** `create()` and
  `openExisting()` (`writeTexturedMaterial()`) now decode PNG textures via the
  built-in `package:archive` PNG decoder and write SketchUp's unweighted
  integer-floor RGBA average `[avg_r, avg_g, avg_b, avg_a, 0, avg_r, avg_g,
  avg_b, 255]` into `CMaterial` instead of hardcoded white `(255, 255, 255)`,
  matching `SUMaterialGetColor` and `SUTextureGetAverageColor` in `SketchUpAPI`;
  JPEG, TIFF, and undecodable or oversize (`> 178,956,970` pixels) images keep
  `(255, 255, 255, 255)` (**Changed results** for `Material.color` on PNG
  textured materials written by `create()` / `openExisting()`) (#285).
- **Classic scenes, `Page.selected`, nested-component vertex labels, and `SkpModel.camera`:**
  `readPageList` now tries the four `(pid, compact)` scene-record layouts after
  the schema/version default so SketchUp 2018 schema-12 compact scene lists
  parse, `Page.selected` marks the active scene in both classic and 2021+ VFF
  (`6D62`) files, classic `CText` labels attached to a vertex inside nested
  components compose their instance path transforms into `TextEntity.point`,
  `ViewCamera` / `SkpModel.camera` exposes the saved view across classic
  (`CCamera`) and 2021+ VFF (`FA01 > 34BC`) files, and `_readEntityListInner`
  guards null tags (`0x0000`) during slot-base candidate probing (**Changed
  results** for classic scene lists, `Page.selected`, nested vertex label
  points, and `SkpModel.camera`) (#754).
- **Model and entity attribute dictionaries in `openExisting()`:**
  `extractClassicDefaults()`, `buildBlankV17()`, `create()`, `openExisting()`,
  and `parseLegacy()` now preserve every non-`ModelProperties` model attribute
  dictionary (not only `GeoReference`, including empty `""` names and 0-key
  dictionaries) and typed entity attribute dictionaries across component and
  group definitions (`isGroup`), component instances, groups (`addGroupInstance`),
  faces, solid and textured materials, and `Layer0` plus custom tags across all
  13 classic `CAttributeNamed` value types (`Null`, `Byte`, `Short`, `Int32`,
  `Float`, `Double`, `Bool`, `Color`, `Time`, `String`, `Array`, `Length`,
  `Point3d`, `Vector3d`) (#559).
- **Classic `openExisting()` settings across SketchUp 3–2020 and TIFF textures:**
  `extractClassicDefaults()`, `buildBlankV17()`, `create()`, and `parseLegacy()`
  now derive `AreaUnit = LengthUnit`, `VolumeUnit = LengthUnit`, and
  `AreaPrecision = VolumePrecision = 2` when absent on SketchUp 2019 and older
  files; decode SketchUp 8 `CSkpStyle` `kind = 5` RGBA colour and `kind = 3`
  signed-int properties, SketchUp 3–6 tail `UnitsOptions` / `PageOptions` /
  `SlideshowOptions`, SketchUp 4–5 `CCamera` tails, and SketchUp 3 inline
  cameras, `CShadowInfo`, `"Style"` metadata, and `CSkFont` records; preserve
  `DisplayShadows` and all non-style `CRenderingOptions` fields across schemas
  `22..39`; round-trip the model `GeoReference` `CAttributeNamed` dictionary
  (`SUModelIsGeoReferenced`); and carry little- and big-endian TIFF textures
  (`II*\x00` / `MM\x00*`) verbatim via `CDib` `subtype = 3` (#559).
- **OpenSKP defaults for the classic v17 blank document:** `buildBlankV17()` and
  `create()` now build the `6,068`-byte classic `{17.0.1}` blank document with
  OpenSKP's own defaults (`"OpenSKP Default"` plain white style with
  `(242, 242, 242)` / `(148, 166, 184)` face shading, `(90, -120, 80)` `35°`
  perspective start camera, `"Verdana"` `10` pt annotation font, unlocated
  equinox shadow settings, decimal units, and deterministic OpenSKP style GUIDs),
  while `openExisting()` extracts and preserves the opened file's own defaults;
  removed `test/fixtures/blank_v17.skp` (**Changed results** for newly written
  classic `.skp` start view and style) (#559).
- **Text label `leader` vector in writer and reader:** `SkpBuilder.addText()`
  and `ComponentDefinitionBuilder.addText()` now write `leader` directly into
  the `CText` leader slot instead of `point + leader` (matching
  `SUTextGetLeaderVector` in `SketchUpAPI`), and `TextEntity.leader` exposes the
  stored 3-vector across classic (pre-2021) and 2021+ VFF files (`labelPoint`
  retains the same stored value for compatibility; files written by earlier
  versions of OpenSKP keep their stored `point + leader` value and cannot be
  told apart) (#285).
- **Hidden entities and back-side texture placement in scenes:** `buildScene()`
  now omits faces (`Face.hidden`) and group/component placements carrying
  SketchUp's *Hide* flag (and everything nested inside a hidden placement) by
  default, `buildInstancedScene()` omits hidden faces from
  `InstancedMeshResource` primitives while keeping hidden placements as
  `InstancedNode` entries with `hidden == true`, and
  `ParseOptions(includeHidden: true)` restores hidden geometry in both. Faces
  sharing one textured material on front and back with differing UV placement —
  whether painted on both sides or inheriting that texture on an unpainted side
  from a painted enclosing instance or group — are now emitted as two
  single-sided triangle sets with each side's own UVs, verified against
  `SketchUpAPI` (`sdk_scene_hidden_back_uv_{2017,2020,2021}.skp`) and `create()`
  (#754).
- **Scene instance paint, tag, and inherited texture ground-truth tests:**
  added `SketchUpAPI` 2017, 2020, 2021+ (`sdk_scene_instance_paint_{2017,2020,2021}.skp`)
  and `create()` ground-truth verification across `parse()`, `buildScene()`, and
  `buildInstancedScene()` for plain and textured painted component instances and
  groups on non-default tags, inherited textured UVs on unpainted faces,
  own-material face preservation, and two-level nested unpainted instances (#559).
- **Tag line style name on `Layer`:** `Layer.lineStyle` (`String`, `""` when
  unset) now exposes each tag's SketchUp line style name across 2021+ VFF
  (`913C` / `0802`) and classic 2019–2020 (`CCustomLineStyle`) files, matching
  `SULayerGetLineStyle` + `SULineStyleGetName` (#285).
- **Exact attribute and entity strings:** 2021+ VFF `material.xml` material
  names preserve literal tabs and `\n` (XML 1.0 §2.11 EOL normalization without
  `XmlDocument`'s §3.3.3 whitespace folding, matching `SUMaterialGetName`),
  2021+ `SkpModel.layers` resolves `Layer_*` material folders through
  `8C3C > 8F3C` to the exact `8D3C` tag name (preserving `\r\n`, matching
  `SULayerGetName`), and classic `CAttributeNamed` dictionaries with an empty
  name (`""`) are preserved (#285).
- **Classic v17 blank document built in code:** `create()` and `openExisting()`
  now construct the empty SketchUp 2017 (`{17.0.1}`, `5,796` bytes) document
  field by field in `lib/src/blank_document.dart` (`buildBlankV17()`) and take
  every splice offset, length, and MFC store-map slot from that builder.
  Removed `lib/src/scaffold_data.dart` and `lib/src/scaffold/blank_v17.skp` so
  the published package ships no SketchUp-written bytes while keeping written
  `.skp` output byte-identical (#559).

- **Per-instance `InstancedNode.hidden` flag:** `buildInstancedScene()` now sets
  `InstancedNode.hidden` (`bool?`) on every placed component instance and group
  from its own SketchUp *Hide* flag across classic (pre-2021) and 2021+ VFF
  files (`false` on `ROOT`, `null` when unset or on scenes read back with
  `fromFragments`), matching TypeScript and Rust (#285, #527).

- **Classic scene narrow-scan fallback:** when `readPageList` gives up on a
  classic (pre-2021) `CViewPage` list with an unknown layout or capture-flags
  word, `parseLegacy` now falls back to `scanPages` to recover scene `name` and
  `hiddenLayers` for `0x0c00` / `0x0c20` scene records, matching Python, C++,
  and Rust (#285).

- **Definition- and model-level attribute dictionaries:** classic (pre-2021)
  `CComponentDefinition` records now populate `Definition.attributeDictionaries`
  with typed values; `SkpModel.attributeDictionaries` (shared on
  `model.root.attributeDictionaries`) reads model-wide dictionaries from both
  2021+ VFF (`F601`) and classic pre-2021 headers (excluding internal
  `ModelProperties`); and `buildScene()` populates
  `InstanceNode.definitionAttributeDictionaries` stringified (#285).
- **Attribute dictionaries in JSON export:** `toJson(model, scene)` now
  writes `attribute_dictionaries` alongside `properties` on every
  `scene_hierarchy` node and `mesh_index` entry (#285).
- **Face-anchored text points:** classic (SketchUp 3–2020) `CText` records
  anchored on a `CFace` (`connKind == 7`) and 2021+ VFF `0x55F0` texts with
  `0x5209 == 7` now reconstruct `TextEntity.point` in the target face's
  outer-loop basis and lift it through any component or group instance path,
  matching `SUTextGetPoint` (#559).
- **Classic text anchors and labels:** classic (pre-2021) `CText` vertex
  anchors (`connKind == 2`) only resolve when `connectionPaths` carries no
  `extra` reference or nested instance paths, `_textDelimiter` never borrows
  bytes from before `r.pos`, and unanchored `ctype == 2` fallback scans never
  read into `labelPoint`, keeping `texts` identical across all six ports
  (#559).
- **Material names on scenes and GLB:** `buildScene()` and
  `buildInstancedScene()` keep each SketchUp material's `name` on
  `gltfMaterials` (leaving unpainted face materials unnamed) and keep
  differently named materials of the same colour separate; `toGlb` /
  `exportGlb` and `toInstancedGlb` / `exportInstancedGlb` write `name` into
  glTF `materials` (#285).
- **Colorized textures in GLB:** `toGlb` / `exportGlb` and `toInstancedGlb` /
  `exportInstancedGlb` with `textures: true` bake colorized PNG textures out of
  the box (shift or tint within 1/255 of SketchUp's own result, once per
  colour, using the existing `archive` dependency). Pass an optional
  `SkpImageCodec` (`imageCodec:`) to also bake colorized JPEG textures at
  quality 95; without it, colorized JPEGs keep their tinted factor with one
  warning. JPEG EXIF `APP1` orientation blocks are stripped without
  re-encoding, and textures above 178,956,970 pixels keep their source bytes
  and tinted factor with one warning (#285).
- **SketchUp 3 files:** curves and arcs, painted component and group instances,
  text fonts, infinite guide lines and zero-material headers in SketchUp 3
  (`{3.0.x}`) files are read properly (#284).
- **Color by Tag:** `SkpModel.colorByTag` reads SketchUp's active *Color by Tag*
  (`DisplayColorByLayer`) style setting in SketchUp 4–2020 and 2021+ files
  (#697).
- **Textures and writer parity:** `addFace` and `addCircle` solve `frontUv` /
  `backUv` in SketchUp's normal-derived basis and scale pins by
  `(appliedWidth, appliedHeight)`; `openExisting()` and `toDartCode()` keep
  `appliedHeight` instead of resetting it to `1.0` (#696). Faces with both UV
  pins and attributes keep their attribute dictionaries in SketchUp, and curves
  drawn over existing edges split cleanly without dropping the curve (#693).
- **Changed results:** `buildScene()` and `buildInstancedScene()` project
  default face UVs in SketchUp's basis (changing UVs on nearly horizontal and
  downward textured faces to match SketchUp and Python, #696), keep front and
  back sides separate whenever they do not resolve to the same material even if
  their RGB colours match (#697), keep differently named materials of the same
  colour separate on scenes, GLB, and OBJ/MTL exports (#285), and with
  `ParseOptions(unpaintedFaces: 'tag')`
  colour each unpainted face side by its own `Face.layer` tag before falling
  back to the placement's tag (#697), and preserve tabs, line breaks, and empty
  dictionary names in VFF material/tag names and classic attribute dictionaries
  (#285).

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
