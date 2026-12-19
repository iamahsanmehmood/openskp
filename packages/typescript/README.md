# OpenSKP

**The open-source SketchUp (`.skp`) file parser, writer, and converter — TypeScript / JavaScript edition.**

Parse, write, and convert `.skp` files without SketchUp. No SDK. No
license. Zero native dependencies — `fflate` handles ZIP extraction,
`earcut` handles triangulation, and `flatbuffers` handles Fragments (`.frag`)
serialization, so it runs anywhere JavaScript does: Node.js or the browser.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![npm](https://img.shields.io/npm/v/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![Node](https://img.shields.io/node/v/openskp.svg?logo=node.js&logoColor=white)](https://www.npmjs.com/package/openskp)

🏠 [openskp.com](https://openskp.com) · 🌐 [Try the Live Web Viewer](https://iamahsanmehmood.github.io/openskp/) · 📖 [Docs](https://iamahsanmehmood.github.io/openskp/docs/) · [Changelog](https://github.com/iamahsanmehmood/openskp/blob/main/CHANGELOG.md)

![A house model read from a .skp file, turning around](https://raw.githubusercontent.com/iamahsanmehmood/openskp/main/assets/demo.gif)

Questions and ideas are welcome in [Discussions](https://github.com/iamahsanmehmood/openskp/discussions). If OpenSKP is useful to you, a [star on GitHub](https://github.com/iamahsanmehmood/openskp) helps others find it.

> [!IMPORTANT]
> This project was built by reverse engineering a proprietary binary format. It is not affiliated with or endorsed by Trimble Inc. or SketchUp.

## What is OpenSKP?

OpenSKP is an open-source, cross-platform parser for
SketchUp binary files — reverse-engineered from both the modern **VFF
container** (SketchUp 2021+) and the classic **MFC `CArchive`** container
(SketchUp 3–2020; see [version support](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)). It gives you full programmatic access to geometry,
materials, components, layers, and metadata, with no SketchUp installation
and no proprietary SDK required. The same parser and export API also ship
as first-class packages for Python, .NET, Dart, and C++ — see the
[project README](https://github.com/iamahsanmehmood/openskp) for the full
cross-language picture.

This package can also *write* new `.skp` files from scratch, and edit
existing ones, checked byte-for-byte in CI against the SDK-validated
Python writer (see [Writing](#writing) below and
[Writer validation](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#writer-validation)).

## Features

- **Full-fidelity parsing** — vertices, edges, faces, normals, UV
  coordinates, nested component hierarchies, layers/tags, materials,
  textures, styles, and dynamic-component attributes.
- **Both SketchUp file generations** — modern VFF (2021+) and classic MFC
  (SketchUp 3–2020) containers, transparently, behind one `parseSkp()`/`.parse()`
  call.
- **Scene baking** — an opt-in `buildScene()` pass resolves the full placed
  scene graph to world-space, triangulated, export-ready geometry.
- **Instancing preserved** — `buildInstancedScene()` keeps SketchUp's own
  instancing instead of baking it out: unique geometry once, plus one
  transform per placement, so a component placed 1,000 times costs one copy
  of its buffers. Losslessly — no decimation or quantisation. See
  [Choosing an API](#choosing-an-api).
- **Native multi-format conversion** — glTF (GLB), Wavefront OBJ/MTL, STL,
  PLY, AutoCAD DXF (3DFACE and Polyface Mesh), IFC4 (BIM/ISO 10303-21 STEP),
  ThatOpen Fragments (.frag binary for high-speed Web BIM streaming), and
  JSON — all written from scratch, no third-party CAD/BIM SDK involved.
  The DXF writer is verified against real desktop AutoCAD, not just lenient
  DXF readers. Also COLLADA 1.4.1 (`.dae`) and Google Earth KMZ, placed on
  the globe from the model's own SketchUp geo-location.
- **Runs anywhere JavaScript does** — zero native dependencies, works in
  Node.js and directly in the browser from a `File`/`Blob`.
- **Structured observability** — opt-in progress reporting and
  structured, location-carrying parse errors.
- **Write support** — build new `.skp` files from scratch in either the
  classic SketchUp 2017 (`create()`) or modern SketchUp 2021+ VFF
  (`createVff()`) container: geometry (including true, editable circular/arc
  curves, freeform polylines, faces with holes cut out, and non-planar
  auto-triangulation), materials (solid + PNG/JPEG textures), layers/tags,
  nested component definitions and groups, instance rotation/visibility,
  annotations (texts, linear dimensions, guides, and section planes), scenes,
  the start camera (`createVff()`), and custom attribute dictionaries — or load and
  extend an existing classic file with `openExisting()` or a 2021+ VFF file
  with `createVff(template)`. No SDK or bundled `.skp` template at runtime;
  checked byte-for-byte in CI against the SDK-validated C++ and Python writers
  (see [Writer validation](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#writer-validation)
  and [Writing](#writing) below).

## Installation

```bash
npm install openskp
```

## Quick Start

```typescript
import { SkpFile } from 'openskp';

// Node.js
const skp = SkpFile.open('model.skp');
const model = skp.parse();

console.log(model.version, model.layers.length, 'layers');

// Inspect definitions (component geometry) - model.definitions is a Map
for (const [id, defn] of model.definitions) {
  console.log(`${defn.name}: ${defn.faces.length} faces, ${defn.vertices.length} vertices`);
}

// model.root holds whatever is placed directly in the model, not inside
// any component/group
console.log(model.root.instances.length, 'root-level instances');

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
const scene = skp.buildScene();
console.log(scene.glbPrimitives.length, 'renderable mesh primitives');

// Or keep the file's instancing instead of baking it out: unique geometry
// once, plus a transform per placement.
const instanced = skp.buildInstancedScene();
console.log(instanced.meshResources.length, 'unique meshes');
```

In the browser, parse a `File` or `Blob` (for example from an
`<input type="file">`), or pass any `Uint8Array` (including a Node.js
`Buffer` from `fs.readFileSync` or `builder.toBytes()`) directly:

```typescript
import { parseSkp } from 'openskp';

async function read(file: File) {
  return parseSkp(await file.arrayBuffer());
}
```

## Command line

The package also provides an `openskp` command (Node.js), with the same
commands and output as the Python package's:

```bash
# Inspect version, units, counts, tags, and materials
npx openskp info model.skp

# Convert to .glb, .obj, .stl, .ply, .dxf, .ifc, .json, .dae, or .kmz (inferred from extension)
npx openskp convert model.skp output.glb
npx openskp convert model.skp output.glb --textures --instanced  # embed textures, share component meshes
npx openskp convert model.skp output.obj
npx openskp convert model.skp output.kmz --latitude 48.8584 --longitude 2.2945

# Purge unused definitions, materials, tags, empty tag folders, styles, and thumbnails (2021+ .skp)
npx openskp purge model.skp --dry-run
npx openskp purge model.skp model_purged.skp
npx openskp purge model.skp model_purged.skp --json

# Repair damaged 2021+ .skp files (never modifies the input)
npx openskp repair broken.skp --dry-run
npx openskp repair broken.skp fixed.skp
npx openskp repair broken.skp fixed.skp --json

npx openskp --version
```

## Choosing an API

Three entry points, in increasing order of what they compute. Each one
re-parses the file independently, so you only pay for the one you call.

| Use | When |
|---|---|
| `parseSkp()` / `.parse()` | You want the file's raw contents — definitions, layers, materials, metadata — with no scene-graph instancing resolved. Fastest and lightest. |
| `buildScene()` / `.buildScene()` | You want a flat, world-space, triangulated scene to hand straight to a renderer or an exporter (`toGLB`, `toOBJ`, `toSTL`, `toIFC`, …). Every placement is baked into its own vertex buffers. |
| `buildInstancedScene()` / `.buildInstancedScene()` | You want the same geometry, but with the file's instancing preserved: each definition triangulated once and referenced by every placement. |

### The memory tradeoff

`buildScene()` bakes each placed instance into its own world-space buffers,
so its output scales with:

```
definition geometry x number of placed instances
```

`buildInstancedScene()` stores each distinct definition once and puts the
placement on the node, so it scales with:

```
unique geometry + instance transforms
```

For a model that reuses components heavily — furniture, facade panels,
fixtures, anything repeated — that is the difference between an output that
grows with the model's *placement count* and one that grows with its
*distinct content*. On a synthetic scene of one 24-face component repeated
1,000 times, the geometry buffers are 1,000x smaller (3,562 KB vs 3.6 KB)
and the exported GLB is 48x smaller.

The cost is that you must apply the node transforms yourself (or hand the
result to `toInstancedGLB()`, or to any glTF/three.js-style scene graph,
which do it natively). If you just want flat triangles, `buildScene()` is
still the simpler call.

**This is lossless instancing preservation, not mesh decimation.** No
vertices are removed, merged, quantised or approximated. The triangles are
exactly the ones `buildScene()` produces; they are stored once and
referenced N times instead of copied N times. The test suite asserts this
directly, by flattening the instanced result and comparing it against the
baked one on the repository's real `.skp` fixtures.

### Coordinate systems and units

SketchUp stores geometry in **inches on a Z-up** axis system. Both scene
builders convert to **metres on glTF's Y-up** axes, applying the same
`(x, y, z) -> (x, z, -y)` swap, so:

- `GlbPrimitive.positions` are in metres, Y-up, relative to `GlbPrimitive.origin`
  (zero within 100 m of the origin); add `origin` (or call `worldPositions(prim)`)
  when reading raw positions, or set your mesh/node translation from `origin` when
  drawing.
- `LocalPrimitive.positions` / `normals` are in metres, Y-up, and in
  **definition-local space** relative to `InstancedMeshResource.origin` (already
  folded into each placing `InstancedNode.matrix`) — no instance transform applied.
- `InstancedNode.matrix` is a 16-element **column-major glTF matrix**, in
  metres, Y-up, and is **relative to its parent**. Compose the chain by
  walking the tree, exactly as glTF does. The root node's matrix is the
  identity (or translates by its `meshOrigin` when loose root geometry sits
  further than 100 m from the origin).
- `InstancedNode.positionMm` is the one exception: it is the node's
  **absolute** position in **millimetres on SketchUp's Z-up** axes, kept in
  that frame so it matches the baked path's `InstanceNode.positionMm`
  field for metadata comparisons.

Normals are left in local space deliberately. Transforming them is the
consumer's job (glTF's own rule: inverse-transpose of the node's upper-left
3x3), and deferring it is what keeps non-uniform and mirrored
(negative-determinant) scales correct without baking a per-placement copy of
the normal buffer.

### How material variants affect resource reuse

Two placements share a mesh resource when their *effective rendered
geometry* is identical — which is not the same as sharing a definition ID.
The same component renders differently depending on where it is placed, so
resource identity also accounts for:

- the **inherited instance material** (SketchUp's "paint the component"),
  which sets both the colour of unpainted faces and, through its texture's
  tile size, their UVs;
- **texture identity**, not just averaged colour — two different images can
  average to the same RGB;
- the **effective layer's fallback colour**, which is what an entirely
  unpainted face renders as.

So two instances of one definition painted with different materials produce
two resource *variants*, while two instances with the same effective context
share one. Front/back material resolution, per-face UV mapping and
double-sided-vs-split geometry all follow deterministically from the
definition plus those inputs. `InstancedMeshResource.variantKey` exposes the
resolved context if you need to see why a definition produced more than one
resource. Resource IDs (`mesh_0`, `mesh_1`, …) are stable and deterministic
for a given file.

### Current rendering settings

For classic (SketchUp 4–2020) and VFF files, `parseSkp()` exposes the model's
current settings independently of the styles catalog and saved scenes.

```ts
const model = parseSkp(bytes);
const mode = model.renderingOptions?.RenderMode;
const xray = model.renderingOptions?.ModelTransparency;
const cutsVisible = model.sectionDisplay?.cuts;
```

`renderingOptions` uses SketchUp option names. Colours are RGBA byte tuples.
Individual fields can be absent. `sectionDisplay` contains the two booleans
`planes` and `cuts`. Missing records return `null`, so applications can apply
their own defaults. Reading these values does not change scene generation.

### Edge and face visibility

SketchUp does not draw every edge it stores. Three flags suppress an edge:
`hidden` (explicitly hidden), and `soft`/`smooth` — the smoothing flags
that make a faceted surface read as curved. That last pair is why a
rounded model carries far more edges than it appears to: every curve is
triangles stitched by edges that define the shape and are never shown.

These are parsed and exposed on `Edge`, but acting on them is opt-in.

```typescript
import fs from 'fs';
import { parseSkp, isDrawableEdge } from 'openskp';

const buffer = fs.readFileSync('model.skp');
const model = parseSkp(buffer);
const visible = model.root.edges.filter(isDrawableEdge);
```

How much that saves is strongly model-dependent — measured across this
repository's fixtures, 27.3% of edges are non-drawable on aggregate, but
that ranges from **0.2% on a mostly-flat model to 66.1% on a
curved-surface one**. Use it in wireframe/hidden-line renderers built on
`parseSkp()` output, where drawing suppressed edges is both slower and
visually wrong.

For faces, both scene builders take an opt-in flag:

```typescript
const scene = buildScene(buffer, { respectEdgeVisibility: true });
```

This skips faces carrying SketchUp's "Hide" flag. It does **not** filter
edges, because neither scene builder emits edges — their output is face
triangles. Hidden faces are rare in practice (none in this repository's
fixtures), so expect this to be correct rather than dramatic; the edge
helper above is where the real saving lives. Off by default, since what
SketchUp draws is a display policy rather than a parsing fact.

### Cataloguing models

Two things an asset browser or block library needs, without paying for a
full parse or a render:

```typescript
import fs from 'fs';
import { extractThumbnail, buildScene } from 'openskp';

const buffer = fs.readFileSync('model.skp');

// The preview image SketchUp already saved inside the file. Reads
// container metadata only - no geometry parsing, no renderer.
const thumb = extractThumbnail(buffer);
if (thumb) {
  // thumb.data (raw bytes), thumb.mimeType, thumb.width, thumb.height
  fs.writeFileSync('cover.png', thumb.data);
}

// The model's overall size, computed during the bake.
const scene = buildScene(buffer);
if (scene.bounds) {
  const [w, h, d] = scene.bounds.size;       // metres, glTF Y-up
  console.log(`${w.toFixed(2)} x ${h.toFixed(2)} x ${d.toFixed(2)} m`);
  console.log('centre:', scene.bounds.center); // e.g. to frame a camera
}
```

`extractThumbnail()` prefers SketchUp's clean `model_thumbnail` over
`preview_thumbnail`, which has the red/green/blue axis lines drawn in and
reads as clutter on a catalogue card; `thumb.source` says which was used.

It returns `null` rather than throwing when there is no usable preview.
That includes **legacy (pre-2021 MFC) files**: those embed PNGs too, but
the container stores them without entry names, so a thumbnail cannot be
distinguished from a material's texture image without guessing.

`scene.bounds` is `null` for a model with no geometry, so an empty model
stays distinguishable from one sitting at the origin.
`buildInstancedScene()` exposes the same field, computed from the placed
node transforms so both builders agree.

### Exporting an instanced GLB

```typescript
import { SkpFile, toInstancedGLB } from 'openskp';
import * as fs from 'fs';

const instanced = SkpFile.open('model.skp').buildInstancedScene();

// Multiple glTF nodes reference the SAME mesh - the vertex and index
// buffers are written once, not once per placement.
fs.writeFileSync('model.glb', toInstancedGLB(instanced));

// Pass { textures: true } to embed the texture images, as with toGLB().
fs.writeFileSync('textured.glb', toInstancedGLB(instanced, { textures: true }));
```

A definition that resolves to several materials becomes one glTF mesh with
several primitives, which is glTF's normal representation — not several
nodes. `toGLB()` and `buildScene()` are untouched and still produce exactly
what they always have.

## Exporting

```typescript
import { toGLB, toInstancedGLB, toOBJ, toMTL, exportOBJ, toSTLAscii, toSTLBinary, exportSTL, toPLYAscii, toPLYBinary, exportPLY, toDXF, exportDXF, toIFC, exportIFC, toDAE, exportDAE, toKMZBytes, exportKMZ, GeoLocation, toFragments, toJSON } from 'openskp';

// Serialize a built scene straight to .glb bytes (in-memory, no disk I/O).
// Index buffers are written as UNSIGNED_SHORT when every index fits, which
// is the usual case - roughly halving the index data at no loss.
const glbBytes = toGLB(scene);

// Instancing-preserving GLB: one mesh, many nodes (see Choosing an API)
const instancedGlb = toInstancedGLB(instanced);

// Export to Wavefront OBJ string, plus a companion .mtl material library
const objText = toOBJ(scene, 'output.mtl');
const mtlText = toMTL(scene);

// Node.js only: writes both output.obj and output.mtl together
exportOBJ(scene, 'output.obj');

// Export to STL ASCII or Binary string/buffer
const stlText = toSTLAscii(scene);
const stlBytes = toSTLBinary(scene);

// Export to PLY ASCII or Binary string/buffer
const plyText = toPLYAscii(scene);
const plyBytes = toPLYBinary(scene);

// Export to AutoCAD 3D DXF text format (R2000 / AC1015 compliant)
const dxfText = toDXF(scene);

// Node.js only: export directly to a .dxf file
exportDXF(scene, 'output.dxf');

// Export to IFC4 / BIM (ISO 10303-21 STEP format string / file)
const ifcText = toIFC(scene);
exportIFC(scene, 'output.ifc');

// Export to COLLADA 1.4.1: { xml, textures, triangleCount, bounds } in memory,
// or (Node.js only) a .dae file with its textures written beside it
const dae = toDAE(scene);
exportDAE(scene, 'output.dae');

// Export to a Google Earth KMZ - takes the SkpFile. A model geo-located in
// SketchUp is placed from its own location; otherwise pass one.
const kmzBytes = toKMZBytes(skp);
exportKMZ(skp, 'output.kmz', { location: new GeoLocation(48.8584, 2.2945) });

// Export to ThatOpen Fragments (.frag binary format for Web BIM 3D streaming)
const fragBytes = toFragments(instanced);
// Or directly via SkpFile:
// const fragBytes = skp.toFragments();

// Full metadata as a JSON-compatible object
const meta = toJSON(model, scene);
```

STL contains only the front winding of each SketchUp face, including faces
painted differently on each side; STL does not carry colour. GLB and the
colour-capable OBJ, PLY, DXF, IFC and Fragments exports retain separately
painted sides.

### Colorized textures in scenes and GLB

`buildScene()` and `buildInstancedScene()`, as well as `toGLB()` and
`toInstancedGLB()` with `{ textures: true }`, bake SketchUp's colorized PNG
textures (hue shift and tint) automatically using the existing `fflate`
dependency. To bake colorized JPEG textures synchronously during scene building
or GLB export as well, pass an `imageCodec` in `SceneOptions` or `GlbOptions` —
for example with [`jpeg-js`](https://www.npmjs.com/package/jpeg-js)
(install separately if needed; not a dependency of `openskp`):

```typescript
import * as jpeg from 'jpeg-js';
import { toGLB, type ImageCodec } from 'openskp';

const jpegCodec: ImageCodec = {
  decode: (bytes) => jpeg.decode(bytes, { useTArray: true }),
  encode: (image, _mimeType, quality) => jpeg.encode(image, quality).data,
};

const glb = toGLB(scene, { textures: true, imageCodec: jpegCodec });
```

Without `imageCodec`, JPEG textures are still embedded (with any EXIF `APP1`
orientation block stripped) and colorized ones keep their material tint factor,
logging one warning via `onLog`.

## Writing

OpenSKP can *create* new `.skp` files from scratch in both container
generations — with zero bundled `.skp` templates or native SDK dependencies:

- **`create()`** builds a **SketchUp 2017 (`{17.0.1}`)** classic MFC `CArchive`
  file in code (`buildBlankV17()`), readable in SketchUp 2017 and every newer
  release, verified byte-identical to C++ and Python in CI.
- **`createVff()`** builds a **SketchUp 2021+ (`{25.0.571}`)** modern VFF
  (ZIP + TLV) file in code (`buildBlankVff()`), supporting a similar model-building
  API (`addScene()` with `hiddenLayers` included) plus `setCamera()`, built-in PNG and
  JPEG textured-material average colour decoding, section-plane `name`/`symbol`/`active`,
  extending an existing VFF `.skp` template (`createVff(template)`), and VFF
  header integrity verification (`checkIntegrity()`), verified entry-by-entry
  byte-identical to Python's `create_vff()` and validated against `SketchUpAPI`.

`create()` and its component definitions support `addEdges(points, options)` for
independent straight edges. Use `{ closed: true }` to connect the last point to
the first. To control individual face boundaries, call `addEdges` before
`addFace`. Reused edges keep their original layer and hidden, soft and smooth
flags. Use `addPolyline` when the segments should form a SketchUp curve.

`openExisting()` loads an *existing* classic-format file and rebuilds it as a
new classic builder, so more geometry can be added before saving. See
[`src/create.ts`](https://github.com/iamahsanmehmood/openskp/blob/main/packages/typescript/src/create.ts)
and [`src/create-vff.ts`](https://github.com/iamahsanmehmood/openskp/blob/main/packages/typescript/src/create-vff.ts)
for the full scope notes.

```typescript
import { create, createVff, checkIntegrity } from 'openskp';

// Classic SketchUp 2017+ (.skp)
const builder = create();

// Materials and layers
const red = builder.addMaterial('Red', [255, 0, 0]);
const brick = builder.addTextureMaterial('Brick', brickPngBytes); // a Uint8Array with a PNG or JPEG
const roofLayer = builder.addLayer('Roof', { color: [180, 60, 40] });

// In classic create(), addComponentDefinition/addGroup calls come before root
// addInstance/addFace calls (createVff() lifts this ordering constraint).
const chair = builder.addComponentDefinition('Chair', (def) => {
  def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]);
});
builder.addInstance(chair, { translation: [50, 0, 0] });
builder.addInstance(chair, { translation: [100, 0, 0], hidden: true });

builder.addFace(
  [[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]],
  { material: red, layer: roofLayer }
);

builder.save('output_classic.skp'); // Node.js only; use builder.toBytes() in the browser

// Modern SketchUp 2021+ VFF (.skp)
const vff = createVff();
const wallTag = vff.addLayer('Walls', { color: [180, 60, 40] });
const terracotta = vff.addMaterial('Terracotta', [200, 85, 55]);
vff.addFace(
  [[0, 0, 0], [120, 0, 0], [120, 80, 0], [0, 80, 0]],
  { material: terracotta, layer: wallTag }
);
vff.setCamera([160, -140, 110], [60, 40, 0], { perspective: true, fov: 35 });
vff.addScene('Overview', [160, -140, 110], [60, 40, 0], { hiddenLayers: [] });

const vffBytes = vff.toBytes();
console.assert(checkIntegrity(vffBytes));
vff.save('output_vff.skp');
```

### Editing an existing file

```typescript
import { openExisting } from 'openskp';

const { builder, warnings, definitions } = openExisting('building.skp');
for (const w of warnings) console.log('not fully reproduced:', w);

builder.addCircle([0, 0, 100], [0, 0, 1], 50);
builder.save('building_edited.skp');
```

### Generating code from a file

`toTypeScriptCode()` takes the opposite approach: instead of a builder you
keep editing, it returns a **string of source code** — a re-runnable
transcript of `create()` calls that rebuilds an equivalent file when run:

```typescript
import { SkpFile, toTypeScriptCode } from 'openskp';

const model = SkpFile.open('building.skp').parse();
console.log(toTypeScriptCode(model));
```

Useful for handing a real model to an AI coding agent as editable
starting code, or for a diffable, reviewable text representation of a
`.skp` file. Shares the same fidelity scope as `openExisting()` above.

`warnings` is the honest account of what couldn't be faithfully
reproduced from that specific source file. Every material/layer the
source had is reachable on `builder.materialsByName`/`builder.layersByName`
without a separate lookup, and `definitions` maps each replayed component
definition's own name to its builder for placing more instances of
something the source already defined.

### Purging unused data (SketchUp 2021+)

`purge(bytes, { dryRun })` removes unused component/group definitions (including nested unused definitions), unused paint materials and their archive files (preserving selected `30D6`, layer/image materials, and shared textures), unused tags (never removing `Layer0`, resetting an unused active tag to `Layer0`, and cleaning scene hidden-tag lists), empty tag folders, unused styles (preserving active, working-copy, and scene styles), and orphaned definition thumbnails from a SketchUp 2021+ (VFF) buffer — working in both browsers and Node.js without mutating the input buffer or rebuilding the model. Node.js callers can also use `purgeFile(srcPath, dstPath, { dryRun })` (which writes atomically and refuses to overwrite the input file) or `npx openskp purge`:

```typescript
import { purge } from 'openskp';

const preview = purge(skpBytes, { dryRun: true });
console.log(preview.definitionsRemoved, preview.materialsRemoved, preview.tagsRemoved);

const { data } = purge(skpBytes);
// `data` is the purged Uint8Array (valid VFF integrity word, ready to save or download)
```

For models whose uncompressed `model.dat` is 4 GiB or larger, use the streaming Python CLI (`openskp purge`). See [docs/PURGE.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/PURGE.md).

### Repairing damaged files (SketchUp 2021+)

`repair(bytes, { dryRun })` inspects and repairs damaged SketchUp 2021+ (VFF) buffers in both browsers and Node.js without mutating the input: rebuilding missing or cut ZIP archive directories from verified intact local entries (omitting damaged non-essential entries with explicit reporting), recomputing wrong `F401`/`F901`/`7017`/`7117` container sizes and optional `0063` upper-32-bit size words (preserving SketchUp 2021.0/2021.1 files that omit `0063` without inventing them) after walking actual top-level TLV records, and recomputing the VFF header integrity word. Unrepairable damage (cut/corrupt `model.dat` or `meta/meta.dat`, inner definition TLV overruns, missing styles, dangling references) is reported in `unrepaired` instead of guessed over. Node.js callers can also use `repairFile(srcPath, dstPath, { dryRun })` or `npx openskp repair`:

```typescript
import { repair } from 'openskp';

const preview = repair(damagedBytes, { dryRun: true });
console.log(preview.fixes, preview.unrepaired);

const { data, written } = repair(damagedBytes);
```

See [docs/REPAIR.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/REPAIR.md).
## Observability

`parse()`/`buildScene()` accept an optional options object for progress
reporting and structured errors — silent by default:

```typescript
const model = skp.parse({
  onProgress: (info) => console.log(`${info.stage}: ${info.current}/${info.total}`),
  onLog: (level, message) => console.log(`[${level}] ${message}`),
});
```

Parse failures throw `SkpParseError`, carrying `stage`, `recordIndex`,
`totalRecords`, `tag`, and `definitionId` context, with the original
error preserved as `.cause`. See
[docs/OBSERVABILITY.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/OBSERVABILITY.md) for the full
cross-language reference.

## Known limitation: large files

Memory use scales worse than the other four ports on very large files —
a 113 MB file needs 8–16 GB of Node heap, and files beyond ~150-200 MB
may not parse in a browser tab at all (a typical tab's heap ceiling is
~4 GB). Root cause: V8's per-object overhead on millions of small
geometry objects. See
[docs/DEVELOPER_GUIDE.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/DEVELOPER_GUIDE.md#performance) for
verified numbers before parsing very large files in this package.

## Package Structure

| Module | Purpose |
|---|---|
| `parser.ts` | TLV binary parser for SketchUp's internal format |
| `model.ts` | Interfaces for geometry, layers, materials, scenes |
| `legacy.ts` | Classic MFC container support (SketchUp 3–2020) |
| `vff.ts` | VFF/ZIP container handling (`fflate`-based) |
| `triangulator.ts` | Planar polygon triangulation (`earcut`) |
| `transforms.ts` | 3D matrix transforms and coordinate conversions |
| `observability.ts` | Progress/log callback types |
| `errors.ts` | `SkpParseError` and structured failure context |
| `face-groups.ts` | Local-space face grouping shared by both scene builders |
| `instanced.ts` | Instancing-preserving scene builder (`buildInstancedScene`) |
| `instanced-glb.ts` | GLB exporter that reuses one mesh across many nodes |
| `blank-document.ts` | Code-built classic SketchUp 2017 (`{17.0.1}`) blank document |
| `create.ts` | Classic `.skp` binary writer (`create()`) |
| `edit.ts` | Classic `.skp` editor (`openExisting()`) |
| `blank-document-vff.ts` | Code-built modern SketchUp 2021+ VFF (`{25.0.571}`) blank document |
| `create-vff.ts` | Modern 2021+ VFF `.skp` writer (`createVff()`, `checkIntegrity()`) |
| `index.ts` | Public entry point — `SkpFile`, `parseSkp`, `buildScene`, `buildInstancedScene`, `create`, `createVff`, `toGLB`, `toInstancedGLB`, `toJSON` |

## Requirements

Node.js ≥ 22.12.0 (building from source requires 22.18+, 24.11+, or 26+), or any modern browser. No native dependencies (pure-JavaScript runtime dependencies: `earcut`, `fflate`, `flatbuffers`).

## Used in Production

OpenSKP powers the SketchUp import pipeline for
[FrameSmart](https://frame-smart.com/) (a 3D collaboration platform) and
[IngeTrazo](https://ingetrazo.com/) (a
SketchUp-alternative 3D modeler with a BIM → IFC bridge). Using OpenSKP in
your own project? [Open an issue](https://github.com/iamahsanmehmood/openskp/issues)
or a PR to get added here.

## Contributing

The Python package in `../python/` and this package are both independent
implementations — see [docs/LANGUAGE_PARITY.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md)
for current feature differences.
See [CONTRIBUTING.md](https://github.com/iamahsanmehmood/openskp/blob/main/CONTRIBUTING.md) for guidelines.

## License

MIT — see [LICENSE](https://github.com/iamahsanmehmood/openskp/blob/main/LICENSE)
