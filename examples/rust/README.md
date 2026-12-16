# Read a SketchUp model and export GLB

This example uses OpenSkp's Rust crate. It opens the chair-and-table sample from the web viewer, prints a summary, and writes a GLB next to the sample. The example depends on `packages/rust` by path; in your own project use `cargo add openskp`.

From the repository root, with Rust 1.88 or newer:

```sh
cd examples/rust
cargo run
```

After Cargo's build messages, it prints:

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

`SkpFile::open()` reads the file, and `parse()` returns the model with its component definitions, tags (layers) and materials. `model.root().instances` lists the placements directly in the model; a placement without its own name falls back to the name of its definition. `build_scene()` prepares the geometry and `export_glb()` serializes it to `examples/web-viewer/samples/chair_and_table.glb`. Rerun the example to regenerate that file.

Pass a different `.skp` path as the first argument to inspect another model, for example `cargo run -- ../web-viewer/samples/modern_house.skp`. The GLB is written next to the input and replaces any file of that name.
