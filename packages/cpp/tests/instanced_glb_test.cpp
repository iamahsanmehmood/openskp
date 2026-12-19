#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <gtest/gtest.h>
#include <initializer_list>
#include <iomanip>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include <openskp/openskp.hpp>

#define TINYGLTF_NO_STB_IMAGE
#define TINYGLTF_NO_STB_IMAGE_WRITE
#include <tiny_gltf.h>

#include "test_helpers.hpp"

// Instanced GLB export (openskp#200, ported from TypeScript's
// toInstancedGLB()).

namespace openskp {
namespace {

// TinyGLTF is built with TINYGLTF_NO_STB_IMAGE, so it has no default pixel
// decoder and refuses to load a GLB with embedded images unless the caller
// supplies one. These tests only check structure (bufferView, mimeType,
// indices), never pixel data, so a no-op stand-in is enough.
bool skip_image_decode(tinygltf::Image*, const int, std::string*, std::string*, int, int,
                       const unsigned char*, int, void*) {
  return true;
}

tinygltf::Model load_glb(const ByteBuffer& bytes) {
  tinygltf::Model model;
  tinygltf::TinyGLTF loader;
  loader.SetImageLoader(skip_image_decode, nullptr);
  std::string error;
  std::string warning;
  EXPECT_TRUE(loader.LoadBinaryFromMemory(&model, &error, &warning, bytes.data(), bytes.size()))
      << error << warning;
  EXPECT_TRUE(error.empty()) << error;
  return model;
}

bool contains_bytes(const ByteBuffer& haystack, std::initializer_list<std::uint8_t> needle) {
  return std::search(haystack.begin(), haystack.end(), needle.begin(), needle.end()) !=
         haystack.end();
}

constexpr std::array<double, 16> kIdentity{
    1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
};

InstancedMeshResource make_box_resource(const std::string& id) {
  InstancedMeshResource r;
  r.id = id;
  r.definition_id = 1;
  r.definition_name = "Box";
  r.variant_key = "1|255,255,255";
  LocalPrimitive prim;
  prim.positions = {0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 0, 1, 1, 0, 1, 1, 1, 1, 0, 1, 1};
  prim.normals.assign(prim.positions.size(), 0.0f);
  prim.uvs.assign((prim.positions.size() / 3) * 2, 0.0f);
  prim.indices = {0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6};
  prim.material_index = 0;
  r.primitives = {prim};
  return r;
}

TEST(InstancedGlb, SerializesInstancedSceneWithSharedMesh) {
  const auto scene = SkpFile::open(test::fixture("gondola_v20.skp")).build_instanced_scene();
  const auto bytes = to_instanced_glb(scene);
  ASSERT_GE(bytes.size(), 12);
  EXPECT_EQ(std::string(bytes.begin(), bytes.begin() + 4), "glTF");

  const auto model = load_glb(bytes);
  EXPECT_EQ(model.meshes.size(), scene.mesh_resources.size());
  // gondola_v20.skp reuses components heavily: far fewer nodes-with-mesh
  // than instances would require if geometry were duplicated per
  // placement is the actual instancing evidence, checked below via file
  // size instead (structural node/mesh counts alone don't prove reuse as
  // clearly as a size comparison against the baked export).
}

TEST(InstancedGlb, ExportOmitsImagesByDefault) {
  const auto scene = SkpFile::open(test::fixture("capilla_quiroz_v17.skp")).build_instanced_scene();
  const auto bytes = to_instanced_glb(scene);

  const std::string text(bytes.begin(), bytes.end());
  EXPECT_EQ(text.find("\"images\""), std::string::npos);
  EXPECT_FALSE(contains_bytes(bytes, {0xff, 0xd8, 0xff}));

  const auto model = load_glb(bytes);
  EXPECT_TRUE(model.images.empty());
}

TEST(InstancedGlb, ExportEmbedsTexturesWhenAsked) {
  const auto scene = SkpFile::open(test::fixture("capilla_quiroz_v17.skp")).build_instanced_scene();
  const auto without_textures = to_instanced_glb(scene);
  const auto with_textures = to_instanced_glb(scene, InstancedGlbOptions{true});

  EXPECT_GT(with_textures.size(), without_textures.size());
  EXPECT_TRUE(contains_bytes(with_textures, {0xff, 0xd8, 0xff}));

  const auto model = load_glb(with_textures);
  ASSERT_EQ(model.images.size(), 3);
  for (const auto& image : model.images) {
    EXPECT_GE(image.bufferView, 0);
    ASSERT_GE(image.mimeType.size(), 6);
    EXPECT_EQ(image.mimeType.substr(0, 6), "image/");
  }

  bool found_textured_material = false;
  for (const auto& material : model.materials) {
    if (material.pbrMetallicRoughness.baseColorTexture.index >= 0) {
      found_textured_material = true;
    }
  }
  EXPECT_TRUE(found_textured_material);
}

TEST(InstancedGlb, IsSmallerThanTheBakedExportOnAFileWithRepeatedGeometry) {
  const auto baked_scene = SkpFile::open(test::fixture("gondola_v20.skp")).build_scene();
  const auto instanced_scene =
      SkpFile::open(test::fixture("gondola_v20.skp")).build_instanced_scene();

  const auto baked_bytes = to_glb(baked_scene);
  const auto instanced_bytes = to_instanced_glb(instanced_scene);

  EXPECT_LT(instanced_bytes.size(), baked_bytes.size());
}

TEST(InstancedGlb, ManyDistinctMeshResourcesStayNearLinearNotQuadratic) {
  // Regression test for openskp#305: make_model() reserved its shared
  // binary buffer to exactly its own new size on every append_values()
  // call (once per primitive per attribute array) instead of once
  // upfront for the true final size, forcing a full copy of everything
  // appended so far on every single call - turning what should be
  // amortized-O(1) appends into O(resource count squared). On a real
  // 65,000-resource file this was 713s under WASM (56.6x slower than
  // the ~12.6s after the fix) and 39s even natively for just 10,000
  // resources. 8,000 distinct tiny resources is calibrated to make the
  // quadratic behavior obvious (~9.4s, measured against the pre-fix
  // code) while staying comfortably fast when fixed (~0.3s) - a >10x
  // margin either way, so this isn't sensitive to normal CI slowness.
  InstancedScene scene;
  scene.gltf_materials = {{}};
  constexpr int kResourceCount = 8000;
  scene.mesh_resources.reserve(kResourceCount);
  InstancedNode root;
  root.name = "ROOT";
  root.matrix = kIdentity;
  root.children.reserve(kResourceCount);
  for (int i = 0; i < kResourceCount; ++i) {
    const auto id = "mesh_" + std::to_string(i);
    scene.mesh_resources.push_back(make_box_resource(id));
    InstancedNode leaf;
    leaf.name = "Box" + std::to_string(i);
    leaf.matrix = kIdentity;
    leaf.mesh_resource_id = id;
    root.children.push_back(std::move(leaf));
  }
  scene.scene_hierarchy = std::move(root);

  const auto start = std::chrono::steady_clock::now();
  const auto bytes = to_instanced_glb(scene);
  const auto elapsed_ms =
      std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();

  EXPECT_GT(bytes.size(), 0u);
  // Fixed: comfortably under a second. Quadratic-buggy: several seconds
  // at this size and climbing fast with scene size - 5s leaves ample
  // margin above real (fixed) runs without being able to hide a
  // reintroduced O(n^2). Under a sanitizer everything runs ~10-20x slower
  // (a fixed run took 5-6.5s on CI's sanitizers job) and the quadratic
  // version slower still (minutes), so the limit scales with it.
#if defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_THREAD__)
  constexpr double kLimitMs = 40000.0;
#elif defined(__has_feature)
#if __has_feature(address_sanitizer) || __has_feature(thread_sanitizer)
  constexpr double kLimitMs = 40000.0;
#else
  constexpr double kLimitMs = 5000.0;
#endif
#else
  constexpr double kLimitMs = 5000.0;
#endif
  EXPECT_LT(elapsed_ms, kLimitMs) << "took " << elapsed_ms << "ms - looks quadratic again";
}

TEST(InstancedGlb, ExportInstancedGlbFileRoundTrips) {
  const auto scene = SkpFile::open(test::fixture("capilla_quiroz_v17.skp")).build_instanced_scene();
  const auto output =
      std::filesystem::temp_directory_path() / "openskp-cpp-instanced-export-test.glb";
  export_instanced_glb(scene, output, InstancedGlbOptions{true});

  std::ifstream stream(output, std::ios::binary | std::ios::ate);
  ASSERT_TRUE(stream);
  const auto size = stream.tellg();
  ByteBuffer actual(static_cast<std::size_t>(size));
  stream.seekg(0);
  stream.read(reinterpret_cast<char*>(actual.data()), size);
  stream.close();

  EXPECT_TRUE(contains_bytes(actual, {0xff, 0xd8, 0xff}));
  std::filesystem::remove(output);
}

ByteBuffer make_solid_png_1x1(std::uint8_t r, std::uint8_t g, std::uint8_t b) {
  auto crc32 = [](const std::uint8_t* data, std::size_t len) -> std::uint32_t {
    std::uint32_t c = 0xffffffffu;
    for (std::size_t i = 0; i < len; ++i) {
      c ^= data[i];
      for (int k = 0; k < 8; ++k) c = (c & 1u) ? (0xedb88320u ^ (c >> 1)) : (c >> 1);
    }
    return c ^ 0xffffffffu;
  };
  auto push_be32 = [](ByteBuffer& out, std::uint32_t v) {
    out.push_back(static_cast<std::uint8_t>((v >> 24) & 0xffu));
    out.push_back(static_cast<std::uint8_t>((v >> 16) & 0xffu));
    out.push_back(static_cast<std::uint8_t>((v >> 8) & 0xffu));
    out.push_back(static_cast<std::uint8_t>(v & 0xffu));
  };
  auto append_chunk = [&](ByteBuffer& out, const char tag[4], const ByteBuffer& payload) {
    push_be32(out, static_cast<std::uint32_t>(payload.size()));
    const std::size_t crc_start = out.size();
    out.insert(out.end(), tag, tag + 4);
    out.insert(out.end(), payload.begin(), payload.end());
    push_be32(out, crc32(out.data() + crc_start, out.size() - crc_start));
  };

  // Uncompressed zlib stream for 1 scanline: filter=0, R, G, B.
  const std::array<std::uint8_t, 4> raw = {0u, r, g, b};
  std::uint32_t s1 = 1u;
  std::uint32_t s2 = 0u;
  for (std::uint8_t v : raw) {
    s1 = (s1 + v) % 65521u;
    s2 = (s2 + s1) % 65521u;
  }
  const std::uint32_t adler = (s2 << 16) | s1;
  ByteBuffer idat = {0x78u, 0x01u,  0x01u,  0x04u,  0x00u, 0xfbu,
                     0xffu, raw[0], raw[1], raw[2], raw[3]};
  push_be32(idat, adler);

  ByteBuffer ihdr = {0, 0, 0, 1, 0, 0, 0, 1, 8, 2, 0, 0, 0};
  ByteBuffer png = {0x89u, 0x50u, 0x4eu, 0x47u, 0x0du, 0x0au, 0x1au, 0x0au};
  append_chunk(png, "IHDR", ihdr);
  append_chunk(png, "IDAT", idat);
  append_chunk(png, "IEND", {});
  return png;
}

std::array<double, 16> mat4_mul(const std::array<double, 16>& a, const std::array<double, 16>& b) {
  std::array<double, 16> out{};
  for (int col = 0; col < 4; ++col) {
    for (int row = 0; row < 4; ++row) {
      double s = 0.0;
      for (int k = 0; k < 4; ++k) s += a[k * 4 + row] * b[col * 4 + k];
      out[col * 4 + row] = s;
    }
  }
  return out;
}

std::array<double, 16> node_local_matrix(const tinygltf::Node& node) {
  if (node.matrix.size() == 16) {
    std::array<double, 16> m{};
    for (std::size_t i = 0; i < 16; ++i) m[i] = node.matrix[i];
    return m;
  }
  auto m = kIdentity;
  if (node.translation.size() == 3) {
    m[12] = node.translation[0];
    m[13] = node.translation[1];
    m[14] = node.translation[2];
  }
  return m;
}

std::vector<std::string> extract_glb_world_triangles(const ByteBuffer& glb) {
  const auto model = load_glb(glb);
  std::vector<std::string> tris;
  if (model.scenes.empty()) return tris;
  const auto& sc =
      model.scenes.at(model.defaultScene >= 0 ? static_cast<std::size_t>(model.defaultScene) : 0u);

  auto fmt_coord = [](double v) -> std::string {
    double r = std::round(v * 10000.0) / 10000.0;
    if (r == 0.0) r = 0.0;
    std::ostringstream oss;
    oss << std::fixed << std::setprecision(4) << r;
    return oss.str();
  };

  std::function<void(int, const std::array<double, 16>&)> walk =
      [&](int node_idx, const std::array<double, 16>& parent_m) {
        const auto& node = model.nodes.at(static_cast<std::size_t>(node_idx));
        const auto world = mat4_mul(parent_m, node_local_matrix(node));
        if (node.mesh >= 0) {
          const auto& mesh = model.meshes.at(static_cast<std::size_t>(node.mesh));
          for (const auto& prim : mesh.primitives) {
            const auto pos_it = prim.attributes.find("POSITION");
            if (pos_it == prim.attributes.end()) continue;
            const auto& pos_acc = model.accessors.at(static_cast<std::size_t>(pos_it->second));
            const auto& pos_bv = model.bufferViews.at(static_cast<std::size_t>(pos_acc.bufferView));
            const auto& pos_buf = model.buffers.at(static_cast<std::size_t>(pos_bv.buffer)).data;
            const std::size_t pos_stride = pos_bv.byteStride ? pos_bv.byteStride : 12u;
            const std::size_t pos_base = pos_bv.byteOffset + pos_acc.byteOffset;

            std::vector<std::string> wpts(pos_acc.count);
            for (std::size_t i = 0; i < pos_acc.count; ++i) {
              float xyz[3]{};
              std::memcpy(xyz, pos_buf.data() + pos_base + i * pos_stride, sizeof(xyz));
              const double wx =
                  world[0] * xyz[0] + world[4] * xyz[1] + world[8] * xyz[2] + world[12];
              const double wy =
                  world[1] * xyz[0] + world[5] * xyz[1] + world[9] * xyz[2] + world[13];
              const double wz =
                  world[2] * xyz[0] + world[6] * xyz[1] + world[10] * xyz[2] + world[14];
              wpts[i] = fmt_coord(wx) + "," + fmt_coord(wy) + "," + fmt_coord(wz);
            }

            std::vector<std::uint32_t> indices;
            if (prim.indices >= 0) {
              const auto& idx_acc = model.accessors.at(static_cast<std::size_t>(prim.indices));
              const auto& idx_bv =
                  model.bufferViews.at(static_cast<std::size_t>(idx_acc.bufferView));
              const auto& idx_buf = model.buffers.at(static_cast<std::size_t>(idx_bv.buffer)).data;
              const std::size_t idx_base = idx_bv.byteOffset + idx_acc.byteOffset;
              indices.resize(idx_acc.count);
              for (std::size_t i = 0; i < idx_acc.count; ++i) {
                if (idx_acc.componentType == TINYGLTF_COMPONENT_TYPE_UNSIGNED_INT) {
                  std::uint32_t v = 0;
                  std::memcpy(&v, idx_buf.data() + idx_base + i * 4, 4);
                  indices[i] = v;
                } else if (idx_acc.componentType == TINYGLTF_COMPONENT_TYPE_UNSIGNED_SHORT) {
                  std::uint16_t v = 0;
                  std::memcpy(&v, idx_buf.data() + idx_base + i * 2, 2);
                  indices[i] = v;
                }
              }
            } else {
              indices.resize(wpts.size());
              for (std::size_t i = 0; i < wpts.size(); ++i)
                indices[i] = static_cast<std::uint32_t>(i);
            }

            for (std::size_t i = 0; i + 2 < indices.size(); i += 3) {
              const auto& a = wpts[indices[i]];
              const auto& b = wpts[indices[i + 1]];
              const auto& c = wpts[indices[i + 2]];
              std::array<std::string, 3> rots = {a + "|" + b + "|" + c, b + "|" + c + "|" + a,
                                                 c + "|" + a + "|" + b};
              std::sort(rots.begin(), rots.end());
              tris.push_back(rots[0]);
            }
          }
        }
        for (int child : node.children) walk(child, world);
      };

  for (int root_idx : sc.nodes) walk(root_idx, kIdentity);
  std::sort(tris.begin(), tris.end());
  return tris;
}

TEST(InstancedGlb, HiddenNodesOmittedAndMatchesFlatGlb) {
  for (const char* fixture : {"instanced_hidden_vff.skp", "instanced_hidden_classic.skp"}) {
    SCOPED_TRACE(fixture);
    const auto path = test::fixture(fixture);
    const auto flat_glb = to_glb(SkpFile::open(path).build_scene());
    const auto inst_scene = SkpFile::open(path).build_instanced_scene();

    // build_instanced_scene() still keeps hidden nodes intact.
    std::vector<std::string> scene_names;
    std::function<void(const InstancedNode&)> collect = [&](const InstancedNode& n) {
      scene_names.push_back(n.name);
      for (const auto& c : n.children) collect(c);
    };
    collect(inst_scene.scene_hierarchy);
    EXPECT_NE(std::find(scene_names.begin(), scene_names.end(), "HiddenComp"), scene_names.end());
    EXPECT_NE(std::find(scene_names.begin(), scene_names.end(), "HiddenGroup"), scene_names.end());

    const auto inst_glb = to_instanced_glb(inst_scene);
    InstancedGlbOptions include_opts;
    include_opts.include_hidden = true;
    const auto inst_all_glb = to_instanced_glb(inst_scene, include_opts);

    const auto flat_tris = extract_glb_world_triangles(flat_glb);
    const auto inst_tris = extract_glb_world_triangles(inst_glb);
    const auto inst_all_tris = extract_glb_world_triangles(inst_all_glb);

    EXPECT_EQ(flat_tris.size(), 12u);
    EXPECT_EQ(inst_tris, flat_tris);
    EXPECT_EQ(inst_all_tris.size(), 28u);

    const auto vis_model = load_glb(inst_glb);
    const auto all_model = load_glb(inst_all_glb);
    EXPECT_EQ(vis_model.meshes.size(), 2u);
    EXPECT_EQ(all_model.meshes.size(), 4u);
    for (const auto& n : vis_model.nodes) {
      EXPECT_NE(n.name, "HiddenComp");
      EXPECT_NE(n.name, "HiddenGroup");
      EXPECT_NE(n.name, "NestedHidden");
      EXPECT_NE(n.name, "NestedHiddenGroup");
    }
  }
}

TEST(InstancedGlb, HiddenOnlyMeshesMaterialsAndTexturesOmitted) {
  auto b = create();
  TextureMaterialOptions vis_mat_opts;
  vis_mat_opts.filename = "visible.png";
  const int vis_mat =
      b->add_texture_material_bytes("VisibleTex", make_solid_png_1x1(30, 180, 60), vis_mat_opts);
  TextureMaterialOptions hid_mat_opts;
  hid_mat_opts.filename = "hidden.png";
  const int hid_mat =
      b->add_texture_material_bytes("HiddenTex", make_solid_png_1x1(220, 40, 40), hid_mat_opts);

  FaceOptions vis_face;
  vis_face.material = vis_mat;
  vis_face.back_material = vis_mat;
  auto& vis_def = b->add_component_definition("VisBox");
  vis_def.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, vis_face);
  vis_def.close();

  FaceOptions hid_face;
  hid_face.material = hid_mat;
  hid_face.back_material = hid_mat;
  auto& hid_def = b->add_component_definition("HidBox");
  hid_def.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, hid_face);
  hid_def.close();

  InstanceOptions vis_inst;
  vis_inst.name = "VisInst";
  b->add_instance(vis_def, vis_inst);
  InstanceOptions hid_inst;
  hid_inst.name = "HidInst";
  hid_inst.translation = {30, 0, 0};
  hid_inst.hidden = true;
  b->add_instance(hid_def, hid_inst);

  const auto skp_bytes = b->to_bytes();
  const auto inst_scene = SkpFile::from_buffer(skp_bytes).build_instanced_scene();

  InstancedGlbOptions vis_opts;
  vis_opts.textures = true;
  InstancedGlbOptions all_opts;
  all_opts.textures = true;
  all_opts.include_hidden = true;

  const auto glb_vis = to_instanced_glb(inst_scene, vis_opts);
  const auto glb_all = to_instanced_glb(inst_scene, all_opts);
  const auto glb_flat = to_glb(SkpFile::from_buffer(skp_bytes).build_scene(), GlbOptions{true});

  const auto m_vis = load_glb(glb_vis);
  const auto m_all = load_glb(glb_all);
  EXPECT_EQ(m_vis.meshes.size(), 1u);
  EXPECT_EQ(m_all.meshes.size(), 2u);
  EXPECT_EQ(m_vis.materials.size(), 1u);
  EXPECT_EQ(m_all.materials.size(), 2u);
  EXPECT_EQ(m_vis.materials[0].name, "VisibleTex");
  EXPECT_EQ(m_vis.images.size(), 1u);
  EXPECT_EQ(m_all.images.size(), 2u);
  EXPECT_EQ(extract_glb_world_triangles(glb_vis), extract_glb_world_triangles(glb_flat));
}

TEST(InstancedGlb, SwitchedOffTagStaysVisibleLikeFlatGlb) {
  auto b = create();
  LayerOptions off_opts;
  off_opts.hidden = true;
  const int off_tag = b->add_layer("OffTag", off_opts);
  auto& tile = b->add_component_definition("Tile");
  tile.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  tile.close();
  InstanceOptions inst_opts;
  inst_opts.name = "OnOffTag";
  inst_opts.layer = off_tag;
  b->add_instance(tile, inst_opts);

  const auto skp_bytes = b->to_bytes();
  const auto flat_tris =
      extract_glb_world_triangles(to_glb(SkpFile::from_buffer(skp_bytes).build_scene()));
  const auto inst_tris = extract_glb_world_triangles(
      to_instanced_glb(SkpFile::from_buffer(skp_bytes).build_instanced_scene()));
  EXPECT_FALSE(flat_tris.empty());
  EXPECT_EQ(inst_tris, flat_tris);
}

TEST(InstancedGlb, FarLooseEdgesWithoutHiddenIsByteForByteIdentical) {
  const auto path = test::fixture("far_loose_edges_2017.skp");
  const auto inst_scene = SkpFile::open(path).build_instanced_scene();

  std::map<EntityId, std::array<double, 3>> mesh_origin_by_def;
  for (const auto& r : inst_scene.mesh_resources) {
    if (r.definition_id) mesh_origin_by_def[*r.definition_id] = r.origin;
  }
  for (const auto& c : inst_scene.curve_resources) {
    if (c.definition_id) {
      auto it = mesh_origin_by_def.find(*c.definition_id);
      if (it != mesh_origin_by_def.end()) EXPECT_EQ(c.origin, it->second);
    }
  }

  const auto glb_default = to_instanced_glb(inst_scene);
  InstancedGlbOptions include_opts;
  include_opts.include_hidden = true;
  const auto glb_include = to_instanced_glb(inst_scene, include_opts);
  const auto glb_flat = to_glb(SkpFile::open(path).build_scene());

  EXPECT_EQ(glb_default, glb_include);
  EXPECT_EQ(extract_glb_world_triangles(glb_default), extract_glb_world_triangles(glb_flat));
}

}  // namespace
}  // namespace openskp
