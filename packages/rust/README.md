# OpenSKP — Rust

**The open-source SketchUp (`.skp`) file parser, writer, and converter — Rust edition.**

A pure Rust package with no external crates: DEFLATE, ZIP and FlatBuffers are implemented in-tree. It began as a
port of the [C++ package](https://github.com/iamahsanmehmood/openskp/blob/main/packages/cpp) and now follows the [Python one](https://github.com/iamahsanmehmood/openskp/blob/main/packages/python); see
[what each language has](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md).

> [!IMPORTANT]
> This project was built by reverse engineering a proprietary binary format. It is not affiliated with or endorsed by Trimble Inc. or SketchUp.

```toml
[dependencies]
openskp = "1.11"
```

Versions 0.1 to 0.5 of this crate name were a different project by another author, now called
[skpwright](https://github.com/hew3d/skpwright). Its author kindly passed the name on.

Requires **Rust 1.88 or newer** (2021 edition; tested on `1.88` and `stable` in CI).

## Reading

```rust
use openskp::{ParseOptions, SkpFile};

let model = SkpFile::open("building.skp")?.parse(&ParseOptions::default())?;
println!("{} {} definitions", model.version, model.definitions.len());
```

Both containers are read: VFF (SketchUp 2021+) and the classic MFC `CArchive` (SketchUp 3–2020; see [docs/LANGUAGE_PARITY.md](https://github.com/iamahsanmehmood/openskp/blob/main/docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)).

Section planes are in `Definition::section_planes`; `Definition::active_section_plane_id` and
`Page::active_section_plane_id` name the one that cuts, for the model and for each scene (2021+ files).

`Layer::id` is the id that `Face::layer_id`, `Edge::layer_id` and the other entities' layer ids name;
`SkpModel::layer_by_id(id)` and `layers_by_id()` turn such an id into its layer.

`face_uv_basis` and `compute_face_uv` give the texture coordinates of a point on a face, and
`Instance::matrix4x4()` the placement as a 4x4 matrix; the `transforms` module has more of these.

## Writing, editing and code generation

- `openskp::create()` returns an `SkpBuilder` for a new SketchUp 2017 (`{17.0.1}`) classic-format file from scratch,
  scenes included (`SkpBuilder::add_scene`: camera and hidden layers).
- `openskp::create_vff::create_vff(VffCreateOptions::default())` returns `Result<VffBuilder, SkpWriteError>` for a new SketchUp 2021+ file: faces, materials and
  textures, tags, components, groups, curves, attribute dictionaries, texts, dimensions, guides,
  section planes and scenes. Its empty document is built in code, and CI checks its output byte for
  byte against Python's `create_vff()`.
- `openskp::open_existing()` loads a classic-format file to extend it.
- `openskp::purge()` / `purge_file()` write a copy of a SketchUp 2021+ file without unused
  definitions, materials, tags and styles; `purge_check()` tells first whether that is worth it.
- `openskp::to_rust_code()` turns a parsed model into Rust source that rebuilds it.

## Command line

```sh
cargo install openskp
openskp info model.skp                  # add --json for JSON
openskp convert model.skp model.glb     # or .obj .stl .ply .dxf .ifc .json .dae .kmz .usda
openskp purge model.skp smaller.skp     # 2021+ files; --dry-run only reports
```

`.glb` takes `--textures`, `--instanced` and `--single-surface`. `openskp convert --help` lists every option.

## Converting

`to_glb` / `export_glb`, `to_instanced_glb`, `to_obj` + `to_mtl`, `to_stl_ascii` / `to_stl_binary`,
`to_ply_ascii` / `to_ply_binary`, `to_dxf`, `to_ifc`, `to_json`, `to_usda` / `to_usda_instanced` (OpenUSD), `to_dae` / `export_dae` (COLLADA 1.4.1),
`to_kmz_bytes` / `export_kmz` (Google Earth KMZ, placed from the model's geo-location or a
`GeoLocation` you pass), and `to_fragments`. `read_fragments` reads a `.frag` file back.

STL contains only the front winding of each SketchUp face, including faces painted differently on
each side; STL does not carry colour. GLB and the colour-capable OBJ, PLY, DXF, IFC and Fragments
exports retain separately painted sides. When drawing or reading `GlbPrimitive::positions` directly,
add `prim.origin` (or call `openskp::world_positions(&prim)`) because meshes further than 100 m
from the origin store `f32` positions relative to an `f64` `origin`.

`build_scene` / `build_instanced_scene`, as well as `GlbOptions::new().with_textures(true)` and
`InstancedGlbOptions::new().with_textures(true)`, bake colorized PNG textures in-tree on top of
`inflate` / `deflate` with no external crates (matching SketchUp's shift and tint modes within
1/255). To also bake colorized JPEG textures, pass a synchronous
[`ImageCodec`](https://github.com/iamahsanmehmood/openskp/blob/main/packages/rust/src/glb_textures.rs) via `ParseOptions::with_image_codec(...)` or `GlbOptions::with_image_codec(...)`
(struct or `(decode, encode)` closure pair).

`ParseOptions::with_single_surface(true)` builds scenes with each face once, double-sided, for path
tracers such as Blender Cycles.

In IFC, a named group or component that holds others becomes an `IfcElementAssembly`.
`to_ifc_with_path_classifier` lets you choose each element's type from its name, layer and path.

## Viewer

`viewer/` is a small in-browser `.skp` viewer (Rust → `wasm32`, WebGL2) built into a single HTML file:

```sh
rustup target add wasm32-unknown-unknown
./viewer/build.sh   # or viewer\build.ps1 on Windows
```

## Tests

```sh
cargo test --release
```

Fixtures live in `tests/fixtures`. `tests/fixtures/create_reference` holds files written by the C++
writer (from `oracle_driver.cpp`); the Rust writer must reproduce them byte for byte.

## License

MIT — see [LICENSE](https://github.com/iamahsanmehmood/openskp/blob/main/LICENSE).
