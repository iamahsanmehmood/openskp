#include <filesystem>
#include <gtest/gtest.h>
#include <map>
#include <string>

#include <openskp/openskp.hpp>
#if OPENSKP_ENABLE_GLTF
#define TINYGLTF_NO_STB_IMAGE
#define TINYGLTF_NO_STB_IMAGE_WRITE
#include <tiny_gltf.h>
#endif

namespace openskp {
namespace {

std::filesystem::path python_fixture(const char* name) {
  return std::filesystem::path(OPENSKP_FIXTURES) / "../../../python/tests/fixtures" / name;
}

#if OPENSKP_ENABLE_GLTF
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
#endif

TEST(MaterialColorAlpha, ParseIgnoresClassicColorAlphaByte) {
  const auto skp = SkpFile::open(python_fixture("material_color_alpha_without_opacity_flag.skp"));
  const auto model = skp.parse();

  std::map<std::string, const Material*> by_name;
  for (const auto& mat : model.materials) {
    by_name[mat.name] = &mat;
  }

  ASSERT_TRUE(by_name.count("AlphaNoFlag"));
  EXPECT_EQ(by_name["AlphaNoFlag"]->color, (Color4{170, 205, 225, 255}));
  EXPECT_NEAR(by_name["AlphaNoFlag"]->transparency, 1.0, 1e-9);

  ASSERT_TRUE(by_name.count("AlphaFlagOffWithTrans"));
  EXPECT_EQ(by_name["AlphaFlagOffWithTrans"]->color, (Color4{220, 140, 80, 255}));
  EXPECT_NEAR(by_name["AlphaFlagOffWithTrans"]->transparency, 1.0, 1e-9);

  ASSERT_TRUE(by_name.count("AlphaWithFlag"));
  EXPECT_EQ(by_name["AlphaWithFlag"]->color, (Color4{60, 160, 120, 255}));
  EXPECT_NEAR(by_name["AlphaWithFlag"]->transparency, 0.5, 1e-9);

  ASSERT_TRUE(by_name.count("NormalTranslucent"));
  EXPECT_EQ(by_name["NormalTranslucent"]->color, (Color4{40, 80, 200, 255}));
  EXPECT_NEAR(by_name["NormalTranslucent"]->transparency, 0.4, 1e-9);
}

TEST(MaterialColorAlpha, ScenesAndGlbMatchSketchUpOpacityAndAlphaMode) {
  const auto skp = SkpFile::open(python_fixture("material_color_alpha_without_opacity_flag.skp"));
  const auto baked = skp.build_scene();
  const auto instanced = skp.build_instanced_scene();

  for (const auto* mats : {&baked.gltf_materials, &instanced.gltf_materials}) {
    std::map<std::string, const GltfMaterial*> by_name;
    for (const auto& m : *mats) {
      if (!m.name.empty()) by_name[m.name] = &m;
    }

    ASSERT_TRUE(by_name.count("AlphaNoFlag"));
    EXPECT_NEAR(by_name["AlphaNoFlag"]->pbr_metallic_roughness.base_color_factor[3], 1.0, 1e-9);
    ASSERT_TRUE(by_name.count("AlphaFlagOffWithTrans"));
    EXPECT_NEAR(by_name["AlphaFlagOffWithTrans"]->pbr_metallic_roughness.base_color_factor[3], 1.0,
                1e-9);
    ASSERT_TRUE(by_name.count("AlphaWithFlag"));
    EXPECT_NEAR(by_name["AlphaWithFlag"]->pbr_metallic_roughness.base_color_factor[3], 0.5, 1e-9);
    ASSERT_TRUE(by_name.count("NormalTranslucent"));
    EXPECT_NEAR(by_name["NormalTranslucent"]->pbr_metallic_roughness.base_color_factor[3], 0.4,
                1e-9);
  }

#if OPENSKP_ENABLE_GLTF
  const auto glb_model = load_glb(to_glb(baked));
  std::map<std::string, const tinygltf::Material*> glb_by_name;
  for (const auto& m : glb_model.materials) {
    if (!m.name.empty()) glb_by_name[m.name] = &m;
  }

  EXPECT_EQ(glb_by_name["AlphaNoFlag"]->alphaMode, "OPAQUE");
  EXPECT_NEAR(glb_by_name["AlphaNoFlag"]->pbrMetallicRoughness.baseColorFactor[3], 1.0, 1e-9);
  EXPECT_EQ(glb_by_name["AlphaFlagOffWithTrans"]->alphaMode, "OPAQUE");
  EXPECT_NEAR(glb_by_name["AlphaFlagOffWithTrans"]->pbrMetallicRoughness.baseColorFactor[3], 1.0,
              1e-9);
  EXPECT_EQ(glb_by_name["AlphaWithFlag"]->alphaMode, "BLEND");
  EXPECT_NEAR(glb_by_name["AlphaWithFlag"]->pbrMetallicRoughness.baseColorFactor[3], 0.5, 1e-9);
  EXPECT_EQ(glb_by_name["NormalTranslucent"]->alphaMode, "BLEND");
  EXPECT_NEAR(glb_by_name["NormalTranslucent"]->pbrMetallicRoughness.baseColorFactor[3], 0.4, 1e-9);
#endif
}

}  // namespace
}  // namespace openskp
