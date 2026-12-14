# Face Graphs and Labelled Point Clouds

`openskp.build_face_graph` and `openskp.sample_point_cloud` extract deterministic, ML-ready geometric representations from any SketchUp (`.skp`) file — classic (SketchUp 3–2020) or 2021+ (VFF) — preserving component definitions, materials, tags, and SketchUp's soft/smooth edge flags.

Both functions traverse placed faces in the exact same deterministic order, so every sampled point's `face_indices[i]` points directly to `graph.nodes[face_indices[i]]`.

## Quick Example

```python
import openskp

# 1. Face adjacency graph (faces as nodes, shared edges as links)
graph = openskp.build_face_graph("chair_and_table.skp", units="m")
print(f"Nodes (faces): {graph.num_nodes}, Links (shared edges): {graph.num_edges}")

node_x = graph.node_features()              # (N, 7) float32: [cx, cy, cz, nx, ny, nz, area]
edge_index = graph.edge_index()             # (2, 2*E) int64 (undirected COO adjacency)
edge_attr = graph.edge_features()           # (2*E, 4) float32: [angle_rad, soft, smooth, length]

for link in graph.edges[:3]:
    print(link.source, "<->", link.target, f"{link.angle_deg:.1f} deg", link.soft, link.smooth)

# 2. Seeded, area-weighted labelled point cloud
cloud = openskp.sample_point_cloud("chair_and_table.skp", num_points=4096, seed=42, units="m")
print(cloud.points.shape)                   # (4096, 3) float32 (Z-up metres)
print(cloud.normals.shape)                  # (4096, 3) float32

# Per-point semantic labels (definition, material, tag)
i = 0
print(
    cloud.definitions[cloud.definition_ids[i]],
    cloud.materials[cloud.material_ids[i]] if cloud.material_ids[i] >= 0 else "(unpainted)",
    cloud.tags[cloud.tag_ids[i]],
)

# Save deterministic, pickle-free NumPy archive
cloud.save_npz("chair_and_table_4096.npz")
```

## Face Graph (`openskp.build_face_graph`)

```python
graph = openskp.build_face_graph(src, *, include_hidden=False, units="m", max_faces=500_000)
```

- **Nodes (`FaceNode`)**: every visible placed face in world space (Z-up, metres by default or SketchUp native inches with `units="in"`):
  - `index`, `face_id`, `definition`, `instance_path`, `material`, `back_material`, `tag`
  - `centroid` (area-weighted centroid accounting for holes), `normal` (unit normal transformed by `(M^{-1})^T`, preserving outward orientation under mirrors and non-uniform scales), `area`, `vertex_count`, `hole_count`
- **Preflight face-count guard**: `max_faces` (default `500_000`) checks total expanded placed faces in `O(|defs| + |insts|)` before materializing nodes, raising `SkpParseError` immediately on exponential instancing chains unless overridden (`max_faces=None` or a higher limit).
- **Links (`FaceEdge`)**: every unordered pair of faces sharing an edge inside the same placed definition:
  - `source`, `target`, `edge_id`
  - `angle_rad`, `angle_deg` — dihedral angle between world-space face normals in `[0, pi]` (`0` for coplanar faces, `90` for orthogonal box edges)
  - `soft`, `smooth`, `hidden` — SketchUp's edge shading/visibility flags
  - `length` — world-space edge length in `units`
- **ML / Array exports**:
  - `graph.edge_index(undirected=True)` -> `(2, 2*E)` `int64` COO adjacency (`undirected=False` for `(2, E)`)
  - `graph.node_features()` -> `(N, 7)` `float32` (`[cx, cy, cz, nx, ny, nz, area]`)
  - `graph.edge_features(undirected=True)` -> `(2*E, 4)` `float32` (`[angle_rad, soft, smooth, length]`)
  - `graph.to_arrays()` and `graph.to_dict()` for `.npz` and JSON serialization

## Labelled Point Clouds (`openskp.sample_point_cloud`)

```python
cloud = openskp.sample_point_cloud(src, num_points=1024, *, seed=0, include_hidden=False, units="m")
```

- Triangulates each definition once (including concave faces, holes, and overlapping holes) and samples directly over the component definition DAG with probability strictly proportional to world-space surface area (including non-uniform scales, shears, mirrors, and deeply nested instancing), using Osada's uniform barycentric parameterization inside each triangle.
- **Deterministic**: identical `(src, num_points, seed, include_hidden, units)` always produces bit-for-bit identical NumPy arrays and `.npz` files.
- **Per-point arrays on `LabelledPointCloud`**:
  - `points`: `(N, 3)` `float32` world-space coordinates
  - `normals`: `(N, 3)` `float32` unit surface normals
  - `face_indices`: `(N,)` `int32` index into `build_face_graph(...).nodes`
  - `definition_ids`, `material_ids` (`-1` when unpainted), `tag_ids`: `(N,)` `int32` indices into sorted vocabularies `definitions`, `materials`, `tags`
  - Convenience accessors: `definition_labels`, `material_labels`, `tag_labels`, `to_arrays()`, `save_npz(path)`, `to_dict()`
