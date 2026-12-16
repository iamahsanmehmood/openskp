#include <cmath>
#include <gtest/gtest.h>

#include <openskp/openskp.hpp>
using namespace openskp;

TEST(Triangulator, ComputesFaceNormal) {
  auto normal = compute_face_normal({Vec3{0, 0, 0}, Vec3{1, 0, 0}, Vec3{1, 1, 0}, Vec3{0, 1, 0}});
  ASSERT_TRUE(normal.has_value());
  EXPECT_NEAR((*normal)[0], 0, 1e-12);
  EXPECT_NEAR((*normal)[1], 0, 1e-12);
  EXPECT_NEAR((*normal)[2], 1, 1e-12);
  EXPECT_FALSE(compute_face_normal({Vec3{0, 0, 0}, Vec3{1, 0, 0}}).has_value());
}

TEST(Triangulator, SplitsQuadConsistently) {
  std::map<EntityId, Vertex> vertices{
      {0, {0, 0, 0, 0}}, {1, {1, 1, 0, 0}}, {2, {2, 1, 1, 0}}, {3, {3, 0, 1, 0}}};
  const auto triangles = triangulate_face_3d(vertices, {{0, 1, 2, 3}}, {0, 0, 1});
  ASSERT_EQ(triangles.size(), 2);
  EXPECT_EQ(triangles[0], (std::array<EntityId, 3>{0, 1, 2}));
  EXPECT_EQ(triangles[1], (std::array<EntityId, 3>{0, 2, 3}));
}

static double tri_area(const std::vector<std::array<EntityId, 3>>& ts,
                       const std::map<EntityId, Vertex>& v) {
  double a = 0;
  for (auto& t : ts) {
    auto& p = v.at(t[0]);
    auto& q = v.at(t[1]);
    auto& r = v.at(t[2]);
    a += std::abs((q.x - p.x) * (r.y - p.y) - (r.x - p.x) * (q.y - p.y)) / 2;
  }
  return a;
}

TEST(Triangulator, Concave) {
  std::map<EntityId, Vertex> v{{0, {0, 0, 0, 0}}, {1, {1, 4, 0, 0}}, {2, {2, 4, 2, 0}},
                               {3, {3, 2, 2, 0}}, {4, {4, 2, 4, 0}}, {5, {5, 0, 4, 0}}};
  auto t = triangulate_face_3d(v, {{0, 1, 2, 3, 4, 5}}, {0, 0, 1});
  EXPECT_EQ(t.size(), 4);
  EXPECT_NEAR(tri_area(t, v), 12, 1e-6);
}

TEST(Triangulator, ConcaveQuadSplitsAlongInsideDiagonal) {
  // A dart of area 4 whose reflex corner is vertex 1: the 0-2 diagonal runs outside it.
  std::map<EntityId, Vertex> v{
      {0, {0, 4, 0, 0}}, {1, {1, 1, 1, 0}}, {2, {2, 0, 4, 0}}, {3, {3, 0, 0, 0}}};
  auto t = triangulate_face_3d(v, {{0, 1, 2, 3}}, {0, 0, 1});
  EXPECT_EQ(t.size(), 2);
  EXPECT_NEAR(tri_area(t, v), 4, 1e-9);
}

TEST(Triangulator, Hole) {
  std::map<EntityId, Vertex> v{{0, {0, 0, 0, 0}},   {1, {1, 10, 0, 0}},  {2, {2, 10, 10, 0}},
                               {3, {3, 0, 10, 0}},  {10, {10, 4, 4, 0}}, {11, {11, 6, 4, 0}},
                               {12, {12, 6, 6, 0}}, {13, {13, 4, 6, 0}}};
  auto t = triangulate_face_3d(v, {{0, 1, 2, 3}, {10, 11, 12, 13}}, {0, 0, 1});
  EXPECT_FALSE(t.empty());
  EXPECT_NEAR(tri_area(t, v), 96, 1e-6);
}

// Port of the Python/.NET/TypeScript/Dart fix for openskp#285's hole-hole-
// overlap triangulation bug (see .NET's OverlappingFaceHolesTests.cs for
// the full writeup this mirrors). Root cause here specifically: earcut_2d
// bridges each hole into the outer boundary independently (its own take
// on ear-clipping-with-holes, distinct from the mapbox-style hole-index
// API the other 4 ports use) - bridging a second, overlapping hole into a
// polygon a first hole has already been spliced into can produce a
// self-intersecting merged ring, which clip()'s own degenerate-vertex
// fallback then silently erodes well beyond the two affected holes
// (observed on the real fixture this fix targets: Untitled.skp).
static std::vector<EntityId> add_circle(std::map<EntityId, Vertex>& v, EntityId first_id, double cx,
                                        double cy, double r, int n = 24) {
  std::vector<EntityId> ids;
  for (int i = 0; i < n; ++i) {
    double a = 2 * 3.14159265358979323846 * i / n;
    EntityId id = first_id + i;
    v[id] = {id, cx + r * std::cos(a), cy + r * std::sin(a), 0};
    ids.push_back(id);
  }
  return ids;
}

TEST(Triangulator, OverlappingHolesMatchIndependentAnalyticalCircleUnionArea) {
  // Strongest possible check: the expected area is computed a totally
  // independent way (the closed-form circle-circle intersection formula),
  // not via this port's own triangulator - catching wrong-but-plausible
  // output a triangle count alone could miss.
  const double r = 0.1969;
  const double gap = 0.33 - 2 * r;
  ASSERT_LT(gap, 0) << "these two circles must genuinely overlap, not just sit close";

  const double w = 2.0, h = 4.0;
  const double c1x = 1.0, c1y = 1.8345;
  const double c2x = 1.0, c2y = 2.1655;

  std::map<EntityId, Vertex> v{
      {0, {0, 0, 0, 0}}, {1, {1, w, 0, 0}}, {2, {2, w, h, 0}}, {3, {3, 0, h, 0}}};
  auto hole1 = add_circle(v, 100, c1x, c1y, r);
  auto hole2 = add_circle(v, 200, c2x, c2y, r);

  auto t = triangulate_face_3d(v, {{0, 1, 2, 3}, hole1, hole2}, {0, 0, 1});
  ASSERT_FALSE(t.empty());

  double baked_area = tri_area(t, v);
  double dist = std::sqrt((c1x - c2x) * (c1x - c2x) + (c1y - c2y) * (c1y - c2y));
  double inter =
      2 * r * r * std::acos(dist / (2 * r)) - (dist / 2) * std::sqrt(4 * r * r - dist * dist);
  double union_area = 2 * 3.14159265358979323846 * r * r - inter;
  double expected_area = w * h - union_area;

  // Filter-based triangulation is coarser at the cut than a clean union
  // boundary, so allow a wider tolerance than a from-scratch computation's
  // own 1% - 5% comfortably separates "correct, just coarser" from the
  // pre-fix bug (which was off by a much larger margin - the real
  // fixture's own total triangle count dropped by roughly 10% pre-fix).
  double rel_error = std::abs(baked_area - expected_area) / expected_area;
  EXPECT_LT(rel_error, 0.05) << "baked area " << baked_area << " vs analytical " << expected_area
                             << " (rel err " << rel_error << ")";
}

TEST(Triangulator, FallsBackToOuterLoopFanWhenEarcutYieldsNothing) {
  // Five collinear vertices: earcut_2d clips away every zero-area ear and
  // returns empty, so triangulate_face_3d falls back to fan triangulation of
  // loops[0], matching Python's _core.py (Part of #285).
  std::map<EntityId, Vertex> v{{0, {0, 0, 0, 0}},
                               {1, {1, 1, 0, 0}},
                               {2, {2, 2, 0, 0}},
                               {3, {3, 3, 0, 0}},
                               {4, {4, 4, 0, 0}}};
  const auto triangles = triangulate_face_3d(v, {{0, 1, 2, 3, 4}}, {0, 0, 1});
  ASSERT_EQ(triangles.size(), 3u);
  EXPECT_EQ(triangles[0], (std::array<EntityId, 3>{0, 1, 2}));
  EXPECT_EQ(triangles[1], (std::array<EntityId, 3>{0, 2, 3}));
  EXPECT_EQ(triangles[2], (std::array<EntityId, 3>{0, 3, 4}));

  // A missing vertex on the general path must still yield nothing.
  EXPECT_TRUE(triangulate_face_3d(v, {{0, 1, 2, 3, 99}}, {0, 0, 1}).empty());
  // Fewer than 3 vertices in the outer loop must still yield nothing.
  EXPECT_TRUE(triangulate_face_3d(v, {{0, 1}}, {0, 0, 1}).empty());
}

TEST(Triangulator, ConcaveAndMultiHoleFacesCoverExactArea) {
  constexpr double kSqInPerSqM = 1.0 / (0.0254 * 0.0254);
  const double s2 = 1.0 / std::sqrt(2.0);
  const double s6 = 1.0 / std::sqrt(6.0);
  auto tilted = [&](double x, double y) -> Vec3 {
    return {150.0 + x * s2 + y * s6, 150.0 - x * s2 + y * s6, 30.0 - 2.0 * y * s6};
  };

  struct Case {
    const char* name;
    std::vector<Vec3> outer;
    std::vector<std::vector<Vec3>> holes;
    std::size_t expected_tris;
    double expected_area;
  };

  const std::vector<Case> cases = {
      {"L_shape",
       {{0, 0, 0}, {20, 0, 0}, {20, 10, 0}, {10, 10, 0}, {10, 20, 0}, {0, 20, 0}},
       {},
       4,
       300.0},
      {"U_shape",
       {{0, 0, 0},
        {30, 0, 0},
        {30, 20, 0},
        {23, 20, 0},
        {23, 5, 0},
        {7, 5, 0},
        {7, 20, 0},
        {0, 20, 0}},
       {},
       6,
       360.0},
      {"Comb_5tooth",
       {{0, 0, 0},   {54, 0, 0},  {54, 20, 0}, {48, 20, 0}, {48, 6, 0},  {42, 6, 0}, {42, 20, 0},
        {36, 20, 0}, {36, 6, 0},  {30, 6, 0},  {30, 20, 0}, {24, 20, 0}, {24, 6, 0}, {18, 6, 0},
        {18, 20, 0}, {12, 20, 0}, {12, 6, 0},  {6, 6, 0},   {6, 20, 0},  {0, 20, 0}},
       {},
       18,
       744.0},
      {"Rect_3holes",
       {{0, 0, 0}, {100, 0, 0}, {100, 60, 0}, {0, 60, 0}},
       {{{8, 8, 0}, {28, 8, 0}, {28, 23, 0}, {8, 23, 0}},
        {{40, 12, 0}, {58, 12, 0}, {58, 32, 0}, {40, 32, 0}},
        {{72, 38, 0}, {87, 38, 0}, {87, 50, 0}, {72, 50, 0}}},
       20,
       5160.0},
      {"L_3holes",
       {{0, 0, 0}, {100, 0, 0}, {100, 50, 0}, {50, 50, 0}, {50, 100, 0}, {0, 100, 0}},
       {{{10, 10, 0}, {20, 10, 0}, {20, 20, 0}, {10, 20, 0}},
        {{65, 15, 0}, {77, 15, 0}, {77, 23, 0}, {65, 23, 0}},
        {{15, 65, 0}, {25, 65, 0}, {25, 77, 0}, {15, 77, 0}}},
       22,
       7184.0},
      {"U_3holes",
       {{0, 0, 0},
        {100, 0, 0},
        {100, 80, 0},
        {70, 80, 0},
        {70, 30, 0},
        {30, 30, 0},
        {30, 80, 0},
        {0, 80, 0}},
       {{{10, 45, 0}, {20, 45, 0}, {20, 65, 0}, {10, 65, 0}},
        {{40, 10, 0}, {60, 10, 0}, {60, 20, 0}, {40, 20, 0}},
        {{80, 45, 0}, {90, 45, 0}, {90, 65, 0}, {80, 65, 0}}},
       24,
       5400.0},
      {"Tilted_U_hole",
       {tilted(0, 0), tilted(40, 0), tilted(40, 30), tilted(28, 30), tilted(28, 12), tilted(12, 12),
        tilted(12, 30), tilted(0, 30)},
       {{tilted(4, 3), tilted(10, 3), tilted(10, 9), tilted(4, 9)}},
       12,
       876.0},
  };

  for (const auto& c : cases) {
    SCOPED_TRACE(c.name);
    auto builder = create();
    FaceOptions opts;
    opts.holes = c.holes;
    builder->add_face(c.outer, opts);
    auto scene = SkpFile::from_buffer(builder->to_bytes()).build_scene();

    std::size_t tris = 0;
    double area_m2 = 0.0;
    for (const auto& prim : scene.surface_primitives()) {
      tris += prim.indices.size() / 3;
      for (std::size_t t = 0; t < prim.indices.size(); t += 3) {
        const std::size_t ia = static_cast<std::size_t>(prim.indices[t]) * 3;
        const std::size_t ib = static_cast<std::size_t>(prim.indices[t + 1]) * 3;
        const std::size_t ic = static_cast<std::size_t>(prim.indices[t + 2]) * 3;
        const double ux = prim.positions[ib] - prim.positions[ia];
        const double uy = prim.positions[ib + 1] - prim.positions[ia + 1];
        const double uz = prim.positions[ib + 2] - prim.positions[ia + 2];
        const double vx = prim.positions[ic] - prim.positions[ia];
        const double vy = prim.positions[ic + 1] - prim.positions[ia + 1];
        const double vz = prim.positions[ic + 2] - prim.positions[ia + 2];
        const double cx = uy * vz - uz * vy;
        const double cy = uz * vx - ux * vz;
        const double cz = ux * vy - uy * vx;
        area_m2 += 0.5 * std::sqrt(cx * cx + cy * cy + cz * cz);
      }
    }

    EXPECT_EQ(tris, c.expected_tris);
    EXPECT_NEAR(area_m2 * kSqInPerSqM, c.expected_area, 1e-2);
  }
}
