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
