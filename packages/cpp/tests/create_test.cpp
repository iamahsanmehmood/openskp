// Tests for openskp::create (packages/cpp/src/create.cpp), the C++ port of
// packages/python/src/openskp/create.py. Mirrors the feature-area coverage of
// packages/python/tests/test_create.py, adapted to this project's GoogleTest/round-trip-through-
// our-own-reader idiom (see legacy_single_material_test.cpp for precedent): most tests build a
// file with SkpBuilder, then parse the resulting bytes back with SkpFile::from_buffer(...).parse()
// and assert on the resulting SkpModel - the same "read your own output back with the
// already-trusted reader" validation strategy this project already uses on the read side.

#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <gtest/gtest.h>
#include <map>
#include <string>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

// A local constant instead of <cmath>'s non-standard M_PI (MSVC only defines it with
// _USE_MATH_DEFINES set before <cmath> is first included, which isn't guaranteed here) - avoids
// that portability trap across this project's GCC/Clang/MSVC CI matrix.
constexpr double kPi = 3.14159265358979323846;

SkpModel round_trip(SkpBuilder& builder) {
  ByteBuffer bytes = builder.to_bytes();
  return SkpFile::from_buffer(bytes).parse();
}

// A syntactically-tiny PNG - just the magic bytes plus filler. write_textured_material embeds
// image bytes verbatim without decoding them as a real image, so this is sufficient to exercise
// the writer/reader's own byte plumbing without needing a real PNG encoder in the test.
ByteBuffer fake_png_bytes() {
  ByteBuffer data = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
  data.insert(data.end(), 64, 0x42);
  return data;
}

// ---------------------------------------------------------------------------------------------
// Single face / basic geometry.
// ---------------------------------------------------------------------------------------------

TEST(Create, SingleFaceRoundTrips) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}});

  SkpModel model = round_trip(*builder);
  const Definition& root = model.root();
  ASSERT_EQ(root.faces.size(), 1u);
  EXPECT_EQ(root.vertices.size(), 4u);
  EXPECT_EQ(root.edges.size(), 4u);

  std::vector<Point3> expected = {{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}};
  for (const auto& p : expected) {
    bool found = false;
    for (const auto& [id, v] : root.vertices) {
      if (v.x == p[0] && v.y == p[1] && v.z == p[2]) found = true;
    }
    EXPECT_TRUE(found) << "expected vertex (" << p[0] << ", " << p[1] << ", " << p[2]
                       << ") not found";
  }
}

TEST(Create, SharedVerticesAndEdgesAreDeduplicated) {
  auto builder = create();
  // Two triangles sharing an edge - the shared 2 vertices/1 edge should not be duplicated.
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}});
  builder->add_face({{0, 0, 0}, {10, 10, 0}, {0, 10, 0}});

  SkpModel model = round_trip(*builder);
  const Definition& root = model.root();
  EXPECT_EQ(root.faces.size(), 2u);
  EXPECT_EQ(root.vertices.size(), 4u);  // not 6
  EXPECT_EQ(root.edges.size(), 5u);     // not 6
}

TEST(Create, FaceRequiresAtLeast3Points) {
  auto builder = create();
  EXPECT_THROW(builder->add_face({{0, 0, 0}, {1, 0, 0}}), SkpWriteError);
}

TEST(Create, NonCoplanarFaceRaisesWithoutAutoTriangulate) {
  auto builder = create();
  EXPECT_THROW(builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 5}, {0, 10, 0}}), SkpWriteError);
}

// ---------------------------------------------------------------------------------------------
// Material/layer handle validation.
// ---------------------------------------------------------------------------------------------

std::vector<Point3> square_pts() { return {{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}; }

TEST(Create, AddFaceRejectsALayerHandlePassedAsMaterial) {
  // The exact real-world mistake this guards against: a caller accidentally passes a layer
  // handle into FaceOptions::material (e.g. via a field mix-up in a wrapper function around
  // add_face). Before this check, the layer's slot silently became a dangling material
  // reference - openskp's own reader tolerated it, but real SketchUp rejected the resulting
  // file outright.
  auto builder = create();
  int layer = builder->add_layer("Layer0");
  FaceOptions opts;
  opts.material = layer;
  EXPECT_THROW(builder->add_face(square_pts(), opts), SkpWriteError);
}

TEST(Create, AddFaceRejectsAMaterialHandlePassedAsLayer) {
  auto builder = create();
  int mat = builder->add_material("Red", Color3{255, 0, 0});
  FaceOptions opts;
  opts.layer = mat;
  EXPECT_THROW(builder->add_face(square_pts(), opts), SkpWriteError);
}

TEST(Create, AddFaceRejectsAnUnrelatedBackMaterialHandle) {
  auto builder = create();
  int layer = builder->add_layer("Layer0");
  FaceOptions opts;
  opts.back_material = layer;
  EXPECT_THROW(builder->add_face(square_pts(), opts), SkpWriteError);
}

TEST(Create, AddFaceRejectsAHandleFromADifferentBuilder) {
  auto other_builder = create();
  int stray_material = other_builder->add_material("Blue", Color3{0, 0, 255});
  auto builder = create();
  FaceOptions opts;
  opts.material = stray_material;
  EXPECT_THROW(builder->add_face(square_pts(), opts), SkpWriteError);
}

TEST(Create, AddInstanceRejectsALayerHandlePassedAsMaterial) {
  auto builder = create();
  int layer = builder->add_layer("Layer0");
  auto& chair = builder->add_component_definition("Chair");
  chair.add_face(square_pts());
  chair.close();
  InstanceOptions opts;
  opts.material = layer;
  EXPECT_THROW(builder->add_instance(chair, opts), SkpWriteError);
}

TEST(Create, AddGroupRejectsAnUnrelatedLayerHandle) {
  auto builder = create();
  int mat = builder->add_material("Red", Color3{255, 0, 0});
  GroupOptions opts;
  opts.name = "Table";
  opts.layer = mat;
  EXPECT_THROW(builder->add_group(opts), SkpWriteError);
}

TEST(Create, ComponentScopeAddFaceRejectsAnUnrelatedHandle) {
  auto builder = create();
  int layer = builder->add_layer("Layer0");
  auto& chair = builder->add_component_definition("Chair");
  FaceOptions opts;
  opts.material = layer;
  EXPECT_THROW(chair.add_face(square_pts(), opts), SkpWriteError);
  // the definition must still be usable after a rejected call
  chair.add_face(square_pts());
}

TEST(Create, AddFaceAcceptsARealMaterialAndLayer) {
  auto builder = create();
  int mat = builder->add_material("Red", Color3{255, 0, 0});
  int layer = builder->add_layer("MyLayer");
  FaceOptions opts;
  opts.material = mat;
  opts.layer = layer;
  builder->add_face(square_pts(), opts);
  EXPECT_GT(builder->to_bytes().size(), 0u);
}

// ---------------------------------------------------------------------------------------------
// Materials.
// ---------------------------------------------------------------------------------------------

TEST(Create, SolidMaterialRoundTrips) {
  auto builder = create();
  int red = builder->add_material("Red", Color3{255, 0, 0});
  FaceOptions opts;
  opts.material = red;
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.materials.size(), 1u);
  EXPECT_EQ(model.materials[0].name, "Red");
  EXPECT_EQ(model.materials[0].color[0], 255);
  EXPECT_EQ(model.materials[0].color[1], 0);
  EXPECT_EQ(model.materials[0].color[2], 0);

  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  ASSERT_TRUE(f.material_id.has_value());
  const Material* mat = model.material_by_id(*f.material_id);
  ASSERT_NE(mat, nullptr);
  EXPECT_EQ(mat->name, "Red");
}

TEST(Create, DuplicateMaterialNameReturnsSameHandle) {
  auto builder = create();
  int a = builder->add_material("Blue", Color3{0, 0, 255});
  int b = builder->add_material("Blue", Color3{10, 10, 10});  // different rgba is ignored on repeat
  EXPECT_EQ(a, b);
  EXPECT_EQ(builder->materials_by_name.at("Blue"), a);
}

TEST(Create, TexturedMaterialRoundTrips) {
  auto tmp_path = std::filesystem::temp_directory_path() / "openskp_create_test_texture.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  int brick = builder->add_texture_material("Brick", tmp_path);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(tmp_path);

  ASSERT_EQ(model.materials.size(), 1u);
  const Material& mat = model.materials[0];
  EXPECT_EQ(mat.name, "Brick");
  ASSERT_TRUE(mat.texture.has_value());
  ASSERT_TRUE(mat.texture->data.has_value());
  EXPECT_EQ(*mat.texture->data, fake_png_bytes());
}

TEST(Create, FolderOfATextureOrImageIsNotStored) {
  const auto folder = std::filesystem::temp_directory_path() / "openskp-private-folder";
  std::filesystem::create_directories(folder);
  const auto png_path = folder / "tex.png";
  {
    std::ofstream f(png_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  int brick = builder->add_texture_material("Brick", png_path);
  builder->add_texture_material("Options", png_path, TextureMaterialOptions{});
  TextureMaterialOptions chosen;
  chosen.filename = "C:/Textures/tex.png";
  builder->add_texture_material("Chosen", png_path, chosen);
  builder->add_image(png_path, 48, 36);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove_all(folder);

  std::map<std::string, std::string> stored;
  for (const Material& mat : model.materials) {
    ASSERT_TRUE(mat.texture.has_value()) << mat.name;
    EXPECT_EQ(mat.texture->filename.find("private-folder"), std::string::npos) << mat.name;
    stored[mat.name] = mat.texture->filename;
  }
  EXPECT_EQ(stored["Brick"], "tex.png");
  EXPECT_EQ(stored["Options"], "tex.png");
  EXPECT_EQ(stored["Chosen"], "C:/Textures/tex.png");
}

TEST(Create, TexturedMaterialFromBytesRoundTrips) {
  auto builder = create();
  TextureMaterialOptions topts;
  topts.width = 24.0;
  topts.height = 12.0;
  int brick = builder->add_texture_material_bytes("Brick", fake_png_bytes(), topts);
  EXPECT_EQ(builder->add_texture_material_bytes("Brick", fake_png_bytes()), brick);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.materials.size(), 1u);
  const Material& mat = model.materials[0];
  EXPECT_EQ(mat.name, "Brick");
  ASSERT_TRUE(mat.texture.has_value());
  ASSERT_TRUE(mat.texture->data.has_value());
  EXPECT_EQ(*mat.texture->data, fake_png_bytes());
  EXPECT_EQ(mat.texture->filename, "Brick.png");
  EXPECT_DOUBLE_EQ(mat.texture->width, 24.0);
  EXPECT_DOUBLE_EQ(mat.texture->height, 12.0);
}

TEST(Create, TexturedMaterialFromBytesRejectsEmptyAndUnknownBytes) {
  auto builder = create();
  EXPECT_THROW(builder->add_texture_material_bytes("Empty", ByteBuffer{}), SkpWriteError);
  EXPECT_THROW(builder->add_texture_material_bytes("Gif", ByteBuffer{'G', 'I', 'F', '8', '9', 'a'}),
               SkpWriteError);
}

TEST(Create, TexturedMaterialDefaultAppliedHeightIsOneNotCorrupted) {
  // Regression test for a real bug: until 2026-08-28, an omitted
  // applied_height wrote a corrupted internal sentinel byte pattern
  // (~1.29e-231) instead of a real number - confirmed via real SketchUp
  // screenshots to render as a streaky, vertically-smeared texture.
  // add_texture_material's applied WIDTH is unconditionally 1.0 (a
  // deliberate ground-truth value); height should match it by default
  // now, not silently corrupt every caller who doesn't know to pass
  // applied_height=1.0 explicitly.
  auto tmp_path = std::filesystem::temp_directory_path() / "openskp_create_test_texture_height.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  int brick = builder->add_texture_material("Brick", tmp_path);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(tmp_path);

  ASSERT_EQ(model.materials.size(), 1u);
  ASSERT_TRUE(model.materials[0].texture.has_value());
  EXPECT_DOUBLE_EQ(model.materials[0].texture->width, 1.0);
  EXPECT_DOUBLE_EQ(model.materials[0].texture->height, 1.0);
}

TEST(Create, TexturedMaterialExplicitAppliedHeightStillOverridable) {
  auto tmp_path =
      std::filesystem::temp_directory_path() / "openskp_create_test_texture_height2.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  int brick = builder->add_texture_material("Brick", tmp_path, 48.0);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(tmp_path);

  ASSERT_EQ(model.materials.size(), 1u);
  ASSERT_TRUE(model.materials[0].texture.has_value());
  EXPECT_DOUBLE_EQ(model.materials[0].texture->height, 48.0);
}

// Real SketchUp writes the material's own tile size in BOTH axes (a file authored in SketchUp
// Web carries 8.0 x 16.0 for a brick); a texture applied without positioning carries no per-face
// UV record, so this pair IS its mapping (openskp#252).
TEST(Create, TexturedMaterialAppliedSizeFullyOverridable) {
  auto tmp_path = std::filesystem::temp_directory_path() / "openskp_create_test_texture_size.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  int brick = builder->add_texture_material("Brick", tmp_path, 16.0, 8.0);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(tmp_path);

  ASSERT_EQ(model.materials.size(), 1u);
  ASSERT_TRUE(model.materials[0].texture.has_value());
  EXPECT_DOUBLE_EQ(model.materials[0].texture->width, 8.0);
  EXPECT_DOUBLE_EQ(model.materials[0].texture->height, 16.0);
}

TEST(Create, TexturedMaterialCarriesOpacity) {
  auto tmp_path =
      std::filesystem::temp_directory_path() / "openskp_create_test_texture_opacity.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  int voile = builder->add_texture_material("Voile", tmp_path, std::nullopt, std::nullopt, 0.5);
  FaceOptions opts;
  opts.material = voile;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(tmp_path);

  ASSERT_EQ(model.materials.size(), 1u);
  EXPECT_NEAR(model.materials[0].transparency, 0.5, 1e-9);
}

TEST(Create, SolidMaterialCarriesOpacity) {
  auto builder = create();
  int glass = builder->add_material("Glass", Color4{200, 220, 255, 255}, 0.35);
  FaceOptions opts;
  opts.material = glass;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);

  ASSERT_EQ(model.materials.size(), 1u);
  EXPECT_NEAR(model.materials[0].transparency, 0.35, 1e-9);
}

TEST(Create, OmittedOpacityStaysFullyOpaque) {
  auto builder = create();
  int red = builder->add_material("Red", Color3{255, 0, 0});
  FaceOptions opts;
  opts.material = red;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);

  ASSERT_EQ(model.materials.size(), 1u);
  EXPECT_DOUBLE_EQ(model.materials[0].transparency, 1.0);
}

TEST(Create, RgbaAlphaBelow255BecomesOpacityAndExplicitOpacityWins) {
  auto builder = create();
  int glass = builder->add_material("Glass", Color4{170, 205, 225, 90});
  int explicit_mat = builder->add_material("Explicit", Color4{170, 205, 225, 90}, 0.5);
  int solid = builder->add_material("Solid", Color3{10, 20, 30});
  FaceOptions f1;
  f1.material = glass;
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, f1);
  FaceOptions f2;
  f2.material = explicit_mat;
  builder->add_face({{0, 0, 10}, {100, 0, 10}, {100, 100, 10}, {0, 100, 10}}, f2);
  FaceOptions f3;
  f3.material = solid;
  builder->add_face({{0, 0, 20}, {100, 0, 20}, {100, 100, 20}, {0, 100, 20}}, f3);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.materials.size(), 3u);
  auto find_mat = [&](const std::string& name) -> const Material& {
    for (const auto& m : model.materials) {
      if (m.name == name) return m;
    }
    throw std::runtime_error("missing material: " + name);
  };
  const auto& mat_glass = find_mat("Glass");
  EXPECT_EQ(mat_glass.color, (Color4{170, 205, 225, 255}));
  EXPECT_NEAR(mat_glass.transparency, 90.0 / 255.0, 1e-9);
  const auto& mat_explicit = find_mat("Explicit");
  EXPECT_EQ(mat_explicit.color, (Color4{170, 205, 225, 255}));
  EXPECT_NEAR(mat_explicit.transparency, 0.5, 1e-9);
  const auto& mat_solid = find_mat("Solid");
  EXPECT_EQ(mat_solid.color, (Color4{10, 20, 30, 255}));
  EXPECT_DOUBLE_EQ(mat_solid.transparency, 1.0);
}

TEST(Create, AddImagePlacesARealImageEntityNotAPlainTexturedFace) {
  auto tmp_path = std::filesystem::temp_directory_path() / "openskp_create_test_image.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto builder = create();
  ImageOptions opts;
  opts.translation = {0, 0, 40};
  opts.rotation = Rotation{{1, 0, 0}, kPi / 2};
  builder->add_image(tmp_path, 48, 36, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(tmp_path);

  int image_def_count = 0;
  EntityId image_def_id = 0;
  for (const auto& [id, def] : model.definitions) {
    if (def.is_image) {
      image_def_count++;
      image_def_id = id;
      EXPECT_EQ(def.faces.size(), 1u);
    }
  }
  EXPECT_EQ(image_def_count, 1);
  ASSERT_EQ(model.root().instances.size(), 1u);
  ASSERT_TRUE(model.root().instances[0].ref_idx.has_value());
  EXPECT_EQ(*model.root().instances[0].ref_idx, image_def_id);
}

TEST(Create, MaterialsMustPrecedeGeometry) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  EXPECT_THROW(builder->add_material("TooLate", Color3{1, 2, 3}), SkpWriteError);
}

// ---------------------------------------------------------------------------------------------
// Layers.
// ---------------------------------------------------------------------------------------------

TEST(Create, LayerRoundTrips) {
  auto builder = create();
  LayerOptions opts;
  opts.color = Color4{10, 20, 30, 255};
  opts.hidden = true;
  int roof = builder->add_layer("Roof", opts);
  FaceOptions fopts;
  fopts.layer = roof;
  builder->add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}}, fopts);

  SkpModel model = round_trip(*builder);
  // Layer0 (from the scaffold) + the new "Roof" layer.
  ASSERT_EQ(model.layers.size(), 2u);
  const Layer* roof_layer = nullptr;
  for (const auto& l : model.layers) {
    if (l.name == "Roof") roof_layer = &l;
  }
  ASSERT_NE(roof_layer, nullptr);
  EXPECT_TRUE(roof_layer->hidden);
  EXPECT_EQ(roof_layer->color[0], 10);
  EXPECT_EQ(roof_layer->color[1], 20);
  EXPECT_EQ(roof_layer->color[2], 30);
}

// ---------------------------------------------------------------------------------------------
// Component definitions + instances.
// ---------------------------------------------------------------------------------------------

TEST(Create, ComponentDefinitionAndMultipleInstances) {
  auto builder = create();
  auto& chair = builder->add_component_definition("Chair");
  chair.add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
  chair.close();

  InstanceOptions a;
  a.translation = {100, 0, 0};
  builder->add_instance(chair, a);
  InstanceOptions b;
  b.translation = {200, 0, 0};
  b.name = "Second Chair";
  builder->add_instance(chair, b);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.definitions.size(), 1u);
  const Definition& def = model.definitions.begin()->second;
  EXPECT_EQ(def.name, "Chair");
  EXPECT_EQ(def.faces.size(), 1u);

  ASSERT_EQ(model.root().instances.size(), 2u);
  bool found_translation_100 = false, found_named = false;
  for (const auto& inst : model.root().instances) {
    ASSERT_GE(inst.matrix.size(), 12u);
    if (std::abs(inst.matrix[9] - 100.0) < 1e-9) found_translation_100 = true;
    if (inst.name == "Second Chair") found_named = true;
  }
  EXPECT_TRUE(found_translation_100);
  EXPECT_TRUE(found_named);
}

TEST(Create, InstanceMustReferenceAClosedDefinitionFromTheSameBuilder) {
  auto builder = create();
  auto& chair = builder->add_component_definition("Chair");
  chair.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  // Not yet closed.
  EXPECT_THROW(builder->add_instance(chair), SkpWriteError);
  chair.close();

  auto other_builder = create();
  EXPECT_THROW(other_builder->add_instance(chair), SkpWriteError);
}

// ---------------------------------------------------------------------------------------------
// Groups + nesting.
// ---------------------------------------------------------------------------------------------

TEST(Create, GroupSelfPlaces) {
  auto builder = create();
  GroupOptions opts;
  opts.name = "Table";
  opts.translation = {50, 0, 0};
  auto& table = builder->add_group(opts);
  table.add_face({{0, 0, 0}, {30, 0, 0}, {30, 30, 0}, {0, 30, 0}});
  table.close();

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.definitions.size(), 1u);
  ASSERT_EQ(model.root().instances.size(), 1u);
  const Instance& inst = model.root().instances[0];
  EXPECT_EQ(inst.name, "Table");
  ASSERT_GE(inst.matrix.size(), 12u);
  EXPECT_NEAR(inst.matrix[9], 50.0, 1e-9);
}

TEST(Create, AGroupIsWrittenAsAGroupAndAComponentAsAComponent) {
  // SketchUp 2025's own library reports one group definition and one component definition for a
  // file like this (openskp#446)
  auto builder = create();
  GroupOptions opts;
  opts.name = "Table";
  auto& table = builder->add_group(opts);
  table.add_face(square_pts());
  table.close();
  auto& chair = builder->add_component_definition("Chair");
  chair.add_face(square_pts());
  chair.close();
  builder->add_instance(chair);

  SkpModel model = round_trip(*builder);
  int groups = 0;
  for (const auto& d : model.definitions) {
    if (d.second.is_group) ++groups;
    if (d.second.name == "Chair") EXPECT_FALSE(d.second.is_group);
  }
  EXPECT_EQ(groups, 1);
}

TEST(Create, AGroupPlacedInsideAComponentIsAGroup) {
  // SketchUp 2025's own library reports the placed definition as a group definition and the
  // enclosing one as a component (openskp#467)
  auto builder = create();
  auto& engine = builder->add_component_definition("Engine");
  engine.add_face(square_pts());
  engine.close();
  auto& car = builder->add_component_definition("Car");
  car.add_face(square_pts());
  GroupInstanceOptions gopts;
  gopts.translation = {50, 0, 10};
  car.add_group_instance(engine, gopts);
  car.close();
  builder->add_instance(car);

  SkpModel model = round_trip(*builder);
  for (const auto& d : model.definitions) {
    if (d.second.name == "Engine") EXPECT_TRUE(d.second.is_group);
    if (d.second.name == "Car") EXPECT_FALSE(d.second.is_group);
  }
}

TEST(Create, GroupAttributesRoundTrip) {
  // Groups used to hardcode a null attribute pointer on the belief that a CGroup never carries a
  // CAttributeContainer - real production files (SketchUp 2020-legacy export, ground truth)
  // contradicted this (openskp#261). Smoke test only, matching InstanceAttributesRoundTrip above:
  // model.root().instances[].properties isn't wired to custom CAttributeNamed dictionaries in
  // this port.
  auto builder = create();
  GroupOptions opts;
  opts.name = "Table";
  opts.attributes["sku"] = std::string{"TBL-1"};
  opts.attributes["qty"] = std::int32_t{2};
  auto& table = builder->add_group(opts);
  table.add_face({{0, 0, 0}, {30, 0, 0}, {30, 30, 0}, {0, 30, 0}});
  table.close();

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().instances.size(), 1u);
}

TEST(Create, NestedDefinitionInstanceAndNestedGroupInstance) {
  auto builder = create();
  auto& wheel = builder->add_component_definition("Wheel");
  wheel.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  wheel.close();

  auto& engine = builder->add_component_definition("Engine");
  engine.add_face({{0, 0, 0}, {30, 0, 0}, {30, 30, 0}, {0, 30, 0}});
  engine.close();

  auto& car = builder->add_component_definition("Car");
  car.add_face({{0, 0, 0}, {150, 0, 0}, {150, 60, 0}, {0, 60, 0}});
  InstanceOptions wheel_inst;
  wheel_inst.translation = {0, 0, 0};
  car.add_instance(wheel, wheel_inst);
  GroupInstanceOptions engine_group;
  engine_group.translation = {50, 0, 10};
  car.add_group_instance(engine, engine_group);
  car.close();

  builder->add_instance(car);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.definitions.size(), 3u);
  const Definition* car_def = nullptr;
  for (const auto& [id, defn] : model.definitions) {
    if (defn.name == "Car") car_def = &defn;
  }
  ASSERT_NE(car_def, nullptr);
  EXPECT_EQ(car_def->faces.size(), 1u);
  EXPECT_EQ(car_def->instances.size(), 2u);  // the wheel instance + the engine group instance
}

TEST(Create, NestedGroupInstanceCarriesItsOwnAttributesToo) {
  auto builder = create();
  auto& engine = builder->add_component_definition("Engine");
  engine.add_face({{0, 0, 0}, {30, 0, 0}, {30, 30, 0}, {0, 30, 0}});
  engine.close();

  auto& car = builder->add_component_definition("Car");
  car.add_face({{0, 0, 0}, {150, 0, 0}, {150, 60, 0}, {0, 60, 0}});
  GroupInstanceOptions engine_group;
  engine_group.translation = {50, 0, 10};
  engine_group.attributes["part"] = std::string{"V6"};
  car.add_group_instance(engine, engine_group);
  car.close();

  builder->add_instance(car);

  SkpModel model = round_trip(*builder);
  const Definition* car_def = nullptr;
  for (const auto& [id, defn] : model.definitions) {
    if (defn.name == "Car") car_def = &defn;
  }
  ASSERT_NE(car_def, nullptr);
  EXPECT_EQ(car_def->instances.size(), 1u);
}

TEST(Create, EachNestedLevelKeepsItsOwnInstanceNameInMeshIndex) {
  // Cross-language parity check for openskp#240: Python, TypeScript, .NET,
  // and Dart all had a bug where a shallow instance's own name overwrote
  // every mesh beneath it in scene.mesh_index, since a shallow instance's
  // path is always a string prefix of every deeper descendant's path too.
  // C++ never had that bug - each mesh's name is set once, correctly, at
  // creation time from its own path, with no later backfill/cascading
  // pass at all - but this test locks that in so it can't regress toward
  // the same bug the other four languages had.
  auto builder = create();
  auto& leaf = builder->add_component_definition("Leaf");
  leaf.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}, {0, 1, 0}});
  leaf.close();
  auto& middle = builder->add_component_definition("Middle");
  middle.add_face({{0, 0, 10}, {1, 0, 10}, {1, 1, 10}, {0, 1, 10}});
  InstanceOptions leaf_inst;
  leaf_inst.name = "LeafInstance";
  middle.add_instance(leaf, leaf_inst);
  middle.close();
  auto& outer = builder->add_component_definition("Outer");
  outer.add_face({{0, 0, 20}, {1, 0, 20}, {1, 1, 20}, {0, 1, 20}});
  InstanceOptions middle_inst;
  middle_inst.name = "MiddleInstance";
  outer.add_instance(middle, middle_inst);
  outer.close();
  InstanceOptions outer_inst;
  outer_inst.name = "OuterInstance";
  builder->add_instance(outer, outer_inst);

  Scene scene = SkpFile::from_buffer(builder->to_bytes()).build_scene();
  std::vector<std::string> names;
  for (const auto& prim : scene.surface_primitives()) {
    names.push_back(scene.mesh_index.at(prim.geom_name).name);
  }
  std::sort(names.begin(), names.end());
  EXPECT_EQ(names, (std::vector<std::string>{"LeafInstance", "MiddleInstance", "OuterInstance"}));
  std::set<std::string> all_names;
  for (const auto& [geom_name, meta] : scene.mesh_index) all_names.insert(meta.name);
  EXPECT_EQ(all_names, (std::set<std::string>(names.begin(), names.end())));
}

TEST(Create, DefinitionCannotNestAnInstanceOfItself) {
  auto builder = create();
  auto& a = builder->add_component_definition("A");
  a.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  EXPECT_THROW(a.add_instance(a), SkpWriteError);
}

// ---------------------------------------------------------------------------------------------
// Rotation + hidden.
// ---------------------------------------------------------------------------------------------

TEST(Create, RotationConvenienceProducesARotationMatrix) {
  auto builder = create();
  auto& part = builder->add_component_definition("Part");
  part.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  part.close();

  InstanceOptions opts;
  opts.rotation = Rotation{Point3{0, 0, 1}, kPi / 2.0};
  builder->add_instance(part, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().instances.size(), 1u);
  const auto& m = model.root().instances[0].matrix;
  ASSERT_GE(m.size(), 9u);
  // Row-major 3x3 rotation by +90 degrees around Z: (1,0,0)->(0,1,0), i.e. m[0]=cos=0, m[1]=-sin=-1
  EXPECT_NEAR(m[0], 0.0, 1e-9);
  EXPECT_NEAR(m[1], -1.0, 1e-9);
  EXPECT_NEAR(m[3], 1.0, 1e-9);
  EXPECT_NEAR(m[4], 0.0, 1e-9);
}

TEST(Create, MatrixAndRotationAreMutuallyExclusive) {
  auto builder = create();
  auto& part = builder->add_component_definition("Part");
  part.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  part.close();

  InstanceOptions opts;
  opts.matrix3x3 = Matrix3x3{1, 0, 0, 0, 1, 0, 0, 0, 1};
  opts.rotation = Rotation{Point3{0, 0, 1}, 1.0};
  EXPECT_THROW(builder->add_instance(part, opts), SkpWriteError);
}

TEST(Create, HiddenFaceAndInstanceRoundTrip) {
  auto builder = create();
  auto& part = builder->add_component_definition("Part");
  part.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  part.close();
  InstanceOptions iopts;
  iopts.hidden = true;
  builder->add_instance(part, iopts);

  FaceOptions fopts;
  fopts.hidden = true;
  builder->add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}}, fopts);

  SkpModel model = round_trip(*builder);
  bool found_hidden_face = false;
  for (const auto& [id, f] : model.root().faces) {
    if (f.hidden) found_hidden_face = true;
  }
  EXPECT_TRUE(found_hidden_face);
  ASSERT_EQ(model.root().instances.size(), 1u);
  EXPECT_TRUE(model.root().instances[0].hidden);
}

// ---------------------------------------------------------------------------------------------
// Holes + auto_triangulate.
// ---------------------------------------------------------------------------------------------

TEST(Create, FaceWithHoleHasTwoLoops) {
  auto builder = create();
  std::vector<Point3> wall = {{0, 0, 0}, {200, 0, 0}, {200, 100, 0}, {0, 100, 0}};
  std::vector<Point3> window = {{80, 30, 0}, {120, 30, 0}, {120, 70, 0}, {80, 70, 0}};
  FaceOptions opts;
  opts.holes = {window};
  builder->add_face(wall, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  ASSERT_EQ(f.loops.size(), 2u);
  EXPECT_EQ(f.loops[0].size(), 4u);
  EXPECT_EQ(f.loops[1].size(), 4u);
  // 4 outer + 4 hole vertices/edges, all distinct (hole does not touch the boundary).
  EXPECT_EQ(model.root().vertices.size(), 8u);
  EXPECT_EQ(model.root().edges.size(), 8u);
}

namespace {

std::vector<std::vector<Point3>> read_back_loops(const std::vector<Point3>& wall,
                                                 const std::vector<Point3>& hole) {
  auto builder = create();
  FaceOptions opts;
  opts.holes = {hole};
  builder->add_face(wall, opts);
  SkpModel model = round_trip(*builder);
  const auto& root = model.root();
  std::vector<std::vector<Point3>> loops;
  for (const auto& loop : root.faces.begin()->second.loops) {
    std::vector<Point3> ring;
    for (const CoEdge& co_edge : loop) {
      const Edge& edge = root.edges.at(co_edge.edge_id);
      const Vertex& v = root.vertices.at(co_edge.orientation == 1 ? edge.v1_id : edge.v2_id);
      ring.push_back({v.x, v.y, v.z});
    }
    loops.push_back(ring);
  }
  return loops;
}

double newell_z(const std::vector<Point3>& ring) {
  double z = 0;
  for (std::size_t i = 0; i < ring.size(); ++i) {
    const Point3& p = ring[i];
    const Point3& q = ring[(i + 1) % ring.size()];
    z += (p[0] - q[0]) * (p[1] + q[1]);
  }
  return z;
}

}  // namespace

// SketchUp always saves a hole wound opposite to its face's outer boundary and readers can depend
// on it (#815), so the writer reverses a hole passed wound the same way as the boundary.
TEST(Create, HoleIsSavedWoundOppositeToTheOuterBoundary) {
  for (bool flip_wall : {false, true}) {
    for (bool flip_hole : {false, true}) {
      std::vector<Point3> wall = {{0, 0, 0}, {200, 0, 0}, {200, 100, 0}, {0, 100, 0}};
      std::vector<Point3> window = {{80, 30, 0}, {120, 30, 0}, {120, 70, 0}, {80, 70, 0}};
      if (flip_wall) std::reverse(wall.begin(), wall.end());
      if (flip_hole) std::reverse(window.begin(), window.end());
      auto loops = read_back_loops(wall, window);
      ASSERT_EQ(loops.size(), 2u);
      EXPECT_EQ(loops[0], wall);
      EXPECT_EQ(loops[1].size(), 4u);
      EXPECT_LT(newell_z(loops[0]) * newell_z(loops[1]), 0)
          << "wall reversed: " << flip_wall << ", hole reversed: " << flip_hole;
    }
  }
}

TEST(Create, HoleAlreadyWoundOppositeIsWrittenUnchanged) {
  std::vector<Point3> wall = {{0, 0, 0}, {200, 0, 0}, {200, 100, 0}, {0, 100, 0}};
  std::vector<Point3> opposite = {{80, 70, 0}, {120, 70, 0}, {120, 30, 0}, {80, 30, 0}};
  auto loops = read_back_loops(wall, opposite);
  ASSERT_EQ(loops.size(), 2u);
  EXPECT_EQ(loops[1], opposite);
}

TEST(Create, HoleNeedsAtLeast3Points) {
  auto builder = create();
  FaceOptions opts;
  opts.holes = {{{1, 1, 0}, {2, 2, 0}}};
  EXPECT_THROW(builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, opts),
               SkpWriteError);
}

TEST(Create, AutoTriangulateSplitsANonPlanarQuadIntoTwoFaces) {
  auto builder = create();
  FaceOptions opts;
  opts.auto_triangulate = true;
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 5}, {0, 10, 0}}, opts);

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().faces.size(), 2u);
}

TEST(Create, AutoTriangulateLeavesAnAlreadyPlanarQuadAsOneFace) {
  auto builder = create();
  FaceOptions opts;
  opts.auto_triangulate = true;
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, opts);

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().faces.size(), 1u);
}

// ---------------------------------------------------------------------------------------------
// Circles, arcs, polylines.
// ---------------------------------------------------------------------------------------------

TEST(Create, CircleProducesAFaceWithNSegmentVerticesAndEdges) {
  auto builder = create();
  CircleOptions opts;
  opts.num_segments = 16;
  builder->add_circle({50, 50, 0}, {0, 0, 1}, 40.0, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().faces.size(), 1u);
  EXPECT_EQ(model.root().vertices.size(), 16u);
  EXPECT_EQ(model.root().edges.size(), 16u);
}

TEST(Create, ArcProducesEdgesButNoFace) {
  auto builder = create();
  ArcOptions opts;
  opts.num_segments = 8;
  builder->add_arc({50, 50, 0}, {0, 0, 1}, 40.0, 0.0, kPi / 2.0, opts);

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().faces.size(), 0u);
  EXPECT_EQ(model.root().vertices.size(), 9u);  // num_segments + 1 endpoints
  EXPECT_EQ(model.root().edges.size(), 8u);
}

TEST(Create, CircleAndArcRejectNonPositiveRadiusAndLeaveBuilderUsable) {
  for (double r : {-5.0, -0.001, 0.0, -0.0}) {
    auto builder = create();
    {
      auto& wheel = builder->add_component_definition("Wheel");
      EXPECT_THROW(wheel.add_circle({0, 0, 0}, {0, 0, 1}, r), SkpWriteError);
      EXPECT_THROW(wheel.add_arc({0, 0, 0}, {0, 0, 1}, r, 0.0, 1.0), SkpWriteError);
      wheel.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
    }
    EXPECT_THROW(builder->add_circle({0, 0, 0}, {0, 0, 1}, r), SkpWriteError);
    EXPECT_THROW(builder->add_arc({0, 0, 0}, {0, 0, 1}, r, 0.0, 1.0), SkpWriteError);
  }

  auto usable = create();
  EXPECT_THROW(usable->add_circle({0, 0, 0}, {0, 0, 1}, -5.0), SkpWriteError);
  EXPECT_THROW(usable->add_arc({0, 0, 0}, {0, 0, 1}, -5.0, 0.0, 1.0), SkpWriteError);
  usable->add_circle({0, 0, 0}, {0, 0, 1}, 5.0);
  SkpModel model = round_trip(*usable);
  EXPECT_EQ(model.root().faces.size(), 1u);
}

TEST(Create, PolylineProducesEdgesButNoFace) {
  auto builder = create();
  builder->add_polyline({{0, 0, 0}, {10, 10, 0}, {20, 0, 0}, {30, 10, 0}});

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().faces.size(), 0u);
  EXPECT_EQ(model.root().vertices.size(), 4u);
  EXPECT_EQ(model.root().edges.size(), 3u);
}

TEST(Create, ClosedPolylineConnectsLastPointToFirst) {
  auto builder = create();
  PolylineOptions opts;
  opts.closed = true;
  builder->add_polyline({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, opts);

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().vertices.size(), 4u);
  EXPECT_EQ(model.root().edges.size(), 4u);
}

TEST(Create, PolylineLayerRoundTripsOnEveryEdge) {
  auto builder = create();
  const int walls = builder->add_layer("Walls");
  PolylineOptions opts;
  opts.layer = walls;
  builder->add_polyline({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}}, opts);
  builder->add_polyline({{0, 20, 0}, {10, 20, 0}});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().edges.size(), 3u);
  int on_walls = 0;
  int untagged = 0;
  for (const auto& [id, edge] : model.root().edges) {
    if (edge.layer == "Walls") ++on_walls;
    if (edge.layer.empty() || edge.layer == "Layer0") ++untagged;
  }
  EXPECT_EQ(on_walls, 2);
  EXPECT_EQ(untagged, 1);
}

TEST(Create, PolylineRejectsAForeignLayerHandle) {
  auto builder = create();
  PolylineOptions opts;
  opts.layer = 42;
  EXPECT_THROW(builder->add_polyline({{0, 0, 0}, {10, 0, 0}}, opts), SkpWriteError);
}

// ---------------------------------------------------------------------------------------------
// Attributes.
// ---------------------------------------------------------------------------------------------

TEST(Create, InstanceAttributesRoundTrip) {
  // Writer stores custom attributes as CAttributeNamed. The public model now
  // keeps their types (int32/double/string), matching Python's
  // Instance.attribute_dictionaries. properties stays the stringified
  // dynamic_attributes view and is empty here.
  auto builder = create();
  auto& part = builder->add_component_definition("Part");
  part.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  part.close();

  InstanceOptions opts;
  opts.attributes["count"] = std::int32_t{42};
  opts.attributes["label"] = std::string{"widget"};
  opts.attributes["weight"] = 3.5;
  builder->add_instance(part, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().instances.size(), 1u);
  const auto& inst = model.root().instances[0];
  EXPECT_TRUE(inst.properties.empty());
  const auto& attrs = inst.attribute_dictionaries.at("attributes");
  EXPECT_EQ(attrs.at("count").kind, ParsedAttribute::Kind::Integer);
  EXPECT_EQ(attrs.at("count").integer, 42);
  EXPECT_EQ(attrs.at("label"), "widget");
  EXPECT_EQ(attrs.at("weight").kind, ParsedAttribute::Kind::Float);
  EXPECT_DOUBLE_EQ(attrs.at("weight").number, 3.5);
}

TEST(Create, InstanceBooleanAndLengthAttributesKeepTheirTypes) {
  // SketchUp's own boolean (type 7) and Length (type 12) - Python's `bool` / `create.Length` -
  // used to be unwritable here (a bool had to go out as an int32, a Length as a plain double)
  // and read back as Integer / Float.
  auto builder = create();
  auto& part = builder->add_component_definition("Part");
  part.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}});
  part.close();

  InstanceOptions opts;
  opts.attributes["visible"] = AttributeBool{true};
  opts.attributes["hidden"] = AttributeBool{false};
  opts.attributes["depth"] = AttributeLength{15.5};
  opts.attributes["weight"] = 3.5;
  builder->add_instance(part, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().instances.size(), 1u);
  const auto& attrs = model.root().instances[0].attribute_dictionaries.at("attributes");
  EXPECT_EQ(attrs.at("visible").kind, ParsedAttribute::Kind::Boolean);
  EXPECT_EQ(attrs.at("visible").integer, 1);
  EXPECT_EQ(attrs.at("hidden").kind, ParsedAttribute::Kind::Boolean);
  EXPECT_EQ(attrs.at("hidden").integer, 0);
  EXPECT_EQ(attrs.at("depth").kind, ParsedAttribute::Kind::Length);
  EXPECT_DOUBLE_EQ(attrs.at("depth").number, 15.5);
  EXPECT_EQ(attrs.at("weight").kind, ParsedAttribute::Kind::Float);
  // Stringified views keep the integer / float text they always had.
  EXPECT_EQ(attrs.at("visible").to_string(), "1");
  EXPECT_EQ(attrs.at("depth").to_string(), "15.5");
}

TEST(Create, LayerExtraDictionariesRoundTrip) {
  auto builder = create();
  LayerOptions opts;
  opts.extra_dictionaries["plugin"]["n"] = std::int32_t{7};
  builder->add_layer("Walls", opts);
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});

  SkpModel model = round_trip(*builder);
  const Layer* walls = nullptr;
  for (const auto& layer : model.layers) {
    if (layer.name == "Walls") walls = &layer;
  }
  ASSERT_NE(walls, nullptr);
  ASSERT_TRUE(walls->attribute_dictionaries.count("plugin"));
  EXPECT_EQ(walls->attribute_dictionaries.at("plugin").at("n"), "7");
}

TEST(Create, FaceAndDefinitionAttributesDoNotThrow) {
  // The reader's public model doesn't expose face/definition-level attributes (see edit.hpp's
  // own documented gap), so this is a smoke test that writing them at least succeeds and
  // produces a file our own reader still parses without error - not a content assertion.
  auto builder = create();
  DefinitionOptions dopts;
  dopts.attributes["material_code"] = std::string{"ABC-123"};
  auto& part = builder->add_component_definition("Part", dopts);
  FaceOptions fopts;
  fopts.attributes["area_sqft"] = 12.5;
  part.add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}}, fopts);
  part.close();
  builder->add_instance(part);

  EXPECT_NO_THROW(round_trip(*builder));
}

// ---------------------------------------------------------------------------------------------
// Explicit texture positioning (front_uv/back_uv).
// ---------------------------------------------------------------------------------------------

std::filesystem::path write_fake_png(const char* name) {
  auto path = std::filesystem::temp_directory_path() / name;
  std::ofstream f(path, std::ios::binary);
  ByteBuffer png = fake_png_bytes();
  f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  return path;
}

void expect_matrix(const std::array<double, 9>& m, const std::array<double, 9>& expected,
                   double abs = 1e-9) {
  for (int i = 0; i < 9; ++i) EXPECT_NEAR(m[i], expected[i], abs) << "m[" << i << "]";
}

TEST(Create, ExplicitFrontUvRoundTrips) {
  auto builder = create();
  int brick = builder->add_material("Brick", Color3{150, 100, 50});
  FaceOptions opts;
  opts.material = brick;
  opts.front_uv = UvCorrespondence{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{50, 0, 0}, {1.0, 0.0}},
      {Point3{0, 50, 0}, {0.0, 1.0}},
  };
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  EXPECT_TRUE(f.uv_transform.has_value());
}

TEST(Create, VertexOrderDoesNotTurnTheMapping) {
  // Same 100×100 square listed from a different corner so the first edge runs +Y,
  // pinned to u = x/50, v = y/50. SketchUp's basis is the normal alone ((X, Y)
  // for a horizontal face), so the stored matrix must stay diag(50, 50). The
  // writer used to solve in a first-edge basis and turned this face 90°.
  auto png = write_fake_png("openskp_uv_vertex_order.png");
  auto builder = create();
  int tex = builder->add_texture_material("Brick", png);
  FaceOptions opts;
  opts.material = tex;
  opts.front_uv = UvCorrespondence{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{50, 0, 0}, {1.0, 0.0}},
      {Point3{0, 50, 0}, {0.0, 1.0}},
  };
  builder->add_face({{100, 0, 0}, {100, 100, 0}, {0, 100, 0}, {0, 0, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(png);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  ASSERT_TRUE(f.uv_transform.has_value());
  expect_matrix(*f.uv_transform, {50.0, 0.0, 0.0, 0.0, 50.0, 0.0, 0.0, 0.0, 1.0});
}

TEST(Create, DownwardFaceUsesMinusXPlusY) {
  // Clockwise XY loop → normal −Z. Pins (0,0)→(0,0), (2,0)→(1,0), (0,2)→(0,1)
  // in SketchUp's downward (−X, +Y) basis store xf = diag(−2, 2). The old
  // first-edge writer produced diag(2, −2); the (X, −Y) reader mirror turned
  // every underside.
  auto png = write_fake_png("openskp_uv_downward.png");
  auto builder = create();
  int tex = builder->add_texture_material("Brick", png);
  FaceOptions opts;
  opts.material = tex;
  opts.front_uv = UvCorrespondence{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{2, 0, 0}, {1.0, 0.0}},
      {Point3{0, 2, 0}, {0.0, 1.0}},
  };
  builder->add_face({{0, 2, 0}, {2, 2, 0}, {2, 0, 0}, {0, 0, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(png);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  ASSERT_TRUE(f.normal.has_value());
  EXPECT_NEAR((*f.normal)[2], -1.0, 1e-9);
  ASSERT_TRUE(f.uv_transform.has_value());
  expect_matrix(*f.uv_transform, {-2.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 1.0});
}

TEST(Create, PinsAreInTilesWhateverTheAppliedSize) {
  // Pins are in tiles; SketchUp stores the matrix in texture-inches. A 10 in
  // tile with (50,0)→(1,0) must store a 5× scale, not the unscaled 50 that
  // made a 2 m water tile 78.74× too big.
  auto png = write_fake_png("openskp_uv_tile_size.png");
  auto builder = create();
  int tex = builder->add_texture_material("Brick", png, 10.0, 10.0);
  FaceOptions opts;
  opts.material = tex;
  opts.front_uv = UvCorrespondence{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{50, 0, 0}, {1.0, 0.0}},
      {Point3{0, 50, 0}, {0.0, 1.0}},
  };
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(png);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  ASSERT_TRUE(f.uv_transform.has_value());
  expect_matrix(*f.uv_transform, {5.0, 0.0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 1.0});
}

TEST(Create, TiltedFaceEdgeAlignedMappingIsAPureScale) {
  auto png = write_fake_png("openskp_uv_tilted.png");
  auto builder = create();
  int tex = builder->add_texture_material("Brick", png);
  constexpr double s = 70.71067811865476;  // 100 / sqrt(2)
  FaceOptions opts;
  opts.material = tex;
  opts.front_uv = UvCorrespondence{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{100, 0, 0}, {1.0, 0.0}},
      {Point3{0, s, s}, {0.0, 1.0}},
  };
  builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, s, s}, {0, s, s}}, opts);

  SkpModel model = round_trip(*builder);
  std::filesystem::remove(png);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  ASSERT_TRUE(f.uv_transform.has_value());
  expect_matrix(*f.uv_transform, {100.0, 0.0, 0.0, 0.0, 100.0, 0.0, 0.0, 0.0, 1.0}, 1e-6);
}

// ---------------------------------------------------------------------------------------------
// Exact archive-slot-32767 boundary (see create.hpp's module docstring and create.cpp's
// ArchiveWriter::backref/new_of_known_class comments for why this exact boundary is a real,
// previously-shipped bug class in the Python port this mirrors).
// ---------------------------------------------------------------------------------------------

TEST(Create, LargeModelCrossingTheSlotBoundaryRoundTrips) {
  // Deliberately uses unique (non-shared) vertices per triangle - the same worst-case shape a
  // flattened CAD import produces, landing the 0x7FFF crossing at a non-hand-picked slot.
  auto builder = create();
  constexpr int kTriangles = 5000;
  for (int i = 0; i < kTriangles; ++i) {
    double x = i * 10.0;
    builder->add_face({{x, 0.0, 0.0}, {x + 1.0, 0.0, 0.0}, {x, 1.0, 0.0}});
  }

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().faces.size(), static_cast<std::size_t>(kTriangles));
}

// ---------------------------------------------------------------------------------------------
// Writer: section plane / dimension / text / construction line / construction point.
//
// Ports create.py's add_section_plane/add_dimension/add_text/add_construction_line/
// add_construction_point, byte-exact against the same real-SketchUp-harvested record templates
// (see docs/dimension-record-notes.md) Python's own writer already uses.
//
// SectionPlane/Text/Dimension round-trip fully - legacy.cpp's readers for them already expose
// real data on model.root() (confirmed correct in a prior PR/test, before this writer existed).
// ConstructionLine/ConstructionPoint only smoke-test for now: legacy.cpp's readers for those two
// currently discard the geometry they parse rather than exposing it on model.root() at all, a
// separate, already-tracked openskp#285 item ("Writer + reader: construction lines/points").
// ---------------------------------------------------------------------------------------------

TEST(Create, SectionPlaneTextDimensionRoundTrip) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  builder->add_section_plane({10, 20, 30}, {0, 0, 1});
  builder->add_text("Hello", {5, 5, 5});
  builder->add_dimension({0, 0, 0}, {10, 0, 0});

  SkpModel model = round_trip(*builder);

  ASSERT_EQ(model.root().section_planes.size(), 1u);
  const auto& sp = model.root().section_planes[0];
  EXPECT_NEAR(sp.plane[0], 0.0, 1e-6);
  EXPECT_NEAR(sp.plane[1], 0.0, 1e-6);
  EXPECT_NEAR(sp.plane[2], 1.0, 1e-6);
  EXPECT_NEAR(sp.plane[3], -30.0, 1e-6);
  EXPECT_FALSE(sp.hidden);

  ASSERT_EQ(model.root().texts.size(), 1u);
  EXPECT_EQ(model.root().texts[0].text, "Hello");
  EXPECT_FALSE(model.root().texts[0].hidden);

  EXPECT_EQ(model.root().dimensions.size(), 1u);
}

TEST(Create, DimensionTextOverrideRoundTrips) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  DimensionOptions custom;
  custom.text = "Wall A";
  builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, -5, 0}, custom);
  builder->add_dimension({0, 0, 0}, {0, 10, 0}, Point3{-5, 0, 0}, DimensionOptions{});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().dimensions.size(), 2u);
  EXPECT_EQ(model.root().dimensions[0].text, "Wall A");
  EXPECT_TRUE(model.root().dimensions[1].text.empty());
}

void expect_vec3(const std::optional<Vec3>& actual, const Vec3& expected) {
  ASSERT_TRUE(actual);
  for (int i = 0; i < 3; ++i) EXPECT_NEAR((*actual)[i], expected[i], 1e-9);
}

TEST(Create, DimensionMeasureAxisRoundTrips) {
  // SketchUp's X/Y/Z dimensions measure the span's component along an axis: the frame X axis
  // with the plane-X constraint. A diagonal span keeps both endpoints and the axis.
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  DimensionOptions along_x;
  along_x.measure_axis = Point3{-2, 0, 0};
  builder->add_dimension({0, 0, 0}, {10, 4, 6}, Point3{0, 0, 3}, along_x);
  DimensionOptions along_z;
  along_z.measure_axis = Point3{0, 0, 1};
  // The offset's component along the axis is dropped, as for an aligned dimension.
  builder->add_dimension({1, 2, 3}, {4, 6, 8}, Point3{-5, 0, 7}, along_z);
  builder->add_dimension({0, 0, 0}, {3, 4, 0}, Point3{0, 0, 2}, DimensionOptions{});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().dimensions.size(), 3u);
  const auto& x = model.root().dimensions[0];
  expect_vec3(x.a, {0, 0, 0});
  expect_vec3(x.b, {10, 4, 6});
  EXPECT_EQ(x.axis, 1);
  expect_vec3(x.axis_direction, {-1, 0, 0});
  expect_vec3(x.offset_vector, {0, 0, 3});

  const auto& z = model.root().dimensions[1];
  expect_vec3(z.b, {4, 6, 8});
  EXPECT_EQ(z.axis, 1);
  expect_vec3(z.axis_direction, {0, 0, 1});
  expect_vec3(z.offset_vector, {-5, 0, 0});

  // Without a measure axis the frame X axis is the span, as before.
  const auto& aligned = model.root().dimensions[2];
  EXPECT_EQ(aligned.axis, 1);
  expect_vec3(aligned.axis_direction, {0.6, 0.8, 0});
}

TEST(Create, DimensionMeasureAxisRejectsDegenerateAxes) {
  auto builder = create();
  auto& definition = builder->add_component_definition("Dims");
  DimensionOptions zero;
  zero.measure_axis = Point3{0, 0, 0};
  EXPECT_THROW(builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, 3, 0}, zero), SkpWriteError);
  DimensionOptions across;
  across.measure_axis = Point3{0, 1, 0};
  EXPECT_THROW(builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, 0, 3}, across),
               SkpWriteError);
  DimensionOptions infinite;
  infinite.measure_axis = Point3{INFINITY, 0, 0};
  EXPECT_THROW(builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, 3, 0}, infinite),
               SkpWriteError);
  EXPECT_THROW(definition.add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, 3, 0}, across),
               SkpWriteError);
}

TEST(Create, SectionPlaneNormalizesANonUnitNormal) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  builder->add_section_plane({0, 0, 5}, {0, 0, 2});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().section_planes.size(), 1u);
  EXPECT_NEAR(model.root().section_planes[0].plane[2], 1.0, 1e-6);
  EXPECT_NEAR(model.root().section_planes[0].plane[3], -5.0, 1e-6);
}

TEST(Create, TwoDimensionsShareOneEmbeddedFont) {
  // add_dimension/add_text only ever embed the CSkFont payload inline on the FIRST call and
  // back-ref it afterwards - exercise that shared-state path across a call pair without
  // asserting on font bytes directly (the point here is that a second dimension doesn't corrupt
  // the archive's slot numbering).
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  builder->add_dimension({0, 0, 0}, {10, 0, 0});
  builder->add_dimension({0, 5, 0}, {10, 5, 0});
  builder->add_text("First", {1, 1, 1});

  SkpModel model = round_trip(*builder);
  EXPECT_EQ(model.root().dimensions.size(), 2u);
  EXPECT_EQ(model.root().texts.size(), 1u);
}

TEST(Create, AnnotationDrawingPropertiesRoundTrip) {
  auto builder = create();
  const int layer = builder->add_layer("Annotations");
  DimensionOptions dim_options;
  dim_options.layer = layer;
  dim_options.hidden = true;
  TextOptions text_options;
  text_options.layer = layer;
  text_options.hidden = true;
  auto& nested = builder->add_component_definition("TextOnly");
  text_options.screen_position = std::array<double, 2>{0.23, 0.67};
  nested.add_text("Screen label", {0, 0, 0}, {0, 0, 0}, text_options);
  nested.close();
  builder->add_instance(nested);
  text_options.screen_position.reset();
  builder->add_text("Root label", {2, 3, 4}, {0, 0, 5}, text_options);
  builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, 3, 0}, dim_options);

  const auto model = round_trip(*builder);
  ASSERT_EQ(model.root().dimensions.size(), 1u);
  EXPECT_EQ(model.root().dimensions[0].layer, "Annotations");
  EXPECT_TRUE(model.root().dimensions[0].hidden);
  ASSERT_EQ(model.root().texts.size(), 1u);
  const auto& text = model.root().texts[0];
  EXPECT_EQ(text.layer, "Annotations");
  EXPECT_TRUE(text.hidden);
  ASSERT_TRUE(text.point && text.label_point);
  EXPECT_EQ(*text.point, (Vec3{2, 3, 4}));
  EXPECT_EQ(*text.label_point, (Vec3{0, 0, 5}));
  const Definition* definition = nullptr;
  for (const auto& pair : model.definitions)
    if (pair.second.name == "TextOnly") definition = &pair.second;
  ASSERT_NE(definition, nullptr);
  ASSERT_EQ(definition->texts.size(), 1u);
  const auto& screen = definition->texts[0];
  EXPECT_EQ(screen.layer, "Annotations");
  EXPECT_TRUE(screen.hidden);
  EXPECT_EQ(screen.leader_type, 0);
  ASSERT_TRUE(screen.screen_position);
  EXPECT_EQ(*screen.screen_position, (std::array<double, 2>{0.23, 0.67}));
}

TEST(Create, LeaderlessModelTextRetainsBothPointsAndVisibility) {
  auto builder = create();
  const auto add = [](auto& sink) {
    for (int type : {0, 1, 2}) {
      for (bool display : {false, true}) {
        TextOptions options;
        options.leader_type = type;
        options.display_leader = display;
        sink.add_text("Model label", {5, 6, 7}, {2, 3, 4}, options);
      }
    }
    TextOptions screen;
    screen.screen_position = std::array<double, 2>{0.23, 0.67};
    sink.add_text("Screen label", {0, 0, 0}, {0, 0, 0}, screen);
  };
  auto& nested = builder->add_component_definition("Leader visibility");
  add(nested);
  nested.close();
  builder->add_instance(nested);
  add(*builder);
  const auto model = round_trip(*builder);
  const auto verify = [](const Definition& owner) {
    ASSERT_EQ(owner.texts.size(), 7u);
    for (std::size_t i = 0; i < 6; ++i) {
      const auto& text = owner.texts[i];
      ASSERT_TRUE(text.point && text.label_point);
      EXPECT_EQ(*text.point, (Vec3{5, 6, 7}));
      EXPECT_EQ(*text.label_point, (Vec3{2, 3, 4}));
      EXPECT_NE(text.leader_type, 0);  // zero would turn it into screen text in SketchUp
      EXPECT_EQ(text.display_leader, i == 3 || i == 5);
    }
    EXPECT_EQ(owner.texts[6].leader_type, 0);
    ASSERT_TRUE(owner.texts[6].screen_position);
    EXPECT_EQ(*owner.texts[6].screen_position, (std::array<double, 2>{0.23, 0.67}));
  };
  verify(model.root());
  ASSERT_EQ(model.definitions.size(), 1u);
  verify(model.definitions.begin()->second);
}

TEST(Create, InvalidAnnotationOptionsLeaveArchiveUsable) {
  auto builder = create();
  DimensionOptions dim_options;
  dim_options.layer = 999;
  EXPECT_THROW(builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{0, 3, 0}, dim_options),
               SkpWriteError);
  TextOptions text_options;
  text_options.layer = 999;
  EXPECT_THROW(builder->add_text("Bad layer", {0, 0, 0}, {1, 0, 0}, text_options), SkpWriteError);
  text_options.layer.reset();
  text_options.screen_position = std::array<double, 2>{-1, 0.5};
  EXPECT_THROW(builder->add_text("Bad position", {0, 0, 0}, {1, 0, 0}, text_options),
               SkpWriteError);
  builder->add_text("Valid", {0, 0, 0}, {1, 0, 0});
  const auto model = round_trip(*builder);
  EXPECT_TRUE(model.root().dimensions.empty());
  ASSERT_EQ(model.root().texts.size(), 1u);
  EXPECT_EQ(model.root().texts[0].text, "Valid");
}

TEST(Create, ConstructionLineAndPointDoNotCorruptTheFile) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  builder->add_construction_point({1, 2, 3});
  builder->add_construction_line({0, 0, 0}, Point3{10, 0, 0});
  builder->add_construction_line({0, 0, 0}, std::nullopt, Point3{0, 0, 1});
  builder->add_section_plane({10, 20, 30}, {0, 0, 1});  // still readable afterwards

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().section_planes.size(), 1u);
  EXPECT_NEAR(model.root().section_planes[0].plane[3], -30.0, 1e-6);
}

TEST(Create, GuideOptionsRoundTripHiddenFlagAndLayer) {
  auto builder = create();
  const int guides = builder->add_layer("Guides");
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  builder->add_construction_point({1, 2, 3}, GuideOptions{std::nullopt, true});
  builder->add_construction_point({4, 5, 6}, GuideOptions{guides, false});
  builder->add_construction_line({0, 0, 0}, Point3{10, 0, 0}, std::nullopt,
                                 GuideOptions{guides, true});
  builder->add_construction_line({0, 0, 4}, std::nullopt, Point3{0, 0, 1});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().construction_points.size(), 2u);
  EXPECT_TRUE(model.root().construction_points[0].hidden);
  EXPECT_TRUE(model.root().construction_points[0].layer.empty());
  EXPECT_FALSE(model.root().construction_points[1].hidden);
  EXPECT_EQ(model.root().construction_points[1].layer, "Guides");
  ASSERT_EQ(model.root().construction_lines.size(), 2u);
  EXPECT_TRUE(model.root().construction_lines[0].hidden);
  EXPECT_EQ(model.root().construction_lines[0].layer, "Guides");
  EXPECT_FALSE(model.root().construction_lines[1].hidden);
  EXPECT_TRUE(model.root().construction_lines[1].layer.empty());
}

namespace {

OrderedAttributeDictList guide_test_dicts(const std::string& tag) {
  return {{"MyPlugin",
           {{"tag", tag},
            {"count", std::int32_t{7}},
            {"ratio", 1.25},
            {"on", AttributeBool{true}},
            {"list", AttributeArray{{std::int32_t{1}, std::string("two")}}}}},
          {"Other", {{"name", std::string("\xE5\x8F\x82\xE8\x80\x83")}}}};
}

void expect_guide_test_dicts(const ParsedAttrDictionaries& dicts,
                             const OrderedAttributeDictList& typed, const std::string& tag) {
  ASSERT_EQ(dicts.size(), 2u);
  const auto& own = dicts.at("MyPlugin");
  ASSERT_EQ(own.size(), 5u);
  EXPECT_EQ(own.at("tag").text, tag);
  EXPECT_EQ(own.at("count").integer, 7);
  EXPECT_DOUBLE_EQ(own.at("ratio").number, 1.25);
  EXPECT_EQ(own.at("on").kind, ParsedAttribute::Kind::Boolean);
  EXPECT_EQ(own.at("on").integer, 1);
  ASSERT_EQ(own.at("list").array.size(), 2u);
  EXPECT_EQ(own.at("list").array[1].text, "two");
  EXPECT_EQ(dicts.at("Other").at("name").text, "\xE5\x8F\x82\xE8\x80\x83");
  ASSERT_EQ(typed.size(), 2u);
  EXPECT_EQ(typed[0].name, "MyPlugin");
}

template <typename Target>
void add_attributed_guides(Target& target, int layer) {
  GuideOptions options;
  options.layer = layer;
  options.hidden = true;
  options.ordered_attribute_dicts = guide_test_dicts("point");
  target.add_construction_point({1, 2, 3}, options);
  options.ordered_attribute_dicts = guide_test_dicts("finite");
  target.add_construction_line({0, 0, 0}, Point3{10, 0, 0}, std::nullopt, options);
  options.ordered_attribute_dicts = guide_test_dicts("infinite");
  target.add_construction_line({0, 0, 4}, std::nullopt, Point3{0, 0, 1}, options);
  options.ordered_attribute_dicts = guide_test_dicts("ray");
  target.add_construction_line({0, 5, 0}, Point3{0, 1, 0}, 0.0, 1e30, options);
  target.add_construction_point({7, 8, 9});  // none, right after guides that carry some
}

void expect_attributed_guides(const Definition& defn) {
  ASSERT_EQ(defn.construction_points.size(), 2u);
  ASSERT_EQ(defn.construction_lines.size(), 3u);
  const auto& point = defn.construction_points[0];
  expect_guide_test_dicts(point.attribute_dictionaries, point.typed_attribute_dictionaries,
                          "point");
  EXPECT_TRUE(point.hidden);
  EXPECT_EQ(point.layer, "Guides");
  EXPECT_TRUE(defn.construction_points[1].attribute_dictionaries.empty());
  EXPECT_TRUE(defn.construction_points[1].typed_attribute_dictionaries.empty());
  EXPECT_NEAR(defn.construction_points[1].position[2], 9.0, 1e-9);
  const char* tags[] = {"finite", "infinite", "ray"};
  for (std::size_t i = 0; i < 3; ++i) {
    const auto& line = defn.construction_lines[i];
    expect_guide_test_dicts(line.attribute_dictionaries, line.typed_attribute_dictionaries,
                            tags[i]);
    EXPECT_TRUE(line.hidden);
    EXPECT_EQ(line.layer, "Guides");
  }
  EXPECT_TRUE(defn.construction_lines[0].start && defn.construction_lines[0].end);
  EXPECT_FALSE(defn.construction_lines[1].start || defn.construction_lines[1].end);
  EXPECT_TRUE(defn.construction_lines[2].start && !defn.construction_lines[2].end);
}

}  // namespace

TEST(Create, GuideAttributeDictionariesRoundTripAtRootAndInDefinitions) {
  auto builder = create();
  const int guides = builder->add_layer("Guides");
  auto& def = builder->add_component_definition("Marker");
  add_attributed_guides(def, guides);
  def.close();
  builder->add_instance(def);
  add_attributed_guides(*builder, guides);
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});

  const SkpModel model = round_trip(*builder);
  expect_attributed_guides(model.root());
  EXPECT_EQ(model.root().faces.size(), 1u);
  std::size_t markers = 0;
  for (const auto& [id, d] : model.definitions) {
    if (d.name != "Marker") continue;
    ++markers;
    expect_attributed_guides(d);
  }
  EXPECT_EQ(markers, 1u);
}

TEST(Create, GuideAttributesRejectConflictingInputsBeforeWriting) {
  auto builder = create();
  GuideOptions options;
  options.attributes = {{"a", std::int32_t{1}}};
  options.ordered_attribute_dicts = {{"Other", {{"b", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_construction_point({1, 2, 3}, options), SkpWriteError);
  EXPECT_THROW(builder->add_construction_line({0, 0, 0}, Point3{1, 0, 0}, std::nullopt, options),
               SkpWriteError);
  EXPECT_THROW(builder->add_construction_line({0, 0, 0}, Point3{1, 0, 0}, 0.0, 1e30, options),
               SkpWriteError);
  options.ordered_attribute_dicts.clear();
  builder->add_construction_point({4, 5, 6}, options);
  GuideOptions named;
  named.dictionaries = {{"A", {{"k", std::int32_t{3}}}}, {"B", {{"k", std::int32_t{4}}}}};
  builder->add_construction_point({7, 8, 9}, named);

  const SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().construction_points.size(), 2u);
  EXPECT_TRUE(model.root().construction_lines.empty());
  const auto& both = model.root().construction_points[1].attribute_dictionaries;
  EXPECT_EQ(both.at("A").at("k").integer, 3);
  EXPECT_EQ(both.at("B").at("k").integer, 4);
  EXPECT_EQ(
      model.root().construction_points[0].attribute_dictionaries.at("attributes").at("a").integer,
      1);
}

TEST(Create, GuideOptionsRejectAForeignLayerHandle) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  EXPECT_THROW(builder->add_construction_point({1, 2, 3}, GuideOptions{42, false}), SkpWriteError);
}

TEST(Create, SectionPlaneOptionsRoundTripLayerAndHiddenFlag) {
  auto builder = create();
  const int cuts = builder->add_layer("Cuts");
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  SectionPlaneOptions opts;
  opts.layer = cuts;
  opts.hidden = true;
  opts.locked = true;
  builder->add_section_plane({0, 0, 5}, {0, 0, 1}, opts);
  builder->add_section_plane({0, 5, 0}, {0, 1, 0});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().section_planes.size(), 2u);
  EXPECT_EQ(model.root().section_planes[0].layer, "Cuts");
  EXPECT_TRUE(model.root().section_planes[0].hidden);
  EXPECT_FALSE(model.root().section_planes[1].hidden);
  EXPECT_NE(model.root().section_planes[1].layer, "Cuts");
}

TEST(Create, SectionPlaneInsideAComponentDefinition) {
  auto builder = create();
  auto& def = builder->add_component_definition("Room");
  def.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  def.add_section_plane({0, 0, 3}, {0, 0, -1});
  def.close();
  builder->add_instance(def);

  SkpModel model = round_trip(*builder);
  std::size_t planes = 0;
  for (const auto& [id, d] : model.definitions) {
    if (d.name == "Room") planes += d.section_planes.size();
  }
  EXPECT_EQ(planes, 1u);
  EXPECT_TRUE(model.root().section_planes.empty());
}

TEST(Create, SectionPlaneRejectsAForeignLayerHandle) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  SectionPlaneOptions opts;
  opts.layer = 42;
  EXPECT_THROW(builder->add_section_plane({0, 0, 0}, {0, 0, 1}, opts), SkpWriteError);
}

TEST(Create, AddSectionPlaneRejectsAZeroNormal) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  EXPECT_THROW(builder->add_section_plane({0, 0, 0}, {0, 0, 0}), SkpWriteError);
}

TEST(Create, AddConstructionLineRequiresExactlyOneOfPoint2OrDirection) {
  auto builder = create();
  builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  EXPECT_THROW(builder->add_construction_line({0, 0, 0}), SkpWriteError);
  EXPECT_THROW(builder->add_construction_line({0, 0, 0}, Point3{1, 0, 0}, Point3{0, 1, 0}),
               SkpWriteError);
}

TEST(Create, NestedDefinitionConstructionRoundTrips) {
  // Construction is last in the nested definition on purpose: that is the
  // case that used to desync legacy_walk (cline trailer calibration
  // against the definition's nrel=0 tail). Root-level guides follow, so
  // a wrong cached trailer length would also corrupt those.
  auto builder = create();
  auto& nested = builder->add_component_definition("GuideGroup");
  nested.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  nested.add_construction_point({4.0, 5.0, 6.0});
  nested.add_construction_line({1.0, 1.0, 1.0}, Point3{2.0, 2.0, 2.0});
  nested.close();
  builder->add_instance(nested);
  builder->add_construction_point({1.0, 2.0, 3.0});
  builder->add_construction_line({0.0, 0.0, 0.0}, Point3{12.0, 0.0, 0.0});
  builder->add_construction_line({0.0, 0.0, 4.0}, std::nullopt, Point3{0.0, 0.0, 1.0});

  SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.root().construction_points.size(), 1u);
  EXPECT_NEAR(model.root().construction_points[0].position[0], 1.0, 1e-9);
  EXPECT_NEAR(model.root().construction_points[0].position[1], 2.0, 1e-9);
  EXPECT_NEAR(model.root().construction_points[0].position[2], 3.0, 1e-9);

  ASSERT_EQ(model.root().construction_lines.size(), 2u);
  ASSERT_TRUE(model.root().construction_lines[0].start && model.root().construction_lines[0].end);
  EXPECT_NEAR((*model.root().construction_lines[0].end)[0], 12.0, 1e-9);
  EXPECT_FALSE(model.root().construction_lines[1].start);
  EXPECT_FALSE(model.root().construction_lines[1].end);
  EXPECT_NEAR(model.root().construction_lines[1].point[2], 4.0, 1e-9);

  const Definition* group = nullptr;
  for (const auto& kv : model.definitions) {
    if (kv.second.name == "GuideGroup") group = &kv.second;
  }
  ASSERT_NE(group, nullptr);
  ASSERT_EQ(group->construction_points.size(), 1u);
  EXPECT_NEAR(group->construction_points[0].position[0], 4.0, 1e-9);
  ASSERT_EQ(group->construction_lines.size(), 1u);
  ASSERT_TRUE(group->construction_lines[0].start && group->construction_lines[0].end);
}

TEST(Create, ModelGuidIsUniquePerBuilderAndStableAcrossWrites) {
  const ByteBuffer default_blank{0xbc, 0x4b, 0x77, 0x76, 0xde, 0x1c, 0xba, 0x5f,
                                 0xb9, 0xba, 0x69, 0x14, 0xfe, 0x7e, 0x4b, 0xda};
  auto first = create();
  auto second = create();
  first->add_face(square_pts());
  second->add_face(square_pts());
  const auto a = first->to_bytes(), b = second->to_bytes(), again = first->to_bytes();
  ASSERT_GE(a.size(), 68u);
  ASSERT_GE(b.size(), 68u);
  ASSERT_GE(again.size(), 68u);
  const ByteBuffer guid(a.begin() + 52, a.begin() + 68);
  EXPECT_NE(guid, default_blank);
  EXPECT_NE(guid, ByteBuffer(b.begin() + 52, b.begin() + 68));
  EXPECT_EQ(guid, ByteBuffer(again.begin() + 52, again.begin() + 68));
  // Version/variant bits in Windows GUID order.
  EXPECT_EQ(guid[7] & 0xf0, 0x40);
  EXPECT_EQ(guid[8] & 0xc0, 0x80);
}

TEST(Create, OpenExistingPreservesModelGuid) {
  const ByteBuffer native{0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x46,
                          0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff};
  const auto tmp = std::filesystem::temp_directory_path() / "openskp_preserve_model_guid_test.skp";
  {
    auto builder = create();
    builder->set_guid("00112233-4455-4677-8899-aabbccddeeff");
    builder->add_face(square_pts());
    builder->save(tmp);
  }
  const auto reopened = open_existing(tmp);
  const auto rebuilt = reopened.builder->to_bytes();
  std::filesystem::remove(tmp);
  ASSERT_GE(rebuilt.size(), 68u);
  EXPECT_EQ(ByteBuffer(rebuilt.begin() + 52, rebuilt.begin() + 68), native);
}

TEST(Create, ExplicitModelGuidUsesNativeByteOrder) {
  auto builder = create();
  builder->add_face(square_pts());
  const ByteBuffer native{0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x46,
                          0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff};
  for (const auto* guid :
       {"00112233-4455-4677-8899-aabbccddeeff", "00112233445546778899AABBCCDDEEFF"}) {
    builder->set_guid(guid);
    const auto data = builder->to_bytes();
    ASSERT_GE(data.size(), 68u);
    EXPECT_EQ(ByteBuffer(data.begin() + 52, data.begin() + 68), native);
  }
  EXPECT_THROW(builder->set_guid("not-a-guid"), SkpWriteError);
  EXPECT_THROW(builder->set_guid("00112233445546778899AABBCCDDEEFZ"), SkpWriteError);
  EXPECT_THROW(builder->set_guid("00112233-4455-4677-8899a-abbccddeeff"), SkpWriteError);
  const auto unchanged = builder->to_bytes();
  EXPECT_EQ(ByteBuffer(unchanged.begin() + 52, unchanged.begin() + 68), native);
  builder->set_guid("");
  const auto reset = builder->to_bytes();
  EXPECT_NE(ByteBuffer(reset.begin() + 52, reset.begin() + 68), native);
}

TEST(Create, DefinitionGuidPreservedInArchiveAndPublicModel) {
  for (const auto* guid :
       {"00112233-4455-4677-8899-aabbccddeeff", "00112233445546778899AABBCCDDEEFF"}) {
    auto builder = create();
    DefinitionOptions options;
    options.guid = guid;
    auto& def = builder->add_component_definition("Identified", options);
    def.add_face(square_pts());
    def.close();
    builder->add_instance(def);
    const auto data = builder->to_bytes();
    const ByteBuffer native{0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x46,
                            0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff};
    EXPECT_NE(std::search(data.begin(), data.end(), native.begin(), native.end()), data.end());
    const auto model = SkpFile::from_buffer(data).parse();
    ASSERT_EQ(model.definitions.size(), 1u);
    EXPECT_EQ(model.definitions.begin()->second.guid, "00112233445546778899AABBCCDDEEFF");
    ASSERT_EQ(model.root().instances.size(), 1u);
    ASSERT_TRUE(model.root().instances[0].ref_idx.has_value());
    EXPECT_EQ(model.definitions.at(*model.root().instances[0].ref_idx).guid,
              "00112233445546778899AABBCCDDEEFF");
  }
}

TEST(Create, InvalidDefinitionGuidDoesNotPartiallyAddDefinition) {
  auto builder = create();
  DefinitionOptions options;
  options.guid = "not-a-guid";
  EXPECT_THROW(builder->add_component_definition("Invalid", options), SkpWriteError);
  auto& good = builder->add_component_definition("Valid");
  good.add_face(square_pts());
  good.close();
  builder->add_instance(good);
  const auto model = round_trip(*builder);
  ASSERT_EQ(model.definitions.size(), 1u);
  EXPECT_EQ(model.definitions.begin()->second.name, "Valid");
}

TEST(Create, DefaultDefinitionGuidsAreDistinctAndStable) {
  auto builder = create();
  auto& a = builder->add_component_definition("Same name");
  a.add_face(square_pts());
  a.close();
  auto& b = builder->add_component_definition("Same name");
  b.add_face(square_pts());
  b.close();
  builder->add_instance(a);
  builder->add_instance(b);
  const auto first = round_trip(*builder), second = round_trip(*builder);
  ASSERT_EQ(first.definitions.size(), 2u);
  auto it = first.definitions.begin();
  const auto guid = it++->second.guid;
  EXPECT_NE(guid, it->second.guid);
  for (const auto& entry : first.definitions)
    EXPECT_EQ(entry.second.guid, second.definitions.at(entry.first).guid);
}

template <typename CharT, std::size_t N>
std::string utf8_str(const CharT (&s)[N]) {
  return std::string(reinterpret_cast<const char*>(s), N - 1);
}

TEST(Create, AttributeStringsCrossMfcLengthBoundaries) {
  for (const std::size_t length : {254u, 255u, 256u, 65533u, 65534u, 65535u, 65536u}) {
    SCOPED_TRACE(length);
    auto builder = create();
    auto& definition = builder->add_component_definition("TextCarrier");
    definition.add_face({{0, 0, 0}, {1, 0, 0}, {0, 1, 0}});
    definition.close();
    InstanceOptions options;
    options.attribute_dict_name = "RoundTrip";
    const std::string ascii(length, 'x');
    const std::string unicode = std::string(length - 2, 'x') + utf8_str(u8"\U0001F600");
    options.attributes["ascii"] = ascii;
    options.attributes["unicode"] = unicode;
    builder->add_instance(definition, options);
    const auto model = round_trip(*builder);
    ASSERT_EQ(model.root().instances.size(), 1u);
    const auto& attrs = model.root().instances.front().attribute_dictionaries.at("RoundTrip");
    EXPECT_EQ(attrs.at("ascii").text, ascii);
    EXPECT_EQ(attrs.at("unicode").text, unicode);
  }
}

TEST(Create, MalformedUtf16AttributeStringsUseReplacementCharacters) {
  auto builder = create();
  auto& definition = builder->add_component_definition("TextCarrier");
  definition.add_face({{0, 0, 0}, {1, 0, 0}, {0, 1, 0}});
  definition.close();
  InstanceOptions options;
  options.attribute_dict_name = "RoundTrip";
  options.attributes["damaged"] = "WXYZQ";
  options.attributes["intact"] = "still readable";
  builder->add_instance(definition, options);

  auto bytes = builder->to_bytes();
  const ByteBuffer original = {'W', 0, 'X', 0, 'Y', 0, 'Z', 0, 'Q', 0};
  // Lone low surrogate, high followed by ASCII, then a valid pair at the end.
  const ByteBuffer malformed = {0x00, 0xDC, 0x00, 0xD8, 'Y', 0, 0x3D, 0xD8, 0x00, 0xDE};
  const auto start = std::search(bytes.begin(), bytes.end(), original.begin(), original.end());
  ASSERT_NE(start, bytes.end());
  std::copy(malformed.begin(), malformed.end(), start);
  const auto parsed = SkpFile::from_buffer(bytes).parse();
  ASSERT_EQ(parsed.root().instances.size(), 1u);
  const auto& attrs = parsed.root().instances.front().attribute_dictionaries.at("RoundTrip");
  EXPECT_EQ(attrs.at("damaged").text, utf8_str(u8"\uFFFD\uFFFDY\U0001F600"));
  EXPECT_EQ(attrs.at("intact").text, "still readable");

  // A trailing high surrogate cannot read into the next archive field.
  *(start + 9) = 0xD8;
  const auto trailing = SkpFile::from_buffer(bytes).parse();
  ASSERT_EQ(trailing.root().instances.size(), 1u);
  EXPECT_EQ(
      trailing.root().instances.front().attribute_dictionaries.at("RoundTrip").at("damaged").text,
      utf8_str(u8"\uFFFD\uFFFDY\uFFFD\uFFFD"));
}

TEST(Create, MultipleAttributeDictsPreserveOrderAndRoundTripAcrossEntities) {
  auto utf16_offset = [](const ByteBuffer& haystack, const std::string& ascii) -> std::size_t {
    ByteBuffer needle;
    needle.reserve(ascii.size() * 2);
    for (char c : ascii) {
      needle.push_back(static_cast<std::uint8_t>(c));
      needle.push_back(0);
    }
    auto it = std::search(haystack.begin(), haystack.end(), needle.begin(), needle.end());
    return it == haystack.end() ? std::string::npos
                                : static_cast<std::size_t>(std::distance(haystack.begin(), it));
  };

  auto builder = create();
  DefinitionOptions def_opts;
  def_opts.attribute_dicts = {
      {"z_def_first", {{"part", std::string{"Stud"}}}},
      {"a_def_second", {{"rev", std::int32_t{2}}}},
  };
  auto& stud = builder->add_component_definition("Stud", def_opts);

  FaceOptions face_opts;
  face_opts.attribute_dicts = {
      {"z_face_first", {{"area", 12.5}}},
      {"a_face_second", {{"tag", std::string{"panel"}}}},
  };
  stud.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, face_opts);

  CircleOptions circle_opts;
  circle_opts.attribute_dicts = {
      {"z_circ_first", {{"r", 5.0}}},
      {"a_circ_second", {{"seg", std::int32_t{24}}}},
  };
  stud.add_circle({0, 0, 5}, {0, 0, 1}, 5.0, circle_opts);
  stud.close();

  auto& assembly = builder->add_component_definition("Assembly");
  InstanceOptions nested_inst;
  nested_inst.attribute_dicts = {
      {"z_nest_inst", {{"idx", std::int32_t{1}}}},
      {"a_nest_inst", {{"code", std::string{"N1"}}}},
  };
  assembly.add_instance(stud, nested_inst);

  GroupInstanceOptions nested_grp;
  nested_grp.name = "NestedGroup";
  nested_grp.attribute_dicts = {
      {"z_nest_grp", {{"g", std::int32_t{1}}}},
      {"a_nest_grp", {{"h", std::int32_t{2}}}},
  };
  assembly.add_group_instance(stud, nested_grp);
  assembly.close();

  GroupOptions grp_opts;
  grp_opts.name = "W-1";
  grp_opts.attribute_dicts = {
      {"z_grp_first", {{"depth", 15.5}}},
      {"m_grp_second", {{"sku", std::string{"GRP-1"}}}},
      {"a_grp_third", {{"guide", std::int32_t{1}}}},
  };
  auto& grp = builder->add_group(grp_opts);
  grp.add_face({{0, 0, 0}, {5, 0, 0}, {5, 5, 0}});
  grp.close();

  InstanceOptions inst_opts;
  inst_opts.attribute_dicts = {
      {"z_inst_first", {{"part", std::string{"Stud"}}, {"depth", 94.92}}},
      {"dynamic_attributes", {{"count", std::int32_t{4}}}},
      {"a_inst_third", {{"guide", std::int32_t{1}}}},
  };
  builder->add_instance(assembly, inst_opts);

  const ByteBuffer bytes = builder->to_bytes();
  // Exact caller-supplied list order (non-alphabetical) is preserved in the written archive.
  EXPECT_LT(utf16_offset(bytes, "z_def_first"), utf16_offset(bytes, "a_def_second"));
  EXPECT_LT(utf16_offset(bytes, "z_face_first"), utf16_offset(bytes, "a_face_second"));
  EXPECT_LT(utf16_offset(bytes, "z_circ_first"), utf16_offset(bytes, "a_circ_second"));
  EXPECT_LT(utf16_offset(bytes, "z_nest_inst"), utf16_offset(bytes, "a_nest_inst"));
  EXPECT_LT(utf16_offset(bytes, "z_nest_grp"), utf16_offset(bytes, "a_nest_grp"));
  EXPECT_LT(utf16_offset(bytes, "z_grp_first"), utf16_offset(bytes, "m_grp_second"));
  EXPECT_LT(utf16_offset(bytes, "m_grp_second"), utf16_offset(bytes, "a_grp_third"));
  EXPECT_LT(utf16_offset(bytes, "z_inst_first"), utf16_offset(bytes, "dynamic_attributes"));
  EXPECT_LT(utf16_offset(bytes, "dynamic_attributes"), utf16_offset(bytes, "a_inst_third"));

  const SkpModel model = SkpFile::from_buffer(bytes).parse();
  ASSERT_EQ(model.root().instances.size(), 2u);
  const auto& grp_inst = model.root().instances[0];
  EXPECT_EQ(grp_inst.attribute_dictionaries.at("m_grp_second").at("sku").text, "GRP-1");
  EXPECT_DOUBLE_EQ(grp_inst.attribute_dictionaries.at("z_grp_first").at("depth").number, 15.5);
  EXPECT_EQ(grp_inst.attribute_dictionaries.at("a_grp_third").at("guide").integer, 1);

  const auto& root_inst = model.root().instances[1];
  EXPECT_EQ(root_inst.properties.at("count"), "4");
  EXPECT_EQ(root_inst.attribute_dictionaries.at("z_inst_first").at("part").text, "Stud");
  EXPECT_EQ(root_inst.attribute_dictionaries.at("a_inst_third").at("guide").integer, 1);
}

TEST(Create, PassingBothAttributesAndAttributeDictsThrows) {
  auto builder = create();
  auto& chair = builder->add_component_definition("Chair");
  chair.add_face({{0, 0, 0}, {1, 0, 0}, {0, 1, 0}});
  chair.close();

  InstanceOptions bad_inst;
  bad_inst.attributes["a"] = std::int32_t{1};
  bad_inst.attribute_dicts = {{"b", {{"c", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_instance(chair, bad_inst), SkpWriteError);

  GroupOptions bad_grp;
  bad_grp.attributes["a"] = std::int32_t{1};
  bad_grp.attribute_dicts = {{"b", {{"c", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_group(bad_grp), SkpWriteError);

  GroupInstanceOptions bad_grp_inst;
  bad_grp_inst.attributes["a"] = std::int32_t{1};
  bad_grp_inst.attribute_dicts = {{"b", {{"c", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_group_instance(chair, bad_grp_inst), SkpWriteError);

  FaceOptions bad_face;
  bad_face.attributes["a"] = std::int32_t{1};
  bad_face.attribute_dicts = {{"b", {{"c", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_face({{0, 0, 0}, {1, 0, 0}, {0, 1, 0}}, bad_face), SkpWriteError);

  CircleOptions bad_circle;
  bad_circle.attributes["a"] = std::int32_t{1};
  bad_circle.attribute_dicts = {{"b", {{"c", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_circle({0, 0, 0}, {0, 0, 1}, 5.0, bad_circle), SkpWriteError);

  DefinitionOptions bad_def;
  bad_def.attributes["a"] = std::int32_t{1};
  bad_def.attribute_dicts = {{"b", {{"c", std::int32_t{2}}}}};
  EXPECT_THROW(builder->add_component_definition("Bad", bad_def), SkpWriteError);
}

TEST(Create, OpaqueTexturedMaterialUsesAlpha255AndSingleQuadCounter15) {
  auto single = create();
  single->add_face(square_pts());
  const auto single_bytes = single->to_bytes();
  ASSERT_GE(single_bytes.size(), 1995u);
  std::uint64_t next_pid = 0;
  for (int i = 0; i < 8; ++i)
    next_pid |= static_cast<std::uint64_t>(single_bytes[1987 + i]) << (8 * i);
  EXPECT_EQ(next_pid, 15u);

  auto tmp_path = std::filesystem::temp_directory_path() / "openskp_create_test_alpha255.png";
  {
    std::ofstream f(tmp_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }
  auto builder = create();
  int brick = builder->add_texture_material("Brick", tmp_path);
  FaceOptions opts;
  opts.material = brick;
  builder->add_face(square_pts(), opts);
  const auto model = round_trip(*builder);
  std::filesystem::remove(tmp_path);
  ASSERT_EQ(model.materials.size(), 1u);
  EXPECT_EQ(model.materials[0].color, (Color4{255, 255, 255, 255}));
  EXPECT_FALSE(model.materials[0].colorized);
}

TEST(Create, InvalidAnnotationInputsLeaveLayerAndDefinitionUsable) {
  auto builder = create();
  const double nan = std::numeric_limits<double>::quiet_NaN();
  const double inf = std::numeric_limits<double>::infinity();

  EXPECT_THROW(builder->add_dimension({0, 0, 0}, {0, 0, 0}, 10.0), SkpWriteError);
  EXPECT_THROW(builder->add_dimension({nan, 0, 0}, {10, 0, 0}, 10.0), SkpWriteError);
  EXPECT_THROW(builder->add_dimension({0, 0, 0}, {10, 0, 0}, Point3{nan, 0, 0}), SkpWriteError);

  TextOptions bad_screen;
  bad_screen.screen_position = std::array<double, 2>{-0.1, 0.5};
  EXPECT_THROW(builder->add_text("Bad screen", {0, 0, 0}, {1, 0, 0}, bad_screen), SkpWriteError);
  EXPECT_THROW(builder->add_text("\xFF", {0, 0, 0}, {1, 0, 0}), SkpWriteError);
  EXPECT_THROW(builder->add_text("\xED\xA0\x80", {0, 0, 0}, {1, 0, 0}), SkpWriteError);
  EXPECT_THROW(builder->add_text("NaN", {nan, 0, 0}, {1, 0, 0}), SkpWriteError);
  EXPECT_THROW(builder->add_text("Inf", {0, 0, 0}, {inf, 0, 0}), SkpWriteError);

  const int after_layer = builder->add_layer("AfterReject");
  auto& def = builder->add_component_definition("DefAfterReject");
  EXPECT_THROW(def.add_text("\xFF", {0, 0, 0}, {1, 0, 0}), SkpWriteError);
  TextOptions valid_opts;
  valid_opts.layer = after_layer;
  def.add_text("Nested valid", {0, 0, 0}, {1, 0, 0}, valid_opts);
  def.close();
  builder->add_instance(def);
  builder->add_text("Valid", {0, 0, 0}, {1, 0, 0}, valid_opts);

  const auto model = round_trip(*builder);
  ASSERT_EQ(model.root().texts.size(), 1u);
  EXPECT_EQ(model.root().texts[0].text, "Valid");
  EXPECT_EQ(model.root().texts[0].layer, "AfterReject");
  ASSERT_EQ(model.definitions.size(), 1u);
  ASSERT_EQ(model.definitions.begin()->second.texts.size(), 1u);
  EXPECT_EQ(model.definitions.begin()->second.texts[0].text, "Nested valid");
}

TEST(Create, FaceWithUvAndAttributesWritesDictionariesBeforeTextureCoords) {
  auto png = write_fake_png("openskp_uv_and_attrs.png");
  auto builder = create();
  int tex = builder->add_texture_material("Brick", png);
  FaceOptions opts;
  opts.material = tex;
  opts.front_uv = UvCorrespondence{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{50, 0, 0}, {1.0, 0.0}},
      {Point3{0, 50, 0}, {0.0, 1.0}},
  };
  opts.attribute_dicts = {
      {"attributes", {{"d", std::int32_t{1}}}},
      {"second", {{"k", std::string{"v"}}}},
  };
  builder->add_face(square_pts(), opts);
  ByteBuffer raw = builder->to_bytes();
  std::filesystem::remove(png);

  const std::uint8_t second_utf16[] = {'s', 0, 'e', 0, 'c', 0, 'o', 0, 'n', 0, 'd', 0};
  const std::string ftc_ascii = "CFaceTextureCoords";
  auto dict_it =
      std::search(raw.begin(), raw.end(), std::begin(second_utf16), std::end(second_utf16));
  auto ftc_it = std::search(raw.begin(), raw.end(), ftc_ascii.begin(), ftc_ascii.end());
  ASSERT_NE(dict_it, raw.end());
  ASSERT_NE(ftc_it, raw.end());
  EXPECT_LT(dict_it, ftc_it);

  const auto model = parse_skp(raw);
  ASSERT_EQ(model.root().faces.size(), 1u);
  const Face& f = model.root().faces.begin()->second;
  EXPECT_TRUE(f.uv_transform.has_value());
  EXPECT_EQ(f.attribute_dictionaries.at("attributes").at("d"), ParsedAttribute::from_integer(1));
  EXPECT_EQ(f.attribute_dictionaries.at("second").at("k").text, "v");
}

TEST(Create, CirclePinsScaleByAppliedSizeMatchingFace) {
  auto png = write_fake_png("openskp_circle_uv_scale.png");
  auto builder = create();
  int tex = builder->add_texture_material("Brick", png, 20.0, 10.0);
  int back_tex = builder->add_texture_material("BackBrick", png, 8.0, 4.0);
  const UvCorrespondence front_pins{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{50, 0, 0}, {1.0, 0.0}},
      {Point3{0, 40, 0}, {0.0, 1.0}},
  };
  const UvCorrespondence back_pins{
      {Point3{0, 0, 0}, {0.0, 0.0}},
      {Point3{20, 0, 0}, {1.0, 0.0}},
      {Point3{0, 16, 0}, {0.0, 1.0}},
  };

  auto& def = builder->add_component_definition("DiscDef");
  FaceOptions fopts;
  fopts.material = tex;
  fopts.back_material = back_tex;
  fopts.front_uv = front_pins;
  fopts.back_uv = back_pins;
  def.add_face(square_pts(), fopts);
  CircleOptions copts;
  copts.material = tex;
  copts.back_material = back_tex;
  copts.front_uv = front_pins;
  copts.back_uv = back_pins;
  def.add_circle({200, 0, 0}, {0, 0, 1}, 30.0, copts);
  def.close();
  builder->add_instance(def);

  builder->add_face(square_pts(), fopts);
  builder->add_circle({200, 0, 0}, {0, 0, 1}, 30.0, copts);

  const SkpModel model = round_trip(*builder);
  std::filesystem::remove(png);

  auto check_owner = [](const Definition& owner) {
    ASSERT_EQ(owner.faces.size(), 2u);
    auto it = owner.faces.begin();
    const Face& quad = it->second;
    ++it;
    const Face& disc = it->second;
    ASSERT_TRUE(quad.uv_transform.has_value());
    ASSERT_TRUE(disc.uv_transform.has_value());
    expect_matrix(*disc.uv_transform, *quad.uv_transform);
    ASSERT_TRUE(quad.uv_transform_back.has_value());
    ASSERT_TRUE(disc.uv_transform_back.has_value());
    expect_matrix(*disc.uv_transform_back, *quad.uv_transform_back);
  };
  check_owner(model.root());
  ASSERT_EQ(model.definitions.size(), 1u);
  check_owner(model.definitions.begin()->second);
}

TEST(Create, CurvesOverExistingAndRetracingEdgesOmitSharedEdges) {
  const std::vector<Point3> sq = {{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}};

  auto b1 = create();
  b1->add_face(sq);
  PolylineOptions closed_opts;
  closed_opts.closed = true;
  b1->add_polyline(sq, closed_opts);
  const ByteBuffer raw1 = b1->to_bytes();
  const std::string ccurve_ascii = "CCurve";
  EXPECT_EQ(std::search(raw1.begin(), raw1.end(), ccurve_ascii.begin(), ccurve_ascii.end()),
            raw1.end());
  EXPECT_EQ(parse_skp(raw1).root().edges.size(), 4u);

  auto b2 = create();
  b2->add_face(sq);
  b2->add_polyline({{20, -10, 0}, {20, 0, 0}, {10, 0, 0}, {10, 10, 0}, {20, 10, 0}, {20, 20, 0}});
  b2->add_polyline({{0, 30, 0}, {10, 30, 0}, {0, 30, 0}, {10, 30, 0}});
  const SkpModel m2 = round_trip(*b2);
  EXPECT_EQ(m2.root().edges.size(), 9u);
  std::set<EntityId> unique_curves;
  std::size_t curved_edge_count = 0;
  for (const auto& [id, edge] : m2.root().edges) {
    (void)id;
    if (edge.curve_id.has_value()) {
      ++curved_edge_count;
      unique_curves.insert(*edge.curve_id);
    }
  }
  EXPECT_EQ(curved_edge_count, 4u);
  EXPECT_EQ(unique_curves.size(), 2u);

  auto b3 = create();
  CircleOptions c8;
  c8.num_segments = 8;
  b3->add_circle({0, 0, 0}, {0, 0, 1}, 10.0, c8);
  b3->add_circle({0, 0, 0}, {0, 0, 1}, 10.0, c8);
  const SkpModel m3 = round_trip(*b3);
  EXPECT_EQ(m3.root().edges.size(), 8u);
  EXPECT_EQ(m3.root().arcs.size(), 1u);
}

TEST(Create, TextLeadersMatchSketchUpFixturesAndWriterStoresLeaderVector) {
  for (const auto& [fixture_name, is_vff] : std::array<std::pair<const char*, bool>, 2>{
           {{"sdk_text_leaders_2017.skp", false}, {"sdk_text_leaders_2021.skp", true}}}) {
    SCOPED_TRACE(fixture_name);
    const SkpModel model = SkpFile::open(test::fixture(fixture_name)).parse();
    ASSERT_EQ(model.root().texts.size(), 6u);
    const auto find_text = [&](const std::string& s) -> const TextEntity& {
      for (const auto& t : model.root().texts)
        if (t.text == s) return t;
      ADD_FAILURE() << "missing text: " << s;
      return model.root().texts.front();
    };

    const auto& fp = find_text("Free pushpin");
    EXPECT_EQ(fp.point, (std::optional<Vec3>{Vec3{100.0, 50.0, 20.0}}));
    EXPECT_EQ(fp.label_point, (std::optional<Vec3>{Vec3{130.0, 60.0, 45.0}}));
    EXPECT_EQ(fp.leader_type, 2);
    EXPECT_EQ(fp.arrow_type, 3);

    const auto& fv = find_text("Free view");
    EXPECT_EQ(fv.point, (std::optional<Vec3>{Vec3{30.0, -10.0, 5.0}}));
    EXPECT_EQ(fv.label_point, (std::optional<Vec3>{Vec3{25.0, 18.0, 0.0}}));
    EXPECT_EQ(fv.leader_type, 1);
    EXPECT_EQ(fv.arrow_type, 1);

    const auto& vp = find_text("Vertex pushpin");
    EXPECT_EQ(vp.point, (std::optional<Vec3>{Vec3{20.0, 30.0, 0.0}}));
    EXPECT_EQ(vp.label_point, (std::optional<Vec3>{Vec3{-12.0, 15.0, 22.0}}));
    EXPECT_EQ(vp.leader_type, 2);
    EXPECT_EQ(vp.arrow_type, 4);

    const auto& vv = find_text("Vertex view");
    EXPECT_EQ(vv.point, (std::optional<Vec3>{Vec3{20.0, 0.0, 0.0}}));
    EXPECT_EQ(vv.label_point, (std::optional<Vec3>{Vec3{16.0, -9.0, 0.0}}));
    EXPECT_EQ(vv.leader_type, 1);
    EXPECT_EQ(vv.arrow_type, 2);

    const auto& hid = find_text("Hidden leader");
    EXPECT_EQ(hid.point, (std::optional<Vec3>{Vec3{40.0, 15.0, 8.0}}));
    EXPECT_EQ(hid.label_point, (std::optional<Vec3>{Vec3{10.0, 20.0, 30.0}}));
    EXPECT_EQ(hid.leader_type, 0);
    EXPECT_EQ(hid.arrow_type, 3);

    const auto& scr = find_text("Screen note");
    if (is_vff) {
      EXPECT_FALSE(scr.point.has_value());
    } else {
      EXPECT_EQ(scr.point, (std::optional<Vec3>{Vec3{0.0, 0.0, 0.0}}));
    }
    EXPECT_EQ(scr.label_point, (std::optional<Vec3>{Vec3{0.0, 0.0, 0.0}}));
    EXPECT_EQ(scr.screen_position,
              (std::optional<std::array<double, 2>>{std::array<double, 2>{0.25, 0.75}}));
    EXPECT_EQ(scr.leader_type, 0);
    EXPECT_EQ(scr.arrow_type, 0);
  }

  auto builder = create();
  auto& sub = builder->add_component_definition("Sub");
  sub.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  sub.add_text("comp_pin", {5, 6, 7}, {-3, 4, 9});
  sub.close();
  InstanceOptions inst_opts;
  inst_opts.translation = {50, 0, 0};
  builder->add_instance(sub, inst_opts);
  builder->add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
  builder->add_text("pin", {100, 50, 20}, {130, 60, 45});
  TextOptions view_opts;
  view_opts.leader_type = 1;
  view_opts.arrow_type = 1;
  builder->add_text("view", {30, -10, 5}, {25, 18, 0}, view_opts);
  TextOptions hid_opts;
  hid_opts.display_leader = false;
  builder->add_text("hidden_disp", {40, 15, 8}, {10, 20, 30}, hid_opts);

  const SkpModel written = round_trip(*builder);
  ASSERT_EQ(written.root().texts.size(), 3u);
  EXPECT_EQ(written.root().texts[0].point, (std::optional<Vec3>{Vec3{100, 50, 20}}));
  EXPECT_EQ(written.root().texts[0].label_point, (std::optional<Vec3>{Vec3{130, 60, 45}}));
  EXPECT_EQ(written.root().texts[1].label_point, (std::optional<Vec3>{Vec3{25, 18, 0}}));
  EXPECT_EQ(written.root().texts[1].leader_type, 1);
  EXPECT_EQ(written.root().texts[2].label_point, (std::optional<Vec3>{Vec3{10, 20, 30}}));
  EXPECT_FALSE(written.root().texts[2].display_leader);

  const Definition* sub_def = nullptr;
  for (const auto& [id, def] : written.definitions) {
    (void)id;
    if (def.name == "Sub") sub_def = &def;
  }
  ASSERT_NE(sub_def, nullptr);
  ASSERT_EQ(sub_def->texts.size(), 1u);
  EXPECT_EQ(sub_def->texts[0].point, (std::optional<Vec3>{Vec3{5, 6, 7}}));
  EXPECT_EQ(sub_def->texts[0].label_point, (std::optional<Vec3>{Vec3{-3, 4, 9}}));

  const auto tmp_path = std::filesystem::temp_directory_path() / "openskp_cpp_leader_test.skp";
  builder->save(tmp_path);
  try {
    auto edited = open_existing(tmp_path);
    edited.builder->add_text("after_edit", {100, 50, 20}, {130, 60, 45});
    const SkpModel edited_model = round_trip(*edited.builder);
    ASSERT_EQ(edited_model.root().texts.size(), 1u);
    EXPECT_EQ(edited_model.root().texts[0].text, "after_edit");
    EXPECT_EQ(edited_model.root().texts[0].point, (std::optional<Vec3>{Vec3{100, 50, 20}}));
    EXPECT_EQ(edited_model.root().texts[0].label_point, (std::optional<Vec3>{Vec3{130, 60, 45}}));
    EXPECT_EQ(to_cpp_code(edited_model).find("add_text"), std::string::npos);
    std::filesystem::remove(tmp_path);
  } catch (...) {
    std::error_code ec;
    std::filesystem::remove(tmp_path, ec);
    throw;
  }
}

TEST(Create, SetCameraPerspectiveAndOrthoRoundTrips) {
  {
    auto builder = create();
    CameraOptions cam;
    cam.eye = {120.0, -80.0, 60.0};
    cam.target = {10.0, 20.0, 5.0};
    cam.perspective = true;
    cam.fov = 45.0;
    builder->set_camera(cam);
    builder->add_face(square_pts());

    const SkpModel model = round_trip(*builder);
    ASSERT_TRUE(model.camera.has_value());
    EXPECT_FALSE(model.camera->parallel);
    EXPECT_NEAR(model.camera->fov, 45.0, 1e-6);
    for (std::size_t i = 0; i < 3; ++i) {
      EXPECT_NEAR(model.camera->eye[i], cam.eye[i], 1e-6);
      EXPECT_NEAR(model.camera->target[i], cam.target[i], 1e-6);
    }
  }
  {
    auto builder = create();
    CameraOptions cam;
    cam.eye = {0.0, 0.0, 500.0};
    cam.target = {0.0, 0.0, 0.0};
    cam.perspective = false;
    cam.ortho_height = 240.0;
    builder->set_camera(cam);
    builder->add_face(square_pts());

    const SkpModel model = round_trip(*builder);
    ASSERT_TRUE(model.camera.has_value());
    EXPECT_TRUE(model.camera->parallel);
    EXPECT_NEAR(model.camera->ortho_height, 240.0, 1e-6);
  }
}

TEST(Create, SetCameraRejectsInvalidInputs) {
  auto builder = create();
  CameraOptions bad_coincide;
  bad_coincide.eye = {10.0, 10.0, 10.0};
  bad_coincide.target = {10.0, 10.0, 10.0};
  EXPECT_THROW(builder->set_camera(bad_coincide), SkpWriteError);

  CameraOptions bad_fov;
  bad_fov.fov = 180.0;
  EXPECT_THROW(builder->set_camera(bad_fov), SkpWriteError);

  CameraOptions bad_ortho;
  bad_ortho.ortho_height = 0.0;
  EXPECT_THROW(builder->set_camera(bad_ortho), SkpWriteError);

  CameraOptions bad_up;
  bad_up.eye = {0.0, 0.0, 100.0};
  bad_up.target = {0.0, 0.0, 0.0};
  bad_up.up = Point3{0.0, 0.0, 1.0};
  EXPECT_THROW(builder->set_camera(bad_up), SkpWriteError);
}

TEST(Create, AddSceneRoundTripsCamerasAndHiddenLayers) {
  auto builder = create();
  const int walls = builder->add_layer("Walls");
  const int roof = builder->add_layer("Roof");
  FaceOptions fopts;
  fopts.layer = walls;
  builder->add_face(square_pts(), fopts);

  SceneOptions s1;
  s1.eye = {150.0, -120.0, 80.0};
  s1.target = {50.0, 50.0, 0.0};
  s1.perspective = true;
  s1.fov = 50.0;
  s1.hidden_layers = {roof};
  builder->add_scene("Hero", s1);

  SceneOptions s2;
  s2.eye = {50.0, 50.0, 400.0};
  s2.target = {50.0, 50.0, 0.0};
  s2.perspective = false;
  s2.ortho_height = 300.0;
  s2.hidden_layers = {walls, roof};
  builder->add_scene("Top Plan", s2);

  const SkpModel model = round_trip(*builder);
  ASSERT_EQ(model.pages.size(), 2u);

  EXPECT_EQ(model.pages[0].name, "Hero");
  EXPECT_FALSE(model.pages[0].parallel);
  EXPECT_NEAR(model.pages[0].fov, 50.0, 1e-6);
  ASSERT_TRUE(model.pages[0].eye.has_value());
  ASSERT_TRUE(model.pages[0].target.has_value());
  for (std::size_t i = 0; i < 3; ++i) {
    EXPECT_NEAR((*model.pages[0].eye)[i], s1.eye[i], 1e-6);
    EXPECT_NEAR((*model.pages[0].target)[i], s1.target[i], 1e-6);
  }
  ASSERT_EQ(model.pages[0].hidden_layers.size(), 1u);
  EXPECT_EQ(model.pages[0].hidden_layers[0], "Roof");

  EXPECT_EQ(model.pages[1].name, "Top Plan");
  EXPECT_TRUE(model.pages[1].parallel);
  EXPECT_NEAR(model.pages[1].ortho_height, 300.0, 1e-6);
  ASSERT_EQ(model.pages[1].hidden_layers.size(), 2u);
  EXPECT_EQ(model.pages[1].hidden_layers[0], "Walls");
  EXPECT_EQ(model.pages[1].hidden_layers[1], "Roof");
}

TEST(Create, AddSceneRejectsInvalidNameDuplicateAndForeignLayer) {
  auto builder = create();
  const int red = builder->add_material("Red", Color3{255, 0, 0});
  builder->add_face(square_pts());

  EXPECT_THROW(builder->add_scene("", SceneOptions{}), SkpWriteError);
  EXPECT_THROW(builder->add_scene(std::string(255, 'x'), SceneOptions{}), SkpWriteError);

  SceneOptions zero_layer;
  zero_layer.hidden_layers = {0};
  EXPECT_THROW(builder->add_scene("ZeroLayer", zero_layer), SkpWriteError);

  SceneOptions bad_layer;
  bad_layer.hidden_layers = {red};
  EXPECT_THROW(builder->add_scene("BadLayer", bad_layer), SkpWriteError);

  builder->add_scene("View 1", SceneOptions{});
  EXPECT_THROW(builder->add_scene("View 1", SceneOptions{}), SkpWriteError);
}

TEST(Create, TexturedMaterialAverageColorPngJpegAndTiffFallback) {
  auto from_hex = [](const char* hex) -> ByteBuffer {
    ByteBuffer out;
    const std::size_t n = std::strlen(hex);
    out.reserve(n / 2);
    for (std::size_t i = 0; i + 1 < n; i += 2) {
      auto nibble = [](char c) -> unsigned {
        if (c >= '0' && c <= '9') return static_cast<unsigned>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<unsigned>(c - 'a' + 10);
        return static_cast<unsigned>(c - 'A' + 10);
      };
      out.push_back(static_cast<std::uint8_t>((nibble(hex[i]) << 4) | nibble(hex[i + 1])));
    }
    return out;
  };

  const ByteBuffer png_frac = from_hex(
      "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73"
      "0000001649444154789c63b863a3a1517187c1664bf0e7531a00273705e5b95b39c2"
      "0000000049454e44ae426082");
  const ByteBuffer png_rgba = from_hex(
      "89504e470d0a1a0a0000000d494844520000000200000002080600000072b60d24"
      "0000001849444154789c633c91a2f19f8181818191e1d70910cd00002f850418ec31f950"
      "0000000049454e44ae426082");
  const ByteBuffer jpg_tile = from_hex(
      "ffd8ffe000104a46494600010100000100010000ffdb004300020101010101020101010202020202040302020202"
      "0504040304060506060605060606070908060709070606080b08090a0a0a0a0a06080b0c0b0a0c090a0a0affdb00"
      "4301020202020202050303050a0706070a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a"
      "0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0affc00011080008001003011100021101031101ffc4001f000001"
      "05"
      "01010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d"
      "01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a2526"
      "2728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485"
      "868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6"
      "d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc4001f010003010101010101010101000000000000"
      "0102030405060708090a0bffc400b511000201020404030407050404000102770001020311040521310612415107"
      "61711322328108144291a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a4344"
      "45464748494a535455565758595a636465666768696a737475767778797a82838485868788898a92939495969798"
      "999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9"
      "eaf2f3f4f5f6f7f8f9faffda000c03010002110311003f00f27afe6b3fd483b0aff590ff009d73ffd9");
  const ByteBuffer tif_solid = from_hex(
      "49492a00080000000a00000104000100000002000000010104000100000002000000020103000300000086000000"
      "03010300010000000100000006010300010000000200000011010400010000008c00000015010300010000000300"
      "000016010400010000000200000017010400010000000c0000001c01030001000000010000000000000008000800"
      "08003c8cd23c8cd23c8cd23c8cd2");

  auto b = create();
  const int m_frac = b->add_texture_material_bytes("PngFrac", png_frac);
  const int m_rgba = b->add_texture_material_bytes("PngRgba", png_rgba);
  const int m_jpg = b->add_texture_material_bytes("JpgTile", jpg_tile);
  const int m_tif = b->add_texture_material_bytes("TifSolid", tif_solid);
  const std::array<int, 4> mats{m_frac, m_rgba, m_jpg, m_tif};
  for (std::size_t i = 0; i < mats.size(); ++i) {
    const double x0 = static_cast<double>(i) * 20.0;
    FaceOptions fo;
    fo.material = mats[i];
    b->add_face({{x0, 0, 0}, {x0 + 10.0, 0, 0}, {x0 + 10.0, 10.0, 0}}, fo);
  }

  const ByteBuffer raw = b->to_bytes();
  const SkpModel parsed = SkpFile::from_buffer(raw).parse();
  std::map<std::string, Color4> by_name;
  for (const auto& m : parsed.materials) by_name[m.name] = m.color;
  EXPECT_EQ(by_name.at("PngFrac"), (Color4{140, 140, 95, 255}));
  EXPECT_EQ(by_name.at("PngRgba"), (Color4{100, 175, 120, 255}));
  EXPECT_EQ(by_name.at("JpgTile"), (Color4{130, 100, 125, 255}));
  EXPECT_EQ(by_name.at("TifSolid"), (Color4{255, 255, 255, 255}));

  const ByteBuffer needle{100, 175, 120, 127, 0, 100, 175, 120, 255};
  EXPECT_NE(std::search(raw.begin(), raw.end(), needle.begin(), needle.end()), raw.end());
}

TEST(Create, ComponentAndRootAnnotationsShareSingleSkFont) {
  auto b = create();
  auto& room = b->add_component_definition("Room");
  room.add_face(square_pts());
  DimensionOptions room_dim;
  room_dim.text = "Stud A";
  room.add_dimension({0.0, 0.0, 0.0}, {100.0, 0.0, 0.0}, Point3{0.0, -8.0, 0.0}, room_dim);
  room.add_text("In definition", {0.0, 0.0, 0.0}, {15.0, 15.0, 15.0});
  room.close();
  b->add_instance(room);
  b->add_face(square_pts());
  DimensionOptions root_dim;
  root_dim.text = "Wall A";
  b->add_dimension({0.0, 0.0, 0.0}, {100.0, 0.0, 0.0}, Point3{0.0, -12.0, 0.0}, root_dim);
  b->add_text("At root", {50.0, 50.0, 0.0});

  const ByteBuffer raw = b->to_bytes();
  const ByteBuffer verdana_utf16{'V', 0, 'e', 0, 'r', 0, 'd', 0, 'a', 0, 'n', 0, 'a', 0};
  int verdana_count = 0;
  for (auto it = raw.begin();;) {
    it = std::search(it, raw.end(), verdana_utf16.begin(), verdana_utf16.end());
    if (it == raw.end()) break;
    ++verdana_count;
    it += static_cast<std::ptrdiff_t>(verdana_utf16.size());
  }
  EXPECT_EQ(verdana_count, 3);

  const SkpModel model = SkpFile::from_buffer(raw).parse();
  const auto& room_def = model.definitions.at(room.slot());
  ASSERT_EQ(room_def.dimensions.size(), 1u);
  EXPECT_EQ(room_def.dimensions[0].text, "Stud A");
  ASSERT_EQ(room_def.texts.size(), 1u);
  EXPECT_EQ(room_def.texts[0].text, "In definition");
  ASSERT_EQ(model.root().dimensions.size(), 1u);
  EXPECT_EQ(model.root().dimensions[0].text, "Wall A");
  ASSERT_EQ(model.root().texts.size(), 1u);
  EXPECT_EQ(model.root().texts[0].text, "At root");
}

}  // namespace
}  // namespace openskp
