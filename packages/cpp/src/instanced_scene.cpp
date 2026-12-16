#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <limits>
#include <set>
#include <sstream>
#include <unordered_map>
#include <utility>

#include "curves.hpp"
#include "face_groups.hpp"
#include "glb_textures.hpp"
#include "internal.hpp"

namespace openskp {
namespace {

constexpr double kInchesToMm = 25.4;
constexpr double kInchesToM = 0.0254;

constexpr std::array<double, 16> kIdentityGltf{
    1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
};

// Convert one instance's 13-element SketchUp matrix (inches, Z-up) into a
// 16-element column-major glTF matrix (metres, Y-up).
//
// The axis change is the similarity transform C * M * C^-1 with
// C: (x, y, z) -> (x, z, -y), so it composes correctly through nesting:
// converting each level and multiplying gives the same result as
// converting the fully-composed SketchUp matrix. Translation is scaled to
// metres; the rotation/scale block is unitless and is not.
std::array<double, 16> to_gltf_matrix(const std::vector<double>& raw) {
  // Fold the matrix's scale term (index 12, SketchUp's homogeneous 1/w) into
  // the rotation and translation first, so an instance scaled through it is
  // placed and sized correctly (openskp#444).
  const auto m = fold_scale(raw);
  double a = m[0], b = m[1], c = m[2];
  double d = m[3], e = m[4], f = m[5];
  double g = m[6], h = m[7], i = m[8];
  double tx = m.size() > 9 ? m[9] : 0.0;
  double ty = m.size() > 10 ? m[10] : 0.0;
  double tz = m.size() > 11 ? m[11] : 0.0;

  double r00 = a, r01 = c, r02 = -b;
  double r10 = g, r11 = i, r12 = -h;
  double r20 = -d, r21 = -f, r22 = e;

  return {
      r00,
      r10,
      r20,
      0,
      r01,
      r11,
      r21,
      0,
      r02,
      r12,
      r22,
      0,
      tx * kInchesToM,
      tz * kInchesToM,
      -ty * kInchesToM,
      1,
  };
}

// Multiply two 16-element column-major matrices (out = a * b).
std::array<double, 16> mul4(const std::array<double, 16>& a, const std::array<double, 16>& b) {
  std::array<double, 16> out{};
  for (int col = 0; col < 4; ++col) {
    for (int row = 0; row < 4; ++row) {
      double s = 0;
      for (int k = 0; k < 4; ++k) s += a[k * 4 + row] * b[col * 4 + k];
      out[col * 4 + row] = s;
    }
  }
  return out;
}

std::array<double, 16> translation4(const std::array<double, 3>& t) {
  return {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, t[0], t[1], t[2], 1};
}

struct ByteContentKeyer {
  std::unordered_map<const ByteBuffer*, std::size_t> by_ptr;
  std::unordered_map<std::uint64_t, std::vector<std::size_t>> buckets;
  std::vector<const ByteBuffer*> seen;

  std::size_t key_for(const ByteBuffer& data) {
    if (const auto hit = by_ptr.find(&data); hit != by_ptr.end()) return hit->second;
    std::uint64_t h = 14695981039346656037ull;
    for (const auto b : data) {
      h ^= static_cast<std::uint64_t>(b);
      h *= 1099511628211ull;
    }
    auto& bucket = buckets[h];
    for (const auto cand : bucket) {
      if (*seen[cand] == data) {
        by_ptr.emplace(&data, cand);
        return cand;
      }
    }
    const std::size_t id = seen.size();
    seen.push_back(&data);
    bucket.push_back(id);
    by_ptr.emplace(&data, id);
    return id;
  }
};

std::uint64_t double_bits(double v) noexcept {
  if (v == 0.0) return 0;
  std::uint64_t bits = 0;
  std::memcpy(&bits, &v, sizeof(bits));
  return bits;
}

std::string resource_key(std::optional<EntityId> defid, const FaceColorKey& color,
                         const FaceColorKey& back_color,
                         const std::shared_ptr<RawMaterial>& inherited_material,
                         ByteContentKeyer& byte_keyer) {
  std::string key = defid ? std::to_string(*defid) : "ROOT";
  key += '|';
  key += std::to_string(color[0]) + ',' + std::to_string(color[1]) + ',' + std::to_string(color[2]);
  if (back_color != color) {
    key += '/' + std::to_string(back_color[0]) + ',' + std::to_string(back_color[1]) + ',' +
           std::to_string(back_color[2]);
  }
  if (inherited_material) {
    key += '|';
    key += inherited_material->name;
    key += '|';
    key += std::to_string(double_bits(material_transparency(inherited_material)));
    key += inherited_material->colorized ? ":1:" : ":0:";
    key += std::to_string(inherited_material->colorize_type);
    key += ':';
    if (inherited_material->texture) {
      const auto& tex = *inherited_material->texture;
      if (tex.data && !tex.data->empty()) {
        key += std::to_string(byte_keyer.key_for(*tex.data));
      } else {
        key += '-';
      }
      const double tile_w = tex.x_scale > 1e-9 ? tex.x_scale : 1.0;
      const double tile_h = tex.y_scale > 1e-9 ? tex.y_scale : 1.0;
      key += ':' + std::to_string(double_bits(tile_w)) + 'x' + std::to_string(double_bits(tile_h));
      if (tex.avg_color) {
        const auto& ac = *tex.avg_color;
        key +=
            ':' + std::to_string(ac[0]) + ',' + std::to_string(ac[1]) + ',' + std::to_string(ac[2]);
      } else {
        key += ":-";
      }
    } else {
      key += '-';
    }
  }
  return key;
}

}  // namespace

InstancedScene build_instanced_scene_raw(RawParsed&& p, const ParseOptions& o) {
  const auto style_colors = unpainted_style_colors(p, o.unpainted_faces);
  InstancedScene scene;
  emit_log(o, LogLevel::information,
           "Building instanced scene: " + std::to_string(p.definitions.size()) +
               " definitions available");
  std::size_t instance_counter = 0;
  std::set<EntityId> active;

  // Textures deduplicated by full content, matching scene.cpp.
  auto texture_index_for = make_texture_index_for(scene.textures, o);

  // Materials deduped globally (same key that groups faces, matching
  // scene.cpp's own reuse of GroupKey for both purposes).
  std::map<GroupKey, std::size_t> material_index_by_key;

  auto get_material_index = [&](const GroupKey& key) -> std::size_t {
    GroupKey mat_key = key;
    mat_key.unpainted_back = false;
    auto found = material_index_by_key.find(mat_key);
    if (found != material_index_by_key.end()) return found->second;
    const auto idx = scene.gltf_materials.size();
    GltfMaterial gm;
    gm.name = key.material_name;
    gm.pbr_metallic_roughness.base_color_factor = {key.color[0] / 255., key.color[1] / 255.,
                                                   key.color[2] / 255., key.transparency};
    gm.pbr_metallic_roughness.base_color_texture = key.texture_index;
    gm.double_sided = key.double_sided;
    gm.colorized = key.colorized && key.texture_index.has_value();
    gm.colorize_type = gm.colorized ? key.colorize_type : 0;
    gm.texture_avg_color = gm.colorized ? key.avg_rgb : std::nullopt;
    scene.gltf_materials.push_back(gm);
    material_index_by_key.emplace(mat_key, idx);
    return idx;
  };

  std::map<std::string, std::size_t> resource_index_by_key;
  std::unordered_map<std::string, std::array<double, 3>> resource_origin_by_id;
  ByteContentKeyer byte_keyer;

  // Identity of a mesh resource: (definition, effective fallback color,
  // inherited material name/colorize/texture+tile) - every input that can
  // change what build_local_face_groups produces for this definition.
  std::map<std::optional<EntityId>, FaceLayerSummary> face_layer_cache;
  auto get_face_layer_summary = [&](std::optional<EntityId> defid,
                                    const GeometryBuilder& b) -> const FaceLayerSummary& {
    auto it = face_layer_cache.find(defid);
    if (it != face_layer_cache.end()) return it->second;
    return face_layer_cache.emplace(defid, summarize_face_layers(p, b, o)).first->second;
  };

  std::map<std::string, std::optional<std::string>> curve_resource_id_by_key;
  std::map<std::optional<EntityId>, PreparedDefCurves> prepared_curves_cache;
  // mesh_origin is the origin of the definition's mesh resource. It depends only
  // on the definition, so it isn't part of the cache key.
  auto curve_resource_for_builder =
      [&](const GeometryBuilder& builder, const std::string& defname, std::optional<EntityId> defid,
          const std::string& layer,
          const std::array<double, 3>& mesh_origin) -> std::optional<std::string> {
    if (!o.include_curve_sets) return std::nullopt;
    const std::string effective_layer =
        layer == "Layer0" ? get_face_layer_summary(defid, builder).uniform_layer.value_or(layer)
                          : layer;
    const std::string key =
        (defid ? std::to_string(*defid) : std::string("ROOT")) + "|" + effective_layer;
    auto hit = curve_resource_id_by_key.find(key);
    if (hit != curve_resource_id_by_key.end()) return hit->second;

    auto prep_it = prepared_curves_cache.find(defid);
    if (prep_it == prepared_curves_cache.end()) {
      prep_it = prepared_curves_cache.emplace(defid, prepare_def_curves(p, builder, o)).first;
    }
    const auto& prepared = prep_it->second;
    if (prepared.runs.empty()) {
      curve_resource_id_by_key.emplace(key, std::nullopt);
      return std::nullopt;
    }

    const bool shifted = is_non_zero_origin(mesh_origin);
    auto make_relative = [&](std::vector<std::array<double, 3>>& points) {
      for (auto& point : points) {
        for (std::size_t k = 0; k < 3; ++k) point[k] = round6(point[k] - mesh_origin[k]);
      }
    };
    std::vector<LocalCurve> local_curves;
    local_curves.reserve(prepared.runs.size());
    for (const auto& run : prepared.runs) {
      std::vector<std::array<double, 3>> pts;
      pts.reserve(run.local_verts.size());
      for (const auto& v : run.local_verts) {
        pts.push_back({round6(v[0] * kCurvesInchesToM), round6(v[2] * kCurvesInchesToM),
                       round6(-v[1] * kCurvesInchesToM)});
      }
      LocalCurve lc;
      lc.closed = run.closed;
      lc.layer = run.explicit_layer.value_or(effective_layer);
      lc.arc = solve_run_arc(builder, run.edge_ids, nullptr, pts, run.closed,
                             &prepared.curve_edge_counts);
      if (shifted) {
        make_relative(pts);
        if (lc.arc) make_relative(lc.arc->points);
      }
      lc.points_m = std::move(pts);
      local_curves.push_back(std::move(lc));
    }
    if (local_curves.empty()) {
      curve_resource_id_by_key.emplace(key, std::nullopt);
      return std::nullopt;
    }

    InstancedCurveResource resource;
    resource.id = "curve_" + std::to_string(scene.curve_resources.size());
    resource.definition_id = defid;
    resource.definition_name = defname;
    resource.curves = std::move(local_curves);
    resource.origin = mesh_origin;
    const std::string id = resource.id;
    curve_resource_id_by_key.emplace(key, id);
    scene.curve_resources.push_back(std::move(resource));
    return id;
  };
  std::function<std::optional<std::string>(const GeometryBuilder&, const std::string&,
                                           std::optional<EntityId>,
                                           const std::shared_ptr<RawMaterial>&, const std::string&)>
      mesh_resource_for_builder;
  mesh_resource_for_builder = [&](const GeometryBuilder& builder, const std::string& defname,
                                  std::optional<EntityId> defid,
                                  const std::shared_ptr<RawMaterial>& inherited_material,
                                  const std::string& layer) -> std::optional<std::string> {
    if (builder.faces.empty()) return std::nullopt;

    FaceColorKey fallback{};
    FaceColorKey fallback_back{};
    bool use_face_tag_colors = false;
    std::string key;
    if (auto inherited_color = material_color(inherited_material)) {
      fallback = fallback_back = *inherited_color;
      key = resource_key(defid, fallback, fallback_back, inherited_material, byte_keyer);
    } else if (style_colors) {
      std::tie(fallback, fallback_back) = *style_colors;
      key = resource_key(defid, fallback, fallback_back, inherited_material, byte_keyer);
    } else {
      const auto& summary = get_face_layer_summary(defid, builder);
      const std::string color_layer = summary.uniform_layer.value_or(layer);
      fallback = fallback_back = default_color(p, color_layer);
      use_face_tag_colors = !inherited_material;
      if (!inherited_material && !summary.has_untagged_face && !summary.uniform_layer) {
        key = (defid ? std::to_string(*defid) : "ROOT") + std::string("|tags");
      } else {
        key = resource_key(defid, fallback, fallback_back, inherited_material, byte_keyer);
      }
    }
    auto hit = resource_index_by_key.find(key);
    if (hit != resource_index_by_key.end()) {
      return scene.mesh_resources[hit->second].id;
    }

    auto groups =
        build_local_face_groups(p, builder,
                                FaceGroupContext{texture_index_for, fallback, fallback_back,
                                                 inherited_material, use_face_tag_colors, o});

    double r_min_x = std::numeric_limits<double>::infinity();
    double r_min_y = std::numeric_limits<double>::infinity();
    double r_min_z = std::numeric_limits<double>::infinity();
    double r_max_x = -std::numeric_limits<double>::infinity();
    double r_max_y = -std::numeric_limits<double>::infinity();
    double r_max_z = -std::numeric_limits<double>::infinity();
    for (auto& kv : groups) {
      auto& g = kv.second;
      if (g.tris.empty()) continue;
      for (const auto& v : g.verts) {
        const double lx = v[0] * kInchesToM;
        const double ly = v[2] * kInchesToM;
        const double lz = -v[1] * kInchesToM;
        if (lx < r_min_x) r_min_x = lx;
        if (lx > r_max_x) r_max_x = lx;
        if (ly < r_min_y) r_min_y = ly;
        if (ly > r_max_y) r_max_y = ly;
        if (lz < r_min_z) r_min_z = lz;
        if (lz > r_max_z) r_max_z = lz;
      }
    }
    const auto resource_origin =
        compute_mesh_origin_from_bounds(r_min_x, r_max_x, r_min_y, r_max_y, r_min_z, r_max_z);

    std::vector<LocalPrimitive> primitives;
    for (auto& kv : groups) {
      auto& g = kv.second;
      if (g.tris.empty()) continue;

      LocalPrimitive prim;
      prim.positions.resize(g.verts.size() * 3);
      prim.normals.resize(g.verts.size() * 3);
      prim.uvs.resize(g.verts.size() * 2);

      for (auto& m : g.map) {
        const auto i = m.second;
        const auto& v = g.verts[i];
        // Local space, so no instance matrix is applied - only the
        // inches->metres scale, SketchUp Z-up -> glTF Y-up axis swap, and the
        // definition's per-mesh origin shift when far from the local origin.
        prim.positions[i * 3] = static_cast<float>(v[0] * kInchesToM - resource_origin[0]);
        prim.positions[i * 3 + 1] = static_cast<float>(v[2] * kInchesToM - resource_origin[1]);
        prim.positions[i * 3 + 2] = static_cast<float>(-v[1] * kInchesToM - resource_origin[2]);
        prim.uvs[i * 2] = g.uvs[i][0];
        prim.uvs[i * 2 + 1] = g.uvs[i][1];

        auto n = g.normals[m.first];
        double l = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
        if (l < 1e-6) {
          n = {0, 0, 1};
        } else {
          for (auto& x : n) x /= l;
        }
        // Same axis swap as positions. No instance-matrix normal
        // transform here: that belongs to the node, and deferring it is
        // precisely what keeps mirrored/non-uniform scales correct per
        // placement.
        prim.normals[i * 3] = float(n[0]);
        prim.normals[i * 3 + 1] = float(n[2]);
        prim.normals[i * 3 + 2] = float(-n[1]);
      }

      prim.indices.reserve(g.tris.size() * 3);
      for (auto& tri : g.tris) {
        prim.indices.push_back(static_cast<std::uint32_t>(tri[0]));
        prim.indices.push_back(static_cast<std::uint32_t>(tri[1]));
        prim.indices.push_back(static_cast<std::uint32_t>(tri[2]));
      }

      prim.material_index = get_material_index(kv.first);
      prim.unpainted_back = kv.first.unpainted_back;
      prim.back_triangles = g.back_tris;
      primitives.push_back(std::move(prim));
    }

    if (primitives.empty()) return std::nullopt;

    InstancedMeshResource resource;
    resource.id = "mesh_" + std::to_string(scene.mesh_resources.size());
    resource.definition_id = defid;
    resource.definition_name = defname;
    resource.variant_key = key;
    resource.primitives = std::move(primitives);
    resource.origin = resource_origin;
    const auto index = scene.mesh_resources.size();
    resource_index_by_key.emplace(key, index);
    const auto id = resource.id;
    resource_origin_by_id.emplace(id, resource_origin);
    scene.mesh_resources.push_back(std::move(resource));
    return id;
  };

  // Walk a definition's placed instances, emitting one node each.
  // current_matrix is the accumulated SketchUp-space matrix and is used
  // ONLY to report each node's absolute position_mm (matching the baked
  // path's metadata); the geometry itself never sees it.
  std::function<std::vector<InstancedNode>(const GeometryBuilder&, std::optional<EntityId>,
                                           const std::vector<double>&, const std::string&,
                                           const std::shared_ptr<RawMaterial>&)>
      walk;
  walk = [&](const GeometryBuilder& builder, std::optional<EntityId> /*defid*/,
             const std::vector<double>& current_matrix, const std::string& parent_layer,
             const std::shared_ptr<RawMaterial>& inherited_material) {
    std::vector<InstancedNode> nodes;
    for (auto& i : builder.instances) {
      const auto new_matrix = multiply_matrices(current_matrix, i.matrix);

      std::string l_name = parent_layer;
      if (!i.layer.empty()) {
        try {
          auto li = p.layer_id_to_name.find(std::stoll(i.layer));
          if (li != p.layer_id_to_name.end()) l_name = li->second;
        } catch (...) {
          l_name = i.layer;
          emit_log(o, LogLevel::debug, "Failed to resolve layer id '" + i.layer + "' to a name");
        }
      }

      auto inst_material = find_material(p, i.material_id);
      if (!inst_material) inst_material = inherited_material;

      // def_name is looked up before building the node, since the name-
      // resolution fallback chain below needs it - same order as Python's
      // instanced_scene.py.
      std::string def_name;
      if (i.ref_idx) {
        auto dd = p.definitions.find(*i.ref_idx);
        if (dd != p.definitions.end()) def_name = dd->second.name;
      }
      const bool def_name_is_real = !def_name.empty() && !is_generic_definition_name(def_name);

      // Same fallback order as openskp.instanced_scene: attribute-dict
      // override ("name"/"label"/"code" on any dictionary except
      // dynamic_attributes and SU_InstanceSet, first dictionary and
      // first key found wins), then the instance's own name, then the
      // definition's own name if it's not itself an auto-generated
      // "Group#1"-style placeholder, then finally the internal index.
      std::optional<std::string> name_override;
      for (const auto& dict : i.attribute_dicts) {
        if (omitted_from_scene(dict.first)) continue;
        const auto& entries = dict.second;
        for (const char* key : {"name", "label", "code"}) {
          auto it = entries.find(key);
          if (it != entries.end()) {
            std::string s = it->second.to_string();
            if (!s.empty()) {
              name_override = std::move(s);
              break;
            }
          }
        }
        if (name_override) break;
      }

      const std::string inst_name = !i.name.empty() ? i.name
                                    : def_name_is_real
                                        ? def_name
                                        : ("Component_" + std::to_string(i.ref_idx.value_or(0)));
      const std::string display_name = name_override.value_or(inst_name);
      const bool name_is_generated = !(name_override || !i.name.empty() || def_name_is_real);

      InstancedNode node;
      node.name = display_name;
      node.name_is_generated = name_is_generated;
      node.guid = i.ref_guid;
      node.layer = l_name;
      node.matrix = to_gltf_matrix(i.matrix);
      node.position_mm = {new_matrix.size() > 9 ? new_matrix[9] * kInchesToMm : 0,
                          new_matrix.size() > 10 ? new_matrix[10] * kInchesToMm : 0,
                          new_matrix.size() > 11 ? new_matrix[11] * kInchesToMm : 0};
      node.properties = i.properties;
      for (const auto& dict : i.attribute_dicts) {
        if (omitted_from_scene(dict.first)) continue;
        node.attribute_dictionaries.emplace(dict.first, stringify_attr_dict(dict.second));
      }
      node.hidden = i.hidden;

      if (i.ref_idx) {
        if (active.count(*i.ref_idx)) {
          throw SkpParseError("Recursive component definition", ParseStage::build_scene, {}, {}, {},
                              {}, *i.ref_idx);
        }
        auto d = p.definitions.find(*i.ref_idx);
        if (d != p.definitions.end()) {
          active.insert(*i.ref_idx);
          node.definition_name = d->second.name;
          node.children = walk(d->second.builder, *i.ref_idx, new_matrix, l_name, inst_material);
          if (l_name == "Layer0" && node.children.empty()) {
            const auto& child_summary = get_face_layer_summary(*i.ref_idx, d->second.builder);
            if (child_summary.uniform_layer) node.layer = *child_summary.uniform_layer;
          }
          // After the children (post-order), matching Python's
          // instanced_scene.py so mesh_resources, gltf_materials and
          // curve_resources register in identical order across ports.
          node.mesh_resource_id = mesh_resource_for_builder(d->second.builder, d->second.name,
                                                            *i.ref_idx, inst_material, l_name);
          if (node.mesh_resource_id) {
            auto origin_it = resource_origin_by_id.find(*node.mesh_resource_id);
            if (origin_it != resource_origin_by_id.end()) node.mesh_origin = origin_it->second;
          }
          node.curve_resource_id = curve_resource_for_builder(d->second.builder, d->second.name,
                                                              *i.ref_idx, l_name, node.mesh_origin);
          active.erase(*i.ref_idx);
        }
      }

      if (node.mesh_resource_id) {
        if (is_non_zero_origin(node.mesh_origin)) {
          // The resource's positions are relative to mesh_origin, so the node
          // translates by it before its own placement transform. Children
          // inherit node.matrix, so undo that shift on each direct child first
          // so nested components stay in place (openskp#903).
          node.matrix = mul4(node.matrix, translation4(node.mesh_origin));
          if (!node.children.empty()) {
            const auto undo =
                translation4({-node.mesh_origin[0], -node.mesh_origin[1], -node.mesh_origin[2]});
            for (auto& child : node.children) {
              child.matrix = mul4(undo, child.matrix);
            }
          }
        }
      }

      nodes.push_back(std::move(node));
      if (++instance_counter % progress_interval == 0)
        emit_progress(o, ParseStage::build_scene, instance_counter, instance_counter);
    }
    return nodes;
  };

  std::vector<double> identity{1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1};
  auto root_children = walk(p.root.builder, std::nullopt, identity, "Layer0", nullptr);

  // Loose geometry drawn straight into the model (not inside any
  // component/group) is kept, as the baked path keeps it: it becomes the
  // root node's own mesh resource.
  auto root_mesh_resource_id =
      mesh_resource_for_builder(p.root.builder, "ROOT_MODEL", std::nullopt, nullptr, "Layer0");

  scene.layer_hidden = p.layer_hidden;
  scene.unread_root_entities = p.unread_root_entities;
  scene.pages = build_pages(p);

  std::array<double, 3> root_mesh_origin{0.0, 0.0, 0.0};
  if (root_mesh_resource_id) {
    auto origin_it = resource_origin_by_id.find(*root_mesh_resource_id);
    if (origin_it != resource_origin_by_id.end()) {
      root_mesh_origin = origin_it->second;
    }
  }
  auto root_curve_resource_id = curve_resource_for_builder(
      p.root.builder, "ROOT_MODEL", std::nullopt, "Layer0", root_mesh_origin);
  auto root_matrix = kIdentityGltf;
  if (is_non_zero_origin(root_mesh_origin)) {
    root_matrix = translation4(root_mesh_origin);
    if (!root_children.empty()) {
      const auto undo =
          translation4({-root_mesh_origin[0], -root_mesh_origin[1], -root_mesh_origin[2]});
      for (auto& child : root_children) {
        child.matrix = mul4(undo, child.matrix);
      }
    }
  }

  scene.scene_hierarchy = InstancedNode{};
  scene.scene_hierarchy.name = "ROOT";
  scene.scene_hierarchy.definition_name = "ROOT_MODEL";
  scene.scene_hierarchy.layer = "Layer0";
  scene.scene_hierarchy.matrix = root_matrix;
  scene.scene_hierarchy.hidden = false;
  scene.scene_hierarchy.mesh_resource_id = root_mesh_resource_id;
  scene.scene_hierarchy.curve_resource_id = root_curve_resource_id;
  scene.scene_hierarchy.mesh_origin = root_mesh_origin;
  scene.scene_hierarchy.children = std::move(root_children);

  // Bounds of the scene AS PLACED: walk the tree, transform each
  // resource's local corners by the accumulated node matrix. Only the 8
  // corners of each resource's local box are transformed rather than
  // every vertex - an affine transform maps a box's corners to the
  // corners of the transformed box, so the result is exact for the
  // axis-aligned bounds, at a fraction of the cost.
  std::map<std::string, std::size_t> resource_index_by_id;
  for (std::size_t idx = 0; idx < scene.mesh_resources.size(); ++idx) {
    resource_index_by_id[scene.mesh_resources[idx].id] = idx;
  }
  std::map<std::string, std::optional<std::pair<std::array<double, 3>, std::array<double, 3>>>>
      local_box_cache;

  std::function<std::optional<std::pair<std::array<double, 3>, std::array<double, 3>>>(
      const std::string&)>
      local_box;
  local_box = [&](const std::string& resource_id)
      -> std::optional<std::pair<std::array<double, 3>, std::array<double, 3>>> {
    auto cached = local_box_cache.find(resource_id);
    if (cached != local_box_cache.end()) return cached->second;

    std::optional<std::pair<std::array<double, 3>, std::array<double, 3>>> box;
    auto found = resource_index_by_id.find(resource_id);
    if (found != resource_index_by_id.end()) {
      const auto& res = scene.mesh_resources[found->second];
      std::array<double, 3> lo{std::numeric_limits<double>::infinity(),
                               std::numeric_limits<double>::infinity(),
                               std::numeric_limits<double>::infinity()};
      std::array<double, 3> hi{-std::numeric_limits<double>::infinity(),
                               -std::numeric_limits<double>::infinity(),
                               -std::numeric_limits<double>::infinity()};
      for (auto& prim : res.primitives) {
        for (std::size_t i = 0; i + 2 < prim.positions.size(); i += 3) {
          for (int k = 0; k < 3; ++k) {
            const double v = prim.positions[i + static_cast<std::size_t>(k)];
            if (v < lo[static_cast<std::size_t>(k)]) lo[static_cast<std::size_t>(k)] = v;
            if (v > hi[static_cast<std::size_t>(k)]) hi[static_cast<std::size_t>(k)] = v;
          }
        }
      }
      if (!std::isinf(lo[0])) box = std::make_pair(lo, hi);
    }
    local_box_cache.emplace(resource_id, box);
    return box;
  };

  std::array<double, 3> b_min{std::numeric_limits<double>::infinity(),
                              std::numeric_limits<double>::infinity(),
                              std::numeric_limits<double>::infinity()};
  std::array<double, 3> b_max{-std::numeric_limits<double>::infinity(),
                              -std::numeric_limits<double>::infinity(),
                              -std::numeric_limits<double>::infinity()};

  std::function<void(const InstancedNode&, const std::array<double, 16>&)> accumulate;
  accumulate = [&](const InstancedNode& node, const std::array<double, 16>& parent) {
    const auto world = mul4(parent, node.matrix);
    if (node.mesh_resource_id) {
      auto box = local_box(*node.mesh_resource_id);
      if (box) {
        const auto& [lo, hi] = *box;
        for (int c = 0; c < 8; ++c) {
          const double x = (c & 1) ? hi[0] : lo[0];
          const double y = (c & 2) ? hi[1] : lo[1];
          const double z = (c & 4) ? hi[2] : lo[2];
          const double wx = world[0] * x + world[4] * y + world[8] * z + world[12];
          const double wy = world[1] * x + world[5] * y + world[9] * z + world[13];
          const double wz = world[2] * x + world[6] * y + world[10] * z + world[14];
          if (wx < b_min[0]) b_min[0] = wx;
          if (wy < b_min[1]) b_min[1] = wy;
          if (wz < b_min[2]) b_min[2] = wz;
          if (wx > b_max[0]) b_max[0] = wx;
          if (wy > b_max[1]) b_max[1] = wy;
          if (wz > b_max[2]) b_max[2] = wz;
        }
      }
    }
    for (auto& child : node.children) accumulate(child, world);
  };
  accumulate(scene.scene_hierarchy, kIdentityGltf);

  if (!std::isinf(b_min[0])) {
    SceneBounds bounds;
    bounds.min = b_min;
    bounds.max = b_max;
    bounds.size = {b_max[0] - b_min[0], b_max[1] - b_min[1], b_max[2] - b_min[2]};
    bounds.center = {(b_min[0] + b_max[0]) / 2, (b_min[1] + b_max[1]) / 2,
                     (b_min[2] + b_max[2]) / 2};
    scene.bounds = bounds;
  }

  bake_scene_textures(scene.textures, scene.gltf_materials, o.log);

  emit_log(o, LogLevel::information,
           "Instanced scene build complete: " + std::to_string(instance_counter) + " instances, " +
               std::to_string(scene.mesh_resources.size()) + " mesh resources");
  return scene;
}

}  // namespace openskp
