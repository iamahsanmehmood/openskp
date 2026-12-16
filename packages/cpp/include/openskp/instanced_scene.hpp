#pragma once

#include <array>
#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include <openskp/export.hpp>
#include <openskp/model.hpp>
#include <openskp/scene.hpp>

namespace openskp {

/// One reusable, DEFINITION-LOCAL triangulated mesh: the instanced
/// counterpart of GlbPrimitive, minus the world transform.
///
/// Positions and normals stay in the definition's own local frame (metres,
/// glTF Y-up - already converted, same as GlbPrimitive), so N placements
/// of the same definition share this one buffer set instead of getting N
/// transformed copies of it. Normal transformation is deferred to the
/// consumer/renderer's node transform (glTF's own inverse-transpose rule),
/// which is what keeps mirrored/non-uniform-scale placements correct
/// without a per-instance normal copy.
struct LocalPrimitive {
  /// Flat [x, y, z, ...] positions in definition-local metres, Y-up, relative
  /// to the owning `InstancedMeshResource::origin` (already folded into
  /// placing nodes' matrices).
  std::vector<float> positions;
  std::vector<float> normals;
  std::vector<float> uvs;
  std::vector<std::uint32_t> indices;
  std::size_t material_index{};
  bool unpainted_back{};
  // Triangle offsets for separately emitted back sides.
  std::vector<std::uint32_t> back_triangles;
};

/// A definition's geometry, resolved for one specific rendering context
/// and ready to be referenced by any number of InstancedNodes.
///
/// One SketchUp definition can yield MORE than one resource: the same
/// component painted with two different colors renders differently and
/// therefore needs a separate variant - see variant_key.
struct InstancedMeshResource {
  std::string id;
  /// nullopt for the root definition (loose, non-component geometry).
  std::optional<EntityId> definition_id;
  std::string definition_name;
  std::string variant_key;
  std::vector<LocalPrimitive> primitives;
  /// Per-mesh origin in definition-local metres (Y-up, float64) that this
  /// resource's stored float32 positions are relative to. Zero near the origin.
  std::array<double, 3> origin{0.0, 0.0, 0.0};
};

/// One definition-local loose-edge run (metres, glTF Y-up).
struct LocalCurve {
  std::vector<std::array<double, 3>> points_m;
  bool closed{};
  std::string layer;
  std::optional<CurveArc> arc;
};

/// A definition's loose-edge runs resolved for one inherited-layer context.
struct InstancedCurveResource {
  std::string id;
  std::optional<EntityId> definition_id;
  std::string definition_name;
  std::vector<LocalCurve> curves;
  /// Metres, Y-up: the offset the points (and arc points) are relative to.
  /// Always InstancedMeshResource::origin of the same definition's mesh
  /// resource, because both are placed by one node matrix, which includes it.
  std::array<double, 3> origin{0.0, 0.0, 0.0};
};

/// One placed node in the instanced scene graph.
///
/// Carries the transform that places its mesh_resource_id (and its whole
/// subtree) into the scene, instead of that transform having been baked
/// into vertex data.
struct InstancedNode {
  std::string name;
  /// True when `name` is a fallback this project generated (no real name
  /// anywhere - no attribute-dict override, no instance name, no
  /// meaningfully-named definition) rather than something a person or a
  /// plugin actually named. A consumer can use this to render such nodes
  /// distinctly (greyed out, routed to an "Uncategorized" bucket) instead
  /// of presenting a synthetic placeholder as if it were real data.
  bool name_is_generated{false};
  std::string definition_name;
  std::string layer;
  /// This instance's own persistent GUID (a real one from the source SKP
  /// file when available - modern/VFF files carry a genuine 16-byte
  /// instance GUID per placement; legacy pre-2021 files don't currently
  /// expose one, so this is "" for them). Never used for geometry/
  /// placement - purely an identity string a consumer (e.g. a
  /// Fragments-format exporter) can carry through so a clicked/selected
  /// element has something stable to key off of.
  std::string guid;
  /// This node's transform RELATIVE TO ITS PARENT, as a 16-element
  /// column-major glTF matrix (metres, Y-up) - directly usable as a glTF
  /// node "matrix". The root node's matrix is the identity.
  std::array<double, 16> matrix{
      1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
  };
  std::array<double, 3> position_mm{};
  std::map<std::string, std::string> properties;
  /// Every attribute dictionary other than SketchUp's own
  /// dynamic_attributes (already on `properties`) and SU_InstanceSet
  /// (always-present Owner/Status boilerplate). Values are stringified.
  /// Model-level Instance::attribute_dictionaries keeps both, with
  /// native types.
  std::map<std::string, std::map<std::string, std::string>> attribute_dictionaries;
  /// Whether this placement itself is hidden (SketchUp's "Hide" on the
  /// instance, not a tag/layer toggle), the same flag Instance::hidden
  /// reports. false for the root; std::nullopt when default-constructed or
  /// on a scene read back with from_fragments(), whose format carries no
  /// per-instance visibility.
  std::optional<bool> hidden;
  std::optional<std::string> mesh_resource_id;
  std::vector<InstancedNode> children;
  std::optional<std::string> curve_resource_id;
  /// Per-mesh origin (metres, Y-up, float64) that the referenced resource's
  /// stored positions are relative to. Already folded into `matrix` and
  /// undone on direct `children`.
  std::array<double, 3> mesh_origin{0.0, 0.0, 0.0};
};

/// Axis-aligned bounds of the scene as PLACED, metres and Y-up.
struct SceneBounds {
  std::array<double, 3> min{};
  std::array<double, 3> max{};
  std::array<double, 3> size{};
  std::array<double, 3> center{};
};

/// The result of build_instanced_scene(): the placed scene graph with
/// SketchUp's instancing PRESERVED rather than baked out.
///
/// Where Scene emits one world-space vertex buffer per placement, this
/// emits each distinct definition+context once (mesh_resources) and refers
/// to it from every placement (scene_hierarchy). Scene size therefore
/// scales with unique geometry + instance transforms instead of
/// definition geometry x placement count.
///
/// Lossless: no decimation, quantisation or geometry approximation of any
/// kind. The triangles are the same triangles the baked path produces,
/// just stored once and referenced N times.
struct OPENSKP_EXPORT InstancedScene {
  std::optional<SceneBounds> bounds;
  InstancedNode scene_hierarchy;
  std::vector<InstancedMeshResource> mesh_resources;
  std::vector<GltfMaterial> gltf_materials;
  /// Distinct texture images the placed materials use, deduplicated by
  /// source bytes - same as Scene::textures.
  std::vector<SceneTexture> textures;
  /// The source file's own per-layer visibility (VFF 8E3C tag), keyed by
  /// layer name - a consumer (e.g. the Fragments exporter) that wants to
  /// respect "this layer was off by default in SketchUp" carries this
  /// through, since the layer concept itself doesn't survive into the
  /// instanced tree/mesh data any other way.
  std::map<std::string, bool> layer_hidden;
  /// Number of top-level entities dropped when a classic (pre-2021) root
  /// entity walk stopped early (0 for complete classic files, VFF files,
  /// and scenes read back from .frag).
  std::size_t unread_root_entities{};
  /// Saved scenes (SketchUp's "Scenes" tabs), identical to SkpModel::pages.
  /// Camera eye/target/up and ortho_height stay in SketchUp's native Z-up
  /// frame and inches (unlike mesh_resources and node matrices, which are
  /// Y-up metres). Empty on scenes read back from .frag.
  std::vector<Page> pages;
  /// Deduplicated local-space loose-edge curve resources referenced by
  /// InstancedNode::curve_resource_id, when ParseOptions::include_curve_sets
  /// is true.
  std::vector<InstancedCurveResource> curve_resources;
};

}  // namespace openskp
