#include <algorithm>
#include <array>
#include <filesystem>
#include <fstream>
#include <gtest/gtest.h>
#include <iterator>
#include <optional>
#include <string>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

// Written and read back with SketchUp 2026's own library, which reports exactly these values.
ShadowInfo beijing() {
  ShadowInfo s;
  s.display_shadows = true;
  s.display_north = true;
  s.display_on_all_faces = false;
  s.display_on_ground_plane = false;
  s.edges_cast_shadows = true;
  s.use_sun_for_all_shading = true;
  s.daylight_savings = true;
  s.light = 61;
  s.dark = 23;
  s.latitude = 39.9289;
  s.longitude = 116.3883;
  s.tz_offset = 8.0;
  s.north_angle = 30.0;
  s.shadow_time = 1794134999u;
  s.city = "\xE5\x8C\x97\xE4\xBA\xAC";     // Beijing
  s.country = "\xE4\xB8\xAD\xE5\x9B\xBD";  // China
  return s;
}

ShadowInfo sydney() {
  ShadowInfo s;
  s.display_shadows = true;
  s.display_on_all_faces = true;
  s.display_on_ground_plane = false;
  s.use_sun_for_all_shading = true;
  s.light = 12;
  s.dark = 34;
  s.latitude = -33.8688;
  s.longitude = 151.2093;
  s.tz_offset = 10.0;
  s.north_angle = 200.0;
  s.shadow_time = 1797843600u;
  s.city = "Sydney";
  s.country = "Australia";
  return s;
}

void expect_same(const std::optional<ShadowInfo>& got, const ShadowInfo& want) {
  ASSERT_TRUE(got);
  EXPECT_EQ(got->display_shadows, want.display_shadows);
  EXPECT_EQ(got->city, want.city);
  EXPECT_EQ(got->shadow_time, want.shadow_time);
  EXPECT_EQ(got->north_angle, want.north_angle);
  EXPECT_TRUE(*got == want);
}

TEST(ShadowInfo, ReadsModelAndScenesSavedBySketchUp) {
  for (const char* name : {"sdk_shadow_info_v6.skp", "sdk_shadow_info_2017.skp",
                           "sdk_shadow_info_2020.skp", "sdk_shadow_info_2021.skp"}) {
    SCOPED_TRACE(name);
    const auto model = SkpFile::open(test::fixture(name)).parse();
    expect_same(model.shadow_info, beijing());
    if (std::string(name) == "sdk_shadow_info_v6.skp") continue;  // its scene records aren't read
    ASSERT_EQ(model.pages.size(), 2u);
    expect_same(model.pages[0].shadow_info, sydney());
    EXPECT_FALSE(model.pages[1].shadow_info);
  }
}

// Values that make no sense drop the scene's shadows, not the scenes.
TEST(ShadowInfo, KeepsAScenesOtherDataWhenItsShadowsAreInvalid) {
  std::ifstream in(test::fixture("sdk_shadow_info_2017.skp"), std::ios::binary);
  ByteBuffer bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
  const std::array<std::uint8_t, 8> brightness{12, 0, 0, 0, 34, 0, 0, 0};  // the scene's
  const auto at = std::search(bytes.begin(), bytes.end(), brightness.begin(), brightness.end());
  ASSERT_NE(at, bytes.end());
  *at = 200;
  const auto model = parse_skp(bytes);
  expect_same(model.shadow_info, beijing());
  ASSERT_EQ(model.pages.size(), 2u);
  EXPECT_EQ(model.pages[0].name, "One");
  EXPECT_FALSE(model.pages[0].shadow_info);
}

TEST(ShadowInfo, ReadsFilesSavedByTheApplication) {
  const auto model = SkpFile::open(test::fixture("capilla_quiroz_v17.skp")).parse();
  ASSERT_TRUE(model.shadow_info);
  EXPECT_TRUE(model.shadow_info->display_shadows);
  EXPECT_EQ(model.shadow_info->city, "Barcelona");
  EXPECT_EQ(model.shadow_info->shadow_time, 1472998359u);
  EXPECT_DOUBLE_EQ(model.shadow_info->latitude, 41.383);
}

ByteBuffer write(const std::optional<ShadowInfo>& document,
                 const std::optional<ShadowInfo>& scene) {
  auto builder = create();
  DocumentOptions options;
  options.shadow_info = document;
  options.style_items[7011] = 1;  // the byte after next to "Display shadows"
  builder->set_document_options(options);
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}});
  SceneOptions with, without;
  with.shadow_info = scene;
  builder->add_scene("With", with);
  builder->add_scene("Without", without);
  return builder->to_bytes();
}

TEST(ShadowInfo, WritesModelAndScenes) {
  const auto model = parse_skp(write(beijing(), sydney()));
  expect_same(model.shadow_info, beijing());
  EXPECT_TRUE(model.color_by_tag);
  ASSERT_EQ(model.pages.size(), 2u);
  expect_same(model.pages[0].shadow_info, sydney());
  expect_same(model.pages[1].shadow_info, beijing());
}

TEST(ShadowInfo, UnsetKeepsTheBlankDocument) {
  const auto model = parse_skp(write(std::nullopt, std::nullopt));
  ASSERT_TRUE(model.shadow_info);
  EXPECT_FALSE(model.shadow_info->display_shadows);
  EXPECT_EQ(model.shadow_info->city, "");
  EXPECT_EQ(model.shadow_info->north_angle, 0.0);
}

TEST(ShadowInfo, RefusesValuesOutOfRange) {
  auto builder = create();
  DocumentOptions options;
  options.shadow_info = beijing();
  options.shadow_info->latitude = 91;
  EXPECT_THROW(builder->set_document_options(options), SkpWriteError);
  options.shadow_info = beijing();
  options.shadow_info->light = 101;
  EXPECT_THROW(builder->set_document_options(options), SkpWriteError);
  options.shadow_info = beijing();
  options.shadow_info->city = "\xE5\x8C";  // cut short
  EXPECT_THROW(builder->set_document_options(options), SkpWriteError);
}

// The stored north is one vector; read as an angle and a vector, any other north lost the lot.
TEST(ShadowInfo, EditingKeepsATurnedNorth) {
  const auto path = std::filesystem::temp_directory_path() / "openskp_shadow_north.skp";
  const auto bytes = write(beijing(), std::nullopt);
  std::ofstream(path, std::ios::binary)
      .write(reinterpret_cast<const char*>(bytes.data()),
             static_cast<std::streamsize>(bytes.size()));
  auto opened = open_existing(path);
  std::filesystem::remove(path);
  opened.builder->add_face({{20, 0, 0}, {30, 0, 0}, {30, 10, 0}});
  expect_same(parse_skp(opened.builder->to_bytes()).shadow_info, beijing());
}

}  // namespace
}  // namespace openskp
