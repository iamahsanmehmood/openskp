#include <algorithm>
#include <cmath>
#include <gtest/gtest.h>
#include <limits>
#include <map>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

const Point3 kA{1, 2, 3}, kB{4, 6, 3}, kC{11, 12, 13}, kD{14, 16, 13};

ByteBuffer u32(uint32_t n) {
  return {uint8_t(n), uint8_t(n >> 8), uint8_t(n >> 16), uint8_t(n >> 24)};
}

ByteBuffer ref(uint32_t slot, bool large = false) {
  if (large) return test::concat({{0xff, 0x7f}, u32(slot)});
  return {uint8_t(slot), uint8_t(slot >> 8)};
}

ByteBuffer point_bytes(Point3 p) { return test::f64s({p[0], p[1], p[2]}); }

ByteBuffer connection(Point3 p) { return test::concat({u32(1), u32(4), point_bytes(p)}); }

size_t locate(const ByteBuffer& bytes, const ByteBuffer& needle) {
  const auto it = std::search(bytes.begin(), bytes.end(), needle.begin(), needle.end());
  if (it == bytes.end()) throw std::runtime_error("dimension test record not found");
  return size_t(it - bytes.begin());
}

ByteBuffer fixture() {
  auto builder = create();
  builder->add_dimension(kA, kB, -2);
  builder->add_dimension(kC, kD, 3);
  // A successful parse must retain entities after the annotations, too.
  builder->add_construction_point({101, 102, 103});
  return builder->to_bytes();
}

uint32_t font_slot(const ByteBuffer& bytes) {
  // The second dimension shares the first one's font: a two-byte backref,
  // followed by five reserved bytes, then its first connection block.
  return read_u16(bytes, locate(bytes, connection(kC)) - 7);
}

ByteBuffer vertex(Point3 p, const ByteBuffer& tag) {
  // A CVertex object has an attribute-container ref, a v17+ PID mask, and xyz.
  return test::concat({tag, {0, 0, 0}, point_bytes(p)});
}

const ByteBuffer kVertexClass{0xff, 0xff, 0, 0, 7, 0, 'C', 'V', 'e', 'r', 't', 'e', 'x'};

void attach(ByteBuffer& bytes, Point3 original, const ByteBuffer& object) {
  const auto at = locate(bytes, connection(original));
  bytes[at] = 2;  // vertex connection, instead of a free point
  std::fill(bytes.begin() + at + 8, bytes.begin() + at + 32, 0);
  bytes.erase(bytes.begin() + at + 32, bytes.begin() + at + 34);  // null object ref
  bytes.insert(bytes.begin() + at + 32, object.begin(), object.end());
}

void expect_point(const std::optional<Vec3>& point, Point3 expected) {
  ASSERT_TRUE(point.has_value());
  for (int i = 0; i < 3; ++i) EXPECT_NEAR((*point)[i], expected[i], 1e-9);
}

void expect_tail(const SkpModel& model) {
  ASSERT_EQ(model.root().construction_points.size(), 1u);
  EXPECT_EQ(model.root().construction_points[0].position, (Vec3{101, 102, 103}));
}

TEST(LegacyDimensionGeometry, FreeEndpointsAndFrameSurviveParsing) {
  const auto model = SkpFile::from_buffer(fixture()).parse();
  ASSERT_EQ(model.root().dimensions.size(), 2u);
  const auto& first = model.root().dimensions[0];
  expect_point(first.a, kA);
  expect_point(first.b, kB);
  EXPECT_DOUBLE_EQ(first.offset, -2);
  expect_point(first.plane_x, {1, 0, 0});
  expect_point(first.normal, {0, 0, 1});
  EXPECT_FALSE(first.offset_vector);  // free/aligned mode: do not invent an axis
  expect_point(model.root().dimensions[1].a, kC);
  expect_point(model.root().dimensions[1].b, kD);
  expect_tail(model);
}

TEST(LegacyDimensionGeometry, InlineVerticesAndLaterBackrefsKeepArchiveAligned) {
  for (bool large : {false, true}) {
    SCOPED_TRACE(large);
    auto bytes = fixture();
    const auto font = font_slot(bytes);
    // Inline class declaration, new object of that class (short/big form),
    // then reuse those vertices in the next dimension (short/big backrefs).
    attach(bytes, kD, ref(font + 3, large));
    attach(bytes, kC, ref(font + 2, large));
    attach(bytes, kB, vertex(kB, ref((large ? 0x80000000u : 0x8000u) | (font + 1), large)));
    attach(bytes, kA, vertex(kA, kVertexClass));
    const auto model = SkpFile::from_buffer(bytes).parse();
    ASSERT_EQ(model.root().dimensions.size(), 2u);
    for (const auto& dim : model.root().dimensions) {
      expect_point(dim.a, kA);
      expect_point(dim.b, kB);
    }
    expect_tail(model);
  }
}

TEST(LegacyDimensionGeometry, ForwardVertexReferencesResolveAfterArchiveWalk) {
  auto bytes = fixture();
  const auto font = font_slot(bytes);
  // First dimension's B defines the vertex class and object. The second
  // dimension then allocates itself, followed by the vertex referenced by A.
  attach(bytes, kC, vertex(kC, ref(0x8000u | (font + 1))));
  attach(bytes, kB, vertex(kB, kVertexClass));
  attach(bytes, kA, ref(font + 4, true));
  const auto model = SkpFile::from_buffer(bytes).parse();
  ASSERT_EQ(model.root().dimensions.size(), 2u);
  expect_point(model.root().dimensions[0].a, kC);
  expect_point(model.root().dimensions[0].b, kB);
  expect_point(model.root().dimensions[1].a, kC);
  expect_tail(model);
}

TEST(LegacyDimensionGeometry, PlaneAxesPreserveSignedOffsetWithReversedEndpoints) {
  for (uint32_t axis : {1u, 2u, 3u}) {
    for (bool reversed : {false, true}) {
      SCOPED_TRACE(axis);
      SCOPED_TRACE(reversed);
      auto builder = create();
      builder->add_dimension(reversed ? kB : kA, reversed ? kA : kB, -2);
      auto bytes = builder->to_bytes();
      const auto at = locate(bytes, connection(reversed ? kA : kB)) + 32 + 2 + 10;
      // After the second connection's paths: normal, X axis, constrained axis.
      const auto frame = test::concat({test::f64s({0, -1, 0, 1, 0, 0}), u32(axis)});
      std::copy(frame.begin(), frame.end(), bytes.begin() + at);
      const auto model = SkpFile::from_buffer(bytes).parse();
      ASSERT_EQ(model.root().dimensions.size(), 1u);
      const auto& dim = model.root().dimensions[0];
      expect_point(dim.normal, {0, -1, 0});
      expect_point(dim.plane_x, {1, 0, 0});
      if (axis == 1)
        expect_point(dim.offset_vector, {0, 0, -2});
      else if (axis == 2)
        expect_point(dim.offset_vector, {2, 0, 0});
      else
        EXPECT_FALSE(dim.offset_vector);
    }
  }
}

TEST(LegacyDimensionGeometry, NestedPathsAreConsumedWithoutPublishingLocalCoordinates) {
  auto bytes = fixture();
  // Replace the first connection's empty first path with one unresolved
  // instance ref. Endpoint B and all following entities must still parse.
  const auto at = locate(bytes, connection(kA)) + 32 + 2 + 2;
  bytes[at] = 1;
  const auto path = ref(1234, true);
  bytes.insert(bytes.begin() + at + 4, path.begin(), path.end());
  const auto model = SkpFile::from_buffer(bytes).parse();
  ASSERT_EQ(model.root().dimensions.size(), 2u);
  EXPECT_FALSE(model.root().dimensions[0].a);
  expect_point(model.root().dimensions[0].b, kB);
  expect_point(model.root().dimensions[1].a, kC);
  expect_tail(model);
}

TEST(LegacyDimensionGeometry, VectorOffsetsSurviveRootAndNestedRoundTrips) {
  struct Sample {
    Point3 a, b, offset, expected;
  };

  const Sample samples[] = {
      {{1, 2, 3}, {11, 2, 3}, {0, 0, 4}, {0, 0, 4}},
      {{11, 2, 3}, {1, 2, 3}, {0, 0, -4}, {0, 0, -4}},
      {{1, 2, 3}, {1, 2, 13}, {-4, 0, 0}, {-4, 0, 0}},
      {{1, 2, 3}, {4, 6, 8}, {-4, 3, 0}, {-4, 3, 0}},
      {{1, 2, 3}, {11, 2, 3}, {7, -4, 0}, {0, -4, 0}},
      {{1, 2, 3}, {1, 2, 13}, {0, 0, 0}, {0, 0, 0}},
      {{1, 2, 3}, {11, 2, 3}, {7, 0, 0}, {0, 0, 0}},
      {{1, 2, 3}, {4, 6, 8}, {3, 4, 5}, {0, 0, 0}},
      {{1, 2, 3}, {11, 2, 3}, {0, 0, 1e-12}, {0, 0, 1e-12}},
  };
  auto builder = create();
  auto& definition = builder->add_component_definition("Dimensions");
  for (const auto& sample : samples) definition.add_dimension(sample.a, sample.b, sample.offset);
  definition.close();
  builder->add_instance(definition);
  for (const auto& sample : samples) builder->add_dimension(sample.a, sample.b, sample.offset);
  auto model = SkpFile::from_buffer(builder->to_bytes()).parse();
  ASSERT_EQ(model.root().dimensions.size(), std::size(samples));
  ASSERT_EQ(model.definitions.size(), 1u);
  ASSERT_EQ(model.definitions.begin()->second.dimensions.size(), std::size(samples));
  for (const auto* dimensions :
       {&model.root().dimensions, &model.definitions.begin()->second.dimensions}) {
    for (size_t i = 0; i < std::size(samples); ++i) {
      const auto& dim = (*dimensions)[i];
      expect_point(dim.a, samples[i].a);
      expect_point(dim.b, samples[i].b);
      expect_point(dim.offset_vector, samples[i].expected);
    }
  }
}

TEST(LegacyDimensionGeometry, InvalidVectorDimensionDoesNotCorruptFollowingRecords) {
  auto builder = create();
  auto& definition = builder->add_component_definition("Dimensions");
  for (double bad :
       {std::numeric_limits<double>::infinity(), std::numeric_limits<double>::quiet_NaN()}) {
    EXPECT_THROW(definition.add_dimension(kA, kB, Point3{bad, 0, 0}), SkpWriteError);
    EXPECT_THROW(builder->add_dimension(Point3{bad, 0, 0}, kB, Point3{0, 0, 1}), SkpWriteError);
  }
  EXPECT_THROW(definition.add_dimension(kA, kA, Point3{0, 0, 1}), SkpWriteError);
  definition.add_dimension(kA, kB, Point3{0, 0, 2});
  definition.close();
  builder->add_instance(definition);
  builder->add_dimension(kA, kB, Point3{0, 0, 3});
  const auto model = SkpFile::from_buffer(builder->to_bytes()).parse();
  ASSERT_EQ(model.root().dimensions.size(), 1u);
  ASSERT_EQ(model.definitions.size(), 1u);
  ASSERT_EQ(model.definitions.begin()->second.dimensions.size(), 1u);
  expect_point(model.root().dimensions[0].offset_vector, {0, 0, 3});
  expect_point(model.definitions.begin()->second.dimensions[0].offset_vector, {0, 0, 2});
}

void patch_attached(ByteBuffer& bytes, double marker_x, uint32_t conn_kind, Point3 params,
                    const ByteBuffer& target_ref, const std::vector<ByteBuffer>& path_refs) {
  const auto needle = test::concat({connection({marker_x, 0, 0}), {0, 0, 0, 0}, u32(0), u32(0)});
  const auto at = locate(bytes, needle);
  ByteBuffer repl = test::concat({u32(conn_kind),
                                  u32(4),
                                  point_bytes(params),
                                  target_ref,
                                  {0, 0},
                                  u32(static_cast<uint32_t>(path_refs.size()))});
  for (const auto& pr : path_refs) repl.insert(repl.end(), pr.begin(), pr.end());
  const auto z = u32(0);
  repl.insert(repl.end(), z.begin(), z.end());
  bytes.erase(bytes.begin() + static_cast<std::ptrdiff_t>(at),
              bytes.begin() + static_cast<std::ptrdiff_t>(at + needle.size()));
  bytes.insert(bytes.begin() + static_cast<std::ptrdiff_t>(at), repl.begin(), repl.end());
}

TEST(LegacyDimensionGeometry, ComponentAttachedDimensionPathsResolveInOwnerSpace) {
  auto b = create();
  auto& d_left = b->add_component_definition("LeftPost");
  d_left.add_polyline({{1, 2, 3}, {11, 22, 33}});
  d_left.close();

  auto& d_right = b->add_component_definition("RightPost");
  d_right.add_polyline({{2, 4, 6}, {7, 9, 11}});
  d_right.close();

  auto& d_inner = b->add_component_definition("InnerBlock");
  d_inner.add_polyline({{1, 1, 1}, {5, 7, 9}});
  d_inner.close();

  auto& d_outer = b->add_component_definition("OuterFrame");
  d_outer.add_polyline({{0, 0, 0}, {20, 0, 0}});
  {
    InstanceOptions opts;
    opts.name = "inner_inst";
    opts.translation = {10, 20, 5};
    opts.matrix3x3 = Matrix3x3{2, 0, 0, 0, 0, -1, 0, 1, 0};
    d_outer.add_instance(d_inner, opts);
  }
  {
    DimensionOptions opts;
    opts.text = "outer_to_inner";
    d_outer.add_dimension({1001, 0, 0}, {1002, 0, 0}, Point3{0, 0, 5}, opts);
    opts.text = "outer_own_to_inner";
    d_outer.add_dimension({1003, 0, 0}, {1004, 0, 0}, Point3{0, 0, 5}, opts);
  }
  d_outer.close();

  auto& d_mir = b->add_component_definition("MirrorPlate");
  d_mir.add_face({{1, 2, 3}, {11, 2, 3}, {11, 12, 3}, {1, 12, 3}});
  d_mir.add_construction_point({4, 5, 6});
  d_mir.add_construction_line({1, 2, 3}, Point3{11, 2, 3});
  d_mir.close();

  constexpr double kPi = 3.14159265358979323846;
  const double c30 = std::cos(kPi / 6.0);
  const double s30 = std::sin(kPi / 6.0);
  {
    GroupOptions gopts;
    gopts.name = "PanelGroup";
    gopts.translation = {20, -30, 10};
    gopts.matrix3x3 = Matrix3x3{c30, 0, s30, 0, 1, 0, -s30, 0, c30};
    auto& grp = b->add_group(gopts);
    grp.add_polyline({{3, 4, 5}, {13, 14, 15}});
    grp.close();
  }

  {
    InstanceOptions opts;
    opts.name = "left_inst";
    opts.translation = {100, 200, 30};
    opts.matrix3x3 = Matrix3x3{0, -1, 0, 1, 0, 0, 0, 0, 1};
    b->add_instance(d_left, opts);
  }
  {
    InstanceOptions opts;
    opts.name = "right_inst";
    opts.translation = {300, -100, 40};
    opts.matrix3x3 = Matrix3x3{-1, 0, 0, 0, -1, 0, 0, 0, 1};
    b->add_instance(d_right, opts);
  }
  const double c45 = std::cos(kPi / 4.0);
  const double s45 = std::sin(kPi / 4.0);
  {
    InstanceOptions opts;
    opts.name = "outer_inst";
    opts.translation = {-50, 40, 15};
    opts.matrix3x3 = Matrix3x3{c45, -s45, 0, s45, c45, 0, 0, 0, 1};
    b->add_instance(d_outer, opts);
  }
  {
    InstanceOptions opts;
    opts.name = "mirror_inst";
    opts.translation = {50, -20, 5};
    opts.matrix3x3 = Matrix3x3{-2, 0, 0, 0, 3, 0, 0, 0, 0.5};
    b->add_instance(d_mir, opts);
  }
  {
    InstanceOptions opts;
    opts.name = "uscale_inst";
    opts.translation = {10, 20, 30};
    b->add_instance(d_mir, opts);
  }

  const std::vector<std::tuple<const char*, double, double>> specs = {
      {"root_component", 2001, 2002},       {"root_nested_2lvl", 2003, 2004},
      {"root_group", 2005, 2006},           {"root_mirrored_scaled", 2007, 2008},
      {"root_uniform_scale", 2009, 2010},   {"root_two_components", 2011, 2012},
      {"root_mixed_free_comp", 2013, 2014}, {"root_edge_mid_and_param", 2015, 2016},
      {"root_guide_and_face", 2017, 2018},  {"root_bad_path", 2019, 2020},
  };
  for (const auto& [label, x1, x2] : specs) {
    DimensionOptions opts;
    opts.text = label;
    b->add_dimension({x1, 0, 0}, {x2, 0, 0}, Point3{0, 0, 5}, opts);
  }
  b->add_construction_point({101, 102, 103});

  auto bytes = b->to_bytes();
  const auto xf_at = locate(bytes, test::f64s({10, 20, 30, 1}));
  const auto scale_bytes = test::f64s({2.5});
  std::copy(scale_bytes.begin(), scale_bytes.end(),
            bytes.begin() + static_cast<std::ptrdiff_t>(xf_at + 24));

  constexpr uint32_t e_left = 16, v_left1 = 18, v_left2 = 19, v_right2 = 28, v_in1 = 35, v_in2 = 36,
                     v_out2 = 44, inst_inner = 46, v_mir1 = 59, v_mir2 = 60, v_mir3 = 62,
                     face_mir = 67, cpoint_mir = 76, cline_mir = 78, v_grp1 = 85, v_grp2 = 86,
                     inst_grp = 90, inst_left = 91, inst_right = 93, inst_outer = 95,
                     inst_mirror = 97, inst_uscale = 99;

  patch_attached(bytes, 1001, 2, {0, 0, 0}, ref(v_in1), {ref(inst_inner)});
  patch_attached(bytes, 1002, 2, {0, 0, 0}, ref(v_in2), {ref(inst_inner)});
  patch_attached(bytes, 1003, 2, {0, 0, 0}, ref(v_out2), {});
  patch_attached(bytes, 1004, 2, {0, 0, 0}, ref(v_in2), {ref(inst_inner)});

  patch_attached(bytes, 2001, 2, {0, 0, 0}, ref(v_left1), {ref(inst_left)});
  patch_attached(bytes, 2002, 2, {0, 0, 0}, ref(v_left2), {ref(inst_left)});
  patch_attached(bytes, 2003, 2, {0, 0, 0}, ref(v_in1), {ref(inst_outer), ref(inst_inner)});
  patch_attached(bytes, 2004, 2, {0, 0, 0}, ref(v_in2), {ref(inst_outer), ref(inst_inner)});
  patch_attached(bytes, 2005, 2, {0, 0, 0}, ref(v_grp1), {ref(inst_grp)});
  patch_attached(bytes, 2006, 2, {0, 0, 0}, ref(v_grp2), {ref(inst_grp)});
  patch_attached(bytes, 2007, 2, {0, 0, 0}, ref(v_mir1), {ref(inst_mirror)});
  patch_attached(bytes, 2008, 2, {0, 0, 0}, ref(v_mir3), {ref(inst_mirror)});
  patch_attached(bytes, 2009, 2, {0, 0, 0}, ref(v_mir1), {ref(inst_uscale)});
  patch_attached(bytes, 2010, 2, {0, 0, 0}, ref(v_mir3), {ref(inst_uscale)});
  patch_attached(bytes, 2011, 2, {0, 0, 0}, ref(v_left1), {ref(inst_left)});
  patch_attached(bytes, 2012, 2, {0, 0, 0}, ref(v_right2), {ref(inst_right)});
  patch_attached(bytes, 2013, 1, {7, 8, 9}, {0, 0}, {});
  patch_attached(bytes, 2014, 2, {0, 0, 0}, ref(v_left2), {ref(inst_left)});
  patch_attached(bytes, 2015, 4, {0, 0, 0}, ref(e_left), {ref(inst_left)});
  patch_attached(bytes, 2016, 5, {0.25, 0, 0}, ref(e_left), {ref(inst_left)});
  patch_attached(bytes, 2017, 3, {0, 0, 0}, ref(cpoint_mir), {ref(inst_uscale)});
  patch_attached(bytes, 2018, 7, {0.2, 0.7, 0}, ref(face_mir), {ref(inst_uscale)});
  patch_attached(bytes, 2019, 2, {0, 0, 0}, ref(v_mir2), {ref(9999, true)});
  patch_attached(bytes, 2020, 6, {3, 0, 0}, ref(cline_mir), {ref(inst_uscale)});

  const auto model = SkpFile::from_buffer(bytes).parse();
  expect_tail(model);
  std::map<std::string, const Dimension*> by_text;
  for (const auto& d : model.root().dimensions) by_text[d.text] = &d;

  expect_point(by_text["root_component"]->a, {98, 201, 33});
  expect_point(by_text["root_component"]->b, {78, 211, 63});

  const double s2 = std::sqrt(2.0) / 2.0;
  expect_point(by_text["root_nested_2lvl"]->a, {-50 - 7 * s2, 40 + 31 * s2, 21});
  expect_point(by_text["root_nested_2lvl"]->b, {-50 + 9 * s2, 40 + 31 * s2, 27});

  expect_point(by_text["root_group"]->a, {20 + 3 * c30 + 5 * s30, -26, 10 - 3 * s30 + 5 * c30});
  expect_point(by_text["root_group"]->b, {20 + 13 * c30 + 15 * s30, -16, 10 - 13 * s30 + 15 * c30});

  expect_point(by_text["root_mirrored_scaled"]->a, {48, -14, 6.5});
  expect_point(by_text["root_mirrored_scaled"]->b, {28, 16, 6.5});

  expect_point(by_text["root_uniform_scale"]->a, {27.5, 55, 82.5});
  expect_point(by_text["root_uniform_scale"]->b, {52.5, 80, 82.5});

  expect_point(by_text["root_two_components"]->a, {98, 201, 33});
  expect_point(by_text["root_two_components"]->b, {293, -109, 51});

  expect_point(by_text["root_mixed_free_comp"]->a, {7, 8, 9});
  expect_point(by_text["root_mixed_free_comp"]->b, {78, 211, 63});

  expect_point(by_text["root_edge_mid_and_param"]->a, {88, 206, 48});
  expect_point(by_text["root_edge_mid_and_param"]->b, {93, 203.5, 40.5});

  expect_point(by_text["root_guide_and_face"]->a, {35, 62.5, 90});
  expect_point(by_text["root_guide_and_face"]->b, {32.5, 72.5, 82.5});

  EXPECT_FALSE(by_text["root_bad_path"]->a.has_value());
  expect_point(by_text["root_bad_path"]->b, {35, 55, 82.5});

  const Definition* outer_def = nullptr;
  for (const auto& [_, def] : model.definitions) {
    if (def.name == "OuterFrame") outer_def = &def;
  }
  ASSERT_NE(outer_def, nullptr);
  std::map<std::string, const Dimension*> outer_by_text;
  for (const auto& d : outer_def->dimensions) outer_by_text[d.text] = &d;
  expect_point(outer_by_text["outer_to_inner"]->a, {12, 19, 6});
  expect_point(outer_by_text["outer_to_inner"]->b, {20, 11, 12});
  expect_point(outer_by_text["outer_own_to_inner"]->a, {20, 0, 0});
  expect_point(outer_by_text["outer_own_to_inner"]->b, {20, 11, 12});
}

TEST(LegacyDimensionGeometry, CapillaQuirozClassicDimensionsAllResolve) {
  const auto model = SkpFile::from_buffer(test::read_fixture("capilla_quiroz_v17.skp")).parse();
  ASSERT_EQ(model.root().dimensions.size(), 28u);
  int unresolved = 0;
  for (const auto& d : model.root().dimensions) {
    if (!d.a || !d.b) ++unresolved;
  }
  EXPECT_EQ(unresolved, 0);
  const Point3 expected_mid{-312.4080734876256, 19.749055477327147, 39.179562728371565};
  expect_point(model.root().dimensions[12].b, expected_mid);
  expect_point(model.root().dimensions[13].a, expected_mid);
}

TEST(LegacyDimensionGeometry, CapillaQuirozConstrainedDimensionsMeasureTheirSpan) {
  // SketchUp 2017 stores plane-X (1) and plane-Y (2) constrained dimensions; Y is normal x X.
  const auto model = SkpFile::from_buffer(test::read_fixture("capilla_quiroz_v17.skp")).parse();
  int counts[3] = {};
  for (const auto& d : model.root().dimensions) {
    ASSERT_GE(d.axis, 0);
    ASSERT_LE(d.axis, 2);
    ++counts[d.axis];
    if (d.axis == 0) {
      EXPECT_FALSE(d.axis_direction);
      continue;
    }
    ASSERT_TRUE(d.axis_direction);
    if (!d.a || !d.b) continue;
    const Vec3 span{(*d.b)[0] - (*d.a)[0], (*d.b)[1] - (*d.a)[1], (*d.b)[2] - (*d.a)[2]};
    const double length = std::hypot(span[0], span[1], span[2]);
    const auto& m = *d.axis_direction;
    EXPECT_NEAR(std::hypot(m[0], m[1], m[2]), 1.0, 1e-9);
    EXPECT_NEAR(std::abs(span[0] * m[0] + span[1] * m[1] + span[2] * m[2]), length, 1e-6);
  }
  EXPECT_EQ(counts[0], 6);
  EXPECT_EQ(counts[1], 11);
  EXPECT_EQ(counts[2], 11);
}

}  // namespace
}  // namespace openskp
