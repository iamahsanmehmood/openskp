#include <algorithm>
#include <array>
#include <cmath>
#include <gtest/gtest.h>
#include <vector>

#include <openskp/openskp.hpp>

namespace openskp {
namespace {

bool is_axis_normal(float nx, float ny, float nz) {
  constexpr std::array<std::array<float, 3>, 6> kAxes = {{
      {1.0f, 0.0f, 0.0f},
      {-1.0f, 0.0f, 0.0f},
      {0.0f, 1.0f, 0.0f},
      {0.0f, -1.0f, 0.0f},
      {0.0f, 0.0f, 1.0f},
      {0.0f, 0.0f, -1.0f},
  }};
  return std::any_of(kAxes.begin(), kAxes.end(), [&](const auto& a) {
    return std::abs(nx - a[0]) < 1e-5f && std::abs(ny - a[1]) < 1e-5f &&
           std::abs(nz - a[2]) < 1e-5f;
  });
}

ByteBuffer build_plain_box_bytes() {
  auto b = create();
  const int mat = b->add_material("Box", Color3{200, 200, 200});
  FaceOptions opts;
  opts.material = mat;
  opts.back_material = mat;
  b->add_face({{0, 0, 0}, {0, 10, 0}, {10, 10, 0}, {10, 0, 0}}, opts);
  b->add_face({{0, 0, 10}, {10, 0, 10}, {10, 10, 10}, {0, 10, 10}}, opts);
  b->add_face({{0, 0, 0}, {10, 0, 0}, {10, 0, 10}, {0, 0, 10}}, opts);
  b->add_face({{0, 10, 0}, {0, 10, 10}, {10, 10, 10}, {10, 10, 0}}, opts);
  b->add_face({{0, 0, 0}, {0, 0, 10}, {0, 10, 10}, {0, 10, 0}}, opts);
  b->add_face({{10, 0, 0}, {10, 10, 0}, {10, 10, 10}, {10, 0, 10}}, opts);
  return b->to_bytes();
}

ByteBuffer build_right_angle_triangles_bytes() {
  auto b = create();
  const int mat = b->add_material("Corner", Color3{200, 200, 200});
  FaceOptions opts;
  opts.material = mat;
  opts.back_material = mat;
  // Face A in XY plane (+Z normal -> glTF +Y) and Face B in XZ plane (-Y normal -> glTF +Z).
  b->add_face({{0, 0, 0}, {10, 0, 0}, {0, 10, 0}}, opts);
  b->add_face({{0, 0, 0}, {10, 0, 0}, {0, 0, 10}}, opts);
  return b->to_bytes();
}

TEST(HardEdgeNormals, PlainBoxAtOriginHas24VerticesWithFaceNormals) {
  const ByteBuffer bytes = build_plain_box_bytes();

  const Scene baked = SkpFile::from_buffer(bytes).build_scene();
  ASSERT_EQ(baked.glb_primitives.size(), 1u);
  const auto& bp = baked.glb_primitives[0];
  EXPECT_EQ(bp.positions.size() / 3, 24u);
  for (std::size_t i = 0; i < bp.normals.size(); i += 3) {
    EXPECT_TRUE(is_axis_normal(bp.normals[i], bp.normals[i + 1], bp.normals[i + 2]));
  }

  const InstancedScene inst = SkpFile::from_buffer(bytes).build_instanced_scene();
  ASSERT_EQ(inst.mesh_resources.size(), 1u);
  ASSERT_EQ(inst.mesh_resources[0].primitives.size(), 1u);
  const auto& ip = inst.mesh_resources[0].primitives[0];
  EXPECT_EQ(ip.positions.size() / 3, 24u);
  for (std::size_t i = 0; i < ip.normals.size(); i += 3) {
    EXPECT_TRUE(is_axis_normal(ip.normals[i], ip.normals[i + 1], ip.normals[i + 2]));
  }
}

TEST(HardEdgeNormals, TwoRightAngleTrianglesAtOriginSplitInto6Vertices) {
  const ByteBuffer bytes = build_right_angle_triangles_bytes();

  auto check_prim = [](const std::vector<float>& positions, const std::vector<float>& normals) {
    ASSERT_EQ(positions.size() / 3, 6u);
    std::vector<std::array<float, 3>> origin_normals;
    for (std::size_t i = 0; i < positions.size(); i += 3) {
      if (std::abs(positions[i]) < 1e-6f && std::abs(positions[i + 1]) < 1e-6f &&
          std::abs(positions[i + 2]) < 1e-6f) {
        origin_normals.push_back({normals[i], normals[i + 1], normals[i + 2]});
      }
    }
    ASSERT_EQ(origin_normals.size(), 2u);
    const bool has_up =
        std::any_of(origin_normals.begin(), origin_normals.end(), [](const auto& n) {
          return std::abs(n[0]) < 1e-5f && std::abs(n[1] - 1.0f) < 1e-5f && std::abs(n[2]) < 1e-5f;
        });
    const bool has_forward =
        std::any_of(origin_normals.begin(), origin_normals.end(), [](const auto& n) {
          return std::abs(n[0]) < 1e-5f && std::abs(n[1]) < 1e-5f && std::abs(n[2] - 1.0f) < 1e-5f;
        });
    EXPECT_TRUE(has_up);
    EXPECT_TRUE(has_forward);
  };

  const Scene baked = SkpFile::from_buffer(bytes).build_scene();
  ASSERT_EQ(baked.glb_primitives.size(), 1u);
  check_prim(baked.glb_primitives[0].positions, baked.glb_primitives[0].normals);

  const InstancedScene inst = SkpFile::from_buffer(bytes).build_instanced_scene();
  ASSERT_EQ(inst.mesh_resources.size(), 1u);
  ASSERT_EQ(inst.mesh_resources[0].primitives.size(), 1u);
  check_prim(inst.mesh_resources[0].primitives[0].positions,
             inst.mesh_resources[0].primitives[0].normals);
}

TEST(HardEdgeNormals, CoplanarFacesStillShareVertices) {
  auto b = create();
  const int mat = b->add_material("Flat", Color3{200, 200, 200});
  FaceOptions opts;
  opts.material = mat;
  opts.back_material = mat;
  b->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}}, opts);
  b->add_face({{0, 0, 0}, {10, 10, 0}, {0, 10, 0}}, opts);
  const ByteBuffer bytes = b->to_bytes();

  EXPECT_EQ(SkpFile::from_buffer(bytes).build_scene().glb_primitives[0].positions.size() / 3, 4u);
  EXPECT_EQ(SkpFile::from_buffer(bytes)
                    .build_instanced_scene()
                    .mesh_resources[0]
                    .primitives[0]
                    .positions.size() /
                3,
            4u);
}

}  // namespace
}  // namespace openskp
