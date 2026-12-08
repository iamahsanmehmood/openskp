#include <algorithm>
#include <gtest/gtest.h>
#include <map>
#include <miniz.h>
#include <stdexcept>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

ByteBuffer synthetic_skp(const std::map<std::string, ByteBuffer>& entries) {
  mz_zip_archive zip{};
  if (!mz_zip_writer_init_heap(&zip, 0, 0)) throw std::runtime_error("cannot create test ZIP");

  const auto add = [&](const std::string& name, const ByteBuffer& data) {
    const void* bytes = data.empty() ? nullptr : data.data();
    if (!mz_zip_writer_add_mem(&zip, name.c_str(), bytes, data.size(), MZ_NO_COMPRESSION)) {
      throw std::runtime_error("cannot add test ZIP entry");
    }
  };

  add("model.dat", {});
  for (const auto& [name, data] : entries) add(name, data);

  void* archive = nullptr;
  std::size_t archive_size = 0;
  if (!mz_zip_writer_finalize_heap_archive(&zip, &archive, &archive_size)) {
    mz_zip_writer_end(&zip);
    throw std::runtime_error("cannot finalize test ZIP");
  }
  mz_zip_writer_end(&zip);

  ByteBuffer result(32);
  result[0] = 0xff;
  result[1] = 0xfe;
  result[2] = 0xff;
  result[3] = 0x0e;
  const auto* begin = static_cast<const std::uint8_t*>(archive);
  result.insert(result.end(), begin, begin + archive_size);
  mz_free(archive);
  return result;
}

ByteBuffer textured_xml(const std::string& name, const std::string& filename) {
  return test::bytes(
      "<?xml version=\"1.0\"?><materialDocument "
      "xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"" +
      name +
      "\" type=\"1\" colorRed=\"10\" colorGreen=\"20\" "
      "colorBlue=\"30\" trans=\"1\" hasTexture=\"1\">"
      "<mat:texture textureFilename=\"" +
      filename +
      "\" xScale=\"24\" yScale=\"12\"/>"
      "</mat:material></materialDocument>");
}

const Material& material(const SkpModel& model, const std::string& name) {
  const auto found = std::find_if(model.materials.begin(), model.materials.end(),
                                  [&](const Material& value) { return value.name == name; });
  if (found == model.materials.end()) throw std::runtime_error("test material not found");
  return *found;
}

TEST(Texture, ExtractsImageFilenameAndTileSize) {
  const ByteBuffer jpeg{0xff, 0xd8, 's', 'y', 'n', 't', 'h', 'e', 't', 'i', 'c'};
  const auto plain = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"Plain\" type=\"0\" colorRed=\"1\" colorGreen=\"2\" "
      "colorBlue=\"3\"/></materialDocument>");
  auto model = parse_skp(synthetic_skp({
      {"materials/Wood/material.xml", textured_xml("Wood", "wood.jpg")},
      {"materials/Wood/wood.jpg", jpeg},
      {"materials/Plain/material.xml", plain},
  }));

  const auto& wood = material(model, "Wood");
  ASSERT_TRUE(wood.texture.has_value());
  EXPECT_EQ(wood.texture->filename, "wood.jpg");
  EXPECT_DOUBLE_EQ(wood.texture->width, 24);
  EXPECT_DOUBLE_EQ(wood.texture->height, 12);
  EXPECT_EQ(wood.texture->data, jpeg);
  EXPECT_FALSE(material(model, "Plain").texture.has_value());
}

TEST(Texture, FallsBackToFolderSiblingForMismatchedFilename) {
  const ByteBuffer jpeg{0xff, 0xd8, 's', 'i', 'b', 'l', 'i', 'n', 'g'};
  auto model = parse_skp(synthetic_skp({
      {"materials/Glass/material.xml", textured_xml("Glass", "glass_safety.jpg")},
      {"materials/Glass/glass_saftey.jpg", jpeg},
  }));

  const auto& glass = material(model, "Glass");
  ASSERT_TRUE(glass.texture.has_value());
  EXPECT_EQ(glass.texture->data, jpeg);
}

TEST(Texture, ResolvesColorizedCopySharingSourceImage) {
  const ByteBuffer png{0x89, 'P', 'N', 'G', 's', 'h', 'a', 'r', 'e', 'd'};
  const auto colorized = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"[Fence]1\" type=\"2\" colorRed=\"27\" colorGreen=\"135\" "
      "colorBlue=\"59\" colorizeType=\"0\">"
      "<mat:texture textureFilename=\"fence.png\" xScale=\"2.75\" yScale=\"2.75\">"
      "<mat:images><mat:image path=\"materials/Fence/fence.png\"/></mat:images>"
      "</mat:texture></mat:material></materialDocument>");
  auto model = parse_skp(synthetic_skp({
      {"materials/Fence/material.xml", textured_xml("Fence", "fence.png")},
      {"materials/Fence/fence.png", png},
      {"materials/[Fence]1/material.xml", colorized},
  }));

  const auto& copy = material(model, "[Fence]1");
  ASSERT_TRUE(copy.texture.has_value());
  EXPECT_EQ(copy.texture->data, png);
  EXPECT_TRUE(copy.colorized);
  EXPECT_EQ(copy.colorize_type, 0);
  EXPECT_EQ(copy.color, (Color4{27, 135, 59, 255}));
  EXPECT_FALSE(material(model, "Fence").colorized);
}

TEST(Material, AppliesTransparencyOnlyWhenEnabled) {
  const auto enabled = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"Enabled\" trans=\"0.27\" useTrans=\"1\"/></materialDocument>");
  const auto disabled = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"Disabled\" trans=\"0.27\" useTrans=\"0\"/></materialDocument>");
  auto model = parse_skp(synthetic_skp({
      {"materials/Enabled/material.xml", enabled},
      {"materials/Disabled/material.xml", disabled},
  }));

  EXPECT_NEAR(material(model, "Enabled").transparency, 0.73, 1e-9);
  EXPECT_DOUBLE_EQ(material(model, "Disabled").transparency, 1.0);
}

TEST(Texture, WriterPbrSharedImageFixtureResolvesColourTextureInsteadOfPbrMaps) {
  const ByteBuffer expected_albedo{
      137, 80, 78,  71,  13,  10,  26,  10,  0,   0,   0,   13,  73,  72,  68,  82,  0,
      0,   0,  4,   0,   0,   0,   2,   8,   6,   0,   0,   0,   127, 168, 125, 99,  0,
      0,   0,  43,  73,  68,  65,  84,  120, 156, 99,  188, 20,  239, 248, 255, 227, 183,
      223, 12, 31,  127, 254, 102, 208, 144, 22,  100, 96,  186, 251, 242, 51,  3,   23,
      59,  11, 131, 178, 24,  47,  195, 131, 151, 159, 24,  0,   29,  184, 14,  95,  70,
      184, 40, 1,   0,   0,   0,   0,   73,  69,  78,  68,  174, 66,  96,  130,
  };

  const auto skp = SkpFile::open(test::fixture("writer_pbr_shared_image_2025.skp"));
  const SkpModel model = skp.parse();
  ASSERT_TRUE(material(model, "StoneBase").texture.has_value());
  ASSERT_TRUE(material(model, "StonePolishedPbr").texture.has_value());
  EXPECT_EQ(material(model, "StoneBase").texture->data, expected_albedo);
  EXPECT_EQ(material(model, "StonePolishedPbr").texture->data, expected_albedo);

  const Scene scene = skp.build_scene();
  std::map<std::string, ByteBuffer> scene_tex;
  for (const auto& gmat : scene.gltf_materials) {
    if (gmat.pbr_metallic_roughness.base_color_texture.has_value()) {
      scene_tex[gmat.name] =
          scene.textures.at(*gmat.pbr_metallic_roughness.base_color_texture).data;
    }
  }
  EXPECT_EQ(scene_tex.at("StoneBase"), expected_albedo);
  EXPECT_EQ(scene_tex.at("StonePolishedPbr"), expected_albedo);
}

TEST(Texture, MatImagePathBeatsSiblingAndFallbackExcludesPbrMapsAndThumbnails) {
  const ByteBuffer same_color = test::bytes("same_folder_color");
  const ByteBuffer shared_color = test::bytes("other_folder_color");
  const ByteBuffer typo_color = test::bytes("typo_sibling_color");
  const ByteBuffer wrong_bytes = test::bytes("wrong_pbr_or_thumb");

  const auto same_xml = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"SameDotSlash\" type=\"1\" hasTexture=\"1\">"
      "<mat:texture textureFilename=\"orig.png\" xScale=\"10\" yScale=\"10\">"
      "<mat:images><mat:image id=\"1\" path=\"./actual.png\" "
      "file_name=\"actual.png\"/></mat:images>"
      "</mat:texture></mat:material></materialDocument>");
  const auto other_xml = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"OtherShared\" type=\"1\" hasTexture=\"1\">"
      "<mat:texture textureFilename=\"shared.png\" xScale=\"12\" yScale=\"12\">"
      "<mat:images><mat:image id=\"1\" path=\"materials/SourceMat/SourceMat.png\" "
      "file_name=\"SourceMat.png\"/></mat:images>"
      "</mat:texture></mat:material></materialDocument>");
  const auto fallback_xml = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"FallbackSkipsPbr\" type=\"1\" hasTexture=\"1\">"
      "<mat:texture textureFilename=\"brick_safety.jpg\" xScale=\"20\" yScale=\"10\"/>"
      "<mat:pbrMR xScale=\"20\" yScale=\"10\">"
      "<mat:metallic_texture id=\"2\" path=\"./01_metallic.png\" file_name=\"01_metallic.png\"/>"
      "<mat:roughness_texture id=\"3\" path=\"./02_roughness.png\" "
      "file_name=\"02_roughness.png\"/>"
      "<mat:normal_texture id=\"4\" path=\"./.png\" file_name=\".png\"/>"
      "<mat:occlusion_texture id=\"5\" path=\"./04_occlusion.png\" "
      "file_name=\"04_occlusion.png\"/>"
      "</mat:pbrMR></mat:material></materialDocument>");
  const auto only_pbr_xml = test::bytes(
      "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">"
      "<mat:material name=\"OnlyPbrAndThumb\" type=\"1\" hasTexture=\"1\">"
      "<mat:texture textureFilename=\"missing.png\" xScale=\"8\" yScale=\"8\"/>"
      "<mat:pbrMR xScale=\"8\" yScale=\"8\">"
      "<mat:normal_texture id=\"2\" path=\"./normal.png\" file_name=\"normal.png\"/>"
      "</mat:pbrMR></mat:material></materialDocument>");

  const SkpModel model = parse_skp(synthetic_skp({
      {"materials/SameDotSlash/00_wrong.png", wrong_bytes},
      {"materials/SameDotSlash/actual.png", same_color},
      {"materials/SameDotSlash/material.xml", same_xml},
      {"materials/SourceMat/SourceMat.png", shared_color},
      {"materials/OtherShared/00_wrong.png", wrong_bytes},
      {"materials/OtherShared/material.xml", other_xml},
      {"materials/FallbackSkipsPbr/Thumbnail.JPG", wrong_bytes},
      {"materials/FallbackSkipsPbr/01_metallic.png", wrong_bytes},
      {"materials/FallbackSkipsPbr/02_roughness.png", wrong_bytes},
      {"materials/FallbackSkipsPbr/.png", wrong_bytes},
      {"materials/FallbackSkipsPbr/04_occlusion.png", wrong_bytes},
      {"materials/FallbackSkipsPbr/zz_brick_saftey.jpg", typo_color},
      {"materials/FallbackSkipsPbr/material.xml", fallback_xml},
      {"materials/OnlyPbrAndThumb/thumbnail.png", wrong_bytes},
      {"materials/OnlyPbrAndThumb/normal.png", wrong_bytes},
      {"materials/OnlyPbrAndThumb/material.xml", only_pbr_xml},
  }));

  EXPECT_EQ(material(model, "SameDotSlash").texture->data, same_color);
  EXPECT_EQ(material(model, "OtherShared").texture->data, shared_color);
  EXPECT_EQ(material(model, "FallbackSkipsPbr").texture->data, typo_color);
  EXPECT_FALSE(material(model, "OnlyPbrAndThumb").texture->data.has_value());
}

}  // namespace
}  // namespace openskp
