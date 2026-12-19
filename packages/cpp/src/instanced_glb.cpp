#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <limits>
#include <map>
#include <optional>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_set>
#include <vector>

#include <openskp/instanced_glb.hpp>

#include "face_groups.hpp"
#include "glb_textures.hpp"

#undef TINYGLTF_IMPLEMENTATION
#ifndef TINYGLTF_NO_STB_IMAGE
#define TINYGLTF_NO_STB_IMAGE
#endif
#ifndef TINYGLTF_NO_STB_IMAGE_WRITE
#define TINYGLTF_NO_STB_IMAGE_WRITE
#endif
#define tinygltf openskp_tinygltf
#include <tiny_gltf.h>
#undef tinygltf

namespace openskp {
namespace {
namespace instanced_glb_detail {

namespace gltf = openskp_tinygltf;

constexpr std::size_t kGlbLimit = std::numeric_limits<std::uint32_t>::max();

void check_finite(double value, const std::string& field) {
  if (!std::isfinite(value)) throw std::invalid_argument(field + " must be finite");
}

void check_binary_growth(std::size_t current, std::size_t count, std::size_t element_size) {
  if (count > kGlbLimit / element_size || current > kGlbLimit - count * element_size) {
    throw std::length_error("scene geometry exceeds GLB's 32-bit binary-buffer limit");
  }
}

void align_buffer(ByteBuffer& buffer) {
  while (buffer.size() % 4 != 0) {
    if (buffer.size() == kGlbLimit) {
      throw std::length_error("scene geometry exceeds GLB's 32-bit binary-buffer limit");
    }
    buffer.push_back(0);
  }
}

void append_u32(ByteBuffer& buffer, std::uint32_t value) {
  buffer.push_back(static_cast<std::uint8_t>(value));
  buffer.push_back(static_cast<std::uint8_t>(value >> 8));
  buffer.push_back(static_cast<std::uint8_t>(value >> 16));
  buffer.push_back(static_cast<std::uint8_t>(value >> 24));
}

void append_f32(ByteBuffer& buffer, float value) {
  static_assert(sizeof(float) == sizeof(std::uint32_t), "GLB export requires 32-bit floats");
  std::uint32_t bits{};
  std::memcpy(&bits, &value, sizeof(bits));
  append_u32(buffer, bits);
}

template <typename T, typename Append>
std::size_t append_values(ByteBuffer& buffer, const std::vector<T>& values, Append append) {
  align_buffer(buffer);
  check_binary_growth(buffer.size(), values.size(), sizeof(T));
  const auto offset = buffer.size();
  buffer.reserve(buffer.size() + values.size() * sizeof(T));
  for (const auto value : values) append(buffer, value);
  return offset;
}

int add_view(gltf::Model& model, std::size_t offset, std::size_t length, int target) {
  gltf::BufferView view;
  view.buffer = 0;
  view.byteOffset = offset;
  view.byteLength = length;
  view.target = target;
  model.bufferViews.push_back(std::move(view));
  return static_cast<int>(model.bufferViews.size() - 1);
}

int add_accessor(gltf::Model& model, int view, std::size_t count, int component_type, int type) {
  gltf::Accessor accessor;
  accessor.bufferView = view;
  accessor.count = count;
  accessor.componentType = component_type;
  accessor.type = type;
  model.accessors.push_back(std::move(accessor));
  return static_cast<int>(model.accessors.size() - 1);
}

void validate_scene(const InstancedScene& scene) {
  constexpr auto kMaxModelEntries = static_cast<std::size_t>(std::numeric_limits<int>::max());
  if (scene.gltf_materials.size() > kMaxModelEntries) {
    throw std::length_error("scene has too many GLB model entries");
  }

  for (std::size_t material_index = 0; material_index < scene.gltf_materials.size();
       ++material_index) {
    const auto& pbr = scene.gltf_materials[material_index].pbr_metallic_roughness;
    for (std::size_t channel = 0; channel < pbr.base_color_factor.size(); ++channel) {
      const auto value = pbr.base_color_factor[channel];
      check_finite(value, "material " + std::to_string(material_index) + " base_color_factor");
      if (value < 0.0 || value > 1.0) {
        throw std::invalid_argument("material " + std::to_string(material_index) +
                                    " base_color_factor must be between 0 and 1");
      }
    }
    check_finite(pbr.metallic_factor,
                 "material " + std::to_string(material_index) + " metallic_factor");
    check_finite(pbr.roughness_factor,
                 "material " + std::to_string(material_index) + " roughness_factor");
  }

  for (std::size_t resource_index = 0; resource_index < scene.mesh_resources.size();
       ++resource_index) {
    const auto& resource = scene.mesh_resources[resource_index];
    for (std::size_t primitive_index = 0; primitive_index < resource.primitives.size();
         ++primitive_index) {
      const auto& primitive = resource.primitives[primitive_index];
      const auto prefix = "resource " + std::to_string(resource_index) + " primitive " +
                          std::to_string(primitive_index) + " ";
      if (primitive.positions.empty()) {
        throw std::invalid_argument(prefix + "positions must not be empty");
      }
      if (primitive.positions.size() % 3 != 0) {
        throw std::invalid_argument(prefix + "positions must contain complete vec3 values");
      }
      if (primitive.normals.size() != primitive.positions.size()) {
        throw std::invalid_argument(prefix + "normals must match positions");
      }
      if (primitive.uvs.size() != primitive.positions.size() / 3 * 2) {
        throw std::invalid_argument(prefix + "uvs must match positions");
      }
      if (primitive.indices.size() % 3 != 0) {
        throw std::invalid_argument(prefix + "indices must contain complete triangles");
      }
      if (primitive.indices.empty()) {
        throw std::invalid_argument(prefix + "indices must not be empty");
      }
      if (primitive.material_index >= scene.gltf_materials.size()) {
        throw std::invalid_argument(prefix + "references an invalid material");
      }

      const auto vertex_count = primitive.positions.size() / 3;
      for (const auto value : primitive.positions) check_finite(value, prefix + "position");
      for (const auto value : primitive.normals) check_finite(value, prefix + "normal");
      for (const auto value : primitive.uvs) check_finite(value, prefix + "uv");
      for (const auto index : primitive.indices) {
        if (index >= vertex_count) throw std::invalid_argument(prefix + "index is out of range");
      }
    }
  }
}

bool is_identity(const std::array<double, 16>& m) {
  static constexpr std::array<double, 16> kIdentity{
      1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
  };
  for (std::size_t i = 0; i < 16; ++i) {
    if (std::abs(m[i] - kIdentity[i]) > 1e-12) return false;
  }
  return true;
}

bool has_hidden_node(const InstancedNode& node) {
  if (node.hidden.value_or(false)) return true;
  for (const auto& child : node.children) {
    if (has_hidden_node(child)) return true;
  }
  return false;
}

void collect_visible_resource_ids(const InstancedNode& node, std::unordered_set<std::string>& out) {
  if (node.hidden.value_or(false)) return;
  if (node.mesh_resource_id) out.insert(*node.mesh_resource_id);
  for (const auto& child : node.children) collect_visible_resource_ids(child, out);
}

int emit_node(gltf::Model& model, const InstancedNode& node,
              const std::map<std::string, int>& mesh_index_by_id, bool filter_hidden,
              bool is_root) {
  gltf::Node gltf_node;
  if (!node.name.empty()) {
    gltf_node.name = node.name;
  } else if (!node.definition_name.empty()) {
    gltf_node.name = node.definition_name;
  }

  // glTF treats an omitted matrix as the identity; writing it out anyway
  // just costs bytes on every node of a large scene.
  if (!is_identity(node.matrix)) {
    gltf_node.matrix.assign(node.matrix.begin(), node.matrix.end());
  }

  if (filter_hidden && is_root && node.hidden.value_or(false)) {
    const auto idx = static_cast<int>(model.nodes.size());
    model.nodes.push_back(gltf_node);
    return idx;
  }

  if (node.mesh_resource_id) {
    auto found = mesh_index_by_id.find(*node.mesh_resource_id);
    if (found != mesh_index_by_id.end()) gltf_node.mesh = found->second;
  }

  const auto idx = static_cast<int>(model.nodes.size());
  model.nodes.push_back(gltf_node);

  for (const auto& child : node.children) {
    if (filter_hidden && child.hidden.value_or(false)) continue;
    const auto child_idx = emit_node(model, child, mesh_index_by_id, filter_hidden, false);
    model.nodes[static_cast<std::size_t>(idx)].children.push_back(child_idx);
  }
  return idx;
}

gltf::Model make_model(const InstancedScene& scene, const InstancedGlbOptions& options) {
  validate_scene(scene);

  const bool filter_hidden = !options.include_hidden && has_hidden_node(scene.scene_hierarchy);

  std::vector<const InstancedMeshResource*> kept_resources;
  std::vector<GltfMaterial> filtered_materials;
  std::vector<SceneTexture> filtered_textures;
  std::vector<std::size_t> mat_remap;

  const std::vector<GltfMaterial>* active_materials = &scene.gltf_materials;
  const std::vector<SceneTexture>* active_textures = &scene.textures;

  if (filter_hidden) {
    std::unordered_set<std::string> visible_ids;
    collect_visible_resource_ids(scene.scene_hierarchy, visible_ids);
    kept_resources.reserve(scene.mesh_resources.size());
    for (const auto& resource : scene.mesh_resources) {
      if (visible_ids.count(resource.id) > 0) kept_resources.push_back(&resource);
    }

    std::set<std::size_t> used_mat_indices;
    for (const auto* resource : kept_resources) {
      for (const auto& source : resource->primitives) {
        if (source.material_index < scene.gltf_materials.size()) {
          used_mat_indices.insert(source.material_index);
        }
      }
    }
    mat_remap.assign(scene.gltf_materials.size(), 0);
    filtered_materials.reserve(used_mat_indices.size());
    for (std::size_t i = 0; i < scene.gltf_materials.size(); ++i) {
      if (used_mat_indices.count(i) > 0) {
        mat_remap[i] = filtered_materials.size();
        filtered_materials.push_back(scene.gltf_materials[i]);
      }
    }

    std::set<std::size_t> used_tex_indices;
    for (const auto& mat : filtered_materials) {
      if (mat.pbr_metallic_roughness.base_color_texture) {
        const auto idx = *mat.pbr_metallic_roughness.base_color_texture;
        if (idx < scene.textures.size()) used_tex_indices.insert(idx);
      }
    }
    std::vector<std::size_t> tex_remap(scene.textures.size(), 0);
    filtered_textures.reserve(used_tex_indices.size());
    for (std::size_t i = 0; i < scene.textures.size(); ++i) {
      if (used_tex_indices.count(i) > 0) {
        tex_remap[i] = filtered_textures.size();
        filtered_textures.push_back(scene.textures[i]);
      }
    }
    for (auto& mat : filtered_materials) {
      if (mat.pbr_metallic_roughness.base_color_texture) {
        const auto idx = *mat.pbr_metallic_roughness.base_color_texture;
        if (idx < tex_remap.size()) {
          mat.pbr_metallic_roughness.base_color_texture = tex_remap[idx];
        }
      }
    }
    active_materials = &filtered_materials;
    active_textures = &filtered_textures;
  } else {
    kept_resources.reserve(scene.mesh_resources.size());
    for (const auto& resource : scene.mesh_resources) kept_resources.push_back(&resource);
  }

  auto resolved =
      resolve_gltf_textures(*active_textures, *active_materials, options.textures, options.log);

  gltf::Model model;
  model.asset.version = "2.0";
  model.asset.generator = "OpenSKP Instanced Exporter";
  model.defaultScene = 0;
  model.scenes.emplace_back();
  model.scenes[0].name = "OpenSKP Instanced Scene";

  for (std::size_t mat_i = 0; mat_i < active_materials->size(); ++mat_i) {
    const auto& source = (*active_materials)[mat_i];
    const auto& source_pbr = source.pbr_metallic_roughness;
    const auto& resolved_mat = resolved.by_material[mat_i];
    gltf::Material material;
    material.name = source.name;
    const std::optional<int> mapped_tex = resolved_mat.gltf_texture_index;
    if (mapped_tex) {
      if (source.colorized && !resolved_mat.colorize_baked) {
        // The unbaked image is multiplied by the material colour, and glTF's
        // baseColorFactor is linear.
        material.pbrMetallicRoughness.baseColorFactor = {
            srgb_to_linear(source_pbr.base_color_factor[0]),
            srgb_to_linear(source_pbr.base_color_factor[1]),
            srgb_to_linear(source_pbr.base_color_factor[2]),
            source_pbr.base_color_factor[3],
        };
      } else {
        material.pbrMetallicRoughness.baseColorFactor = {1.0, 1.0, 1.0,
                                                         source_pbr.base_color_factor[3]};
      }
    } else {
      material.pbrMetallicRoughness.baseColorFactor = {
          srgb_to_linear(source_pbr.base_color_factor[0]),
          srgb_to_linear(source_pbr.base_color_factor[1]),
          srgb_to_linear(source_pbr.base_color_factor[2]),
          source_pbr.base_color_factor[3],
      };
    }
    if (source.colorized) {
      gltf::Value::Object sketchup;
      sketchup.emplace("colorized", gltf::Value(true));
      sketchup.emplace("colorize_type", gltf::Value(source.colorize_type));
      gltf::Value::Object extras;
      extras.emplace("sketchup", gltf::Value(std::move(sketchup)));
      material.extras = gltf::Value(std::move(extras));
    }
    material.pbrMetallicRoughness.metallicFactor = source_pbr.metallic_factor;
    material.pbrMetallicRoughness.roughnessFactor = source_pbr.roughness_factor;
    material.doubleSided = source.double_sided;
    // See glb.cpp's make_model for why: BLEND for genuinely translucent
    // materials, MASK (a safe no-op on an opaque-alpha texture) for
    // textured ones, otherwise glTF's default OPAQUE.
    if (source_pbr.base_color_factor[3] < 1.0) {
      material.alphaMode = "BLEND";
    } else if (options.textures ? mapped_tex.has_value()
                                : source_pbr.base_color_texture.has_value()) {
      material.alphaMode = "MASK";
    }
    if (mapped_tex) {
      material.pbrMetallicRoughness.baseColorTexture.index = *mapped_tex;
    }
    model.materials.push_back(std::move(material));
  }

  model.buffers.emplace_back();
  auto& binary = model.buffers[0].data;

  // append_values() below reserves the buffer to exactly its own new
  // required size on every call (one call per primitive per attribute
  // array) - std::vector::reserve() has no obligation to over-allocate,
  // so a size that only ever grows by "just enough" forces a full
  // reallocation-and-copy of everything appended so far, every single
  // time. On a scene with many mesh resources this turns what should be
  // amortized-O(1) appends into O(total resources squared) copying.
  // Reserving the true final size once, upfront, is a pure amortized-cost
  // fix - it changes no output, only how many times the buffer moves.
  {
    std::size_t total_bytes = 0;
    for (const auto* resource : kept_resources) {
      for (const auto& source : resource->primitives) {
        total_bytes += source.positions.size() * 4 + source.normals.size() * 4 +
                       source.uvs.size() * 4 + source.indices.size() * 4;
      }
    }
    for (const auto& img : resolved.images) {
      total_bytes = (total_bytes + 3) & ~std::size_t{3};
      total_bytes += img.data.size();
    }
    if (total_bytes <= kGlbLimit) binary.reserve(total_bytes);
  }

  std::map<std::string, int> mesh_index_by_id;

  for (const auto* resource_ptr : kept_resources) {
    const auto& resource = *resource_ptr;
    gltf::Mesh mesh;
    mesh.name = resource.definition_name.empty() ? resource.id : resource.definition_name;

    for (const auto& source : resource.primitives) {
      const auto position_offset =
          append_values(binary, source.positions,
                        [](ByteBuffer& bytes, float value) { append_f32(bytes, value); });
      const auto position_view = add_view(model, position_offset, source.positions.size() * 4,
                                          TINYGLTF_TARGET_ARRAY_BUFFER);
      const auto position_accessor =
          add_accessor(model, position_view, source.positions.size() / 3,
                       TINYGLTF_COMPONENT_TYPE_FLOAT, TINYGLTF_TYPE_VEC3);
      auto& accessor = model.accessors[static_cast<std::size_t>(position_accessor)];
      accessor.minValues = {source.positions[0], source.positions[1], source.positions[2]};
      accessor.maxValues = accessor.minValues;
      for (std::size_t index = 3; index < source.positions.size(); index += 3) {
        for (std::size_t axis = 0; axis < 3; ++axis) {
          accessor.minValues[axis] = std::min(accessor.minValues[axis],
                                              static_cast<double>(source.positions[index + axis]));
          accessor.maxValues[axis] = std::max(accessor.maxValues[axis],
                                              static_cast<double>(source.positions[index + axis]));
        }
      }

      const auto normal_offset = append_values(
          binary, source.normals, [](ByteBuffer& bytes, float value) { append_f32(bytes, value); });
      const auto normal_view =
          add_view(model, normal_offset, source.normals.size() * 4, TINYGLTF_TARGET_ARRAY_BUFFER);
      const auto normal_accessor = add_accessor(model, normal_view, source.normals.size() / 3,
                                                TINYGLTF_COMPONENT_TYPE_FLOAT, TINYGLTF_TYPE_VEC3);

      // glTF's V runs down the image, SketchUp's up.
      std::vector<float> uvs = source.uvs;
      for (std::size_t i = 1; i < uvs.size(); i += 2) uvs[i] = 1.0f - uvs[i];
      const auto uv_offset = append_values(
          binary, uvs, [](ByteBuffer& bytes, float value) { append_f32(bytes, value); });
      const auto uv_view =
          add_view(model, uv_offset, source.uvs.size() * 4, TINYGLTF_TARGET_ARRAY_BUFFER);
      const auto uv_accessor = add_accessor(model, uv_view, source.uvs.size() / 2,
                                            TINYGLTF_COMPONENT_TYPE_FLOAT, TINYGLTF_TYPE_VEC2);

      const auto index_offset =
          append_values(binary, source.indices,
                        [](ByteBuffer& bytes, std::uint32_t value) { append_u32(bytes, value); });
      const auto index_view = add_view(model, index_offset, source.indices.size() * 4,
                                       TINYGLTF_TARGET_ELEMENT_ARRAY_BUFFER);
      const auto index_accessor =
          add_accessor(model, index_view, source.indices.size(),
                       TINYGLTF_COMPONENT_TYPE_UNSIGNED_INT, TINYGLTF_TYPE_SCALAR);

      gltf::Primitive primitive;
      primitive.attributes["POSITION"] = position_accessor;
      primitive.attributes["NORMAL"] = normal_accessor;
      primitive.attributes["TEXCOORD_0"] = uv_accessor;
      primitive.indices = index_accessor;
      primitive.material = static_cast<int>(filter_hidden ? mat_remap[source.material_index]
                                                          : source.material_index);
      primitive.mode = TINYGLTF_MODE_TRIANGLES;
      mesh.primitives.push_back(std::move(primitive));
    }

    if (mesh.primitives.empty()) continue;
    mesh_index_by_id[resource.id] = static_cast<int>(model.meshes.size());
    model.meshes.push_back(std::move(mesh));
  }

  if (!resolved.images.empty()) {
    model.samplers.emplace_back();
    model.samplers[0].wrapS = TINYGLTF_TEXTURE_WRAP_REPEAT;
    model.samplers[0].wrapT = TINYGLTF_TEXTURE_WRAP_REPEAT;

    for (auto& img : resolved.images) {
      const std::size_t img_len = img.data.size();
      const auto image_offset = append_values(
          binary, img.data, [](ByteBuffer& bytes, std::uint8_t value) { bytes.push_back(value); });
      ByteBuffer{}.swap(img.data);

      // Not add_view(): that helper always sets BufferView::target, but an
      // image bufferView must leave target unset (glTF's target enum only
      // covers vertex/index buffers - 0 is not a valid value, and TinyGLTF
      // only omits the key from the output when target is its -1 default).
      gltf::BufferView view;
      view.buffer = 0;
      view.byteOffset = image_offset;
      view.byteLength = img_len;
      model.bufferViews.push_back(std::move(view));
      const auto image_view = static_cast<int>(model.bufferViews.size() - 1);

      gltf::Image image;
      image.mimeType = std::move(img.mime_type);
      image.bufferView = image_view;
      model.images.push_back(std::move(image));

      gltf::Texture texture;
      texture.sampler = 0;
      texture.source = static_cast<int>(model.images.size() - 1);
      model.textures.push_back(std::move(texture));
    }
  }

  const auto root_idx =
      emit_node(model, scene.scene_hierarchy, mesh_index_by_id, filter_hidden, true);
  model.scenes[0].nodes.push_back(root_idx);

  return model;
}

}  // namespace instanced_glb_detail
}  // namespace

ByteBuffer to_instanced_glb(const InstancedScene& scene, const InstancedGlbOptions& options) {
  auto model = instanced_glb_detail::make_model(scene, options);
  std::ostringstream stream(std::ios::binary | std::ios::out);
  try {
    openskp_tinygltf::TinyGLTF writer;
    if (!writer.WriteGltfSceneToStream(&model, stream, false, true) || !stream) {
      throw std::runtime_error("TinyGLTF failed to serialize the instanced scene");
    }
  } catch (const std::runtime_error&) {
    throw;
  } catch (const std::exception& error) {
    throw std::runtime_error(std::string("failed to serialize instanced GLB: ") + error.what());
  }
  model = openskp_tinygltf::Model{};

  const auto serialized = stream.str();
  if (serialized.size() > instanced_glb_detail::kGlbLimit) {
    throw std::length_error("serialized GLB exceeds its 32-bit file-size limit");
  }
  return ByteBuffer(serialized.begin(), serialized.end());
}

void export_instanced_glb(const InstancedScene& scene, const std::filesystem::path& output_path,
                          const InstancedGlbOptions& options) {
  const auto bytes = to_instanced_glb(scene, options);
  std::ofstream stream(output_path, std::ios::binary | std::ios::trunc);
  if (!stream) throw std::runtime_error("failed to open GLB output file");
  stream.write(reinterpret_cast<const char*>(bytes.data()),
               static_cast<std::streamsize>(bytes.size()));
  if (!stream) throw std::runtime_error("failed to write GLB output file");
}

}  // namespace openskp
