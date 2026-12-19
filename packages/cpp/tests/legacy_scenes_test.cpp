#include <algorithm>
#include <cstdint>
#include <gtest/gtest.h>
#include <string>
#include <vector>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

// Scenes in a classic (pre-2021) file (openskp#445).
//
// gondola_v20.skp: SketchUp 2020's own save, one scene ("Cena1", capture flags 0x1FF) with a
// parallel-projection camera. sdk_saved_2019/2020.skp: built and saved through SketchUp's C API,
// which writes the scene class at a newer schema than the desktop application. Three scenes: "With
// camera" (eye 100, -200, 80 looking at 5, 5, 0), "No camera" (no saved camera, hides the layer
// "Furniture") and "Plain". SketchUp's own library reads the same scenes back.
// sdk_saved_sections_2019/2020.skp: the same model with two scenes, the first capturing everything
// a scene can (flags 0x1FF), so the second is only found if the first was read to its last byte.
// No private content.

TEST(LegacyScenes, GondolaReadsItsSceneWithTheCamera) {
  const auto model = SkpFile::open(test::fixture("gondola_v20.skp")).parse();
  ASSERT_EQ(model.pages.size(), 1u);
  const auto& p = model.pages[0];
  EXPECT_EQ(p.name, "Cena1");
  ASSERT_TRUE(p.eye.has_value());
  EXPECT_NEAR((*p.eye)[0], 2093.78994893, 1e-6);
  EXPECT_NEAR((*p.eye)[1], 412.425280402, 1e-6);
  EXPECT_NEAR((*p.eye)[2], 135.404197356, 1e-6);
  ASSERT_TRUE(p.target.has_value());
  EXPECT_NEAR((*p.target)[0], 1802.70152746, 1e-6);
  EXPECT_TRUE(p.parallel);
  EXPECT_NEAR(p.ortho_height, 180.650232984, 1e-6);
  EXPECT_TRUE(p.hidden_layers.empty());
}

TEST(LegacyScenes, SdkSavedScenesAreReadWithTheirCamerasAndHiddenLayers) {
  for (const char* name : {"sdk_saved_2019.skp", "sdk_saved_2020.skp"}) {
    SCOPED_TRACE(name);
    const auto model = SkpFile::open(test::fixture(name)).parse();
    ASSERT_EQ(model.pages.size(), 3u);
    EXPECT_EQ(model.pages[0].name, "With camera");
    EXPECT_EQ(model.pages[1].name, "No camera");
    EXPECT_EQ(model.pages[2].name, "Plain");
    ASSERT_TRUE(model.pages[0].eye.has_value());
    EXPECT_EQ(*model.pages[0].eye, (Vec3{100.0, -200.0, 80.0}));
    EXPECT_EQ(*model.pages[0].target, (Vec3{5.0, 5.0, 0.0}));
    EXPECT_EQ(model.pages[0].fov, 30.0);
    EXPECT_FALSE(model.pages[0].parallel);
    EXPECT_TRUE(model.pages[0].hidden_layers.empty());
    EXPECT_FALSE(model.pages[1].eye.has_value());
    EXPECT_FALSE(model.pages[1].target.has_value());
    ASSERT_EQ(model.pages[1].hidden_layers.size(), 1u);
    EXPECT_EQ(model.pages[1].hidden_layers[0], "Furniture");
    EXPECT_FALSE(model.pages[2].eye.has_value());
    EXPECT_TRUE(model.pages[2].hidden_layers.empty());
  }
}

// classic_scenes_2018.skp: SketchUp 2027's save, as SketchUp 2018, of a box with three scenes that
// capture the camera and the hidden layers: "Side" (parallel, hides "Notes" and "Plans"), "Top"
// (parallel, selected) and "Corner" (perspective, hides "Plans"). No private content.
void ExpectTheThreeClassicScenes(const SkpModel& model) {
  ASSERT_EQ(model.pages.size(), 3u);
  EXPECT_EQ(model.pages[0].name, "Side");
  EXPECT_EQ(model.pages[1].name, "Top");
  EXPECT_EQ(model.pages[2].name, "Corner");
  ASSERT_TRUE(model.pages[0].eye.has_value());
  EXPECT_EQ(*model.pages[0].eye, (Vec3{50.0, -300.0, 20.0}));
  EXPECT_TRUE(model.pages[0].parallel);
  EXPECT_NEAR(model.pages[0].ortho_height, 120.0, 1e-9);
  ASSERT_TRUE(model.pages[2].eye.has_value());
  EXPECT_EQ(*model.pages[2].eye, (Vec3{300.0, -250.0, 200.0}));
  EXPECT_FALSE(model.pages[2].parallel);
  EXPECT_EQ(model.pages[0].hidden_layers, (std::vector<std::string>{"Notes", "Plans"}));
  EXPECT_TRUE(model.pages[1].hidden_layers.empty());
  EXPECT_EQ(model.pages[2].hidden_layers, (std::vector<std::string>{"Plans"}));
  EXPECT_FALSE(model.pages[0].selected);
  EXPECT_TRUE(model.pages[1].selected);
  EXPECT_FALSE(model.pages[2].selected);
}

TEST(LegacyScenes, TheSelectedSceneIsMarked) {
  const auto skp = SkpFile::open(test::fixture("classic_scenes_2018.skp"));
  const auto model = skp.parse();
  ExpectTheThreeClassicScenes(model);
  EXPECT_EQ(model.unread_root_entities, 0u);
  EXPECT_EQ(model.root().faces.size(), 6u);
  EXPECT_EQ(model.root().edges.size(), 12u);
  ASSERT_EQ(model.root().construction_lines.size(), 1u);
  const auto& gl = model.root().construction_lines[0];
  EXPECT_EQ(gl.point, (Vec3{0.0, 0.0, 0.0}));
  EXPECT_EQ(gl.direction, (Vec3{1.0, 0.0, 0.0}));
  ASSERT_TRUE(gl.start.has_value());
  ASSERT_TRUE(gl.end.has_value());
  EXPECT_EQ(*gl.start, (Vec3{0.0, 0.0, 0.0}));
  EXPECT_EQ(*gl.end, (Vec3{1.0, 0.0, 0.0}));
  EXPECT_EQ(skp.build_scene().unread_root_entities, 0u);
  EXPECT_EQ(skp.build_instanced_scene().unread_root_entities, 0u);
}

// SketchUp 2018 itself declares the scene class with schema 12 and writes the records as
// SketchUp 2027 does for that format, where the schema is 15: seen in a user's file that can't be
// shared. So the fixture's declaration is changed to schema 12 here.
TEST(LegacyScenes, ASchema12ListInTheCompactLayoutIsRead) {
  auto bytes = test::read_fixture("classic_scenes_2018.skp");
  const std::string declaration = std::string("\xFF\xFF\x0F\x00\x09\x00", 6) + "CViewPage";
  const auto found = std::search(bytes.begin(), bytes.end(), declaration.begin(), declaration.end(),
                                 [](std::uint8_t byte, char c) { return byte == std::uint8_t(c); });
  ASSERT_NE(found, bytes.end());
  found[2] = 0x0C;
  ExpectTheThreeClassicScenes(SkpFile::from_buffer(std::move(bytes)).parse());
}

TEST(LegacyScenes, ASceneCapturingEveryPropertyIsReadToItsLastByte) {
  for (const char* name : {"sdk_saved_sections_2019.skp", "sdk_saved_sections_2020.skp"}) {
    SCOPED_TRACE(name);
    const auto model = SkpFile::open(test::fixture(name)).parse();
    ASSERT_EQ(model.pages.size(), 2u);
    EXPECT_EQ(model.pages[0].name, "Everything");
    EXPECT_EQ(model.pages[1].name, "Plain");
    ASSERT_TRUE(model.pages[0].eye.has_value());
    EXPECT_EQ(*model.pages[0].eye, (Vec3{100.0, -200.0, 80.0}));
    ASSERT_EQ(model.pages[0].hidden_layers.size(), 1u);
    EXPECT_EQ(model.pages[0].hidden_layers[0], "Furniture");
    EXPECT_FALSE(model.pages[1].eye.has_value());
  }
}

}  // namespace
}  // namespace openskp
