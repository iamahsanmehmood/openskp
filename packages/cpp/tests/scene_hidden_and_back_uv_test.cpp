#include <algorithm>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <gtest/gtest.h>
#include <map>
#include <set>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

constexpr double kInch = 0.0254;

const ByteBuffer kPng1x1{
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48,
    0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00,
    0x00, 0x90, 0x77, 0x53, 0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78,
    0x9C, 0x63, 0x38, 0x91, 0x62, 0x04, 0x00, 0x03, 0x56, 0x01, 0x5F, 0xE8, 0x17, 0x84,
    0x52, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
};

double r4(double v) {
  double x = std::round(v * 10000.0) / 10000.0;
  return std::abs(x) < 1e-12 ? 0.0 : x;
}

std::vector<Point3> make_quad(double x0, double y0, double z0) {
  return {{x0, y0, z0}, {x0 + 10.0, y0, z0}, {x0 + 10.0, y0 + 10.0, z0}, {x0, y0 + 10.0, z0}};
}

std::map<int, int> baked_tris_by_z(const Scene& scene) {
  std::map<int, int> out;
  for (const auto& prim : scene.glb_primitives) {
    for (std::size_t t = 0; t < prim.indices.size() / 3; ++t) {
      const auto vi = prim.indices[3 * t];
      const int z = static_cast<int>(std::llround(prim.positions[3 * vi + 1] / kInch));
      out[z] += 1;
    }
  }
  return out;
}

using UvMap = std::map<std::pair<int, int>, std::pair<double, double>>;

struct SideUvs {
  int front_tris = 0;
  int back_tris = 0;
  int ds_tris = 0;
  UvMap front_uvs;
  UvMap back_uvs;
};

SideUvs baked_textured_at_z(const Scene& scene, int z_target) {
  SideUvs res;
  for (const auto& prim : scene.glb_primitives) {
    const auto& mat = scene.gltf_materials.at(prim.material_index);
    if (mat.name != "SignTex") continue;
    const bool ds = mat.double_sided;
    const std::set<std::uint32_t> back_set(prim.back_triangles.begin(), prim.back_triangles.end());
    for (std::size_t t = 0; t < prim.indices.size() / 3; ++t) {
      const auto vi0 = prim.indices[3 * t];
      if (static_cast<int>(std::llround(prim.positions[3 * vi0 + 1] / kInch)) != z_target) {
        continue;
      }
      const bool is_back = back_set.count(static_cast<std::uint32_t>(t)) > 0;
      if (ds) ++res.ds_tris;
      if (is_back) {
        ++res.back_tris;
      } else {
        ++res.front_tris;
      }
      auto& target = is_back ? res.back_uvs : res.front_uvs;
      for (int k = 0; k < 3; ++k) {
        const auto vi = prim.indices[3 * t + k];
        const int x = static_cast<int>(std::llround(prim.positions[3 * vi] / kInch));
        const int y = static_cast<int>(std::llround(-prim.positions[3 * vi + 2] / kInch));
        target[{x, y}] = {r4(prim.uvs[2 * vi]), r4(prim.uvs[2 * vi + 1])};
      }
    }
  }
  return res;
}

SideUvs instanced_resource_uvs(const InstancedScene& instanced, const std::string& res_id) {
  SideUvs out;
  auto it = std::find_if(instanced.mesh_resources.begin(), instanced.mesh_resources.end(),
                         [&](const InstancedMeshResource& r) { return r.id == res_id; });
  if (it == instanced.mesh_resources.end()) return out;
  for (const auto& prim : it->primitives) {
    const auto& mat = instanced.gltf_materials.at(prim.material_index);
    const bool ds = mat.double_sided;
    const std::set<std::uint32_t> back_set(prim.back_triangles.begin(), prim.back_triangles.end());
    for (std::size_t t = 0; t < prim.indices.size() / 3; ++t) {
      const bool is_back = back_set.count(static_cast<std::uint32_t>(t)) > 0;
      if (ds) ++out.ds_tris;
      if (is_back) {
        ++out.back_tris;
      } else {
        ++out.front_tris;
      }
      auto& target = is_back ? out.back_uvs : out.front_uvs;
      for (int k = 0; k < 3; ++k) {
        const auto vi = prim.indices[3 * t + k];
        const int x = static_cast<int>(std::llround(prim.positions[3 * vi] / kInch));
        const int y = static_cast<int>(std::llround(-prim.positions[3 * vi + 2] / kInch));
        target[{x, y}] = {r4(prim.uvs[2 * vi]), r4(prim.uvs[2 * vi + 1])};
      }
    }
  }
  return out;
}

SkpFile build_writer_model() {
  const auto tmp_png = std::filesystem::temp_directory_path() / "openskp_754_tex.png";
  {
    std::ofstream out(tmp_png, std::ios::binary);
    out.write(reinterpret_cast<const char*>(kPng1x1.data()),
              static_cast<std::streamsize>(kPng1x1.size()));
  }
  auto b = create();
  const int sign_tex =
      b->add_texture_material("SignTex", tmp_png, 20.0, 10.0, std::nullopt, std::string("tex.png"));
  std::error_code ec;
  std::filesystem::remove(tmp_png, ec);

  auto& hidden_comp_def = b->add_component_definition("HiddenCompDef");
  hidden_comp_def.add_face(make_quad(0, 0, 1));
  hidden_comp_def.close();

  GroupOptions grp_opts;
  grp_opts.name = "HiddenGroup";
  grp_opts.translation = {60.0, 0.0, 39.0};
  grp_opts.hidden = true;
  auto& grp = b->add_group(grp_opts);
  grp.add_face(make_quad(0, 0, 1));
  grp.close();

  auto& leaf_def = b->add_component_definition("NestedLeafDef");
  leaf_def.add_face(make_quad(0, 0, 1));
  leaf_def.close();

  auto& outer_vis_def = b->add_component_definition("OuterWithHiddenChildDef");
  InstanceOptions inner_hid_opts;
  inner_hid_opts.name = "InnerHiddenInst";
  inner_hid_opts.hidden = true;
  outer_vis_def.add_instance(leaf_def, inner_hid_opts);
  outer_vis_def.close();

  auto& outer_hid_def = b->add_component_definition("OuterWithVisibleChildDef");
  InstanceOptions inner_vis_opts;
  inner_vis_opts.name = "InnerVisibleInst";
  inner_vis_opts.hidden = false;
  outer_hid_def.add_instance(leaf_def, inner_vis_opts);
  outer_hid_def.close();

  auto& mixed_def = b->add_component_definition("MixedFacesDef");
  mixed_def.add_face(make_quad(0, 0, 1));
  FaceOptions hid_face_opts;
  hid_face_opts.hidden = true;
  mixed_def.add_face(make_quad(0, 0, 6), hid_face_opts);
  mixed_def.close();

  auto& inh_def = b->add_component_definition("InheritedBackDef");
  FaceOptions inh_face_opts;
  inh_face_opts.material = sign_tex;
  inh_face_opts.front_uv = {
      {{0.0, 0.0, 1.0}, {0.3, 0.4}},
      {{10.0, 0.0, 1.0}, {2.3, 0.4}},
      {{0.0, 10.0, 1.0}, {0.3, 1.9}},
  };
  inh_def.add_face(make_quad(0, 0, 1), inh_face_opts);
  inh_def.close();

  b->add_face(make_quad(0, 0, 10));
  b->add_face(make_quad(20, 0, 20), hid_face_opts);

  InstanceOptions hc_opts;
  hc_opts.name = "HiddenCompInst";
  hc_opts.translation = {40.0, 0.0, 29.0};
  hc_opts.hidden = true;
  b->add_instance(hidden_comp_def, hc_opts);

  InstanceOptions vo_opts;
  vo_opts.name = "VisibleOuterInst";
  vo_opts.translation = {80.0, 0.0, 49.0};
  vo_opts.hidden = false;
  b->add_instance(outer_vis_def, vo_opts);

  InstanceOptions ho_opts;
  ho_opts.name = "HiddenOuterInst";
  ho_opts.translation = {100.0, 0.0, 59.0};
  ho_opts.hidden = true;
  b->add_instance(outer_hid_def, ho_opts);

  InstanceOptions ma_opts;
  ma_opts.name = "MixedCopyA";
  ma_opts.translation = {120.0, 0.0, 69.0};
  b->add_instance(mixed_def, ma_opts);

  InstanceOptions mb_opts;
  mb_opts.name = "MixedCopyB";
  mb_opts.translation = {140.0, 0.0, 79.0};
  b->add_instance(mixed_def, mb_opts);

  FaceOptions diff_opts;
  diff_opts.material = sign_tex;
  diff_opts.back_material = sign_tex;
  diff_opts.front_uv = {
      {{160.0, 0.0, 90.0}, {0.0, 0.0}},
      {{170.0, 0.0, 90.0}, {1.0, 0.0}},
      {{160.0, 10.0, 90.0}, {0.0, 0.5}},
  };
  diff_opts.back_uv = {
      {{160.0, 0.0, 90.0}, {0.25, 0.15}},
      {{170.0, 0.0, 90.0}, {2.25, 0.15}},
      {{160.0, 10.0, 90.0}, {0.25, 1.65}},
  };
  b->add_face(make_quad(160, 0, 90), diff_opts);

  FaceOptions same_opts;
  same_opts.material = sign_tex;
  same_opts.back_material = sign_tex;
  same_opts.front_uv = {
      {{180.0, 0.0, 100.0}, {0.1, 0.2}},
      {{190.0, 0.0, 100.0}, {1.1, 0.2}},
      {{180.0, 10.0, 100.0}, {0.1, 1.2}},
  };
  same_opts.back_uv = same_opts.front_uv;
  b->add_face(make_quad(180, 0, 100), same_opts);

  InstanceOptions pp_opts;
  pp_opts.name = "PaintedParentInst";
  pp_opts.translation = {200.0, 0.0, 109.0};
  pp_opts.material = sign_tex;
  b->add_instance(inh_def, pp_opts);

  return SkpFile::from_buffer(b->to_bytes());
}

void assert_ground_truth(const SkpFile& skp) {
  const auto baked = skp.build_scene();
  const std::map<int, int> expected_z{{10, 4}, {70, 4}, {80, 4}, {90, 4}, {100, 2}, {110, 4}};
  EXPECT_EQ(baked_tris_by_z(baked), expected_z);

  std::map<std::string, const InstanceNode*> top_baked;
  for (const auto& n : baked.scene_hierarchy.children) top_baked[n.name] = &n;
  EXPECT_EQ(top_baked.size(), 4u);
  ASSERT_TRUE(top_baked.count("VisibleOuterInst"));
  EXPECT_TRUE(top_baked.at("VisibleOuterInst")->children.empty());

  const auto c6 = baked_textured_at_z(baked, 90);
  EXPECT_EQ(std::make_tuple(c6.front_tris, c6.back_tris, c6.ds_tris), std::make_tuple(2, 2, 0));
  const UvMap exp_f6{{{160, 0}, {0.0, 0.0}},
                     {{170, 0}, {1.0, 0.0}},
                     {{170, 10}, {1.0, 0.5}},
                     {{160, 10}, {0.0, 0.5}}};
  const UvMap exp_b6{{{160, 0}, {0.25, 0.15}},
                     {{170, 0}, {2.25, 0.15}},
                     {{170, 10}, {2.25, 1.65}},
                     {{160, 10}, {0.25, 1.65}}};
  EXPECT_EQ(c6.front_uvs, exp_f6);
  EXPECT_EQ(c6.back_uvs, exp_b6);

  const auto c7 = baked_textured_at_z(baked, 100);
  EXPECT_EQ(std::make_tuple(c7.front_tris, c7.back_tris, c7.ds_tris), std::make_tuple(2, 0, 2));
  const UvMap exp_f7{{{180, 0}, {0.1, 0.2}},
                     {{190, 0}, {1.1, 0.2}},
                     {{190, 10}, {1.1, 1.2}},
                     {{180, 10}, {0.1, 1.2}}};
  EXPECT_EQ(c7.front_uvs, exp_f7);
  EXPECT_TRUE(c7.back_uvs.empty());

  const auto c8 = baked_textured_at_z(baked, 110);
  EXPECT_EQ(std::make_tuple(c8.front_tris, c8.back_tris, c8.ds_tris), std::make_tuple(2, 2, 0));
  const UvMap exp_f8{{{200, 0}, {0.3, 0.4}},
                     {{210, 0}, {2.3, 0.4}},
                     {{210, 10}, {2.3, 1.9}},
                     {{200, 10}, {0.3, 1.9}}};
  const UvMap exp_b8{{{200, 0}, {0.0, 0.0}},
                     {{210, 0}, {1.0, 0.0}},
                     {{210, 10}, {1.0, 0.5}},
                     {{200, 10}, {0.0, 0.5}}};
  EXPECT_EQ(c8.front_uvs, exp_f8);
  EXPECT_EQ(c8.back_uvs, exp_b8);

  ParseOptions all_opts;
  all_opts.include_hidden = true;
  const auto baked_all = skp.build_scene(all_opts);
  const std::map<int, int> expected_all_z{{10, 4}, {20, 4},  {30, 4}, {40, 4}, {50, 4},
                                          {60, 4}, {70, 4},  {75, 4}, {80, 4}, {85, 4},
                                          {90, 4}, {100, 2}, {110, 4}};
  EXPECT_EQ(baked_tris_by_z(baked_all), expected_all_z);

  const auto inst = skp.build_instanced_scene();
  std::map<std::string, const InstancedNode*> top_inst;
  for (const auto& n : inst.scene_hierarchy.children) top_inst[n.name] = &n;
  EXPECT_EQ(top_inst.at("HiddenCompInst")->hidden, std::optional<bool>(true));
  EXPECT_EQ(top_inst.at("HiddenGroup")->hidden, std::optional<bool>(true));
  EXPECT_EQ(top_inst.at("VisibleOuterInst")->hidden, std::optional<bool>(false));
  ASSERT_EQ(top_inst.at("VisibleOuterInst")->children.size(), 1u);
  EXPECT_EQ(top_inst.at("VisibleOuterInst")->children[0].name, "InnerHiddenInst");
  EXPECT_EQ(top_inst.at("VisibleOuterInst")->children[0].hidden, std::optional<bool>(true));
  EXPECT_EQ(top_inst.at("HiddenOuterInst")->hidden, std::optional<bool>(true));
  ASSERT_EQ(top_inst.at("HiddenOuterInst")->children.size(), 1u);
  EXPECT_EQ(top_inst.at("HiddenOuterInst")->children[0].name, "InnerVisibleInst");
  EXPECT_EQ(top_inst.at("HiddenOuterInst")->children[0].hidden, std::optional<bool>(false));

  EXPECT_EQ(top_inst.at("MixedCopyA")->mesh_resource_id,
            top_inst.at("MixedCopyB")->mesh_resource_id);
  const auto res_tris_of = [](const InstancedScene& s, const std::string& id) {
    int total = 0;
    for (const auto& r : s.mesh_resources) {
      if (r.id == id) {
        for (const auto& p : r.primitives) total += static_cast<int>(p.indices.size() / 3);
      }
    }
    return total;
  };
  EXPECT_EQ(res_tris_of(inst, *top_inst.at("MixedCopyA")->mesh_resource_id), 4);
  EXPECT_EQ(res_tris_of(inst, *inst.scene_hierarchy.mesh_resource_id), 10);

  const auto ic8 =
      instanced_resource_uvs(inst, *top_inst.at("PaintedParentInst")->mesh_resource_id);
  EXPECT_EQ(std::make_tuple(ic8.front_tris, ic8.back_tris, ic8.ds_tris), std::make_tuple(2, 2, 0));
  const UvMap exp_if8{
      {{0, 0}, {0.3, 0.4}}, {{10, 0}, {2.3, 0.4}}, {{10, 10}, {2.3, 1.9}}, {{0, 10}, {0.3, 1.9}}};
  const UvMap exp_ib8{
      {{0, 0}, {0.0, 0.0}}, {{10, 0}, {1.0, 0.0}}, {{10, 10}, {1.0, 0.5}}, {{0, 10}, {0.0, 0.5}}};
  EXPECT_EQ(ic8.front_uvs, exp_if8);
  EXPECT_EQ(ic8.back_uvs, exp_ib8);

  const auto inst_all = skp.build_instanced_scene(all_opts);
  std::map<std::string, const InstancedNode*> top_inst_all;
  for (const auto& n : inst_all.scene_hierarchy.children) top_inst_all[n.name] = &n;
  EXPECT_EQ(res_tris_of(inst_all, *top_inst_all.at("MixedCopyA")->mesh_resource_id), 8);
  EXPECT_EQ(res_tris_of(inst_all, *inst_all.scene_hierarchy.mesh_resource_id), 14);
}

TEST(SceneHiddenAndBackUv, SdkGroundTruthFixturesMatchSketchUp) {
  for (const char* fname :
       {"sdk_scene_hidden_back_uv_2017.skp", "sdk_scene_hidden_back_uv_2020.skp",
        "sdk_scene_hidden_back_uv_2021.skp"}) {
    SCOPED_TRACE(fname);
    assert_ground_truth(SkpFile::open(test::fixture(fname)));
  }
}

TEST(SceneHiddenAndBackUv, ClassicWriterRoundtripMatchesGroundTruth) {
  assert_ground_truth(build_writer_model());
}

}  // namespace
}  // namespace openskp
