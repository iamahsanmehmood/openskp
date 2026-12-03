# Read a SketchUp model and export GLB

This example uses the published `OpenSkp` NuGet package. It opens the chair-and-table sample from the web viewer, prints a summary, and writes a GLB next to the sample.

From the repository root, with the .NET 8 SDK or newer:

```sh
cd examples/dotnet
dotnet run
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

`SkpFile.Open()` returns the model with its component definitions, tags (layers) and materials. `model.Root.Instances` lists the placements directly in the model; a placement without its own name falls back to the name of its definition. `SkpFile.BuildScene()` prepares the geometry and `GlbExport.ExportGlb()` serializes it to `examples/web-viewer/samples/chair_and_table.glb`. Rerun the example to regenerate that file.

Pass a different `.skp` path as the first argument to inspect another model, for example `dotnet run -- ../web-viewer/samples/modern_house.skp`. The GLB is written next to the input.

To use OpenSkp in your own project, run `dotnet add package OpenSkp`.
