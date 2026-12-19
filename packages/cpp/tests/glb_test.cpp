#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <gtest/gtest.h>
#include <limits>
#include <string>

#include <openskp/instanced_glb.hpp>
#include <openskp/openskp.hpp>

#define TINYGLTF_IMPLEMENTATION
#define TINYGLTF_NO_STB_IMAGE
#define TINYGLTF_NO_STB_IMAGE_WRITE
#include <tiny_gltf.h>

#include "test_helpers.hpp"

namespace openskp {
namespace {

Scene triangle_scene() {
  Scene scene;
  scene.gltf_materials.push_back({"Material_0", "", {{0.25, 0.5, 0.75, 1.0}, 0.1, 0.9}, true});
  scene.glb_primitives.push_back({
      {1.0F, 2.0F, 3.0F, -4.0F, 5.0F, 0.0F, 2.0F, -1.0F, 7.0F},
      {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
      {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
      {0, 1, 2},
      0,
      "triangle",
  });
  return scene;
}

tinygltf::Model load_glb(const ByteBuffer& bytes) {
  tinygltf::Model model;
  tinygltf::TinyGLTF loader;
  std::string error;
  std::string warning;
  EXPECT_TRUE(loader.LoadBinaryFromMemory(&model, &error, &warning, bytes.data(), bytes.size()))
      << error << warning;
  EXPECT_TRUE(error.empty()) << error;
  return model;
}

template <typename T>
T buffer_value(const tinygltf::Model& model, const tinygltf::Accessor& accessor,
               std::size_t index) {
  const auto& view = model.bufferViews.at(static_cast<std::size_t>(accessor.bufferView));
  T value{};
  std::memcpy(&value,
              model.buffers.at(static_cast<std::size_t>(view.buffer)).data.data() +
                  view.byteOffset + accessor.byteOffset + index * sizeof(T),
              sizeof(T));
  return value;
}

TEST(Glb, SerializesSceneAndBinaryData) {
  const auto bytes = to_glb(triangle_scene());
  ASSERT_GE(bytes.size(), 12);
  EXPECT_EQ(std::string(bytes.begin(), bytes.begin() + 4), "glTF");

  const auto model = load_glb(bytes);
  EXPECT_EQ(model.defaultScene, 0);
  ASSERT_EQ(model.scenes.size(), 1);
  ASSERT_EQ(model.scenes[0].nodes, (std::vector<int>{0}));
  ASSERT_EQ(model.nodes.size(), 1);
  EXPECT_EQ(model.nodes[0].mesh, 0);
  ASSERT_EQ(model.meshes.size(), 1);
  ASSERT_EQ(model.meshes[0].primitives.size(), 1);

  const auto& primitive = model.meshes[0].primitives[0];
  EXPECT_EQ(primitive.mode, TINYGLTF_MODE_TRIANGLES);
  EXPECT_EQ(primitive.material, 0);
  ASSERT_TRUE(primitive.attributes.count("POSITION"));
  ASSERT_TRUE(primitive.attributes.count("NORMAL"));
  ASSERT_TRUE(primitive.attributes.count("TEXCOORD_0"));

  const auto& positions = model.accessors.at(primitive.attributes.at("POSITION"));
  EXPECT_EQ(positions.componentType, TINYGLTF_COMPONENT_TYPE_FLOAT);
  EXPECT_EQ(positions.type, TINYGLTF_TYPE_VEC3);
  EXPECT_EQ(positions.count, 3);
  EXPECT_EQ(positions.minValues, (std::vector<double>{-4.0, -1.0, 0.0}));
  EXPECT_EQ(positions.maxValues, (std::vector<double>{2.0, 5.0, 7.0}));
  EXPECT_FLOAT_EQ(buffer_value<float>(model, positions, 0), 1.0F);
  EXPECT_FLOAT_EQ(buffer_value<float>(model, positions, 4), 5.0F);

  const auto& normals = model.accessors.at(primitive.attributes.at("NORMAL"));
  EXPECT_EQ(normals.count, 3);
  EXPECT_FLOAT_EQ(buffer_value<float>(model, normals, 8), 1.0F);

  const auto& uvs = model.accessors.at(primitive.attributes.at("TEXCOORD_0"));
  EXPECT_EQ(uvs.componentType, TINYGLTF_COMPONENT_TYPE_FLOAT);
  EXPECT_EQ(uvs.type, TINYGLTF_TYPE_VEC2);
  EXPECT_EQ(uvs.count, 3);
  EXPECT_FLOAT_EQ(buffer_value<float>(model, uvs, 2), 1.0F);
  // glTF's V runs down from the image's top-left corner, SketchUp's up (#954).
  EXPECT_FLOAT_EQ(buffer_value<float>(model, uvs, 1), 1.0F);
  EXPECT_FLOAT_EQ(buffer_value<float>(model, uvs, 5), 0.0F);

  const auto& indices = model.accessors.at(static_cast<std::size_t>(primitive.indices));
  EXPECT_EQ(indices.componentType, TINYGLTF_COMPONENT_TYPE_UNSIGNED_INT);
  EXPECT_EQ(indices.type, TINYGLTF_TYPE_SCALAR);
  EXPECT_EQ(indices.count, 3);
  EXPECT_EQ(buffer_value<std::uint32_t>(model, indices, 2), 2U);

  ASSERT_EQ(model.materials.size(), 1);
  const auto& pbr = model.materials[0].pbrMetallicRoughness;
  const auto srgb_to_linear = [](double c) {
    return c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4);
  };
  ASSERT_EQ(pbr.baseColorFactor.size(), 4U);
  EXPECT_NEAR(pbr.baseColorFactor[0], srgb_to_linear(0.25), 1e-12);
  EXPECT_NEAR(pbr.baseColorFactor[1], srgb_to_linear(0.5), 1e-12);
  EXPECT_NEAR(pbr.baseColorFactor[2], srgb_to_linear(0.75), 1e-12);
  EXPECT_DOUBLE_EQ(pbr.baseColorFactor[3], 1.0);
  EXPECT_DOUBLE_EQ(pbr.metallicFactor, 0.1);
  EXPECT_DOUBLE_EQ(pbr.roughnessFactor, 0.9);
  EXPECT_EQ(model.materials[0].alphaMode, "OPAQUE");
  EXPECT_TRUE(model.materials[0].doubleSided);
}

TEST(Glb, DeclaresBlendAlphaModeForTranslucentMaterials) {
  Scene scene;
  scene.gltf_materials.push_back({"Glass", "", {{0.16, 0.27, 0.39, 0.5}, 0.0, 0.8}, false});
  scene.glb_primitives.push_back({
      {0.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 0.0F, 1.0F, 0.0F},
      {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
      {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
      {0, 1, 2},
      0,
      "triangle",
  });

  const auto model = load_glb(to_glb(scene));
  ASSERT_EQ(model.materials.size(), 1);
  EXPECT_EQ(model.materials[0].alphaMode, "BLEND");
}

TEST(Glb, DeclaresMaskAlphaModeForTexturedOpaqueMaterials) {
  // glTF's default alphaMode is OPAQUE, which tells a conformant renderer
  // to ignore a texture's own alpha channel entirely. A textured material
  // whose baseColorFactor alpha is 1.0 (SketchUp Warehouse foliage/fence/
  // signage cutouts commonly look like this) needs MASK declared instead,
  // or the image's transparent regions render as a solid rectangle.
  Scene scene;
  GltfMaterial material{"Leaf", "", {{0.2, 0.5, 0.1, 1.0}, 0.0, 0.8}, false};
  material.pbr_metallic_roughness.base_color_texture = std::size_t{0};
  scene.gltf_materials.push_back(material);
  scene.textures.push_back(
      {ByteBuffer{0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a}, "image/png", "leaf.png"});
  scene.glb_primitives.push_back({
      {0.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 0.0F, 1.0F, 0.0F},
      {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
      {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
      {0, 1, 2},
      0,
      "triangle",
  });

  const auto model = load_glb(to_glb(scene));
  ASSERT_EQ(model.materials.size(), 1);
  EXPECT_EQ(model.materials[0].alphaMode, "MASK");
}

TEST(Glb, SerializesAnEmptyScene) {
  const auto model = load_glb(to_glb({}));
  ASSERT_EQ(model.scenes.size(), 1);
  EXPECT_TRUE(model.scenes[0].nodes.empty());
  EXPECT_TRUE(model.meshes.empty());
  EXPECT_TRUE(model.buffers.empty());
}

TEST(Glb, RejectsMalformedGeometry) {
  auto scene = triangle_scene();
  scene.glb_primitives[0].positions.pop_back();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].normals.pop_back();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].uvs.pop_back();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].indices.pop_back();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].indices[2] = 3;
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].material_index = 1;
  EXPECT_THROW(to_glb(scene), std::invalid_argument);
}

TEST(Glb, RejectsNonFiniteAndInvalidPbrValues) {
  auto scene = triangle_scene();
  scene.glb_primitives[0].positions[0] = std::numeric_limits<float>::infinity();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].normals[0] = std::numeric_limits<float>::quiet_NaN();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.glb_primitives[0].uvs[0] = std::numeric_limits<float>::quiet_NaN();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.gltf_materials[0].pbr_metallic_roughness.base_color_factor[0] = -0.1;
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.gltf_materials[0].pbr_metallic_roughness.metallic_factor = 1.1;
  EXPECT_THROW(to_glb(scene), std::invalid_argument);

  scene = triangle_scene();
  scene.gltf_materials[0].pbr_metallic_roughness.roughness_factor =
      std::numeric_limits<double>::quiet_NaN();
  EXPECT_THROW(to_glb(scene), std::invalid_argument);
}

TEST(Glb, ExportsRealFixtureByteForByte) {
  const auto scene = SkpFile::open(test::fixture("SU_File.skp")).build_scene();
  const auto expected = to_glb(scene);
  const auto output = std::filesystem::temp_directory_path() / "openskp-cpp-export-test.bin";
  export_glb(scene, output);

  std::ifstream stream(output, std::ios::binary | std::ios::ate);
  ASSERT_TRUE(stream);
  const auto size = stream.tellg();
  ByteBuffer actual(static_cast<std::size_t>(size));
  stream.seekg(0);
  stream.read(reinterpret_cast<char*>(actual.data()), size);
  stream.close();
  ASSERT_TRUE(stream);
  EXPECT_EQ(actual, expected);
  const auto model = load_glb(actual);
  EXPECT_EQ(model.meshes[0].primitives.size(), scene.glb_primitives.size());
  std::filesystem::remove(output);
}

TEST(Glb, ReportsFileFailuresWithoutCreatingDirectories) {
  const auto output =
      std::filesystem::temp_directory_path() / "openskp-missing-parent" / "asset.any-extension";
  EXPECT_THROW(export_glb(triangle_scene(), output), std::runtime_error);
  EXPECT_FALSE(std::filesystem::exists(output.parent_path()));
}

TEST(Glb, ConvertsSrgbBaseColorFactorToLinearInBakedAndInstancedExports) {
  const auto srgb_to_linear = [](double c) {
    return c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4);
  };

  std::vector<GltfMaterial> mats{
      {"LayerRed", "", {{1.0, 84.0 / 255.0, 84.0 / 255.0, 1.0}, 0.0, 0.8}, false},
      {"White", "", {{1.0, 1.0, 1.0, 1.0}, 0.0, 0.8}, false},
      {"Black", "", {{0.0, 0.0, 0.0, 1.0}, 0.0, 0.8}, false},
      {"MidGrey", "", {{188.0 / 255.0, 188.0 / 255.0, 188.0 / 255.0, 1.0}, 0.0, 0.8}, false},
      {"DarkToe", "", {{10.0 / 255.0, 10.0 / 255.0, 10.0 / 255.0, 128.0 / 255.0}, 0.0, 0.8}, false},
  };

  Scene baked;
  baked.gltf_materials = mats;
  for (std::size_t i = 0; i < mats.size(); ++i) {
    baked.glb_primitives.push_back({
        {0.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 0.0F, 1.0F, 0.0F},
        {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
        {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
        {0, 1, 2},
        i,
        "tri_" + std::to_string(i),
    });
  }

  InstancedScene instanced;
  instanced.gltf_materials = mats;
  InstancedMeshResource res;
  res.id = "res_0";
  res.definition_name = "Def";
  for (std::size_t i = 0; i < mats.size(); ++i) {
    res.primitives.push_back({
        {0.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 0.0F, 1.0F, 0.0F},
        {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
        {0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F},
        {0, 1, 2},
        i,
        false,
    });
  }
  instanced.mesh_resources.push_back(std::move(res));
  instanced.scene_hierarchy.name = "ROOT";
  instanced.scene_hierarchy.mesh_resource_id = "res_0";

  for (const auto& bytes : {to_glb(baked), to_instanced_glb(instanced)}) {
    const auto model = load_glb(bytes);
    ASSERT_EQ(model.materials.size(), 5U);

    const auto& red = model.materials[0].pbrMetallicRoughness.baseColorFactor;
    EXPECT_DOUBLE_EQ(red[0], 1.0);
    EXPECT_NEAR(red[1], 0.0887, 1e-4);
    EXPECT_NEAR(red[2], 0.0887, 1e-4);
    EXPECT_DOUBLE_EQ(red[3], 1.0);

    const auto& white = model.materials[1].pbrMetallicRoughness.baseColorFactor;
    EXPECT_EQ(white, (std::vector<double>{1.0, 1.0, 1.0, 1.0}));

    const auto& black = model.materials[2].pbrMetallicRoughness.baseColorFactor;
    EXPECT_EQ(black, (std::vector<double>{0.0, 0.0, 0.0, 1.0}));

    const auto& mid = model.materials[3].pbrMetallicRoughness.baseColorFactor;
    EXPECT_NEAR(mid[0], 0.503, 1e-3);
    EXPECT_NEAR(mid[0], srgb_to_linear(188.0 / 255.0), 1e-12);

    const auto& toe = model.materials[4].pbrMetallicRoughness.baseColorFactor;
    EXPECT_NEAR(toe[0], (10.0 / 255.0) / 12.92, 1e-12);
    EXPECT_NEAR(toe[3], 128.0 / 255.0, 1e-12);
  }

  // Scene gltf_materials remain sRGB.
  EXPECT_DOUBLE_EQ(baked.gltf_materials[0].pbr_metallic_roughness.base_color_factor[1],
                   84.0 / 255.0);
  EXPECT_DOUBLE_EQ(baked.gltf_materials[3].pbr_metallic_roughness.base_color_factor[0],
                   188.0 / 255.0);

  // Plain textured materials with embedded images write [1, 1, 1, alpha] while
  // keeping scene.gltf_materials untouched (#657).
  const auto capilla_skp = SkpFile::open(test::fixture("capilla_quiroz_v17.skp"));
  const auto capilla_baked = capilla_skp.build_scene();
  const auto capilla_inst = capilla_skp.build_instanced_scene();
  tinygltf::TinyGLTF loader;
  loader.SetImageLoader([](tinygltf::Image*, const int, std::string*, std::string*, int, int,
                           const unsigned char*, int, void*) { return true; },
                        nullptr);
  for (const auto& tex_bytes : {to_glb(capilla_baked, GlbOptions{true}),
                                to_instanced_glb(capilla_inst, InstancedGlbOptions{true})}) {
    tinygltf::Model tex_model;
    std::string err;
    std::string warn;
    ASSERT_TRUE(
        loader.LoadBinaryFromMemory(&tex_model, &err, &warn, tex_bytes.data(), tex_bytes.size()));
    std::size_t tex_count = 0;
    std::size_t half_alpha_count = 0;
    for (const auto& gm : tex_model.materials) {
      if (gm.pbrMetallicRoughness.baseColorTexture.index >= 0) {
        ++tex_count;
        EXPECT_DOUBLE_EQ(gm.pbrMetallicRoughness.baseColorFactor[0], 1.0);
        EXPECT_DOUBLE_EQ(gm.pbrMetallicRoughness.baseColorFactor[1], 1.0);
        EXPECT_DOUBLE_EQ(gm.pbrMetallicRoughness.baseColorFactor[2], 1.0);
        if (gm.pbrMetallicRoughness.baseColorFactor[3] < 1.0) {
          EXPECT_NEAR(gm.pbrMetallicRoughness.baseColorFactor[3], 0.5, 1e-2);
          ++half_alpha_count;
        }
      }
    }
    EXPECT_EQ(tex_count, 4U);
    EXPECT_EQ(half_alpha_count, 2U);
  }
  // Scene gltf_materials still carries the image average colours.
  bool saw_spanish_tile_avg = false;
  for (const auto& sm : capilla_baked.gltf_materials) {
    if (sm.pbr_metallic_roughness.base_color_texture.has_value() &&
        sm.pbr_metallic_roughness.base_color_factor[0] < 0.6 &&
        sm.pbr_metallic_roughness.base_color_factor[2] < 0.2) {
      saw_spanish_tile_avg = true;
    }
  }
  EXPECT_TRUE(saw_spanish_tile_avg);

  // End-to-end model -> scene -> GLB on a real .skp containing one plain and one
  // colorized material sharing the same RGB (200, 80, 60) and PNG image (#657).
  const auto both_skp = SkpFile::open(test::fixture("colorized_and_plain_texture.skp"));
  const auto both_baked = both_skp.build_scene();
  const auto both_inst = both_skp.build_instanced_scene();
  ASSERT_EQ(both_baked.textures.size(), 2U);
  ASSERT_EQ(both_inst.textures.size(), 2U);
  EXPECT_NE(both_baked.textures[0].data, both_baked.textures[1].data);
  for (const auto* mats_ptr : {&both_baked.gltf_materials, &both_inst.gltf_materials}) {
    ASSERT_EQ(mats_ptr->size(), 2U);
    std::set<std::string> seen_names;
    std::set<std::size_t> seen_tex;
    for (const auto& gm : *mats_ptr) {
      EXPECT_FALSE(gm.colorized);
      EXPECT_EQ(gm.colorize_type, 0);
      EXPECT_DOUBLE_EQ(gm.pbr_metallic_roughness.base_color_factor[0], 200.0 / 255.0);
      EXPECT_DOUBLE_EQ(gm.pbr_metallic_roughness.base_color_factor[1], 80.0 / 255.0);
      EXPECT_DOUBLE_EQ(gm.pbr_metallic_roughness.base_color_factor[2], 60.0 / 255.0);
      EXPECT_DOUBLE_EQ(gm.pbr_metallic_roughness.base_color_factor[3], 1.0);
      ASSERT_TRUE(gm.pbr_metallic_roughness.base_color_texture.has_value());
      seen_names.insert(gm.name);
      seen_tex.insert(*gm.pbr_metallic_roughness.base_color_texture);
    }
    EXPECT_EQ(seen_names, (std::set<std::string>{"PlainTile", "TintedTile"}));
    EXPECT_EQ(seen_tex, (std::set<std::size_t>{0U, 1U}));
  }

  for (const auto& with_tex_bytes : {to_glb(both_baked, GlbOptions{true}),
                                     to_instanced_glb(both_inst, InstancedGlbOptions{true})}) {
    tinygltf::Model m;
    std::string err;
    std::string warn;
    ASSERT_TRUE(
        loader.LoadBinaryFromMemory(&m, &err, &warn, with_tex_bytes.data(), with_tex_bytes.size()));
    ASSERT_EQ(m.materials.size(), 2U);
    ASSERT_EQ(m.images.size(), 2U);
    ASSERT_EQ(m.textures.size(), 2U);
    std::size_t saw_plain = 0;
    std::size_t saw_col = 0;
    int plain_tex = -1;
    int col_tex = -1;
    for (const auto& gm : m.materials) {
      EXPECT_GE(gm.pbrMetallicRoughness.baseColorTexture.index, 0);
      EXPECT_LT(gm.pbrMetallicRoughness.baseColorTexture.index, 2);
      EXPECT_EQ(gm.pbrMetallicRoughness.baseColorFactor, (std::vector<double>{1.0, 1.0, 1.0, 1.0}));
      EXPECT_FALSE(gm.extras.IsObject() && gm.extras.Has("sketchup"));
      if (gm.name == "TintedTile") {
        col_tex = gm.pbrMetallicRoughness.baseColorTexture.index;
        ++saw_col;
      } else if (gm.name == "PlainTile") {
        plain_tex = gm.pbrMetallicRoughness.baseColorTexture.index;
        ++saw_plain;
      }
    }
    EXPECT_EQ(saw_plain, 1U);
    EXPECT_EQ(saw_col, 1U);
    EXPECT_NE(plain_tex, col_tex);
  }

  for (const auto& no_tex_bytes : {to_glb(both_baked, GlbOptions{false}),
                                   to_instanced_glb(both_inst, InstancedGlbOptions{false})}) {
    const auto m = load_glb(no_tex_bytes);
    ASSERT_EQ(m.materials.size(), 2U);
    EXPECT_TRUE(m.textures.empty());
    for (const auto& gm : m.materials) {
      EXPECT_EQ(gm.pbrMetallicRoughness.baseColorTexture.index, -1);
      EXPECT_NEAR(gm.pbrMetallicRoughness.baseColorFactor[0], srgb_to_linear(200.0 / 255.0), 1e-12);
      EXPECT_NEAR(gm.pbrMetallicRoughness.baseColorFactor[1], srgb_to_linear(80.0 / 255.0), 1e-12);
      EXPECT_NEAR(gm.pbrMetallicRoughness.baseColorFactor[2], srgb_to_linear(60.0 / 255.0), 1e-12);
      EXPECT_DOUBLE_EQ(gm.pbrMetallicRoughness.baseColorFactor[3], 1.0);
    }
  }
}

TEST(Glb, PreservesMaterialNamesAndSeparatesSameColorMaterials) {
  const ByteBuffer png1x1{
      0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44,
      0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90,
      0x77, 0x53, 0xde, 0x00, 0x00, 0x00, 0x0f, 0x49, 0x44, 0x41, 0x54, 0x78, 0x01, 0x01, 0x04,
      0x00, 0xfb, 0xff, 0x00, 0xdc, 0x28, 0x1e, 0x03, 0x06, 0x01, 0x23, 0xe0, 0x4f, 0x0f, 0xcc,
      0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
  };

  const auto dir = std::filesystem::temp_directory_path() / "openskp-cpp-285-mat-names";
  std::filesystem::create_directories(dir);
  const auto png_path = dir / "brick.png";
  {
    std::ofstream out(png_path, std::ios::binary);
    ASSERT_TRUE(out);
    out.write(reinterpret_cast<const char*>(png1x1.data()),
              static_cast<std::streamsize>(png1x1.size()));
  }

  auto b = create();
  const int coral_a = b->add_material("Coral A", Color3{200, 80, 60});
  const int coral_b = b->add_material("Coral B", Color3{200, 80, 60});
  const int brick_tex = b->add_texture_material("Brick Tex", png_path);

  FaceOptions fa;
  fa.material = coral_a;
  FaceOptions fb;
  fb.material = coral_b;
  FaceOptions ft;
  ft.material = brick_tex;
  b->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, fa);
  b->add_face({{15, 0, 0}, {25, 0, 0}, {25, 10, 0}, {15, 10, 0}}, fb);
  b->add_face({{30, 0, 0}, {40, 0, 0}, {40, 10, 0}, {30, 10, 0}}, ft);
  b->add_face({{45, 0, 0}, {55, 0, 0}, {55, 10, 0}, {45, 10, 0}});

  const auto skp_bytes = b->to_bytes();
  const auto baked = build_scene(skp_bytes);
  const auto instanced = build_instanced_scene(skp_bytes);

  for (const auto* mats : {&baked.gltf_materials, &instanced.gltf_materials}) {
    ASSERT_EQ(mats->size(), 5u);
    std::vector<std::string> named;
    std::size_t unnamed_count = 0;
    for (const auto& m : *mats) {
      if (m.name.empty()) {
        ++unnamed_count;
      } else {
        named.push_back(m.name);
        if (m.name == "Coral A" || m.name == "Coral B") {
          EXPECT_EQ(m.pbr_metallic_roughness.base_color_factor,
                    (std::array<double, 4>{200.0 / 255.0, 80.0 / 255.0, 60.0 / 255.0, 1.0}));
        } else if (m.name == "Brick Tex") {
          EXPECT_EQ(m.pbr_metallic_roughness.base_color_texture, std::optional<std::size_t>(0));
        }
      }
    }
    std::sort(named.begin(), named.end());
    EXPECT_EQ(named, (std::vector<std::string>{"Brick Tex", "Coral A", "Coral B"}));
    EXPECT_EQ(unnamed_count, 2u);
  }

  tinygltf::TinyGLTF loader;
  loader.SetImageLoader([](tinygltf::Image*, const int, std::string*, std::string*, int, int,
                           const unsigned char*, int, void*) { return true; },
                        nullptr);

  for (bool embed_tex : {false, true}) {
    for (const auto& glb_bytes : {to_glb(baked, GlbOptions{embed_tex}),
                                  to_instanced_glb(instanced, InstancedGlbOptions{embed_tex})}) {
      ASSERT_GE(glb_bytes.size(), 20u);
      std::uint32_t json_len = 0;
      std::memcpy(&json_len, glb_bytes.data() + 12, sizeof(json_len));
      ASSERT_LE(20u + json_len, glb_bytes.size());
      const std::string json_chunk(reinterpret_cast<const char*>(glb_bytes.data() + 20), json_len);
      EXPECT_EQ(json_chunk.find("\"name\":\"\""), std::string::npos);

      tinygltf::Model gltf;
      std::string err;
      std::string warn;
      ASSERT_TRUE(
          loader.LoadBinaryFromMemory(&gltf, &err, &warn, glb_bytes.data(), glb_bytes.size()))
          << err << warn;
      ASSERT_EQ(gltf.materials.size(), 5u);
      std::vector<std::string> named;
      std::size_t unnamed_count = 0;
      for (const auto& m : gltf.materials) {
        if (m.name.empty()) {
          ++unnamed_count;
        } else {
          named.push_back(m.name);
          if (m.name == "Brick Tex") {
            if (embed_tex) {
              EXPECT_EQ(m.pbrMetallicRoughness.baseColorTexture.index, 0);
            } else {
              EXPECT_EQ(m.pbrMetallicRoughness.baseColorTexture.index, -1);
            }
          }
        }
      }
      std::sort(named.begin(), named.end());
      EXPECT_EQ(named, (std::vector<std::string>{"Brick Tex", "Coral A", "Coral B"}));
      EXPECT_EQ(unnamed_count, 2u);
    }
  }

  std::filesystem::remove_all(dir);
}

}  // namespace
}  // namespace openskp
