#include <algorithm>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <gtest/gtest.h>
#include <string>
#include <vector>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

ByteBuffer patch_def_count(const ByteBuffer& raw, std::uint32_t delta = 1) {
  const std::string needle = "CComponentDefinition";
  const auto it = std::search(raw.begin(), raw.end(), needle.begin(), needle.end());
  EXPECT_NE(it, raw.end());
  const std::size_t idx = static_cast<std::size_t>(it - raw.begin());
  EXPECT_GE(idx, 10u);
  const std::size_t decl_pos = idx - 6;
  EXPECT_EQ(raw[decl_pos], 0xff);
  EXPECT_EQ(raw[decl_pos + 1], 0xff);
  const std::size_t cnt_pos = decl_pos - 4;

  ByteBuffer out = raw;
  std::uint32_t old_cnt = 0;
  std::memcpy(&old_cnt, out.data() + cnt_pos, sizeof(old_cnt));
  const std::uint32_t next_cnt = old_cnt + delta;
  std::memcpy(out.data() + cnt_pos, &next_cnt, sizeof(next_cnt));
  return out;
}

ByteBuffer read_fixture_bytes(const char* name) {
  std::ifstream in(test::fixture(name), std::ios::binary);
  return ByteBuffer((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

TEST(LegacyImageGuidAndDefCount, LegacyV8ImageWithoutGuidParsesAllTrailingRootEntities) {
  const SkpModel model = SkpFile::open(test::fixture("legacy_v8_image.skp")).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  EXPECT_EQ(model.definitions.size(), 2u);
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 2u);
  const auto box_it = std::find_if(model.definitions.begin(), model.definitions.end(),
                                   [](const auto& kv) { return kv.second.name == "BoxA"; });
  ASSERT_NE(box_it, model.definitions.end());
  EXPECT_EQ(box_it->second.faces.size(), 1u);
  EXPECT_EQ(box_it->second.edges.size(), 4u);
}

TEST(LegacyImageGuidAndDefCount, LegacyV4ImageWithoutPathOrGuidParsesAllRootEntities) {
  const SkpModel model = SkpFile::open(test::fixture("legacy_v4_image.skp")).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  EXPECT_EQ(model.definitions.size(), 2u);
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 2u);
}

TEST(LegacyImageGuidAndDefCount, DefinitionCountOneTooHighStopsBeforeRootEntityCount) {
  auto b = create();
  std::vector<ComponentDefinitionBuilder*> defs;
  for (const char* name : {"DefA", "DefB", "DefC"}) {
    auto& comp = b->add_component_definition(name);
    comp.add_face({{0, 0, 0}, {5, 0, 0}, {5, 5, 0}, {0, 5, 0}});
    comp.close();
    defs.push_back(&comp);
  }
  b->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  for (std::size_t i = 0; i < defs.size(); ++i) {
    InstanceOptions opts;
    opts.translation = {static_cast<double>(i) * 20.0, 0.0, 0.0};
    b->add_instance(*defs[i], opts);
  }

  const ByteBuffer patched = patch_def_count(b->to_bytes(), 1);
  const SkpModel model = SkpFile::from_buffer(patched).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  std::vector<std::string> names;
  for (const auto& [id, def] : model.definitions) names.push_back(def.name);
  std::sort(names.begin(), names.end());
  EXPECT_EQ(names, (std::vector<std::string>{"DefA", "DefB", "DefC"}));
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 3u);
}

TEST(LegacyImageGuidAndDefCount, LegacyV8ImageCombinedWithOverstatedDefinitionCount) {
  const ByteBuffer raw = read_fixture_bytes("legacy_v8_image.skp");
  const SkpModel model = SkpFile::from_buffer(patch_def_count(raw, 1)).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  EXPECT_EQ(model.definitions.size(), 2u);
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 2u);
}

}  // namespace
}  // namespace openskp
