#include <cmath>
#include <filesystem>
#include <fstream>
#include <functional>
#include <gtest/gtest.h>
#include <limits>
#include <string>
#include <vector>

#include "openskp/create.hpp"

namespace {

using namespace openskp;

const std::vector<Point3> kSquare = {
    {0.0, 0.0, 0.0},
    {10.0, 0.0, 0.0},
    {10.0, 10.0, 0.0},
    {0.0, 10.0, 0.0},
};

const std::string kGuid = "00000000-0000-4000-8000-000000000844";

// 1x1 PNG, enough for the writer's magic-byte check.
const ByteBuffer kPng = {
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48,
    0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00,
    0x00, 0x90, 0x77, 0x53, 0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78,
    0x9C, 0x63, 0xF8, 0xCF, 0xC0, 0x00, 0x00, 0x03, 0x01, 0x01, 0x00, 0xC9, 0xFE, 0x92,
    0xEF, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
};

struct GeometryCase {
  std::string label;
  std::function<void(SkpBuilder&)> root_call;
  std::function<void(ComponentDefinitionBuilder&)> def_call;
};

std::vector<GeometryCase> geometry_cases(double bad) {
  std::vector<Point3> face3 = {{0.0, 0.0, 0.0}, {bad, 0.0, 0.0}, {1.0, 1.0, 0.0}};
  std::vector<Point3> face4 = {
      {0.0, 0.0, 0.0}, {10.0, 0.0, 0.0}, {10.0, bad, 0.0}, {0.0, 10.0, 0.0}};
  FaceOptions auto_tri;
  auto_tri.auto_triangulate = true;
  FaceOptions with_hole;
  with_hole.holes = {{{2.0, 2.0, 0.0}, {4.0, 2.0, bad}, {4.0, 4.0, 0.0}}};
  std::vector<Point3> poly = {{0.0, 0.0, 0.0}, {0.0, bad, 0.0}};

  return {
      {"face point", [=](SkpBuilder& b) { b.add_face(face3); },
       [=](ComponentDefinitionBuilder& d) { d.add_face(face3); }},
      {"face point, 4 points", [=](SkpBuilder& b) { b.add_face(face4); },
       [=](ComponentDefinitionBuilder& d) { d.add_face(face4); }},
      {"face point, auto_triangulate", [=](SkpBuilder& b) { b.add_face(face3, auto_tri); },
       [=](ComponentDefinitionBuilder& d) { d.add_face(face3, auto_tri); }},
      {"hole point", [=](SkpBuilder& b) { b.add_face(kSquare, with_hole); },
       [=](ComponentDefinitionBuilder& d) { d.add_face(kSquare, with_hole); }},
      {"polyline point", [=](SkpBuilder& b) { b.add_polyline(poly); },
       [=](ComponentDefinitionBuilder& d) { d.add_polyline(poly); }},
      {"circle center", [=](SkpBuilder& b) { b.add_circle({bad, 0.0, 0.0}, {0.0, 0.0, 1.0}, 5.0); },
       [=](ComponentDefinitionBuilder& d) { d.add_circle({bad, 0.0, 0.0}, {0.0, 0.0, 1.0}, 5.0); }},
      {"circle normal", [=](SkpBuilder& b) { b.add_circle({0.0, 0.0, 0.0}, {0.0, bad, 1.0}, 5.0); },
       [=](ComponentDefinitionBuilder& d) { d.add_circle({0.0, 0.0, 0.0}, {0.0, bad, 1.0}, 5.0); }},
      {"circle radius", [=](SkpBuilder& b) { b.add_circle({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, bad); },
       [=](ComponentDefinitionBuilder& d) { d.add_circle({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, bad); }},
      {"arc center",
       [=](SkpBuilder& b) { b.add_arc({0.0, 0.0, bad}, {0.0, 0.0, 1.0}, 5.0, 0.0, 1.0); },
       [=](ComponentDefinitionBuilder& d) {
         d.add_arc({0.0, 0.0, bad}, {0.0, 0.0, 1.0}, 5.0, 0.0, 1.0);
       }},
      {"arc normal",
       [=](SkpBuilder& b) { b.add_arc({0.0, 0.0, 0.0}, {bad, 0.0, 1.0}, 5.0, 0.0, 1.0); },
       [=](ComponentDefinitionBuilder& d) {
         d.add_arc({0.0, 0.0, 0.0}, {bad, 0.0, 1.0}, 5.0, 0.0, 1.0);
       }},
      {"arc radius",
       [=](SkpBuilder& b) { b.add_arc({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, bad, 0.0, 1.0); },
       [=](ComponentDefinitionBuilder& d) {
         d.add_arc({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, bad, 0.0, 1.0);
       }},
      {"arc start_angle",
       [=](SkpBuilder& b) { b.add_arc({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, 5.0, bad, 1.0); },
       [=](ComponentDefinitionBuilder& d) {
         d.add_arc({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, 5.0, bad, 1.0);
       }},
      {"arc end_angle",
       [=](SkpBuilder& b) { b.add_arc({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, 5.0, 0.0, bad); },
       [=](ComponentDefinitionBuilder& d) {
         d.add_arc({0.0, 0.0, 0.0}, {0.0, 0.0, 1.0}, 5.0, 0.0, bad);
       }},
  };
}

template <typename Fn>
void expect_write_error_contains(Fn&& fn, const std::string& needle, const std::string& ctx) {
  try {
    fn();
    FAIL() << "expected SkpWriteError (" << ctx << ")";
  } catch (const SkpWriteError& e) {
    EXPECT_NE(std::string(e.what()).find(needle), std::string::npos)
        << ctx << ": got '" << e.what() << "', expected '" << needle << "'";
  }
}

TEST(CreateNonFinite, RejectsNonFiniteGeometry) {
  const double bads[] = {
      std::numeric_limits<double>::quiet_NaN(),
      std::numeric_limits<double>::infinity(),
      -std::numeric_limits<double>::infinity(),
  };
  for (double bad : bads) {
    for (const auto& gc : geometry_cases(bad)) {
      const bool neg_radius =
          gc.label.size() >= 6 && gc.label.substr(gc.label.size() - 6) == "radius" && bad < 0.0;
      const std::string expected = neg_radius ? "positive" : "finite";

      expect_write_error_contains(
          [&] {
            auto b = create();
            gc.root_call(*b);
          },
          expected, "root " + gc.label);

      expect_write_error_contains(
          [&] {
            auto b = create();
            auto& part = b->add_component_definition("Part");
            gc.def_call(part);
          },
          expected, "def " + gc.label);
    }
  }
}

TEST(CreateNonFinite, RejectsNonFinitePlacements) {
  const auto tmp = std::filesystem::temp_directory_path() / "openskp_cpp_nf_img.png";
  {
    std::ofstream out(tmp, std::ios::binary);
    out.write(reinterpret_cast<const char*>(kPng.data()),
              static_cast<std::streamsize>(kPng.size()));
  }

  const double bads[] = {
      std::numeric_limits<double>::quiet_NaN(),
      std::numeric_limits<double>::infinity(),
      -std::numeric_limits<double>::infinity(),
  };

  struct PlacementSpec {
    Point3 translation{0.0, 0.0, 0.0};
    std::optional<Matrix3x3> matrix3x3;
    std::optional<Rotation> rotation;
  };

  for (double bad : bads) {
    std::vector<PlacementSpec> specs(4);
    specs[0].translation = {bad, 0.0, 0.0};
    specs[1].matrix3x3 = Matrix3x3{1.0, 0.0, 0.0, 0.0, bad, 0.0, 0.0, 0.0, 1.0};
    specs[2].rotation = Rotation{{0.0, bad, 1.0}, 0.5};
    specs[3].rotation = Rotation{{0.0, 0.0, 1.0}, bad};

    for (const auto& sp : specs) {
      InstanceOptions iopt;
      iopt.translation = sp.translation;
      iopt.matrix3x3 = sp.matrix3x3;
      iopt.rotation = sp.rotation;

      GroupInstanceOptions giopt;
      giopt.translation = sp.translation;
      giopt.matrix3x3 = sp.matrix3x3;
      giopt.rotation = sp.rotation;

      GroupOptions gopt;
      gopt.name = "Table";
      gopt.translation = sp.translation;
      gopt.matrix3x3 = sp.matrix3x3;
      gopt.rotation = sp.rotation;

      ImageOptions imgopt;
      imgopt.translation = sp.translation;
      imgopt.matrix3x3 = sp.matrix3x3;
      imgopt.rotation = sp.rotation;

      expect_write_error_contains(
          [&] {
            auto b = create();
            auto& p = b->add_component_definition("Part");
            p.add_face(kSquare);
            p.close();
            b->add_instance(p, iopt);
          },
          "finite", "root add_instance");

      expect_write_error_contains(
          [&] {
            auto b = create();
            auto& p = b->add_component_definition("Part");
            p.add_face(kSquare);
            p.close();
            b->add_group_instance(p, giopt);
          },
          "finite", "root add_group_instance");

      expect_write_error_contains(
          [&] {
            auto b = create();
            auto& p = b->add_component_definition("Part");
            p.add_face(kSquare);
            p.close();
            auto& a = b->add_component_definition("Assembly");
            a.add_instance(p, iopt);
          },
          "finite", "def add_instance");

      expect_write_error_contains(
          [&] {
            auto b = create();
            auto& p = b->add_component_definition("Part");
            p.add_face(kSquare);
            p.close();
            auto& a = b->add_component_definition("Assembly");
            a.add_group_instance(p, giopt);
          },
          "finite", "def add_group_instance");

      expect_write_error_contains(
          [&] {
            auto b = create();
            b->add_group(gopt);
          },
          "finite", "add_group");

      expect_write_error_contains(
          [&] {
            auto b = create();
            b->add_image(tmp, 10.0, 10.0, imgopt);
          },
          "finite", "add_image");
    }
  }
  std::error_code ec;
  std::filesystem::remove(tmp, ec);
}

TEST(CreateNonFinite, RejectsNonFiniteMaterialOpacity) {
  const double bads[] = {
      std::numeric_limits<double>::quiet_NaN(),
      std::numeric_limits<double>::infinity(),
      -std::numeric_limits<double>::infinity(),
  };
  for (double bad : bads) {
    expect_write_error_contains(
        [&] {
          auto b = create();
          b->add_material("Red", Color4{255, 0, 0, 255}, bad);
        },
        "opacity must be finite", "add_material");

    expect_write_error_contains(
        [&] {
          auto b = create();
          TextureMaterialOptions opts;
          opts.transparency = bad;
          b->add_texture_material_bytes("Tex", kPng, opts);
        },
        "opacity must be finite", "add_texture_material_bytes");
  }
}

TEST(CreateNonFinite, RejectedCallsLeaveBuilderUsable) {
  const double nan = std::numeric_limits<double>::quiet_NaN();
  auto builder = create();
  builder->set_guid(kGuid);
  int red = builder->add_material("Red", Color4{255, 0, 0, 255}, 0.5);
  EXPECT_THROW(builder->add_material("Bad", Color4{0, 255, 0, 255}, nan), SkpWriteError);
  FaceOptions fopt;
  fopt.material = red;
  builder->add_face(kSquare, fopt);
  for (const auto& gc : geometry_cases(nan)) {
    EXPECT_THROW(gc.root_call(*builder), SkpWriteError) << gc.label;
  }

  auto reference = create();
  reference->set_guid(kGuid);
  int ref_red = reference->add_material("Red", Color4{255, 0, 0, 255}, 0.5);
  FaceOptions rfopt;
  rfopt.material = ref_red;
  reference->add_face(kSquare, rfopt);
  EXPECT_EQ(builder->to_bytes(), reference->to_bytes());
}

}  // namespace
