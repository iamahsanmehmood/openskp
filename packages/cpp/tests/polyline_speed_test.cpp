#include <chrono>
#include <gtest/gtest.h>
#include <set>

#include <openskp/openskp.hpp>

namespace openskp {
namespace {

TEST(PolylineSpeed, PreservesEdgeReuseAndCurveRuns) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  builder->add_polyline({{0, 0, 0}, {10, 0, 0}, {20, 0, 0}, {30, 0, 0}});
  PolylineOptions closed;
  closed.closed = true;
  builder->add_polyline({{0, 20, 0}, {10, 20, 0}, {10, 10, 0}, {0, 10, 0}}, closed);
  builder->add_polyline({{1, 0, 0}, {2, 0, 0}, {3, 0, 0}, {2, 0, 0}, {4, 0, 0}});

  const auto model = SkpFile::from_buffer(builder->to_bytes()).parse();
  EXPECT_EQ(model.root().edges.size(), 12u);
  std::set<EntityId> curves;
  for (const auto& [id, edge] : model.root().edges) {
    (void)id;
    if (edge.curve_id) curves.insert(*edge.curve_id);
  }
  EXPECT_EQ(curves.size(), 3u);
}

TEST(PolylineSpeed, ManyMultiPointPolylinesStayLinear) {
  const auto t0 = std::chrono::steady_clock::now();
  auto builder = create();
  for (int i = 0; i < 3000; ++i) {
    builder->add_polyline({{double(i), 0.0, 0.0}, {double(i), 1.0, 0.0}});
  }
  for (int i = 0; i < 2000; ++i) {
    builder->add_polyline(
        {{double(i), 10.0, 0.0}, {double(i), 11.0, 0.0}, {double(i) + 0.5, 11.0, 0.0}});
  }
  const auto bytes = builder->to_bytes();
  const double seconds =
      std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
  EXPECT_LT(seconds, 10.0);
  EXPECT_EQ(SkpFile::from_buffer(bytes).parse().root().edges.size(), 7000u);
}

}  // namespace
}  // namespace openskp
