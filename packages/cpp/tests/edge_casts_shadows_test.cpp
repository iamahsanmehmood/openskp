#include <gtest/gtest.h>

#include <openskp/create.hpp>
#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp::test {
namespace {

void assert_two_cube_casts_shadows(const char* filename) {
  auto model = SkpFile::open(fixture(filename)).parse();
  const Definition* qft_def = nullptr;
  const Definition* soft_def = nullptr;
  for (const auto& [_, d] : model.definitions) {
    if (d.name == "QFT_Quad_Cube") qft_def = &d;
    if (d.name == "SoftenSmooth_Cube") soft_def = &d;
  }
  ASSERT_NE(qft_def, nullptr) << filename;
  ASSERT_NE(soft_def, nullptr) << filename;

  int qft_diags = 0;
  for (const auto& [_, e] : qft_def->edges) {
    if (e.soft && e.smooth && !e.casts_shadows) ++qft_diags;
  }
  int soft_diags = 0;
  for (const auto& [_, e] : soft_def->edges) {
    if (e.soft && e.smooth && e.casts_shadows) ++soft_diags;
    EXPECT_TRUE(e.casts_shadows) << filename;
  }
  EXPECT_EQ(qft_diags, 6) << filename;
  EXPECT_EQ(soft_diags, 6) << filename;
}

TEST(EdgeCastsShadows, Vff2023CubeFixture) {
  assert_two_cube_casts_shadows("openskptestcube_1_2023.skp");
}

TEST(EdgeCastsShadows, Classic2020CubeFixture) {
  assert_two_cube_casts_shadows("openskptestcube_1_2020.skp");
}

TEST(EdgeCastsShadows, PreV4DefaultsTrue) {
  auto model = SkpFile::open(fixture("legacy_v3_textured.skp")).parse();
  std::size_t count = 0;
  for (const auto& [_, e] : model.root().edges) {
    EXPECT_TRUE(e.casts_shadows);
    ++count;
  }
  for (const auto& [_, d] : model.definitions) {
    for (const auto& [_, e] : d.edges) {
      EXPECT_TRUE(e.casts_shadows);
      ++count;
    }
  }
  EXPECT_GT(count, 0u);
}

TEST(EdgeCastsShadows, WriterOutputDefaultsTrue) {
  auto b = create();
  b->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  auto model = SkpFile::from_buffer(b->to_bytes()).parse();
  ASSERT_EQ(model.root().edges.size(), 4u);
  for (const auto& [_, e] : model.root().edges) {
    EXPECT_TRUE(e.casts_shadows);
  }
}

}  // namespace
}  // namespace openskp::test
