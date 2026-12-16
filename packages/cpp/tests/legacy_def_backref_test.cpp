#include <algorithm>
#include <array>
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

ByteBuffer read_fixture_bytes(const char* name) {
  std::ifstream in(test::fixture(name), std::ios::binary);
  return ByteBuffer((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

ByteBuffer rewrite_backref_as_big_ref(const ByteBuffer& raw, bool high_bit = false) {
  std::array<std::uint8_t, 6> needle{};
  const std::uint16_t slot = 12;
  const std::uint32_t root_cnt = 105;
  std::memcpy(needle.data(), &slot, 2);
  std::memcpy(needle.data() + 2, &root_cnt, 4);

  std::vector<std::size_t> hits;
  auto it = raw.begin();
  while ((it = std::search(it, raw.end(), needle.begin(), needle.end())) != raw.end()) {
    hits.push_back(static_cast<std::size_t>(it - raw.begin()));
    ++it;
  }
  EXPECT_EQ(hits.size(), 1u);
  const std::size_t pos = hits.empty() ? 0u : hits[0];

  ByteBuffer out;
  out.reserve(raw.size() + 4);
  out.insert(out.end(), raw.begin(), raw.begin() + static_cast<std::ptrdiff_t>(pos));
  const std::uint16_t esc = 0x7fff;
  const std::uint32_t big = high_bit ? (0x80000000u | 12u) : 12u;
  std::uint8_t rep[6];
  std::memcpy(rep, &esc, 2);
  std::memcpy(rep + 2, &big, 4);
  out.insert(out.end(), rep, rep + 6);
  out.insert(out.end(), raw.begin() + static_cast<std::ptrdiff_t>(pos + 2), raw.end());
  return out;
}

TEST(LegacyDefBackref, TopLevelDefinitionU16BackrefParsesAllRootEntities) {
  const SkpModel model = SkpFile::open(test::fixture("legacy_v7_def_backref.skp")).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  std::vector<std::string> names;
  for (const auto& [id, def] : model.definitions) {
    names.push_back(def.name);
    EXPECT_EQ(def.faces.size(), 1u);
    EXPECT_EQ(def.edges.size(), 4u);
    if (def.name == "A") {
      EXPECT_EQ(def.instances.size(), 1u);
    } else if (def.name == "B") {
      EXPECT_EQ(def.instances.size(), 0u);
    }
  }
  std::sort(names.begin(), names.end());
  EXPECT_EQ(names, (std::vector<std::string>{"A", "B"}));
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 100u);
}

TEST(LegacyDefBackref, TopLevelDefinitionBigU32BackrefParsesAllRootEntities) {
  const ByteBuffer raw = read_fixture_bytes("legacy_v7_def_backref.skp");
  const SkpModel model = SkpFile::from_buffer(rewrite_backref_as_big_ref(raw, false)).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  std::vector<std::string> names;
  for (const auto& [id, def] : model.definitions) {
    names.push_back(def.name);
    EXPECT_EQ(def.faces.size(), 1u);
    EXPECT_EQ(def.edges.size(), 4u);
  }
  std::sort(names.begin(), names.end());
  EXPECT_EQ(names, (std::vector<std::string>{"A", "B"}));
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 100u);
}

TEST(LegacyDefBackref, TopLevelDefinitionBigClassRefNotAcceptedAsObjectBackref) {
  const ByteBuffer raw = read_fixture_bytes("legacy_v7_def_backref.skp");
  EXPECT_THROW((void)SkpFile::from_buffer(rewrite_backref_as_big_ref(raw, true)).parse(),
               std::exception);
}

TEST(LegacyDefBackref, OverstatedDefinitionCountR12StillParsesAllRootEntities) {
  const SkpModel model = SkpFile::open(test::fixture("legacy_v7_def_overcount_r12.skp")).parse();

  EXPECT_EQ(model.unread_root_entities, 0u);
  std::vector<std::string> names;
  for (const auto& [id, def] : model.definitions) {
    names.push_back(def.name);
    EXPECT_EQ(def.faces.size(), 1u);
    EXPECT_EQ(def.edges.size(), 4u);
  }
  std::sort(names.begin(), names.end());
  EXPECT_EQ(names, (std::vector<std::string>{"A", "B"}));
  EXPECT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().edges.size(), 4u);
  EXPECT_EQ(model.root().instances.size(), 12u);
}

}  // namespace
}  // namespace openskp
