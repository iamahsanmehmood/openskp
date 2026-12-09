#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <gtest/gtest.h>
#include <map>
#include <string>
#include <vector>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

// Instanced scene building (openskp#200, ported from TypeScript's
// buildInstancedScene()/toInstancedGLB()).
//
// The strongest correctness evidence available: run BOTH builders over the
// repository's real .skp fixtures and require that flattening the
// instanced result reproduces the baked builder's world-space triangles
// exactly. This covers, on genuine files, everything a synthetic test
// would cover piecewise - nested groups/components, instance-painted
// materials, layers, front/back materials, textures, holes, mirrored
// transforms - because whatever those files happen to contain has to come
// out the same either way.

namespace openskp {
namespace {

// Float32 round-off only, same tolerance and justification as the
// TypeScript reference: the baked path transforms in float64 then stores
// the world-space result as float32; the instanced path stores the
// local-space value as float32 and transforms afterwards. Both are
// single-rounding-step correct, but round at different moments, so a
// coordinate can land one float32 ulp apart between them.
constexpr double kTolerance = 1e-5;

std::array<double, 16> mul4(const std::array<double, 16>& a, const std::array<double, 16>& b) {
  std::array<double, 16> out{};
  for (int col = 0; col < 4; ++col) {
    for (int row = 0; row < 4; ++row) {
      double s = 0;
      for (int k = 0; k < 4; ++k) s += a[k * 4 + row] * b[col * 4 + k];
      out[col * 4 + row] = s;
    }
  }
  return out;
}

std::array<double, 3> apply_matrix(const std::array<double, 16>& m, const std::array<float, 3>& p) {
  return {
      m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12],
      m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
      m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14],
  };
}

constexpr std::array<double, 16> kIdentity4{
    1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1,
};

struct FlatTri {
  std::array<double, 3> a, b, c;
  std::size_t material_index;
};

// Walk the instanced tree, composing node transforms, and emit every
// triangle in world space - i.e. reconstruct what build_scene() bakes.
// Test-only: the whole point of the instanced output is to avoid
// materialising this.
std::vector<FlatTri> flatten_instanced(const InstancedScene& scene) {
  std::map<std::string, const InstancedMeshResource*> by_id;
  for (auto& r : scene.mesh_resources) by_id[r.id] = &r;

  std::vector<FlatTri> out;
  std::function<void(const InstancedNode&, const std::array<double, 16>&)> visit;
  visit = [&](const InstancedNode& node, const std::array<double, 16>& parent) {
    const auto world = mul4(parent, node.matrix);
    if (node.mesh_resource_id) {
      auto found = by_id.find(*node.mesh_resource_id);
      if (found != by_id.end()) {
        for (auto& prim : found->second->primitives) {
          for (std::size_t i = 0; i + 2 < prim.indices.size(); i += 3) {
            std::array<std::array<double, 3>, 3> tri{};
            for (int k = 0; k < 3; ++k) {
              const auto vi = prim.indices[i + static_cast<std::size_t>(k)];
              tri[static_cast<std::size_t>(k)] = apply_matrix(
                  world,
                  {prim.positions[vi * 3], prim.positions[vi * 3 + 1], prim.positions[vi * 3 + 2]});
            }
            out.push_back(FlatTri{tri[0], tri[1], tri[2], prim.material_index});
          }
        }
      }
    }
    for (auto& child : node.children) visit(child, world);
  };
  visit(scene.scene_hierarchy, kIdentity4);
  return out;
}

std::vector<FlatTri> flatten_baked(const Scene& scene) {
  std::vector<FlatTri> out;
  for (auto& prim : scene.glb_primitives) {
    for (std::size_t i = 0; i + 2 < prim.indices.size(); i += 3) {
      std::array<std::array<double, 3>, 3> tri{};
      for (int k = 0; k < 3; ++k) {
        const auto vi = prim.indices[i + static_cast<std::size_t>(k)];
        tri[static_cast<std::size_t>(k)] = {prim.positions[vi * 3], prim.positions[vi * 3 + 1],
                                            prim.positions[vi * 3 + 2]};
      }
      out.push_back(FlatTri{tri[0], tri[1], tri[2], prim.material_index});
    }
  }
  return out;
}

std::size_t instanced_buffer_bytes(const InstancedScene& scene) {
  std::size_t total = 0;
  for (auto& r : scene.mesh_resources) {
    for (auto& p : r.primitives) {
      total +=
          p.positions.size() * 4 + p.normals.size() * 4 + p.uvs.size() * 4 + p.indices.size() * 4;
    }
  }
  return total;
}

std::size_t baked_buffer_bytes(const Scene& scene) {
  std::size_t total = 0;
  for (auto& p : scene.glb_primitives) {
    total +=
        p.positions.size() * 4 + p.normals.size() * 4 + p.uvs.size() * 4 + p.indices.size() * 4;
  }
  return total;
}

bool materials_equal(const GltfMaterial& a, const GltfMaterial& b) {
  const auto& pa = a.pbr_metallic_roughness;
  const auto& pb = b.pbr_metallic_roughness;
  if (pa.base_color_factor != pb.base_color_factor) return false;
  if (pa.metallic_factor != pb.metallic_factor) return false;
  if (pa.roughness_factor != pb.roughness_factor) return false;
  if (pa.base_color_texture.has_value() != pb.base_color_texture.has_value()) return false;
  if (a.double_sided != b.double_sided) return false;
  return true;
}

void walk_metadata_parity(const InstanceNode& baked, const InstancedNode& instanced) {
  EXPECT_EQ(instanced.name, baked.name);
  EXPECT_EQ(instanced.definition_name, baked.definition_name);
  EXPECT_EQ(instanced.layer, baked.layer);
  EXPECT_EQ(instanced.position_mm, baked.position_mm);
  EXPECT_EQ(instanced.properties, baked.properties);
  ASSERT_EQ(instanced.children.size(), baked.children.size());
  for (std::size_t k = 0; k < baked.children.size(); ++k) {
    walk_metadata_parity(baked.children[k], instanced.children[k]);
  }
}

const std::vector<std::string> kFixtures = {
    "SU_File.skp",
    "Untitled.skp",
    "capilla_quiroz_v17.skp",
    "gondola_v20.skp",
    "single_material_v17.skp",
};

class InstancedSceneParity : public ::testing::TestWithParam<std::string> {};

TEST_P(InstancedSceneParity, ReproducesBuildScenesWorldSpaceTriangles) {
  const auto path = test::fixture(GetParam().c_str());
  const auto baked = SkpFile::open(path).build_scene();
  const auto instanced = SkpFile::open(path).build_instanced_scene();

  const auto baked_tris = flatten_baked(baked);
  const auto instanced_tris = flatten_instanced(instanced);

  ASSERT_EQ(instanced_tris.size(), baked_tris.size());

  double worst_delta = 0;
  std::size_t material_mismatches = 0;
  for (std::size_t i = 0; i < baked_tris.size(); ++i) {
    const auto& a = instanced_tris[i];
    const auto& e = baked_tris[i];
    if (!materials_equal(instanced.gltf_materials[a.material_index],
                         baked.gltf_materials[e.material_index])) {
      ++material_mismatches;
    }

    // The baked path flips a mirrored instance's triangle winding
    // (swapping indices[1]/[2]) so a naive renderer sees correct-facing
    // geometry even after the per-instance transform is baked away and
    // "erased." The instanced path doesn't need that: a mirrored
    // instance's negative-determinant matrix stays on the node, and a
    // spec-compliant glTF consumer flips the front-face convention from
    // that - the standard way glTF represents mirrored placements of
    // shared geometry, which a baked, never-shared primitive has no
    // matrix left to do. So the same triangle can legitimately reach here
    // in either winding; try both pairings and keep whichever is closer.
    const auto delta_for = [](const std::array<double, 3>& p1, const std::array<double, 3>& p2) {
      double d = 0;
      for (int k = 0; k < 3; ++k) {
        d = std::max(d,
                     std::abs(p1[static_cast<std::size_t>(k)] - p2[static_cast<std::size_t>(k)]));
      }
      return d;
    };
    const double direct = std::max({delta_for(a.a, e.a), delta_for(a.b, e.b), delta_for(a.c, e.c)});
    const double reflected =
        std::max({delta_for(a.a, e.a), delta_for(a.b, e.c), delta_for(a.c, e.b)});
    worst_delta = std::max(worst_delta, std::min(direct, reflected));
  }

  EXPECT_EQ(material_mismatches, 0u);
  EXPECT_LT(worst_delta, kTolerance);
}

TEST_P(InstancedSceneParity, NeverStoresMoreGeometryThanTheBakedPath) {
  const auto path = test::fixture(GetParam().c_str());
  const auto baked_bytes = baked_buffer_bytes(SkpFile::open(path).build_scene());
  const auto instanced_bytes = instanced_buffer_bytes(SkpFile::open(path).build_instanced_scene());
  // Equal when nothing repeats; strictly smaller once anything does.
  EXPECT_LE(instanced_bytes, baked_bytes);
}

TEST_P(InstancedSceneParity, ResolvesTheSameLayersAndDynamicPropertiesPerNode) {
  const auto path = test::fixture(GetParam().c_str());
  const auto baked = SkpFile::open(path).build_scene();
  const auto instanced = SkpFile::open(path).build_instanced_scene();
  walk_metadata_parity(baked.scene_hierarchy, instanced.scene_hierarchy);
}

INSTANTIATE_TEST_SUITE_P(RealFixtures, InstancedSceneParity, ::testing::ValuesIn(kFixtures));

std::vector<std::pair<std::string, std::optional<bool>>> names_and_hidden(
    const std::vector<InstancedNode>& nodes) {
  std::vector<std::pair<std::string, std::optional<bool>>> out;
  out.reserve(nodes.size());
  for (const auto& n : nodes) out.emplace_back(n.name, n.hidden);
  return out;
}

TEST(InstancedNodeHidden, SdkClassicAndVffFixtures) {
  EXPECT_FALSE(InstancedNode{}.hidden.has_value());

  const std::vector<std::pair<std::string, std::optional<bool>>> expected_classic = {
      {"VisibleComp", false}, {"HiddenComp", true},    {"VisibleGroup", false},
      {"HiddenGroup", true},  {"VisibleOuter", false},
  };
  const std::vector<std::pair<std::string, std::optional<bool>>> expected_vff = {
      {"VisibleComp", false},  {"HiddenComp", true},  {"VisibleOuter", false},
      {"VisibleGroup", false}, {"HiddenGroup", true},
  };
  const std::vector<std::pair<std::string, std::optional<bool>>> expected_nested = {
      {"NestedVisible", false},
      {"NestedHidden", true},
      {"NestedHiddenGroup", true},
  };

  const std::vector<std::pair<const char*, decltype(expected_classic)>> cases = {
      {"instanced_hidden_classic.skp", expected_classic},
      {"instanced_hidden_vff.skp", expected_vff},
  };
  for (const auto& [fixture_name, expected_top] : cases) {
    const auto scene = SkpFile::open(test::fixture(fixture_name)).build_instanced_scene();
    const auto& root = scene.scene_hierarchy;
    EXPECT_EQ(root.hidden, std::optional<bool>(false));
    EXPECT_EQ(names_and_hidden(root.children), expected_top);
    const InstancedNode* outer = nullptr;
    for (const auto& n : root.children) {
      if (n.name == "VisibleOuter") outer = &n;
    }
    ASSERT_NE(outer, nullptr);
    EXPECT_EQ(names_and_hidden(outer->children), expected_nested);
  }
}

TEST(InstancedNodeHidden, WriterAndFragmentsRoundTrip) {
  auto builder = create();
  const std::vector<Point3> quad{{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}};
  auto& box = builder->add_component_definition("Box");
  box.add_face(quad);
  box.close();

  auto& outer = builder->add_component_definition("Outer");
  InstanceOptions nested_vis;
  nested_vis.name = "NestedVisible";
  outer.add_instance(box, nested_vis);
  InstanceOptions nested_hid;
  nested_hid.name = "NestedHidden";
  nested_hid.translation = {20, 0, 0};
  nested_hid.hidden = true;
  outer.add_instance(box, nested_hid);
  outer.close();

  GroupOptions grp_opts;
  grp_opts.name = "HiddenGroup";
  grp_opts.translation = {60, 0, 0};
  grp_opts.hidden = true;
  auto& grp = builder->add_group(grp_opts);
  grp.add_face(quad);
  grp.close();

  InstanceOptions vis_opts;
  vis_opts.name = "Visible";
  builder->add_instance(box, vis_opts);
  InstanceOptions hid_opts;
  hid_opts.name = "Hidden";
  hid_opts.translation = {20, 0, 0};
  hid_opts.hidden = true;
  builder->add_instance(box, hid_opts);
  InstanceOptions outer_opts;
  outer_opts.name = "OuterHidden";
  outer_opts.translation = {40, 0, 0};
  outer_opts.hidden = true;
  builder->add_instance(outer, outer_opts);

  const auto scene = SkpFile::from_buffer(builder->to_bytes()).build_instanced_scene();
  const auto& root = scene.scene_hierarchy;
  EXPECT_EQ(root.hidden, std::optional<bool>(false));
  const std::vector<std::pair<std::string, std::optional<bool>>> expected_top = {
      {"HiddenGroup", true},
      {"Visible", false},
      {"Hidden", true},
      {"OuterHidden", true},
  };
  EXPECT_EQ(names_and_hidden(root.children), expected_top);
  const std::vector<std::pair<std::string, std::optional<bool>>> expected_nested = {
      {"NestedVisible", false},
      {"NestedHidden", true},
  };
  EXPECT_EQ(names_and_hidden(root.children[3].children), expected_nested);

#if OPENSKP_ENABLE_FRAGMENTS
  const auto rebuilt = from_fragments(to_fragments(scene, true));
  std::function<void(const InstancedNode&)> check_unset = [&](const InstancedNode& node) {
    EXPECT_FALSE(node.hidden.has_value()) << node.name;
    for (const auto& child : node.children) check_unset(child);
  };
  check_unset(rebuilt.scene_hierarchy);
#endif
}

TEST(InstancedSceneOrder, PreservesFaceEncounterOrderAndPostOrderTraversal) {
  auto builder = create();
  // Colors chosen in non-RGB-sorted order so std::map<GroupKey, Group> would
  // reorder them into [Dark, Mid, Warm, White] instead of face-encounter order.
  const int white = builder->add_material("White", Color3{240, 235, 230});
  const int dark = builder->add_material("Dark", Color3{30, 35, 40});
  const int warm = builder->add_material("Warm", Color3{190, 110, 60});
  const int mid = builder->add_material("Mid", Color3{90, 140, 70});
  const int child_mat = builder->add_material("ChildMat", Color3{200, 180, 160});
  const int parent_mat = builder->add_material("ParentMat", Color3{40, 60, 80});
  const int root_mat = builder->add_material("RootMat", Color3{120, 130, 140});

  const auto quad_at = [](double x) -> std::vector<Point3> {
    return {{x, 0, 0}, {x + 10, 0, 0}, {x + 10, 10, 0}, {x, 10, 0}};
  };
  const auto face_with = [](int mat) {
    FaceOptions opts;
    opts.material = mat;
    opts.back_material = mat;
    return opts;
  };

  auto& child = builder->add_component_definition("Child");
  child.add_face(quad_at(0), face_with(child_mat));
  child.close();

  auto& parent = builder->add_component_definition("Parent");
  parent.add_face(quad_at(0), face_with(parent_mat));
  InstanceOptions child_inst;
  child_inst.name = "ChildInst";
  child_inst.translation = {20, 0, 0};
  parent.add_instance(child, child_inst);
  parent.close();

  auto& palette = builder->add_component_definition("Palette");
  palette.add_face(quad_at(0), face_with(white));
  palette.add_face(quad_at(20), face_with(dark));
  palette.add_face(quad_at(40), face_with(warm));
  palette.add_face(quad_at(60), face_with(mid));
  palette.close();

  InstanceOptions parent_inst;
  parent_inst.name = "ParentInst";
  builder->add_instance(parent, parent_inst);
  InstanceOptions palette_inst;
  palette_inst.name = "PaletteInst";
  palette_inst.translation = {0, 40, 0};
  builder->add_instance(palette, palette_inst);
  builder->add_face(quad_at(0), face_with(root_mat));

  const auto scene = SkpFile::from_buffer(builder->to_bytes()).build_instanced_scene();

  // Post-order mesh registration (Child before Parent, then Palette, then ROOT_MODEL)
  // matches Python's build_instanced_scene().
  std::vector<std::string> mesh_names;
  for (const auto& m : scene.mesh_resources) mesh_names.push_back(m.definition_name);
  EXPECT_EQ(mesh_names, (std::vector<std::string>{"Child", "Parent", "Palette", "ROOT_MODEL"}));

  // Palette's primitives and global gltf_materials follow face-encounter order,
  // not RGB-sorted order.
  std::vector<std::string> mat_names;
  for (const auto& m : scene.gltf_materials) mat_names.push_back(m.name);
  EXPECT_EQ(mat_names, (std::vector<std::string>{"ChildMat", "ParentMat", "White", "Dark", "Warm",
                                                 "Mid", "RootMat"}));

  ASSERT_EQ(scene.mesh_resources[2].primitives.size(), 4u);
  std::vector<std::size_t> palette_mats;
  for (const auto& p : scene.mesh_resources[2].primitives) palette_mats.push_back(p.material_index);
  EXPECT_EQ(palette_mats, (std::vector<std::size_t>{2, 3, 4, 5}));

  EXPECT_EQ(scene.scene_hierarchy.mesh_resource_id, std::optional<std::string>("mesh_3"));
  ASSERT_EQ(scene.scene_hierarchy.children.size(), 2u);
  EXPECT_EQ(scene.scene_hierarchy.children[0].name, "ParentInst");
  EXPECT_EQ(scene.scene_hierarchy.children[0].mesh_resource_id,
            std::optional<std::string>("mesh_1"));
  ASSERT_EQ(scene.scene_hierarchy.children[0].children.size(), 1u);
  EXPECT_EQ(scene.scene_hierarchy.children[0].children[0].name, "ChildInst");
  EXPECT_EQ(scene.scene_hierarchy.children[0].children[0].mesh_resource_id,
            std::optional<std::string>("mesh_0"));
  EXPECT_EQ(scene.scene_hierarchy.children[1].name, "PaletteInst");
  EXPECT_EQ(scene.scene_hierarchy.children[1].mesh_resource_id,
            std::optional<std::string>("mesh_2"));
}

TEST(InstancedSceneOrder, MatchesPythonOrderOnClassicAndVffFixtures) {
  auto collect_order = [](const char* fixture_name) {
    const auto scene = SkpFile::open(test::fixture(fixture_name)).build_instanced_scene();
    std::vector<std::string> mesh_names;
    std::vector<std::vector<std::size_t>> prim_mats;
    for (const auto& mr : scene.mesh_resources) {
      mesh_names.push_back(mr.definition_name);
      std::vector<std::size_t> mats;
      for (const auto& pr : mr.primitives) mats.push_back(pr.material_index);
      prim_mats.push_back(std::move(mats));
    }
    std::vector<std::string> mat_names;
    for (const auto& m : scene.gltf_materials) mat_names.push_back(m.name);
    std::vector<std::pair<std::string, std::string>> nodes;
    std::function<void(const InstancedNode&)> walk = [&](const InstancedNode& n) {
      nodes.emplace_back(n.name, n.mesh_resource_id.value_or(""));
      for (const auto& c : n.children) walk(c);
    };
    walk(scene.scene_hierarchy);
    return std::make_tuple(std::move(mesh_names), std::move(prim_mats), std::move(mat_names),
                           std::move(nodes));
  };

  {
    const auto [meshes, prims, mats, nodes] = collect_order("nesting_2021.skp");
    EXPECT_EQ(meshes, (std::vector<std::string>{"Group", "Shelf", "Group2"}));
    EXPECT_EQ(prims, (std::vector<std::vector<std::size_t>>{{0, 1}, {0, 1}, {0, 1}}));
    EXPECT_EQ(mats, (std::vector<std::string>{"", ""}));
    EXPECT_EQ(nodes,
              (std::vector<std::pair<std::string, std::string>>{
                  {"ROOT", ""}, {"Outer", "mesh_2"}, {"Shelf", "mesh_1"}, {"Inner", "mesh_0"}}));
  }
  {
    const auto [meshes, prims, mats, nodes] = collect_order("instance_textured_paint_2021.skp");
    EXPECT_EQ(meshes, (std::vector<std::string>{"PanelDef", "PanelDef", "PanelDef", "LeafDef",
                                                "LeafDef", "Group"}));
    EXPECT_EQ(prims,
              (std::vector<std::vector<std::size_t>>{{0, 1}, {2, 1}, {3, 4, 1}, {0}, {2}, {0}}));
    EXPECT_EQ(mats, (std::vector<std::string>{"BrickTex", "GlassSolid", "WoodTex", "", ""}));
    EXPECT_EQ(nodes, (std::vector<std::pair<std::string, std::string>>{{"ROOT", ""},
                                                                       {"BrickPanel", "mesh_0"},
                                                                       {"WoodPanel", "mesh_1"},
                                                                       {"PlainPanel", "mesh_2"},
                                                                       {"OuterInst", ""},
                                                                       {"ChildInherits", "mesh_3"},
                                                                       {"ChildOverrides", "mesh_4"},
                                                                       {"BrickGroup", "mesh_5"}}));
  }
  {
    const auto [meshes, prims, mats, nodes] = collect_order("legacy_v2019_synthetic.skp");
    EXPECT_EQ(meshes, (std::vector<std::string>{"Frame", "InnerFrame", "Panel", "Post"}));
    EXPECT_EQ(prims, (std::vector<std::vector<std::size_t>>{{0, 1}, {2, 1}, {2, 1}, {2, 1}}));
    EXPECT_EQ(mats, (std::vector<std::string>{"Red", "", ""}));
    ASSERT_GE(nodes.size(), 5u);
    EXPECT_EQ(nodes[1], (std::pair<std::string, std::string>{"Frame", "mesh_0"}));
    EXPECT_EQ(nodes[2], (std::pair<std::string, std::string>{"P-1", "mesh_2"}));
    EXPECT_EQ(nodes[3], (std::pair<std::string, std::string>{"InnerFrame", "mesh_1"}));
  }
  {
    const auto [meshes, prims, mats, nodes] = collect_order("gondola_v20.skp");
    EXPECT_EQ(meshes,
              (std::vector<std::string>{"(3D)shelf2B", "Agrupar#2", "Agrupar#15", "Componente#1",
                                        "Agrupar#1", "Agrupar#5", "Agrupar#4", "Agrupar#12",
                                        "Agrupar#9", "1#2", "Agrupar#3", "Agrupar#8"}));
    EXPECT_EQ(prims, (std::vector<std::vector<std::size_t>>{{0, 1, 2, 3},
                                                            {4},
                                                            {4},
                                                            {5, 6},
                                                            {7, 6, 8, 9, 10},
                                                            {11},
                                                            {12, 6, 13},
                                                            {11},
                                                            {11},
                                                            {14, 6, 15},
                                                            {11},
                                                            {16, 8, 12}}));
    EXPECT_EQ(mats,
              (std::vector<std::string>{"*4", "*5", "Translucent_Glass_Blue", "*6", "[Color M04]1",
                                        "[Color M04]1", "", "[Color B07]", "[Color E01]",
                                        "[Color B07]", "[Color C01]", "[Color M04]", "[Color M04]",
                                        "[Color H02]", "mat1", "[Color_C13]", "[Color E01]"}));
    ASSERT_EQ(nodes.size(), 99u);
    EXPECT_EQ(nodes[3], (std::pair<std::string, std::string>{"Componente#1", "mesh_3"}));
    EXPECT_EQ(nodes[4], (std::pair<std::string, std::string>{"Agrupar#2", "mesh_1"}));
  }
}

}  // namespace
}  // namespace openskp
