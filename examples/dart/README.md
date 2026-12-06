# Read a SketchUp model and export GLB

This example uses the published `openskp` package. It opens the chair-and-table sample from the web viewer, prints a summary, and writes a GLB next to the sample.

From the repository root, use Dart SDK 3.11 or newer:

```sh
cd examples/dart
dart pub get
dart run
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

`SkpFile.parse()` exposes the component definitions, tags (layers), and materials. The root model's `instances` list contains the placements directly in the model; a placement without its own name falls back to the name of its definition. `buildScene()` prepares the geometry and `exportGlb()` writes it to `examples/web-viewer/samples/chair_and_table.glb`. Rerun the example to regenerate that file.

Pass a different `.skp` path as the first argument to inspect another model, for example `dart run openskp_example ../web-viewer/samples/modern_house.skp`. The GLB is written next to the input.

To use OpenSKP in your own project, run `dart pub add openskp`.
