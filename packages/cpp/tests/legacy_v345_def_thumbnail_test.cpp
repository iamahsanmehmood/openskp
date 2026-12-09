#include <algorithm>
#include <cstdint>
#include <gtest/gtest.h>
#include <string>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

void check_def_thumbnail_fixture(const char* filename, const char* expected_version) {
  SkpFile skp = SkpFile::open(test::fixture(filename));
  const SkpModel model = skp.parse();

  EXPECT_EQ(model.version, expected_version);
  EXPECT_EQ(model.unread_root_entities, 0u);
  ASSERT_EQ(model.definitions.size(), 1u);
  const auto& tile = model.definitions.begin()->second;
  EXPECT_EQ(tile.name, "Tile");
  EXPECT_EQ(tile.faces.size(), 1u);
  EXPECT_EQ(tile.edges.size(), 4u);
  EXPECT_EQ(model.root().faces.size(), 6u);
  EXPECT_EQ(model.root().edges.size(), 24u);
  EXPECT_EQ(model.root().vertices.size(), 24u);
  EXPECT_EQ(model.root().instances.size(), 1u);

  const Scene scene = skp.build_scene();
  EXPECT_EQ(scene.unread_root_entities, 0u);
  EXPECT_FALSE(scene.surface_primitives().empty());

  const InstancedScene instanced = skp.build_instanced_scene();
  EXPECT_EQ(instanced.unread_root_entities, 0u);
  EXPECT_FALSE(instanced.mesh_resources.empty());
}

TEST(LegacyV345DefThumbnail, SketchUp3ReadsRootGeometryAfterThumbnail) {
  check_def_thumbnail_fixture("legacy_v3_def_thumbnail.skp", "{3.0.1}");
}

TEST(LegacyV345DefThumbnail, SketchUp4ReadsRootGeometryAfterThumbnail) {
  check_def_thumbnail_fixture("legacy_v4_def_thumbnail.skp", "{4.0.1}");
}

TEST(LegacyV345DefThumbnail, SketchUp5ReadsRootGeometryAfterThumbnail) {
  check_def_thumbnail_fixture("legacy_v5_def_thumbnail.skp", "{5.0.1}");
}

TEST(LegacyV345DefThumbnail, UnreadableFirstRootEntityThrowsInsteadOfEmptyModel) {
  auto builder = create();
  builder->add_face({{0.0, 0.0, 0.0}, {10.0, 0.0, 0.0}, {10.0, 10.0, 0.0}, {0.0, 10.0, 0.0}});
  ByteBuffer raw = builder->to_bytes();

  const std::string needle = "CEdge";
  const auto it = std::search(raw.begin(), raw.end(), needle.begin(), needle.end());
  ASSERT_NE(it, raw.end());
  const std::size_t idx = static_cast<std::size_t>(it - raw.begin());
  ASSERT_GE(idx, 6u);
  ASSERT_EQ(raw[idx - 6], 0xff);
  ASSERT_EQ(raw[idx - 5], 0xff);
  raw[idx - 6] = 0xfe;
  raw[idx - 5] = 0x7e;

  SkpFile skp = SkpFile::from_buffer(raw);
  try {
    (void)skp.parse();
    FAIL() << "expected SkpParseError when first root entity is unreadable";
  } catch (const SkpParseError& ex) {
    EXPECT_NE(std::string(ex.what()).find("root entity list unreadable"), std::string::npos);
  }
  EXPECT_THROW((void)skp.build_scene(), SkpParseError);
  EXPECT_THROW((void)skp.build_instanced_scene(), SkpParseError);
}

}  // namespace
}  // namespace openskp
