#include <gtest/gtest.h>

#include "internal.hpp"

namespace openskp {
namespace {

RawParsed triangle_with_materials(bool distinct_back) {
  RawParsed parsed;
  parsed.root.builder.vertices = {{1, {0, 0, 0}}, {2, {1, 0, 0}}, {3, {0, 1, 0}}};
  parsed.root.builder.edges = {{10, {1, 2}}, {11, {2, 3}}, {12, {3, 1}}};
  RawFace face;
  face.loops = {{{10, 1}, {11, 1}, {12, 1}}};
  face.normal = {0, 0, 1};
  face.material_id = 100;
  face.back_material_id = distinct_back ? std::optional<EntityId>{200} : face.material_id;
  parsed.root.builder.faces.emplace(20, std::move(face));

  auto front = std::make_shared<RawMaterial>();
  front->name = "front";
  front->r = 10;
  front->g = 20;
  front->b = 30;
  front->transparency = 0.5;
  parsed.materials.emplace(front->name, front);
  parsed.material_id_to_name.emplace(100, front->name);

  auto back = std::make_shared<RawMaterial>();
  back->name = "back";
  back->r = 40;
  back->g = 50;
  back->b = 60;
  back->transparency = 0.25;
  parsed.materials.emplace(back->name, back);
  parsed.material_id_to_name.emplace(200, back->name);
  return parsed;
}

double winding_normal_dot(const GlbPrimitive& primitive) {
  const auto first = primitive.indices[0] * 3;
  const auto second = primitive.indices[1] * 3;
  const auto third = primitive.indices[2] * 3;
  Vec3 a{primitive.positions[second] - primitive.positions[first],
         primitive.positions[second + 1] - primitive.positions[first + 1],
         primitive.positions[second + 2] - primitive.positions[first + 2]};
  Vec3 b{primitive.positions[third] - primitive.positions[first],
         primitive.positions[third + 1] - primitive.positions[first + 1],
         primitive.positions[third + 2] - primitive.positions[first + 2]};
  Vec3 cross{a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
  return cross[0] * primitive.normals[first] + cross[1] * primitive.normals[first + 1] +
         cross[2] * primitive.normals[first + 2];
}

TEST(Scene, UsesOneDoubleSidedPrimitiveWhenFaceMaterialsMatch) {
  auto scene = build_scene_raw(triangle_with_materials(false), {});
  ASSERT_EQ(scene.glb_primitives.size(), 1);
  ASSERT_EQ(scene.gltf_materials.size(), 1);
  EXPECT_TRUE(scene.gltf_materials[0].double_sided);
  EXPECT_DOUBLE_EQ(scene.gltf_materials[0].pbr_metallic_roughness.base_color_factor[3], 0.5);
}

TEST(Scene, PreservesDistinctFrontAndBackFaceMaterials) {
  auto scene = build_scene_raw(triangle_with_materials(true), {});
  ASSERT_EQ(scene.glb_primitives.size(), 2);
  ASSERT_EQ(scene.gltf_materials.size(), 2);

  bool found_front = false;
  bool found_back = false;
  for (const auto& primitive : scene.glb_primitives) {
    const auto& material = scene.gltf_materials.at(primitive.material_index);
    EXPECT_FALSE(material.double_sided);
    ASSERT_GE(primitive.normals.size(), 2);
    if (material.pbr_metallic_roughness.base_color_factor[0] == 10.0 / 255.0) {
      found_front = true;
      EXPECT_GT(primitive.normals[1], 0);
      EXPECT_DOUBLE_EQ(material.pbr_metallic_roughness.base_color_factor[3], 0.5);
    } else if (material.pbr_metallic_roughness.base_color_factor[0] == 40.0 / 255.0) {
      found_back = true;
      EXPECT_LT(primitive.normals[1], 0);
      EXPECT_DOUBLE_EQ(material.pbr_metallic_roughness.base_color_factor[3], 0.25);
    }
  }
  EXPECT_TRUE(found_front);
  EXPECT_TRUE(found_back);
}

// A material's overall opacity can come from either of two independent
// SketchUp mechanisms: the plain RGBA color record's alpha byte
// (RawMaterial::a), or the newer XML material definition's own
// trans/useTrans attribute (RawMaterial::transparency, already exercised by
// UsesOneDoubleSidedPrimitiveWhenFaceMaterialsMatch above). Before this fix,
// material_color() only read transparency - a's default (255, fully
// opaque) meant a translucent material written via the raw color byte (as
// SkpBuilder::add_material's 4-channel overload does) lost its alpha
// entirely once baked into the scene.
RawParsed triangle_with_raw_alpha(int alpha) {
  RawParsed parsed;
  parsed.root.builder.vertices = {{1, {0, 0, 0}}, {2, {1, 0, 0}}, {3, {0, 1, 0}}};
  parsed.root.builder.edges = {{10, {1, 2}}, {11, {2, 3}}, {12, {3, 1}}};
  RawFace face;
  face.loops = {{{10, 1}, {11, 1}, {12, 1}}};
  face.normal = {0, 0, 1};
  face.material_id = 100;
  face.back_material_id = face.material_id;
  parsed.root.builder.faces.emplace(20, std::move(face));

  auto mat = std::make_shared<RawMaterial>();
  mat->name = "glass";
  mat->r = 40;
  mat->g = 70;
  mat->b = 100;
  mat->a = alpha;
  // transparency left at its default (1.0) - this material's opacity comes
  // entirely from the raw color alpha byte, not the XML mechanism.
  parsed.materials.emplace(mat->name, mat);
  parsed.material_id_to_name.emplace(100, mat->name);
  return parsed;
}

TEST(Scene, PropagatesRawColorAlphaByteIntoBaseColorFactor) {
  auto scene = build_scene_raw(triangle_with_raw_alpha(128), {});
  ASSERT_EQ(scene.gltf_materials.size(), 1);
  EXPECT_DOUBLE_EQ(scene.gltf_materials[0].pbr_metallic_roughness.base_color_factor[3],
                   128.0 / 255.0);
}

TEST(Scene, LeavesFullyOpaqueRawAlphaByteForByteUnchanged) {
  auto scene = build_scene_raw(triangle_with_raw_alpha(255), {});
  ASSERT_EQ(scene.gltf_materials.size(), 1);
  EXPECT_DOUBLE_EQ(scene.gltf_materials[0].pbr_metallic_roughness.base_color_factor[3], 1.0);
}

const std::vector<double> kIdentityMatrix{1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1};

RawParsed placed_instance(std::string instance_name, std::string def_name,
                          ParsedAttrDictionaries dicts,
                          std::map<std::string, std::string> properties) {
  RawParsed parsed;
  RawDefinition definition;
  definition.name = std::move(def_name);
  parsed.definitions.emplace(1, std::move(definition));
  RawInstance instance;
  instance.name = std::move(instance_name);
  instance.ref_idx = 1;
  instance.matrix = kIdentityMatrix;
  instance.properties = std::move(properties);
  instance.attribute_dicts = std::move(dicts);
  parsed.root.builder.instances.push_back(std::move(instance));
  return parsed;
}

ParsedAttrDictionaries sketchup_and_plugin_dicts() {
  ParsedAttrDictionaries dicts;
  dicts["dynamic_attributes"] = {{"name", ParsedAttribute::from_string("FromDC")},
                                 {"width", ParsedAttribute::from_string("10")}};
  dicts["SU_InstanceSet"] = {{"Owner", ParsedAttribute::from_string("")}};
  dicts["fbd-einfo"] = {{"name", ParsedAttribute::from_string("FromPlugin")}};
  return dicts;
}

// Model-level Instance::attribute_dictionaries keeps every dictionary.
// Scene nodes drop dynamic_attributes (already on properties) and
// SU_InstanceSet, and neither name may override the display name.
// Mirrors scene.py / instanced_scene.py.
TEST(Scene, SceneOmitsSketchUpDictionariesTheModelKeeps) {
  const std::map<std::string, std::string> properties{{"name", "FromDC"}, {"width", "10"}};
  auto model = build_model(
      placed_instance("GLB-12", "wall_def", sketchup_and_plugin_dicts(), properties), {});
  ASSERT_EQ(model.root().instances.size(), 1u);
  const auto& inst = model.root().instances[0];
  EXPECT_EQ(inst.attribute_dictionaries.at("dynamic_attributes").at("name"), "FromDC");
  EXPECT_EQ(inst.attribute_dictionaries.at("dynamic_attributes").at("width"), "10");
  EXPECT_EQ(inst.attribute_dictionaries.at("SU_InstanceSet").at("Owner"), "");
  EXPECT_EQ(inst.attribute_dictionaries.at("fbd-einfo").at("name"), "FromPlugin");

  auto scene = build_scene_raw(
      placed_instance("GLB-12", "wall_def", sketchup_and_plugin_dicts(), properties), {});
  ASSERT_EQ(scene.scene_hierarchy.children.size(), 1u);
  const auto& baked = scene.scene_hierarchy.children[0];
  EXPECT_EQ(baked.name, "FromPlugin");
  EXPECT_EQ(baked.properties, properties);
  EXPECT_EQ(baked.attribute_dictionaries,
            (std::map<std::string, std::map<std::string, std::string>>{
                {"fbd-einfo", {{"name", "FromPlugin"}}}}));

  auto instanced = build_instanced_scene_raw(
      placed_instance("GLB-12", "wall_def", sketchup_and_plugin_dicts(), properties), {});
  ASSERT_EQ(instanced.scene_hierarchy.children.size(), 1u);
  const auto& node = instanced.scene_hierarchy.children[0];
  EXPECT_EQ(node.name, "FromPlugin");
  EXPECT_FALSE(node.name_is_generated);
  EXPECT_EQ(node.properties, properties);
  EXPECT_EQ(node.attribute_dictionaries, baked.attribute_dictionaries);
}

TEST(Scene, DynamicAttributesNameDoesNotOverrideDisplayName) {
  ParsedAttrDictionaries dicts;
  dicts["dynamic_attributes"] = {{"name", ParsedAttribute::from_string("FromDC")}};
  dicts["SU_InstanceSet"] = {{"Owner", ParsedAttribute::from_string("")}};
  const std::map<std::string, std::string> properties{{"name", "FromDC"}};

  auto scene = build_scene_raw(placed_instance("", "Group#1", dicts, properties), {});
  ASSERT_EQ(scene.scene_hierarchy.children.size(), 1u);
  EXPECT_EQ(scene.scene_hierarchy.children[0].name, "Component_1");
  EXPECT_TRUE(scene.scene_hierarchy.children[0].attribute_dictionaries.empty());
  EXPECT_EQ(scene.scene_hierarchy.children[0].properties, properties);

  auto instanced = build_instanced_scene_raw(placed_instance("", "Group#1", dicts, properties), {});
  ASSERT_EQ(instanced.scene_hierarchy.children.size(), 1u);
  EXPECT_EQ(instanced.scene_hierarchy.children[0].name, "Component_1");
  EXPECT_TRUE(instanced.scene_hierarchy.children[0].name_is_generated);
  EXPECT_TRUE(instanced.scene_hierarchy.children[0].attribute_dictionaries.empty());
}

TEST(Scene, KeepsWindingAndNormalsAlignedForMirroredInstances) {
  auto parsed = triangle_with_materials(true);
  RawDefinition definition;
  definition.name = "mirrored triangle";
  definition.builder = std::move(parsed.root.builder);
  parsed.definitions.emplace(1, std::move(definition));
  RawInstance instance;
  instance.ref_idx = 1;
  instance.matrix = {-2, 0, 0, 0, 3, 0, 0, 0, 4, 0, 0, 0, 1};
  parsed.root.builder.instances.push_back(std::move(instance));

  auto scene = build_scene_raw(std::move(parsed), {});
  ASSERT_EQ(scene.glb_primitives.size(), 2);
  for (const auto& primitive : scene.glb_primitives) EXPECT_GT(winding_normal_dot(primitive), 0);
}

TEST(Scene, RegistersUnpaintedFrontMaterialBeforeBackMaterialInBakedScene) {
  RawParsed parsed;
  parsed.face_colors = std::make_pair(Color3{255, 255, 255}, Color3{164, 178, 187});
  parsed.root.builder.vertices = {{1, {0, 0, 0}}, {2, {1, 0, 0}}, {3, {0, 1, 0}}};
  parsed.root.builder.edges = {{10, {1, 2}}, {11, {2, 3}}, {12, {3, 1}}};
  RawFace face;
  face.loops = {{{10, 1}, {11, 1}, {12, 1}}};
  face.normal = {0, 0, 1};
  parsed.root.builder.add_face(20, std::move(face));

  auto scene = build_scene_raw(std::move(parsed), {});
  ASSERT_EQ(scene.glb_primitives.size(), 2u);
  ASSERT_EQ(scene.gltf_materials.size(), 2u);
  EXPECT_FALSE(scene.glb_primitives[0].unpainted_back);
  EXPECT_EQ(scene.glb_primitives[0].material_index, 0u);
  EXPECT_TRUE(scene.glb_primitives[1].unpainted_back);
  EXPECT_EQ(scene.glb_primitives[1].material_index, 1u);
  EXPECT_DOUBLE_EQ(scene.gltf_materials[0].pbr_metallic_roughness.base_color_factor[0], 1.0);
  EXPECT_DOUBLE_EQ(scene.gltf_materials[1].pbr_metallic_roughness.base_color_factor[0],
                   164.0 / 255.0);
}

TEST(Scene, PreservesFullPrecisionMaterialOpacityWithoutByteQuantization) {
  auto make_parsed = []() {
    RawParsed parsed;
    parsed.root.builder.vertices = {{1, {0, 0, 0}}, {2, {1, 0, 0}}, {3, {0, 1, 0}},
                                    {4, {2, 0, 0}}, {5, {3, 0, 0}}, {6, {2, 1, 0}}};
    parsed.root.builder.edges = {{10, {1, 2}}, {11, {2, 3}}, {12, {3, 1}},
                                 {13, {4, 5}}, {14, {5, 6}}, {15, {6, 4}}};
    RawFace f1;
    f1.loops = {{{10, 1}, {11, 1}, {12, 1}}};
    f1.normal = {0, 0, 1};
    f1.material_id = 100;
    f1.back_material_id = 100;
    parsed.root.builder.add_face(20, std::move(f1));

    RawFace f2;
    f2.loops = {{{13, 1}, {14, 1}, {15, 1}}};
    f2.normal = {0, 0, 1};
    f2.material_id = 200;
    f2.back_material_id = 200;
    parsed.root.builder.add_face(21, std::move(f2));

    // Both 0.300 and 0.301 round to byte 77 (77/255 = 0.30196078...) under
    // 8-bit quantization; both must preserve exact double opacity and stay
    // distinct materials.
    auto m1 = std::make_shared<RawMaterial>();
    m1->name = "Glass";
    m1->r = 40;
    m1->g = 120;
    m1->b = 200;
    m1->transparency = 0.3;
    parsed.materials.emplace("GlassA", m1);
    parsed.material_id_to_name.emplace(100, "GlassA");

    auto m2 = std::make_shared<RawMaterial>();
    m2->name = "Glass";
    m2->r = 40;
    m2->g = 120;
    m2->b = 200;
    m2->transparency = 0.301;
    parsed.materials.emplace("GlassB", m2);
    parsed.material_id_to_name.emplace(200, "GlassB");
    return parsed;
  };

  auto baked = build_scene_raw(make_parsed(), {});
  ASSERT_EQ(baked.gltf_materials.size(), 2u);
  EXPECT_DOUBLE_EQ(baked.gltf_materials[0].pbr_metallic_roughness.base_color_factor[3], 0.3);
  EXPECT_DOUBLE_EQ(baked.gltf_materials[1].pbr_metallic_roughness.base_color_factor[3], 0.301);

  auto inst = build_instanced_scene_raw(make_parsed(), {});
  ASSERT_EQ(inst.gltf_materials.size(), 2u);
  EXPECT_DOUBLE_EQ(inst.gltf_materials[0].pbr_metallic_roughness.base_color_factor[3], 0.3);
  EXPECT_DOUBLE_EQ(inst.gltf_materials[1].pbr_metallic_roughness.base_color_factor[3], 0.301);
}

}  // namespace
}  // namespace openskp
