# Read a SketchUp model and export GLB

This example uses the published `openskp` package. It opens the chair-and-table sample from the web viewer, inspects the model, and writes a GLB next to the sample.

From the repository root, use Node.js 22.18 or newer:

```sh
cd examples/typescript
npm install
npm start
```

```text
SketchUp version: {17.0.1}
Component definitions: 9
Tags (layers): 3
Materials: 4
Top-level components:
 - Table
 - Chair
Wrote chair_and_table.glb
```

`parse()` exposes the component definitions, tags, and materials. The root model's `instances` list contains the placements directly in the model. `buildScene()` prepares the geometry and `toGLB()` serializes it to `examples/web-viewer/samples/chair_and_table.glb`. Rerun the example to regenerate that file.

## Write a model

`write-vff.ts` writes a small room in SketchUp's current format (2021 and newer) with `createVff()`: a floor with a textured material, two walls, a bench component placed twice, and a `Furniture` tag. It then reads the file back with `SkpFile` and prints the counts. It needs openskp 1.8.0 or newer.

From the repository root:

```sh
cd examples/typescript
npm install
npm run write-vff
```

```text
Wrote room.skp
SketchUp version: {25.0.571}
Faces in the model: 3
Component definitions: 1
 - Bench: 6 faces
Component instances: 2
Materials: Tiles (textured), Blue
Tags (layers): Layer0, Furniture
```

`Faces in the model` counts the faces placed directly in the model; the bench's faces belong to its definition. `room.skp` is written to the current folder.

## Bun

The example runs unchanged in Bun. Checked with Bun 1.4.5 and openskp 1.8.0 on Linux aarch64:

```sh
cd examples/typescript
bun install
bun run index.ts
```

```text
SketchUp version: {17.0.1}
Component definitions: 9
Tags (layers): 3
Materials: 4
Top-level components:
 - Table
 - Chair
Wrote chair_and_table.glb
```

In a project of your own, add the package with `bun add openskp`.

The equivalent of `npx openskp info`, from `examples/typescript`:

```sh
bunx --bun openskp info ../web-viewer/samples/chair_and_table.skp
```

```text
File:           ../web-viewer/samples/chair_and_table.skp
Version:        17.0.1
Units:          unknown
Definitions:    9
Instances:      15
Faces:          86
Tags:           3
Materials:      4
Tag list:       Layer0, Chair, Table
Material list:  Walnut, Oak, Charcoal Linen, Brass
```

Without `--bun`, `bunx` runs the command with Node.js if it is installed. `bun run start` does the same, because the `start` script calls `node`.

## Deno

The example also runs unchanged in Deno, which reads the `openskp` dependency from `package.json`. Checked with Deno 2.9.8 and openskp 1.8.0 on Linux aarch64:

```sh
cd examples/typescript
deno install
deno run -A index.ts
```

```text
SketchUp version: {17.0.1}
Component definitions: 9
Tags (layers): 3
Materials: 4
Top-level components:
 - Table
 - Chair
Wrote chair_and_table.glb
```

In a script without a `package.json`, import from `npm:openskp` instead of `openskp`.

The equivalent of `npx openskp info`, after `deno install`:

```sh
deno run -A npm:openskp info ../web-viewer/samples/chair_and_table.skp
```

```text
File:           ../web-viewer/samples/chair_and_table.skp
Version:        17.0.1
Units:          unknown
Definitions:    9
Instances:      15
Faces:          86
Tags:           3
Materials:      4
Tag list:       Layer0, Chair, Table
Material list:  Walnut, Oak, Charcoal Linen, Brass
```

In this folder, run `deno install` first: because of the `package.json`, Deno otherwise stops with `Could not find "openskp" in a node_modules folder`.
