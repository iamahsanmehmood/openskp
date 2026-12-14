# OpenUSD Export (`.usda`)

`openskp.export.usd` and `openskp convert model.skp output.usda` export SketchUp (`.skp`) models directly as standard `#usda 1.0` OpenUSD ASCII files with **no external USD (`pxr`) dependency required**.

## Command-Line Interface

```bash
openskp convert model.skp out/model.usda
```

Textured models automatically write referenced texture images into `out/textures/` alongside `out/model.usda`.

## Python API

```python
from openskp import SkpFile
from openskp.export import usd

# Export with instanced component prototypes as USD references
usd.export("model.skp", "out/model.usda")

# Or build in memory (accepts path, SkpFile, InstancedScene, or baked Scene)
skp = SkpFile.open("model.skp")
doc = usd.to_usda(skp, textures=True)
print(doc.usda[:200])
print(list(doc.textures.keys()))

# Baked (non-instanced) export
baked_doc = usd.to_usda(skp.build_scene())
```

## What Is Emitted

- **Stage metadata**: `defaultPrim = "World"`, `metersPerUnit = 1`, `upAxis = "Y"` (standard OpenUSD metres/Y-up convention; Blender and `usdview` convert automatically).
- **Meshes**: triangulated `Mesh` prims (`subdivisionScheme = "none"`) with `points`, vertex `normals`, `primvars:st` UVs (V flipped to OpenUSD bottom-left origin), `doubleSided` (single-sided for distinct front/back painted faces, double-sided for matching or unpainted faces), tight `extent` bounds, `double3 xformOp:translate` for baked meshes with non-zero per-mesh origin, and `MaterialBindingAPI` material bindings.
- **Materials**: `UsdPreviewSurface` shaders under `/World/Materials` with linear-space `diffuseColor`, `metallic`, `roughness`, and `opacity` (for translucent materials), plus `UsdUVTexture` + `UsdPrimvarReader_float2` (`string inputs:varname = "st"`) networks for textured materials (`sourceColorSpace = "sRGB"`).
- **Instancing via USD references**: when exporting a path, `SkpFile`, or `InstancedScene`, each deduplicated `InstancedMeshResource` is emitted once under non-rendered `class "_Prototypes"` and referenced by every placement via `instanceable = true` + `prepend references = </World/_Prototypes/...>` with float64 row-vector `matrix4d xformOp:transform` (preserving sub-millimetre precision for far-from-origin definitions and root loose geometry).

## Verification in Blender

Verified with Blender 5.3.0's built-in USD importer (`bpy.ops.wm.usd_import(..., import_materials=True, import_usd_preview=True)`) on writer-made instanced/translucent models, far-from-origin models (1 km nested definitions, 1 km root loose geometry, and a baked 3,000 km box), and repository models (`chair_and_table.skp`, `capilla_quiroz_v17.skp`, `SU_File.skp`), matching evaluated triangle counts identically (`72`, `24`, `12`, `704`, `939`, `104`), exact world-space bounding boxes, USD collection instancing, `UsdUVTexture` image links, and `UsdPreviewSurface` linear colours and translucency.
