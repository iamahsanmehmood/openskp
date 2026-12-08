# Model Health Report

`openskp.health_report(source)` and `openskp info --health` inspect a `.skp` file — modern 2021+ VFF or classic SketchUp 3–2020 MFC — or an already-parsed `SkpModel` and report plain structural facts read from the file, each paired with the binary record, TLV tag path, or ZIP entry where it was found.

## What It Reports — Facts, Not Guesses

Every field in `ModelHealthReport` is a direct count or structural property of the parsed records. It does not guess modelling intent, suggest repairs, or infer whether open edges or loose polylines are mistakes (for example, a 2D plan drawing or structural framing line model legitimately consists of loose edges with zero faces).

## Python API

```python
import openskp

report = openskp.health_report("model.skp")

print(report.solid_count, report.open_edge_count, report.stray_edge_count)
print(report.unused_definition_count, report.duplicate_material_group_count)

for defn in report.definitions:
    print(
        defn.name,
        defn.kind,
        "solid=" + str(defn.is_solid),
        "open=" + str(defn.open_edge_count),
        "stray=" + str(defn.stray_edge_count),
        "<-",
        defn.source.format_short(),
    )

for group in report.duplicate_materials:
    print(group.names, group.color_rgb, group.opacity, group.texture_byte_length)
```

`openskp.health_report(...)` accepts a file path (`str` or `pathlib.Path`), an open `SkpFile`, or an already-parsed `SkpModel`.

`report.to_dict(include_edge_ids=False)` returns a JSON-serializable `dict` (pass `include_edge_ids=True` to include the sorted per-definition `open_edge_ids`, `stray_edge_ids`, `non_manifold_edge_ids`, and `zero_length_edge_ids` arrays in addition to their counts), and `report.format_text()` returns the human-readable report printed by `openskp info --health`.

## Command-Line Interface

```bash
# Readable text report
openskp info --health model.skp

# Machine-readable JSON report
openskp info --health --json model.skp
```

## Reported Facts, Sources, and SketchUp C SDK Counterparts

### 1. Per-Definition and Root Geometry Health (`report.root` and `report.definitions`)

Each `DefinitionHealth` entry covers `model.root` (`kind == "root"`, source `model.dat > F601` in VFF or `classic root entity list` in classic files) or one `Definition` in `model.definitions` (`kind` in `{"component", "group", "image"}`, source `model.dat > F901 > 7017 > 7117 > 7C15 (id=...)` in VFF or `CComponentDefinition#<slot>` in classic files):

| Field | Rule | SketchUp C SDK counterpart |
|:---|:---|:---|
| `manifold_edge_count` | Edges in `Definition.edges` referenced by **2** co-edges across `Definition.faces` loops | `SUEdgeGetNumFaces == 2` |
| `open_edge_count` (`open_edge_ids`) | Edges referenced by **1** face co-edge (boundary / leak edges) | `SUEdgeGetNumFaces == 1` |
| `stray_edge_count` (`stray_edge_ids`) | Edges referenced by **0** face co-edges (loose edges) | `SUEdgeGetNumFaces == 0` |
| `non_manifold_edge_count` (`non_manifold_edge_ids`) | Edges referenced by **3 or more** face co-edges (internal fins or shared seams) | `SUEdgeGetNumFaces >= 3` |
| `zero_length_edge_count` (`zero_length_edge_ids`) | Edges whose start and end vertices have identical `(x, y, z)` coordinates (or `v1_id == v2_id`) | `SUEdgeGetStartVertex` / `SUEdgeGetEndVertex` |
| `is_solid` | `face_count > 0`, `edge_count > 0`, and **every edge in the definition is used by exactly two faces** (`manifold_edge_count == edge_count`) | `SUEntitiesGetNumFaces > 0` and all `SUEdgeGetNumFaces == 2` |
| `is_manifold` | `is_solid and child_instance_count == 0` (closed 2-manifold mesh with no nested component, group, or image placements inside it) | `SUComponentDefinitionIsManifold` |
| `instance_count` | Total `Instance` placements anywhere in the file (`model.root` and all `model.definitions`) referencing this definition (`0` on `ROOT`) | `SUComponentDefinitionGetNumInstances` |
| `reachable_from_root` | `True` when `ROOT` reaches this definition through one or more `Instance` placements (`O(\|D\| + \|I\|)` BFS over definition IDs, cycle-safe) | `SUComponentDefinitionGetNumUsedInstances > 0` |
| `unused` | `kind != "root" and instance_count == 0` | `SUComponentDefinitionGetNumInstances == 0` |
| `is_empty` | Zero faces, edges, child placements, texts, dimensions, section planes, construction lines, and construction points | `SUEntities` all counts `== 0` |

> [!NOTE]
> SketchUp's `SUEdgeGetNumFaces` counts co-edge attachments (`SUEdgeUseRef`) on an edge: if a single face contains an interior slit that traverses the same edge forward and backward, SketchUp reports `2` face uses on that edge. `openskp.health_report` counts co-edge entries across `Face.loops` the same way so `open_edge_count`, `stray_edge_count`, `manifold_edge_count`, `non_manifold_edge_count`, and `is_solid` match `SUEdgeGetNumFaces` identically.

### 2. Model-Wide Definition, Material, Tag, and Read-Completeness Facts

| Report collection / field | What is reported | Source location (`HealthSource.record`) | SketchUp C SDK counterpart |
|:---|:---|:---|:---|
| `unused_definitions` (`unused_definition_count`) | Definitions with `instance_count == 0` (no placement anywhere in the file) | `model.dat > F901 > 7017 > 7117 > 7C15 (id=...)` / `CComponentDefinition#<slot>` | `SUComponentDefinitionGetNumInstances == 0` |
| `unreachable_definitions` (`unreachable_definition_count`) | Definitions with `instance_count > 0` that are placed only inside unused definitions (`reachable_from_root == False`) | Same as above | `SUComponentDefinitionGetNumInstances > 0` and `SUComponentDefinitionGetNumUsedInstances == 0` |
| `empty_definitions` (`empty_definition_count`) | Definitions containing zero geometry, child placements, annotations, section planes, or guides | Same as above | — |
| `duplicate_materials` (`duplicate_material_group_count`, `duplicate_material_count`) | Groups of 2+ user materials under distinct names with identical RGB `(r, g, b)`, opacity (`round(transparency, 6)`), colourization mode (`colorized`, `colorize_type`), and raw embedded texture bytes (`SHA-256` and byte length). Internal `Image`-owned materials (`SUMaterialOwnerType_Image`, read directly from binary owner byte `CA32 == 1` in VFF `F701 > C832` and `avg[4] == 1` in classic `CMaterial`, counted in `image_material_count`) are excluded while real `MaterialManager` user materials (including `<auto>1`, `<auto>2`, …) are kept, and materials with missing texture bytes are never merged as equal | `materials/<folder>/material.xml` / `CMaterial#<slot>` | `SUModelGetMaterials` (`SUMaterialGetColor`, `SUMaterialGetUseOpacity`, `SUMaterialGetOpacity`, `SUMaterialGetType`, `SUTextureWriteOriginalToFile`) |
| `unused_materials` (`unused_material_count`) | User materials not referenced by any face (front or back), component/group/image placement, text, dimension, edge, section plane, or guide | `materials/<folder>/material.xml` / `CMaterial#<slot>` | `SUDrawingElementGetMaterial`, `SUFaceGetFrontMaterial`, `SUFaceGetBackMaterial` |
| `missing_texture_materials` (`missing_texture_material_count`) | Textured materials whose embedded image byte stream is absent or empty (`Texture.data` is `None` or `b""`) | `materials/<folder>/material.xml` / `CMaterial#<slot>` | — |
| `unused_tags` (`unused_tag_count`) | Non-`Layer0` tags in `SkpModel.layers` not assigned to any face, edge, placement, text, dimension, section plane, guide, or root/definition container (`8813 > D007 > D207`) | `model.dat > F801 > 983A > 993A > 8C3C (id=...)` / `CLayer#<slot>` | `SUModelPurgeUnusedLayers` |
| `partial_read` (`unread_root_entities`, `unread_root_source`) | Non-zero when a classic MFC file's root entity list stopped early at an unreadable record (`SkpModel.unread_root_entities > 0`) | `classic root entity list` | — |
