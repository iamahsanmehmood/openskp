#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <gtest/gtest.h>
#include <limits>
#include <map>
#include <regex>
#include <sstream>
#include <string>
#include <vector>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

#if OPENSKP_ENABLE_GLTF
#define TINYGLTF_NO_STB_IMAGE
#define TINYGLTF_NO_STB_IMAGE_WRITE
#include <tiny_gltf.h>
#endif

#if OPENSKP_ENABLE_FRAGMENTS
#include <openskp/fragments_export.hpp>
#endif

namespace openskp {
namespace {

constexpr double kInchesPerMetre = 1.0 / 0.0254;
constexpr double kBoxWIn = 10.0;     // 254 mm
constexpr double kBoxDIn = 20.0;     // 508 mm
constexpr double kBoxHIn = 10.0;     // 254 mm
constexpr double kFarM = 3000000.0;  // 3,000 km

template <typename AddFace>
void add_box_faces(AddFace&& add_face, double x0, double y0, double z0, double dx, double dy,
                   double dz) {
  const double x1 = x0 + dx, y1 = y0 + dy, z1 = z0 + dz;
  add_face(std::vector<Point3>{{x0, y0, z0}, {x0, y1, z0}, {x1, y1, z0}, {x1, y0, z0}});
  add_face(std::vector<Point3>{{x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}, {x0, y1, z1}});
  add_face(std::vector<Point3>{{x0, y0, z0}, {x1, y0, z0}, {x1, y0, z1}, {x0, y0, z1}});
  add_face(std::vector<Point3>{{x0, y1, z0}, {x0, y1, z1}, {x1, y1, z1}, {x1, y1, z0}});
  add_face(std::vector<Point3>{{x0, y0, z0}, {x0, y0, z1}, {x0, y1, z1}, {x0, y1, z0}});
  add_face(std::vector<Point3>{{x1, y0, z0}, {x1, y1, z0}, {x1, y1, z1}, {x1, y0, z1}});
}

ByteBuffer make_box_skp(double offset_x_metres) {
  auto b = create();
  const double off_in = offset_x_metres * kInchesPerMetre;
  auto& def = b->add_component_definition("Box");
  add_box_faces([&](const std::vector<Point3>& pts) { def.add_face(pts); }, 0, 0, 0, kBoxWIn,
                kBoxDIn, kBoxHIn);
  def.close();
  InstanceOptions opts;
  opts.name = "Box1";
  opts.translation = {off_in, 0.0, 0.0};
  b->add_instance(def, opts);
  return b->to_bytes();
}

std::array<double, 16> mul4_test(const std::array<double, 16>& a, const std::array<double, 16>& b) {
  std::array<double, 16> out{};
  for (int col = 0; col < 4; ++col) {
    for (int row = 0; row < 4; ++row) {
      double s = 0.0;
      for (int k = 0; k < 4; ++k) s += a[k * 4 + row] * b[col * 4 + k];
      out[col * 4 + row] = s;
    }
  }
  return out;
}

std::array<double, 3> transform_pt(const std::array<double, 16>& m, double x, double y, double z) {
  return {
      m[0] * x + m[4] * y + m[8] * z + m[12],
      m[1] * x + m[5] * y + m[9] * z + m[13],
      m[2] * x + m[6] * y + m[10] * z + m[14],
  };
}

constexpr std::array<double, 16> kIdentityMat{
    1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
};

struct BoundsPair {
  std::array<double, 3> lo{std::numeric_limits<double>::infinity(),
                           std::numeric_limits<double>::infinity(),
                           std::numeric_limits<double>::infinity()};
  std::array<double, 3> hi{-std::numeric_limits<double>::infinity(),
                           -std::numeric_limits<double>::infinity(),
                           -std::numeric_limits<double>::infinity()};
};

std::map<std::string, BoundsPair> instanced_world_bounds_by_name(const InstancedScene& scene) {
  std::map<std::string, const InstancedMeshResource*> res_by_id;
  for (const auto& r : scene.mesh_resources) res_by_id[r.id] = &r;

  std::map<std::string, BoundsPair> out;
  std::function<void(const InstancedNode&, const std::array<double, 16>&)> walk =
      [&](const InstancedNode& node, const std::array<double, 16>& parent) {
        const auto world = mul4_test(parent, node.matrix);
        if (node.mesh_resource_id) {
          auto it = res_by_id.find(*node.mesh_resource_id);
          if (it != res_by_id.end()) {
            BoundsPair bp;
            for (const auto& p : it->second->primitives) {
              for (std::size_t i = 0; i + 2 < p.positions.size(); i += 3) {
                auto pt =
                    transform_pt(world, p.positions[i], p.positions[i + 1], p.positions[i + 2]);
                for (int k = 0; k < 3; ++k) {
                  if (pt[k] < bp.lo[k]) bp.lo[k] = pt[k];
                  if (pt[k] > bp.hi[k]) bp.hi[k] = pt[k];
                }
              }
            }
            out[node.name] = bp;
          }
        }
        for (const auto& ch : node.children) walk(ch, world);
      };
  walk(scene.scene_hierarchy, kIdentityMat);
  return out;
}

#if OPENSKP_ENABLE_FRAGMENTS
std::map<std::string, BoundsPair> fragments_world_bounds_by_name(const InstancedScene& scene) {
  std::map<std::string, const InstancedMeshResource*> res_by_id;
  for (const auto& r : scene.mesh_resources) res_by_id[r.id] = &r;

  std::map<std::string, BoundsPair> out;
  std::function<void(const InstancedNode&)> walk = [&](const InstancedNode& node) {
    if (node.mesh_resource_id) {
      auto it = res_by_id.find(*node.mesh_resource_id);
      if (it != res_by_id.end()) {
        BoundsPair bp;
        for (const auto& p : it->second->primitives) {
          for (std::size_t i = 0; i + 2 < p.positions.size(); i += 3) {
            auto pt =
                transform_pt(node.matrix, p.positions[i], p.positions[i + 1], p.positions[i + 2]);
            for (int k = 0; k < 3; ++k) {
              if (pt[k] < bp.lo[k]) bp.lo[k] = pt[k];
              if (pt[k] > bp.hi[k]) bp.hi[k] = pt[k];
            }
          }
        }
        out[node.name] = bp;
      }
    }
    for (const auto& ch : node.children) walk(ch);
  };
  walk(scene.scene_hierarchy);
  return out;
}
#endif

#if OPENSKP_ENABLE_GLTF
bool skip_image_decode_origin(tinygltf::Image*, const int, std::string*, std::string*, int, int,
                              const unsigned char*, int, void*) {
  return true;
}

tinygltf::Model load_glb_origin(const ByteBuffer& bytes) {
  tinygltf::Model model;
  tinygltf::TinyGLTF loader;
  loader.SetImageLoader(skip_image_decode_origin, nullptr);
  std::string err, warn;
  EXPECT_TRUE(loader.LoadBinaryFromMemory(&model, &err, &warn, bytes.data(),
                                          static_cast<unsigned int>(bytes.size())))
      << err << warn;
  EXPECT_TRUE(err.empty()) << err;
  return model;
}

std::array<double, 16> gltf_node_matrix(const tinygltf::Node& node) {
  if (node.matrix.size() == 16) {
    std::array<double, 16> m{};
    for (std::size_t i = 0; i < 16; ++i) m[i] = node.matrix[i];
    return m;
  }
  auto m = kIdentityMat;
  if (node.translation.size() == 3) {
    m[12] = node.translation[0];
    m[13] = node.translation[1];
    m[14] = node.translation[2];
  }
  return m;
}

BoundsPair glb_world_bounds(const tinygltf::Model& model) {
  BoundsPair bp;
  std::function<void(int, const std::array<double, 16>&)> walk =
      [&](int idx, const std::array<double, 16>& parent) {
        const auto& node = model.nodes[static_cast<std::size_t>(idx)];
        const auto world = mul4_test(parent, gltf_node_matrix(node));
        if (node.mesh >= 0) {
          const auto& mesh = model.meshes[static_cast<std::size_t>(node.mesh)];
          for (const auto& prim : mesh.primitives) {
            const auto& acc =
                model.accessors[static_cast<std::size_t>(prim.attributes.at("POSITION"))];
            const auto& bv = model.bufferViews[static_cast<std::size_t>(acc.bufferView)];
            const auto& buf = model.buffers[static_cast<std::size_t>(bv.buffer)].data;
            const std::size_t base = bv.byteOffset + acc.byteOffset;
            for (std::size_t i = 0; i < acc.count; ++i) {
              float xyz[3];
              std::memcpy(xyz, buf.data() + base + i * 12, 12);
              auto pt = transform_pt(world, xyz[0], xyz[1], xyz[2]);
              for (int k = 0; k < 3; ++k) {
                if (pt[k] < bp.lo[k]) bp.lo[k] = pt[k];
                if (pt[k] > bp.hi[k]) bp.hi[k] = pt[k];
              }
            }
          }
        }
        for (int ch : node.children) walk(ch, world);
      };
  for (int root_idx : model.scenes[0].nodes) walk(root_idx, kIdentityMat);
  return bp;
}

std::map<std::string, BoundsPair> glb_bounds_by_name(const tinygltf::Model& model) {
  std::map<std::string, BoundsPair> out;
  std::function<void(int, const std::array<double, 16>&)> walk =
      [&](int idx, const std::array<double, 16>& parent) {
        const auto& node = model.nodes[static_cast<std::size_t>(idx)];
        const auto world = mul4_test(parent, gltf_node_matrix(node));
        if (node.mesh >= 0) {
          BoundsPair bp;
          const auto& mesh = model.meshes[static_cast<std::size_t>(node.mesh)];
          for (const auto& prim : mesh.primitives) {
            const auto& acc =
                model.accessors[static_cast<std::size_t>(prim.attributes.at("POSITION"))];
            const auto& bv = model.bufferViews[static_cast<std::size_t>(acc.bufferView)];
            const auto& buf = model.buffers[static_cast<std::size_t>(bv.buffer)].data;
            const std::size_t base = bv.byteOffset + acc.byteOffset;
            for (std::size_t i = 0; i < acc.count; ++i) {
              float xyz[3];
              std::memcpy(xyz, buf.data() + base + i * 12, 12);
              auto pt = transform_pt(world, xyz[0], xyz[1], xyz[2]);
              for (int k = 0; k < 3; ++k) {
                if (pt[k] < bp.lo[k]) bp.lo[k] = pt[k];
                if (pt[k] > bp.hi[k]) bp.hi[k] = pt[k];
              }
            }
          }
          out[node.name] = bp;
        }
        for (int ch : node.children) walk(ch, world);
      };
  for (int root_idx : model.scenes[0].nodes) walk(root_idx, kIdentityMat);
  return out;
}
#endif

TEST(PerMeshOrigin, NearOriginKeepsZeroOriginAndUntranslatedGlb) {
  const auto bytes = make_box_skp(0.0);
  const auto scene = build_scene(bytes);
  ASSERT_FALSE(scene.surface_primitives().empty());
  for (const auto& prim : scene.glb_primitives) {
    EXPECT_EQ(prim.origin, (std::array<double, 3>{0.0, 0.0, 0.0}));
    EXPECT_EQ(scene.mesh_index.at(prim.geom_name).origin, (std::array<double, 3>{0.0, 0.0, 0.0}));
  }
#if OPENSKP_ENABLE_GLTF
  const auto glb = to_glb(scene);
  const auto model = load_glb_origin(glb);
  ASSERT_EQ(model.nodes.size(), 1u);
  EXPECT_TRUE(model.nodes[0].translation.empty());
#endif
}

TEST(PerMeshOrigin, FarBakedBoxPreservesMillimetreDimensions) {
  const auto bytes = make_box_skp(kFarM);
  const auto scene = build_scene(bytes);
  const auto prims = scene.surface_primitives();
  ASSERT_FALSE(prims.empty());

  BoundsPair bp;
  for (const auto& prim : prims) {
    EXPECT_EQ(prim.origin, (std::array<double, 3>{kFarM, 0.0, 0.0}));
    EXPECT_EQ(scene.mesh_index.at(prim.geom_name).origin, prim.origin);
    const auto wp = world_positions(prim);
    for (std::size_t i = 0; i + 2 < wp.size(); i += 3) {
      for (int k = 0; k < 3; ++k) {
        if (wp[i + k] < bp.lo[k]) bp.lo[k] = wp[i + k];
        if (wp[i + k] > bp.hi[k]) bp.hi[k] = wp[i + k];
      }
    }
  }
  EXPECT_NEAR(bp.lo[0], kFarM, 1e-5);
  EXPECT_NEAR(bp.hi[0] - bp.lo[0], 0.254, 1e-5);
  EXPECT_NEAR(bp.hi[1] - bp.lo[1], 0.254, 1e-5);
  EXPECT_NEAR(bp.hi[2] - bp.lo[2], 0.508, 1e-5);

#if OPENSKP_ENABLE_GLTF
  const auto glb = to_glb(scene);
  const auto model = load_glb_origin(glb);
  ASSERT_EQ(model.nodes.size(), 1u);
  ASSERT_EQ(model.nodes[0].translation.size(), 3u);
  EXPECT_NEAR(model.nodes[0].translation[0], kFarM, 1e-6);
  EXPECT_NEAR(model.nodes[0].translation[1], 0.0, 1e-6);
  EXPECT_NEAR(model.nodes[0].translation[2], 0.0, 1e-6);

  const auto gb = glb_world_bounds(model);
  EXPECT_NEAR(gb.lo[0], kFarM, 1e-5);
  EXPECT_NEAR(gb.hi[0] - gb.lo[0], 0.254, 1e-5);
  EXPECT_NEAR(gb.hi[1] - gb.lo[1], 0.254, 1e-5);
  EXPECT_NEAR(gb.hi[2] - gb.lo[2], 0.508, 1e-5);
#endif
}

TEST(PerMeshOrigin, AllBakedExportersAddOriginBackAt3000Km) {
  const auto scene = build_scene(make_box_skp(kFarM));

  auto check_span = [](const std::vector<double>& xs) {
    ASSERT_FALSE(xs.empty());
    const double lo = *std::min_element(xs.begin(), xs.end());
    const double hi = *std::max_element(xs.begin(), xs.end());
    EXPECT_NEAR(lo, kFarM, 1e-4);
    EXPECT_NEAR(hi - lo, 0.254, 1e-4);
  };

  // OBJ
  {
    std::istringstream iss(to_obj(scene));
    std::string line;
    std::vector<double> xs;
    while (std::getline(iss, line)) {
      if (line.rfind("v ", 0) == 0) {
        std::istringstream ls(line.substr(2));
        double x = 0;
        ls >> x;
        xs.push_back(x);
      }
    }
    check_span(xs);
  }

  // ASCII STL
  {
    std::istringstream iss(to_stl_ascii(scene, 1.0f));
    std::string line;
    std::vector<double> xs;
    while (std::getline(iss, line)) {
      auto pos = line.find("vertex ");
      if (pos != std::string::npos) {
        std::istringstream ls(line.substr(pos + 7));
        double x = 0;
        ls >> x;
        xs.push_back(x);
      }
    }
    check_span(xs);
  }

  // ASCII PLY
  {
    std::istringstream iss(to_ply_ascii(scene));
    std::string line;
    bool in_body = false;
    std::vector<double> xs;
    while (std::getline(iss, line)) {
      if (!in_body) {
        if (line == "end_header") in_body = true;
        continue;
      }
      if (line.rfind("3 ", 0) == 0) break;
      std::istringstream ls(line);
      double x = 0;
      if (ls >> x) xs.push_back(x);
    }
    check_span(xs);
  }

  // DAE
  {
    const auto dae = to_dae(scene).xml;
    std::smatch m;
    std::regex re(R"(<float_array[^>]*-position-array[^>]*>([^<]+)</float_array>)");
    ASSERT_TRUE(std::regex_search(dae, m, re));
    std::istringstream ls(m[1].str());
    std::vector<double> nums;
    double v = 0;
    while (ls >> v) nums.push_back(v);
    std::vector<double> xs;
    for (std::size_t i = 0; i < nums.size(); i += 3) xs.push_back(nums[i]);
    check_span(xs);
  }

  // DXF (metres)
  {
    const auto dxf = to_dxf(scene, 1.0);
    std::istringstream iss(dxf);
    std::vector<std::string> lines;
    std::string line;
    while (std::getline(iss, line)) {
      auto s = line.find_first_not_of(" \t\r");
      auto e = line.find_last_not_of(" \t\r");
      lines.push_back(s == std::string::npos ? "" : line.substr(s, e - s + 1));
    }
    auto ent = std::find(lines.begin(), lines.end(), "ENTITIES");
    ASSERT_NE(ent, lines.end());
    std::vector<double> xs;
    for (auto it = ent; it + 1 < lines.end(); ++it) {
      if (*it == "10") {
        try {
          double v = std::stod(*(it + 1));
          if (std::abs(v) > 1000.0) xs.push_back(v);
        } catch (...) {
        }
      }
    }
    check_span(xs);
  }

  // IFC4
  {
    const auto ifc = to_ifc(scene, 1.0);
    std::smatch m;
    std::regex re(R"(IFCCARTESIANPOINTLIST3D\(\((.+)\)\);)");
    ASSERT_TRUE(std::regex_search(ifc, m, re));
    std::string body = m[1].str();
    std::regex pt_re(R"(\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\))");
    std::vector<double> xs;
    for (auto it = std::sregex_iterator(body.begin(), body.end(), pt_re);
         it != std::sregex_iterator(); ++it) {
      xs.push_back(std::stod((*it)[1].str()));
    }
    check_span(xs);
  }
}

TEST(PerMeshOrigin, InstancedFarDefinitionPreservesMillimetresAndBounds) {
  auto b = create();
  const double off_in = kFarM * kInchesPerMetre;
  auto& def = b->add_component_definition("FarBox");
  add_box_faces([&](const std::vector<Point3>& pts) { def.add_face(pts); }, off_in, 0, 0, kBoxWIn,
                kBoxDIn, kBoxHIn);
  def.close();
  InstanceOptions opts;
  opts.name = "FarBox1";
  b->add_instance(def, opts);

  const auto inst = build_instanced_scene(b->to_bytes());
  ASSERT_EQ(inst.mesh_resources.size(), 1u);
  EXPECT_EQ(inst.mesh_resources[0].origin, (std::array<double, 3>{kFarM, 0.0, 0.0}));
  EXPECT_EQ(inst.scene_hierarchy.children[0].mesh_origin, (std::array<double, 3>{kFarM, 0.0, 0.0}));
  ASSERT_TRUE(inst.bounds.has_value());
  EXPECT_NEAR(inst.bounds->min[0], kFarM, 1e-4);
  EXPECT_NEAR(inst.bounds->size[0], 0.254, 1e-4);
  EXPECT_NEAR(inst.bounds->size[1], 0.254, 1e-4);
  EXPECT_NEAR(inst.bounds->size[2], 0.508, 1e-4);
}

TEST(PerMeshOrigin, Issue903NestedInnerStaysInPlaceUnderFarOuter) {
  auto b = create();
  constexpr double kBoxIn = 1.0 * kInchesPerMetre;
  auto& inner = b->add_component_definition("Inner");
  add_box_faces([&](const std::vector<Point3>& pts) { inner.add_face(pts); }, 0, 0, 0, kBoxIn,
                kBoxIn, kBoxIn);
  inner.close();

  auto& outer = b->add_component_definition("Outer");
  add_box_faces([&](const std::vector<Point3>& pts) { outer.add_face(pts); },
                1000.0 * kInchesPerMetre, 0, 0, kBoxIn, kBoxIn, kBoxIn);
  InstanceOptions inner_opts;
  inner_opts.name = "InnerInst";
  inner_opts.translation = {5.0 * kInchesPerMetre, 0.0, 0.0};
  outer.add_instance(inner, inner_opts);
  outer.close();

  InstanceOptions outer_opts;
  outer_opts.name = "OuterInst";
  b->add_instance(outer, outer_opts);

  const auto inst = build_instanced_scene(b->to_bytes());
  const auto by_name = instanced_world_bounds_by_name(inst);
  ASSERT_TRUE(by_name.count("OuterInst"));
  ASSERT_TRUE(by_name.count("InnerInst"));
  EXPECT_NEAR(by_name.at("OuterInst").lo[0], 1000.0, 1e-4);
  EXPECT_NEAR(by_name.at("OuterInst").hi[0], 1001.0, 1e-4);
  EXPECT_NEAR(by_name.at("InnerInst").lo[0], 5.0, 1e-4);
  EXPECT_NEAR(by_name.at("InnerInst").hi[0], 6.0, 1e-4);
  ASSERT_TRUE(inst.bounds.has_value());
  EXPECT_NEAR(inst.bounds->min[0], 5.0, 1e-4);
  EXPECT_NEAR(inst.bounds->max[0], 1001.0, 1e-4);

#if OPENSKP_ENABLE_GLTF
  const auto glb_by_name = glb_bounds_by_name(load_glb_origin(to_instanced_glb(inst)));
  ASSERT_TRUE(glb_by_name.count("OuterInst"));
  ASSERT_TRUE(glb_by_name.count("InnerInst"));
  EXPECT_NEAR(glb_by_name.at("OuterInst").lo[0], 1000.0, 1e-4);
  EXPECT_NEAR(glb_by_name.at("InnerInst").lo[0], 5.0, 1e-4);
  EXPECT_NEAR(glb_by_name.at("InnerInst").hi[0], 6.0, 1e-4);
#endif

#if OPENSKP_ENABLE_FRAGMENTS
  const auto frag = to_fragments(inst);
  const auto rt = from_fragments(frag);
  const auto frag_by_name = fragments_world_bounds_by_name(rt);
  ASSERT_TRUE(frag_by_name.count("OuterInst"));
  ASSERT_TRUE(frag_by_name.count("InnerInst"));
  EXPECT_NEAR(frag_by_name.at("OuterInst").lo[0], 1000.0, 1e-3);
  EXPECT_NEAR(frag_by_name.at("OuterInst").hi[0], 1001.0, 1e-3);
  EXPECT_NEAR(frag_by_name.at("InnerInst").lo[0], 5.0, 1e-3);
  EXPECT_NEAR(frag_by_name.at("InnerInst").hi[0], 6.0, 1e-3);
#endif
}

TEST(PerMeshOrigin, RootFarLooseGeometryDoesNotShiftChildInstances) {
  auto b = create();
  constexpr double kBoxIn = 1.0 * kInchesPerMetre;
  auto& child_def = b->add_component_definition("NearChild");
  add_box_faces([&](const std::vector<Point3>& pts) { child_def.add_face(pts); }, 0, 0, 0, kBoxIn,
                kBoxIn, kBoxIn);
  child_def.close();

  add_box_faces([&](const std::vector<Point3>& pts) { b->add_face(pts); }, 1000.0 * kInchesPerMetre,
                0, 0, kBoxIn, kBoxIn, kBoxIn);
  InstanceOptions child_opts;
  child_opts.name = "NearChildInst";
  child_opts.translation = {5.0 * kInchesPerMetre, 0.0, 0.0};
  b->add_instance(child_def, child_opts);

  const auto inst = build_instanced_scene(b->to_bytes());
  EXPECT_EQ(inst.scene_hierarchy.mesh_origin, (std::array<double, 3>{1000.0, 0.0, 0.0}));
  const auto by_name = instanced_world_bounds_by_name(inst);
  EXPECT_NEAR(by_name.at("ROOT").lo[0], 1000.0, 1e-4);
  EXPECT_NEAR(by_name.at("NearChildInst").lo[0], 5.0, 1e-4);
  EXPECT_NEAR(by_name.at("NearChildInst").hi[0], 6.0, 1e-4);

#if OPENSKP_ENABLE_GLTF
  const auto glb_by_name = glb_bounds_by_name(load_glb_origin(to_instanced_glb(inst)));
  EXPECT_NEAR(glb_by_name.at("ROOT").lo[0], 1000.0, 1e-4);
  EXPECT_NEAR(glb_by_name.at("NearChildInst").lo[0], 5.0, 1e-4);
#endif
}

TEST(PerMeshOrigin, TwoLevelNestedFarDefinitionsStayInPlace) {
  auto b = create();
  constexpr double kBoxIn = 1.0 * kInchesPerMetre;
  auto& inner = b->add_component_definition("InnerFar");
  add_box_faces([&](const std::vector<Point3>& pts) { inner.add_face(pts); },
                200.0 * kInchesPerMetre, 0, 0, kBoxIn, kBoxIn, kBoxIn);
  inner.close();

  auto& outer = b->add_component_definition("OuterFar");
  add_box_faces([&](const std::vector<Point3>& pts) { outer.add_face(pts); },
                1000.0 * kInchesPerMetre, 0, 0, kBoxIn, kBoxIn, kBoxIn);
  InstanceOptions inner_opts;
  inner_opts.name = "InnerFarInst";
  inner_opts.translation = {5.0 * kInchesPerMetre, 0.0, 0.0};
  outer.add_instance(inner, inner_opts);
  outer.close();

  InstanceOptions outer_opts;
  outer_opts.name = "OuterFarInst";
  outer_opts.translation = {10.0 * kInchesPerMetre, 0.0, 0.0};
  b->add_instance(outer, outer_opts);

  const auto inst = build_instanced_scene(b->to_bytes());
  const auto by_name = instanced_world_bounds_by_name(inst);
  EXPECT_NEAR(by_name.at("OuterFarInst").lo[0], 1010.0, 1e-4);
  EXPECT_NEAR(by_name.at("InnerFarInst").lo[0], 215.0, 1e-4);
  EXPECT_NEAR(by_name.at("InnerFarInst").hi[0], 216.0, 1e-4);
}

TEST(PerMeshOrigin, RotatedAndScaledFarDefinitionMatchesBakedBounds) {
  auto b = create();
  constexpr double kBoxIn = 1.0 * kInchesPerMetre;
  auto& inner = b->add_component_definition("Inner");
  add_box_faces([&](const std::vector<Point3>& pts) { inner.add_face(pts); }, 0, 0, 0, kBoxIn,
                kBoxIn, kBoxIn);
  inner.close();

  auto& outer = b->add_component_definition("Outer");
  add_box_faces([&](const std::vector<Point3>& pts) { outer.add_face(pts); },
                1000.0 * kInchesPerMetre, 0, 0, kBoxIn, kBoxIn, kBoxIn);
  InstanceOptions inner_opts;
  inner_opts.name = "InnerInst";
  inner_opts.translation = {5.0 * kInchesPerMetre, 0.0, 0.0};
  outer.add_instance(inner, inner_opts);
  outer.close();

  InstanceOptions outer_opts;
  outer_opts.name = "OuterInst";
  outer_opts.translation = {10.0 * kInchesPerMetre, 0.0, 0.0};
  outer_opts.matrix3x3 = Matrix3x3{0.0, -2.0, 0.0, 2.0, 0.0, 0.0, 0.0, 0.0, 2.0};
  b->add_instance(outer, outer_opts);
  const auto bytes = b->to_bytes();

  const auto baked = build_scene(bytes);
  const auto inst = build_instanced_scene(bytes);

  BoundsPair bp;
  for (const auto& p : baked.surface_primitives()) {
    const auto wp = world_positions(p);
    for (std::size_t i = 0; i + 2 < wp.size(); i += 3) {
      for (int k = 0; k < 3; ++k) {
        if (wp[i + k] < bp.lo[k]) bp.lo[k] = wp[i + k];
        if (wp[i + k] > bp.hi[k]) bp.hi[k] = wp[i + k];
      }
    }
  }
  ASSERT_TRUE(inst.bounds.has_value());
  for (int k = 0; k < 3; ++k) {
    EXPECT_NEAR(inst.bounds->min[k], bp.lo[k], 1e-3);
    EXPECT_NEAR(inst.bounds->max[k], bp.hi[k], 1e-3);
  }
}

TEST(PerMeshOrigin, LooseEdgesOfFarDefinitionsAreWhereTheBakedScenePutsThem) {
  // The same face, polyline and arc 1 km from the origin of a turned component
  // and 2 km out in the model itself, plus a component with loose edges only.
  const auto file = SkpFile::open(test::fixture("far_loose_edges_2017.skp"));
  const auto baked = file.build_scene();
  const auto scene = file.build_instanced_scene();
  std::map<std::string, const InstancedCurveResource*> resources;
  std::map<std::string, double> origin_x;
  for (const auto& r : scene.curve_resources) {
    resources[r.id] = &r;
    origin_x[r.definition_name] = r.origin[0];
  }

  using Points = std::vector<std::array<double, 3>>;
  std::vector<Points> runs, arcs;
  std::function<void(const InstancedNode&, const std::array<double, 16>&)> walk =
      [&](const InstancedNode& node, const std::array<double, 16>& parent) {
        const auto world = mul4_test(parent, node.matrix);
        auto place = [&](const Points& points) {
          Points out;
          for (const auto& p : points) out.push_back(transform_pt(world, p[0], p[1], p[2]));
          return out;
        };
        if (node.curve_resource_id) {
          const auto& resource = *resources.at(*node.curve_resource_id);
          EXPECT_EQ(resource.origin, node.mesh_origin);
          for (const auto& curve : resource.curves) {
            runs.push_back(place(curve.points_m));
            if (curve.arc) arcs.push_back(place(curve.arc->points));
          }
        }
        for (const auto& child : node.children) walk(child, world);
      };
  walk(scene.scene_hierarchy, {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1});

  std::vector<Points> expected_runs, expected_arcs;
  for (const auto& c : baked.curve_sets) {
    expected_runs.push_back(c.points_m);
    if (c.arc) expected_arcs.push_back(c.arc->points);
  }
  ASSERT_EQ(runs.size(), 5u);
  ASSERT_EQ(arcs.size(), 2u);
  auto expect_same = [](std::vector<Points> got, std::vector<Points> want) {
    auto by_first = [](const Points& a, const Points& b) {
      return std::abs(a[0][0] - b[0][0]) > 1e-4 ? a[0][0] < b[0][0] : a[0][1] < b[0][1];
    };
    std::sort(got.begin(), got.end(), by_first);
    std::sort(want.begin(), want.end(), by_first);
    ASSERT_EQ(got.size(), want.size());
    for (std::size_t i = 0; i < got.size(); ++i) {
      ASSERT_EQ(got[i].size(), want[i].size());
      for (std::size_t j = 0; j < got[i].size(); ++j) {
        for (int k = 0; k < 3; ++k) EXPECT_NEAR(got[i][j][k], want[i][j][k], 2e-6);
      }
    }
  };
  expect_same(runs, expected_runs);
  expect_same(arcs, expected_arcs);

  EXPECT_EQ(origin_x.at("Lines only"), 0.0);
  EXPECT_NEAR(origin_x.at("Far part"), 1000.0, 1.0);
  EXPECT_NEAR(origin_x.at("ROOT_MODEL"), 2000.0, 1.0);
}

}  // namespace
}  // namespace openskp
