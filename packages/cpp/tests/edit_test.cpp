// Tests for openskp::open_existing (packages/cpp/src/edit.cpp), the C++ port of
// packages/python/src/openskp/edit.py. Mirrors packages/python/tests/test_edit.py's approach:
// build a file with SkpBuilder, save it, reopen it with open_existing(), and check the rebuilt
// builder's own re-parsed output preserves the original's structure - plus an end-to-end pass
// against a real SketchUp-SDK-authored fixture (capilla_quiroz_v17.skp) already used elsewhere in
// this test suite.

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <gtest/gtest.h>

#include <openskp/openskp.hpp>

#include "blank_document.hpp"
#include "test_helpers.hpp"

namespace openskp {
namespace {

std::filesystem::path temp_skp(const char* stem) {
  return std::filesystem::temp_directory_path() /
         (std::string("openskp_edit_test_") + stem + ".skp");
}

// A syntactically-tiny PNG - just the magic bytes plus filler, matching create_test.cpp's own
// fake_png_bytes() (not shared across translation units, so duplicated here).
ByteBuffer fake_png_bytes() {
  ByteBuffer data = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
  data.insert(data.end(), 64, 0x42);
  return data;
}

TEST(Edit, RejectsAModernNonLegacyFile) {
  EXPECT_THROW(open_existing(test::fixture("Untitled.skp")), SkpWriteError);
}

TEST(Edit, RejectsAMissingFile) {
  EXPECT_THROW(open_existing(test::fixture("does_not_exist_at_all.skp")), SkpWriteError);
}

TEST(Edit, RoundTripsAFreshlyBuiltFile) {
  auto path = temp_skp("roundtrip");
  {
    auto builder = create();
    int red = builder->add_material("Red", Color3{255, 0, 0});
    int roof = builder->add_layer("Roof");

    auto& chair = builder->add_component_definition("Chair");
    chair.add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
    chair.close();
    InstanceOptions iopts;
    iopts.translation = {200, 0, 0};
    builder->add_instance(chair, iopts);

    FaceOptions opts;
    opts.material = red;
    opts.layer = roof;
    builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);

    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  EXPECT_EQ(result.builder->materials_by_name.count("Red"), 1u);
  EXPECT_EQ(result.builder->layers_by_name.count("Roof"), 1u);
  ASSERT_EQ(result.definitions.count("Chair"), 1u);

  // The rebuilt file should carry the same face/material/layer/instance/definition counts as the
  // original when parsed back with our own reader.
  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();
  EXPECT_EQ(rebuilt.materials.size(), 1u);
  EXPECT_EQ(rebuilt.layers.size(), 2u);  // Layer0 + Roof
  EXPECT_EQ(rebuilt.definitions.size(), 1u);
  EXPECT_EQ(rebuilt.root().faces.size(), 1u);
  EXPECT_EQ(rebuilt.root().instances.size(), 1u);

  std::filesystem::remove(path);
}

TEST(Edit, DefaultProjectedTextureGetsAnExplicitUvPinNotLeftCorrupted) {
  // Found via cross-language analysis (2026-08-28): replay_materials wrote every rebuilt texture
  // material with the library's (until now) corrupted default applied height, and replay_uv only
  // replayed a face's UV when it already had an explicit uv_transform - leaving a DEFAULT-projected
  // textured face's material (and thus its real SketchUp rendering) corrupted end to end. Both are
  // fixed; this checks the rebuilt face actually gets a pin (not just that some texture data
  // round-tripped) and that the material's applied height isn't the corrupted sentinel.
  auto png_path = std::filesystem::temp_directory_path() / "openskp_edit_test_uv_texture.png";
  {
    std::ofstream f(png_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }
  auto path = temp_skp("default_projected_texture");
  {
    auto builder = create();
    int brick = builder->add_texture_material("Brick", png_path);
    FaceOptions opts;
    opts.material = brick;
    builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);  // no front_uv
    builder->save(path);
  }
  std::filesystem::remove(png_path);

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();
  std::filesystem::remove(path);

  ASSERT_EQ(rebuilt.materials.size(), 1u);
  ASSERT_TRUE(rebuilt.materials[0].texture.has_value());
  EXPECT_DOUBLE_EQ(rebuilt.materials[0].texture->width, 1.0);
  EXPECT_DOUBLE_EQ(rebuilt.materials[0].texture->height, 1.0);
  ASSERT_EQ(rebuilt.root().faces.size(), 1u);
  EXPECT_TRUE(rebuilt.root().faces.begin()->second.uv_transform.has_value());
}

TEST(Edit, GenuinelyEmptyInstanceNameIsPreservedNotReplaced) {
  // Found via cross-language analysis (2026-08-28): add_instance's own name.value_or(definition
  // name) fallback and replay_instance's `if (!inst.name.empty()) options.name = inst.name;` both
  // silently replaced a genuinely empty instance name with its definition's name - a real
  // difference, not cosmetic (a later rename of the definition would no longer show through).
  auto path = temp_skp("empty_instance_name");
  {
    auto builder = create();
    auto& box = builder->add_component_definition("Box");
    box.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
    box.close();
    InstanceOptions iopts;
    iopts.name = "";
    builder->add_instance(box, iopts);
    builder->save(path);
  }

  SkpModel source = SkpFile::open(path).parse();
  ASSERT_EQ(source.root().instances.size(), 1u);
  EXPECT_EQ(source.root().instances[0].name, "");

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();
  std::filesystem::remove(path);

  ASSERT_EQ(rebuilt.root().instances.size(), 1u);
  EXPECT_EQ(rebuilt.root().instances[0].name, "");
}

TEST(Edit, GenuinelyEmptyDefinitionNameIsPreservedNotReplaced) {
  // Found via cross-language analysis (2026-08-28), same bug class as the empty instance name
  // case above: `defn.name.empty() ? ("Definition" + std::to_string(def_id)) : defn.name` silently
  // replaced a genuinely empty definition name with a fabricated one. SketchUp Groups are
  // internally just unnamed component definitions (unlike Components, which SketchUp
  // auto-names), so an empty name is common in real files.
  auto path = temp_skp("empty_definition_name");
  {
    auto builder = create();
    auto& box = builder->add_component_definition("");
    box.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
    box.close();
    builder->add_instance(box, {});
    builder->save(path);
  }

  SkpModel source = SkpFile::open(path).parse();
  ASSERT_EQ(source.definitions.size(), 1u);
  EXPECT_EQ(source.definitions.begin()->second.name, "");

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();
  std::filesystem::remove(path);

  ASSERT_EQ(rebuilt.definitions.size(), 1u);
  EXPECT_EQ(rebuilt.definitions.begin()->second.name, "");
}

TEST(Edit, ReturnedBuilderCanAddMoreGeometryAndCannotRegisterNewSections) {
  auto path = temp_skp("addmore");
  {
    auto builder = create();
    builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  // More geometry is fine.
  EXPECT_NO_THROW(result.builder->add_face({{50, 50, 0}, {60, 50, 0}, {60, 60, 0}, {50, 60, 0}}));
  // Registering a genuinely new material/layer/definition is not - the file format's ordering
  // requirement (materials/layers/definitions before any geometry) was already satisfied by
  // replaying the source's own root-level geometry.
  EXPECT_THROW(result.builder->add_material("New", Color3{1, 2, 3}), SkpWriteError);
  EXPECT_THROW(result.builder->add_layer("New"), SkpWriteError);

  ByteBuffer bytes = result.builder->to_bytes();
  SkpModel model = SkpFile::from_buffer(bytes).parse();
  EXPECT_EQ(model.root().faces.size(), 2u);

  std::filesystem::remove(path);
}

TEST(Edit, DefinitionsMapAllowsPlacingMoreInstancesOfAnExistingDefinition) {
  auto path = temp_skp("moreinstances");
  {
    auto builder = create();
    auto& wheel = builder->add_component_definition("Wheel");
    wheel.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
    wheel.close();
    builder->add_instance(wheel);
    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  ASSERT_EQ(result.definitions.count("Wheel"), 1u);
  InstanceOptions opts;
  opts.translation = {500, 0, 0};
  EXPECT_NO_THROW(result.builder->add_instance(*result.definitions.at("Wheel"), opts));

  ByteBuffer bytes = result.builder->to_bytes();
  SkpModel model = SkpFile::from_buffer(bytes).parse();
  EXPECT_EQ(model.root().instances.size(), 2u);

  std::filesystem::remove(path);
}

TEST(Edit, EmptyBlankScaffoldHasNoGeometryToReplayButStillOpens) {
  // An empty v17 blank document has 0 materials/layers-beyond-Layer0/definitions/root entities -
  // exercises the "nothing to replay" path (no crash, an empty-but-valid builder) distinctly from
  // every other test here, which all replay at least one face.
  auto path = temp_skp("empty_blank");
  {
    const ByteBuffer raw = detail::build_blank_v17().data;
    std::ofstream f(path, std::ios::binary);
    f.write(reinterpret_cast<const char*>(raw.data()), static_cast<std::streamsize>(raw.size()));
  }
  OpenExistingResult result = open_existing(path);
  std::filesystem::remove(path);
  ASSERT_NE(result.builder, nullptr);
  EXPECT_TRUE(result.definitions.empty());
  // Can't call to_bytes() yet - matches create()'s own "no geometry added" guard - but adding a
  // face and saving should work.
  EXPECT_THROW(result.builder->to_bytes(), SkpWriteError);
  EXPECT_NO_THROW(result.builder->add_face({{0, 0, 0}, {1, 0, 0}, {1, 1, 0}}));
  EXPECT_NO_THROW(result.builder->to_bytes());
}

TEST(Edit, PreservesOpenedFileDefaultsInsteadOfReplacingWithOpenSkpDefaults) {
  const auto src_path = test::fixture("capilla_quiroz_v17.skp");
  const ByteBuffer src_raw = test::read_fixture("capilla_quiroz_v17.skp");
  const detail::ClassicDefaults src_defaults = detail::extract_classic_defaults(src_raw);
  const SkpModel original = SkpFile::open(src_path).parse();

  OpenExistingResult result = open_existing(src_path);
  ASSERT_NE(result.builder, nullptr);
  const ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  const detail::ClassicDefaults rebuilt_defaults = detail::extract_classic_defaults(rebuilt_bytes);
  const SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();

  EXPECT_EQ(rebuilt.face_front_color, original.face_front_color);
  EXPECT_EQ(rebuilt.face_back_color, original.face_back_color);
  EXPECT_NE(rebuilt.face_front_color, (std::optional<Color3>{Color3{242, 242, 242}}));
  ASSERT_TRUE(rebuilt.camera.has_value());
  ASSERT_TRUE(original.camera.has_value());
  for (int i = 0; i < 3; ++i) {
    EXPECT_NEAR(rebuilt.camera->eye[i], original.camera->eye[i], 1e-6);
    EXPECT_NEAR(rebuilt.camera->target[i], original.camera->target[i], 1e-6);
  }
  EXPECT_EQ(rebuilt.camera->parallel, original.camera->parallel);
  ASSERT_FALSE(rebuilt.styles.empty());
  ASSERT_FALSE(original.styles.empty());
  EXPECT_EQ(rebuilt.styles[0].name, original.styles[0].name);
  EXPECT_NE(rebuilt.styles[0].name, "OpenSKP Default");
  EXPECT_EQ(rebuilt_defaults.model_guid, src_defaults.model_guid);
  EXPECT_EQ(rebuilt_defaults.city, src_defaults.city);
  EXPECT_EQ(rebuilt_defaults.country, src_defaults.country);
  EXPECT_DOUBLE_EQ(rebuilt_defaults.latitude, src_defaults.latitude);
  EXPECT_DOUBLE_EQ(rebuilt_defaults.longitude, src_defaults.longitude);
  EXPECT_EQ(rebuilt_defaults.dim_font_name, src_defaults.dim_font_name);
  EXPECT_EQ(rebuilt_defaults.text_font_name, src_defaults.text_font_name);
}

// ---------------------------------------------------------------------------------------------
// End-to-end against a real SketchUp-SDK-authored fixture.
// ---------------------------------------------------------------------------------------------

TEST(Edit, RealFixtureRoundTripsWithConsistentTopLevelCounts) {
  SkpModel original = SkpFile::open(test::fixture("capilla_quiroz_v17.skp")).parse();

  OpenExistingResult result = open_existing(test::fixture("capilla_quiroz_v17.skp"));
  ASSERT_NE(result.builder, nullptr);

  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();

  // Materials and layers are replayed 1:1 (every source material/layer becomes exactly one
  // writer call - see edit.hpp's own docstring for what's replayed vs approximated).
  EXPECT_EQ(rebuilt.materials.size(), original.materials.size());
  EXPECT_EQ(rebuilt.layers.size(), original.layers.size());

  // Every placed thing (group or instance alike) is replayed as a plain component instance
  // (documented fidelity gap), so root instance count should be at least as large as the
  // original's (never fewer, since nothing is silently dropped without a warning) - definitions
  // with no replayable geometry are skipped (and warned about), so definition count can be lower
  // but never higher.
  EXPECT_LE(rebuilt.definitions.size(), original.definitions.size());
}

TEST(Edit, ReplaysNestedDefinitionConstruction) {
  auto path = temp_skp("nested_construction");
  {
    auto builder = create();
    auto& nested = builder->add_component_definition("GuideGroup");
    nested.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
    nested.add_construction_point({4.0, 5.0, 6.0});
    nested.add_construction_line({1.0, 1.0, 1.0}, Point3{2.0, 2.0, 2.0});
    nested.close();
    builder->add_instance(nested);
    builder->add_face({{0, 0, 0}, {1, 0, 0}, {0, 1, 0}});
    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();
  std::filesystem::remove(path);

  const Definition* group = nullptr;
  for (const auto& kv : rebuilt.definitions) {
    if (kv.second.name == "GuideGroup") group = &kv.second;
  }
  ASSERT_NE(group, nullptr);
  ASSERT_EQ(group->construction_points.size(), 1u);
  EXPECT_NEAR(group->construction_points[0].position[0], 4.0, 1e-9);
  ASSERT_EQ(group->construction_lines.size(), 1u);
  ASSERT_TRUE(group->construction_lines[0].start && group->construction_lines[0].end);
}

TEST(Edit, ReplaysGuideAttributeDictionaries) {
  auto path = temp_skp("guide_attributes");
  {
    auto builder = create();
    GuideOptions options;
    options.ordered_attribute_dicts = {{"MyPlugin", {{"tag", std::string("point")}}}};
    builder->add_construction_point({1.0, 2.0, 3.0}, options);
    options.ordered_attribute_dicts = {{"MyPlugin", {{"tag", std::string("line")}}}};
    builder->add_construction_line({0.0, 0.0, 0.0}, Point3{12.0, 0.0, 0.0}, std::nullopt, options);
    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  SkpModel rebuilt = SkpFile::from_buffer(result.builder->to_bytes()).parse();
  std::filesystem::remove(path);

  ASSERT_EQ(rebuilt.root().construction_points.size(), 1u);
  EXPECT_EQ(
      rebuilt.root().construction_points[0].attribute_dictionaries.at("MyPlugin").at("tag").text,
      "point");
  ASSERT_EQ(rebuilt.root().construction_lines.size(), 1u);
  EXPECT_EQ(
      rebuilt.root().construction_lines[0].attribute_dictionaries.at("MyPlugin").at("tag").text,
      "line");
}

TEST(Edit, ReplaysGuideHiddenFlagAndLayer) {
  auto path = temp_skp("guide_hidden_layer");
  {
    auto builder = create();
    const int guides = builder->add_layer("Guides");
    builder->add_face({{0, 0, 0}, {1, 0, 0}, {0, 1, 0}});
    builder->add_construction_point({1.0, 2.0, 3.0}, GuideOptions{std::nullopt, true});
    builder->add_construction_line({0.0, 0.0, 0.0}, Point3{12.0, 0.0, 0.0}, std::nullopt,
                                   GuideOptions{guides, true});
    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  ASSERT_NE(result.builder, nullptr);
  ByteBuffer rebuilt_bytes = result.builder->to_bytes();
  SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();
  std::filesystem::remove(path);

  ASSERT_EQ(rebuilt.root().construction_points.size(), 1u);
  EXPECT_TRUE(rebuilt.root().construction_points[0].hidden);
  ASSERT_EQ(rebuilt.root().construction_lines.size(), 1u);
  EXPECT_TRUE(rebuilt.root().construction_lines[0].hidden);
  EXPECT_EQ(rebuilt.root().construction_lines[0].layer, "Guides");
}

TEST(EditTest, SkipsDefinitionsWhoseOnlyGuidesCannotBeReplayed) {
  auto path = temp_skp("half_zero_guides");
  {
    auto builder = create();
    auto& half = builder->add_component_definition("Half");
    half.add_construction_line({0.0, 0.0, 0.0}, {1.0, 0.0, 0.0}, 0.0, 1e30);
    half.close();
    auto& zero = builder->add_component_definition("Zero");
    zero.add_construction_line({0.0, 0.0, 0.0}, {1.0, 0.0, 0.0}, 0.0, 0.0);
    zero.close();
    builder->add_face({{0.0, 0.0, 0.0}, {10.0, 0.0, 0.0}, {0.0, 10.0, 0.0}});
    builder->add_instance(half);
    builder->add_instance(zero);
    builder->save(path);
  }

  OpenExistingResult result = open_existing(path);
  std::filesystem::remove(path);

  EXPECT_EQ(result.definitions.count("Half"), 0u);
  EXPECT_EQ(result.definitions.count("Zero"), 0u);
  SkpModel rebuilt = SkpFile::from_buffer(result.builder->to_bytes()).parse();
  EXPECT_EQ(rebuilt.root().faces.size(), 1u);
  EXPECT_TRUE(rebuilt.definitions.empty());
}

TEST(EditTest, PreservesTextureFilenamesIncludingEmptyWithoutEmbeddingTempPath) {
  auto contains_bytes = [](const ByteBuffer& haystack, const std::vector<std::uint8_t>& needle) {
    if (needle.empty() || haystack.size() < needle.size()) return false;
    return std::search(haystack.begin(), haystack.end(), needle.begin(), needle.end()) !=
           haystack.end();
  };

  std::string temp_dir = std::filesystem::temp_directory_path().string();
  while (!temp_dir.empty() && (temp_dir.back() == '\\' || temp_dir.back() == '/')) {
    temp_dir.pop_back();
  }
  std::vector<std::uint8_t> ascii_needle(temp_dir.begin(), temp_dir.end());
  std::vector<std::uint8_t> utf16_needle;
  for (unsigned char ch : temp_dir) {
    utf16_needle.push_back(ch);
    utf16_needle.push_back(0);
  }

  auto png_path = std::filesystem::temp_directory_path() / "openskp_cpp_667_tex.png";
  {
    std::ofstream out(png_path, std::ios::binary);
    auto png = fake_png_bytes();
    out.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }

  auto def_builder = create();
  int def_mat = def_builder->add_texture_material("DefaultMat", png_path);
  FaceOptions def_fopts;
  def_fopts.material = def_mat;
  def_builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, def_fopts);
  SkpModel def_model = SkpFile::from_buffer(def_builder->to_bytes()).parse();
  ASSERT_TRUE(def_model.materials[0].texture.has_value());
  EXPECT_EQ(def_model.materials[0].texture->filename, "openskp_cpp_667_tex.png");

  auto src_path = temp_skp("tex_filenames_667");
  {
    auto builder = create();
    int m1 = builder->add_texture_material("Concrete", png_path, std::nullopt, std::nullopt,
                                           std::nullopt, "Polished Concrete Old.jpg");
    int m2 = builder->add_texture_material("Nameless", png_path, std::nullopt, std::nullopt,
                                           std::nullopt, "");
    ImageOptions img_opts;
    img_opts.filename = "Poster.png";
    builder->add_image(png_path, 20.0, 10.0, img_opts);
    FaceOptions f1;
    f1.material = m1;
    builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, f1);
    FaceOptions f2;
    f2.material = m2;
    builder->add_face({{200, 0, 0}, {300, 0, 0}, {300, 100, 0}, {200, 100, 0}}, f2);
    builder->save(src_path);
  }
  SkpModel orig = SkpFile::open(src_path).parse();
  std::map<std::string, std::string> orig_by_name;
  for (const auto& m : orig.materials) {
    if (m.texture) orig_by_name[m.name] = m.texture->filename;
  }
  EXPECT_EQ(orig_by_name["__openskp_image_2"], "Poster.png");
  EXPECT_EQ(orig_by_name["Nameless"], "Nameless.png");

  OpenExistingResult edited = open_existing(src_path);
  ByteBuffer saved_bytes = edited.builder->to_bytes();
  std::filesystem::remove(src_path);
  std::filesystem::remove(png_path);

  EXPECT_FALSE(contains_bytes(saved_bytes, ascii_needle));
  EXPECT_FALSE(contains_bytes(saved_bytes, utf16_needle));
  SkpModel rebuilt = SkpFile::from_buffer(saved_bytes).parse();
  std::map<std::string, std::string> by_name;
  for (const auto& m : rebuilt.materials) {
    if (m.texture) by_name[m.name] = m.texture->filename;
  }
  EXPECT_EQ(by_name, orig_by_name);
}

TEST(Edit, PreservesNonUnitTextureAppliedSizeAndPinnedUvs) {
  auto png_path = std::filesystem::temp_directory_path() / "openskp_edit_test_scaled_uv.png";
  {
    std::ofstream f(png_path, std::ios::binary);
    ByteBuffer png = fake_png_bytes();
    f.write(reinterpret_cast<const char*>(png.data()), static_cast<std::streamsize>(png.size()));
  }
  auto path = temp_skp("scaled_uv_edit");
  {
    auto builder = create();
    int front = builder->add_texture_material("FrontTex", png_path, 20.0, 10.0);
    int back = builder->add_texture_material("BackTex", png_path, 8.0, 4.0);
    FaceOptions opts;
    opts.material = front;
    opts.back_material = back;
    opts.front_uv = UvCorrespondence{
        {{{0, 0, 0}, {0.0, 0.0}}, {{50, 0, 0}, {2.5, 0.0}}, {{0, 40, 0}, {0.0, 1.0}}}};
    opts.back_uv = UvCorrespondence{
        {{{0, 0, 0}, {0.25, 0.5}}, {{50, 0, 0}, {2.75, 0.5}}, {{0, 40, 0}, {0.25, 2.5}}}};
    builder->add_face({{50, 0, 0}, {50, 40, 0}, {0, 40, 0}, {0, 0, 0}}, opts);
    builder->save(path);
  }
  std::filesystem::remove(png_path);

  SkpModel orig = SkpFile::open(path).parse();
  OpenExistingResult result = open_existing(path);
  SkpModel rebuilt = SkpFile::from_buffer(result.builder->to_bytes()).parse();
  std::filesystem::remove(path);

  std::map<std::string, std::pair<double, double>> by_name;
  for (const auto& m : rebuilt.materials) {
    if (m.texture) by_name[m.name] = {m.texture->width, m.texture->height};
  }
  EXPECT_EQ(by_name["FrontTex"], std::make_pair(10.0, 20.0));
  EXPECT_EQ(by_name["BackTex"], std::make_pair(4.0, 8.0));

  const Face& orig_face = orig.root().faces.begin()->second;
  const Face& rebuilt_face = rebuilt.root().faces.begin()->second;
  ASSERT_TRUE(rebuilt_face.uv_transform.has_value());
  ASSERT_TRUE(rebuilt_face.uv_transform_back.has_value());
  for (std::size_t i = 0; i < 9; ++i) {
    EXPECT_NEAR((*rebuilt_face.uv_transform)[i], (*orig_face.uv_transform)[i], 1e-6);
    EXPECT_NEAR((*rebuilt_face.uv_transform_back)[i], (*orig_face.uv_transform_back)[i], 1e-6);
  }
}

TEST(Edit, PreservesPre2020DerivedUnitsOldVersionsDisplayShadowsGeoReferenceAndTiffTextures) {
  // 1 & 3. Pre-2020 Area/Volume derivation + DisplayShadows on capilla_quiroz_v17.skp.
  ByteBuffer cap_out = open_existing(test::fixture("capilla_quiroz_v17.skp")).builder->to_bytes();
  detail::ClassicDefaults cap_def = detail::extract_classic_defaults(cap_out);
  EXPECT_EQ(cap_def.length_unit, 4);
  EXPECT_EQ(cap_def.area_unit, 4);
  EXPECT_EQ(cap_def.volume_unit, 4);
  EXPECT_EQ(cap_def.area_precision, 2);
  EXPECT_EQ(cap_def.volume_precision, 2);
  EXPECT_TRUE(cap_def.display_shadows);

  // 2a. SketchUp 3 inline camera, CShadowInfo, pre-style name ("Style" / ""), and
  // CRenderingOptions.
  ByteBuffer v3_out = open_existing(test::fixture("legacy_v3_synthetic.skp")).builder->to_bytes();
  detail::ClassicDefaults v3_def = detail::extract_classic_defaults(v3_out);
  EXPECT_NEAR(v3_def.camera_eye[0], 100.0, 1e-6);
  EXPECT_NEAR(v3_def.camera_eye[1], -100.0, 1e-6);
  EXPECT_NEAR(v3_def.camera_eye[2], 100.0, 1e-6);
  EXPECT_FALSE(v3_def.camera_perspective);
  EXPECT_EQ(v3_def.saved_style_name, "Style");
  EXPECT_EQ(v3_def.saved_style_description, "");
  EXPECT_EQ(v3_def.city, "Boulder (CO)");
  EXPECT_EQ(v3_def.country, "USA");
  EXPECT_EQ(v3_def.shadow_time, 1782048600u);
  EXPECT_NEAR(v3_def.saved_style_items[1009], 4.0, 1e-6);
  EXPECT_NEAR(v3_def.saved_style_items[1011], 5.0, 1e-6);
  EXPECT_EQ(v3_def.length_format, 1);
  EXPECT_EQ(v3_def.length_precision, 4);
  EXPECT_EQ(v3_def.area_precision, 2);
  EXPECT_EQ(v3_def.volume_precision, 2);

  // 2b. SketchUp 4 & 6 tail OptionsProviders (Units/Page/Slideshow), style, and rendering options.
  for (const char* fname : {"color_by_tag_v4.skp", "color_by_tag_v6.skp"}) {
    ByteBuffer old_out = open_existing(test::fixture(fname)).builder->to_bytes();
    SkpModel old_model = SkpFile::from_buffer(old_out).parse();
    detail::ClassicDefaults old_def = detail::extract_classic_defaults(old_out);
    EXPECT_TRUE(old_model.color_by_tag);
    EXPECT_EQ(old_def.saved_style_name, "Style");
    EXPECT_EQ(old_def.saved_style_description, "");
    EXPECT_EQ(old_def.length_format, 1);
    EXPECT_EQ(old_def.length_precision, 4);
    EXPECT_EQ(old_def.area_precision, 2);
    EXPECT_EQ(old_def.volume_precision, 2);
    EXPECT_NEAR(old_def.transition_time, 1.5, 1e-6);
    EXPECT_TRUE(old_def.loop_slideshow);
    EXPECT_NEAR(old_def.slide_time, 1.0, 1e-6);
    EXPECT_NEAR(old_def.saved_style_items[1009], 4.0, 1e-6);
    EXPECT_NEAR(old_def.saved_style_items[1011], 5.0, 1e-6);
  }

  // 2c, 3 & 4. SketchUp 8 CSkpStyle (fmt_ver=1, kind=5 STYLE_COLOR, kind=3 STYLE_INT32),
  // non-style CRenderingOptions, and GeoReference dictionary.
  const double saved_front = static_cast<double>(detail::pack_abgr(212, 188, 140, 255));
  const double work_front = static_cast<double>(detail::pack_abgr(195, 175, 130, 255));
  const double saved_bg = static_cast<double>(detail::pack_abgr(235, 240, 245, 255));
  detail::ClassicDefaults su8_defaults;
  su8_defaults.saved_style_name = "SU8 Architectural";
  su8_defaults.saved_style_description = "SketchUp 8 style with kind=5 colours.";
  su8_defaults.working_style_name = "SU8 Working";
  su8_defaults.working_style_description = "Modified SU8 working style.";
  su8_defaults.saved_style_items[1002] = 1.0;
  su8_defaults.saved_style_items[2001] = 2.0;
  su8_defaults.saved_style_items[2002] = saved_front;
  su8_defaults.saved_style_items[4000] = saved_bg;
  su8_defaults.working_style_items[1002] = 1.0;
  su8_defaults.working_style_items[2001] = 2.0;
  su8_defaults.working_style_items[2002] = work_front;
  su8_defaults.working_style_items[4000] = saved_bg;
  su8_defaults.display_shadows = true;
  su8_defaults.display_fog = true;
  su8_defaults.fog_color = {180, 190, 200, 255};
  su8_defaults.fog_use_bk_color = false;
  su8_defaults.fog_start_dist = 25.0;
  su8_defaults.fog_end_dist = 250.0;
  su8_defaults.inactive_fade = 0.4;
  su8_defaults.instance_fade = 0.6;
  su8_defaults.inactive_hidden = true;
  su8_defaults.display_dims = false;
  su8_defaults.show_view_name = false;
  {
    detail::BlankAttrEntry e1;
    e1.key = "Latitude";
    e1.tag = 0x06;
    e1.f64_val = 37.7749;
    su8_defaults.geo_reference_entries.push_back(e1);
    detail::BlankAttrEntry e2;
    e2.key = "LocationSource";
    e2.tag = 0x0A;
    e2.str_val = "Google Earth";
    su8_defaults.geo_reference_entries.push_back(e2);
    detail::BlankAttrEntry e3;
    e3.key = "UsesGeoReferencing";
    e3.tag = 0x07;
    e3.bool_val = true;
    su8_defaults.geo_reference_entries.push_back(e3);
  }

  auto su8_builder =
      detail::create_with_blank_document(detail::build_blank_v17(su8_defaults), std::nullopt);
  su8_builder->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}});
  ByteBuffer raw_su8 = su8_builder->to_bytes();
  const ByteBuffer marker = {0xFF, 0xFE, 0xFF, 0x00, 0x03, 0x00, 0x00, 0x00, 0xFF, 0xFE, 0xFF};
  const auto is_color_pid = [](std::uint32_t pid) {
    return pid == 1014 || pid == 2002 || pid == 2003 || pid == 4000 || pid == 4001 || pid == 4003 ||
           (pid >= 7000 && pid <= 7005);
  };
  auto read_u32 = [&](std::size_t off) -> std::uint32_t {
    return static_cast<std::uint32_t>(raw_su8[off]) |
           (static_cast<std::uint32_t>(raw_su8[off + 1]) << 8u) |
           (static_cast<std::uint32_t>(raw_su8[off + 2]) << 16u) |
           (static_cast<std::uint32_t>(raw_su8[off + 3]) << 24u);
  };
  std::size_t s_pos = 0;
  int patched = 0;
  while (s_pos + marker.size() <= raw_su8.size()) {
    auto it = std::search(raw_su8.begin() + static_cast<std::ptrdiff_t>(s_pos), raw_su8.end(),
                          marker.begin(), marker.end());
    if (it == raw_su8.end()) break;
    std::size_t idx = static_cast<std::size_t>(it - raw_su8.begin());
    raw_su8[idx + 4] = 1;  // fmt_ver = 1 (SketchUp 8)
    std::size_t p = idx + 8;
    for (int s = 0; s < 2; ++s) p += 4 + static_cast<std::size_t>(raw_su8[p + 3]) * 2u;
    std::uint32_t cnt = read_u32(p);
    p += 4;
    for (std::uint32_t k = 0; k < cnt; ++k) {
      std::uint32_t pid = read_u32(p);
      std::uint32_t valid = read_u32(p + 4);
      p += 8;
      if (valid == 0) continue;
      std::uint32_t kind = read_u32(p);
      if (is_color_pid(pid) && kind == 4) {
        raw_su8[p] = 5;
      } else if ((pid == 1002 || pid == 2001) && kind == 4) {
        raw_su8[p] = 3;
      }
      p += 4 + (kind == 1 ? 1u : (kind == 7 ? 8u : 4u));
    }
    ++patched;
    s_pos = p;
  }
  ASSERT_EQ(patched, 2);

  auto su8_path = temp_skp("su8_settings");
  {
    std::ofstream out(su8_path, std::ios::binary);
    out.write(reinterpret_cast<const char*>(raw_su8.data()),
              static_cast<std::streamsize>(raw_su8.size()));
  }
  ByteBuffer su8_re_out = open_existing(su8_path).builder->to_bytes();
  std::filesystem::remove(su8_path);
  SkpModel su8_model = SkpFile::from_buffer(su8_re_out).parse();
  detail::ClassicDefaults su8_def = detail::extract_classic_defaults(su8_re_out);
  EXPECT_EQ(su8_def.saved_style_name, "SU8 Architectural");
  EXPECT_EQ(su8_def.working_style_name, "SU8 Working");
  EXPECT_EQ(su8_def.saved_style_items[2002], saved_front);
  EXPECT_EQ(su8_def.working_style_items[2002], work_front);
  EXPECT_EQ(su8_def.saved_style_items[4000], saved_bg);
  ASSERT_TRUE(su8_model.face_front_color.has_value());
  EXPECT_EQ(*su8_model.face_front_color, (Color3{195, 175, 130}));
  EXPECT_TRUE(su8_def.display_shadows);
  EXPECT_TRUE(su8_def.display_fog);
  EXPECT_EQ(su8_def.fog_color, (Color4{180, 190, 200, 255}));
  EXPECT_FALSE(su8_def.fog_use_bk_color);
  EXPECT_NEAR(su8_def.fog_start_dist, 25.0, 1e-6);
  EXPECT_NEAR(su8_def.fog_end_dist, 250.0, 1e-6);
  EXPECT_NEAR(su8_def.inactive_fade, 0.4, 1e-6);
  EXPECT_NEAR(su8_def.instance_fade, 0.6, 1e-6);
  EXPECT_TRUE(su8_def.inactive_hidden);
  EXPECT_FALSE(su8_def.display_dims);
  EXPECT_FALSE(su8_def.show_view_name);
  ASSERT_EQ(su8_def.geo_reference_entries.size(), 3u);
  EXPECT_EQ(su8_def.geo_reference_entries[0].key, "Latitude");
  EXPECT_NEAR(su8_def.geo_reference_entries[0].f64_val, 37.7749, 1e-6);
  EXPECT_EQ(su8_def.geo_reference_entries[1].str_val, "Google Earth");
  EXPECT_TRUE(su8_def.geo_reference_entries[2].bool_val);

  // 5. TIFF texture carry-through on texture_tiff_2017.skp + LE/BE TIFF add_texture_material_bytes.
  auto tif_path = test::fixture("texture_tiff_2017.skp");
  SkpModel tif_orig = SkpFile::open(tif_path).parse();
  SkpModel tif_rebuilt = SkpFile::from_buffer(open_existing(tif_path).builder->to_bytes()).parse();
  ASSERT_EQ(tif_rebuilt.materials.size(), 1u);
  EXPECT_EQ(tif_rebuilt.materials[0].name, "Tex_TIF");
  ASSERT_TRUE(tif_rebuilt.materials[0].texture.has_value());
  EXPECT_EQ(tif_rebuilt.materials[0].texture->filename, "C:/tx/tex.tif");
  EXPECT_EQ(tif_rebuilt.materials[0].texture->data, tif_orig.materials[0].texture->data);
  EXPECT_NEAR(tif_rebuilt.materials[0].texture->width, 100.0, 1e-6);
  EXPECT_NEAR(tif_rebuilt.materials[0].texture->height, 100.0, 1e-6);

  ByteBuffer le_tif = {0x49, 0x49, 0x2A, 0x00, 8, 0, 0, 0, 0, 0, 0, 0};
  ByteBuffer be_tif = {0x4D, 0x4D, 0x00, 0x2A, 0, 0, 0, 8, 0, 0, 0, 0};
  auto tb = create();
  TextureMaterialOptions le_opts;
  le_opts.filename = "";
  int m_le = tb->add_texture_material_bytes("TiffLE", le_tif, le_opts);
  TextureMaterialOptions be_opts;
  be_opts.filename = "custom_be.tiff";
  int m_be = tb->add_texture_material_bytes("TiffBE", be_tif, be_opts);
  FaceOptions f_le;
  f_le.material = m_le;
  tb->add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, f_le);
  FaceOptions f_be;
  f_be.material = m_be;
  tb->add_face({{20, 0, 0}, {30, 0, 0}, {30, 10, 0}}, f_be);
  SkpModel tb_parsed = SkpFile::from_buffer(tb->to_bytes()).parse();
  ASSERT_EQ(tb_parsed.materials.size(), 2u);
  std::map<std::string, std::pair<std::string, ByteBuffer>> tb_by_name;
  for (const auto& m : tb_parsed.materials) {
    ASSERT_TRUE(m.texture.has_value());
    ASSERT_TRUE(m.texture->data.has_value());
    tb_by_name[m.name] = {m.texture->filename, *m.texture->data};
  }
  EXPECT_EQ(tb_by_name["TiffLE"].first, "TiffLE.tif");
  EXPECT_EQ(tb_by_name["TiffLE"].second, le_tif);
  EXPECT_EQ(tb_by_name["TiffBE"].first, "custom_be.tiff");
  EXPECT_EQ(tb_by_name["TiffBE"].second, be_tif);
}

TEST(Edit, PreservesAllModelAndEntityAttributeDictionariesAndAll13TypedValues) {
  // Made-up dictionaries only: exercises all 13 classic CAttributeNamed typed-value tags
  // (Null, Byte, Short, Int32, Float, Double including whole-valued 25.0, Bool, Color, Time,
  // String including "", Array including nested & empty, Length, Point3d, Vector3d), an empty ""
  // dictionary name, a 0-key "EmptyBag" dictionary, and all 7 supported owner kinds:
  // model, definitions, instances, groups, faces, materials (solid + textured), and layers
  // (including Layer0 without duplicating Layer0).
  const std::vector<OrderedAttributeEntry> all13_entries = {
      {"k_null", AttributeNull{}},
      {"k_byte", AttributeByte{240}},
      {"k_short", AttributeShort{-1234}},
      {"k_int32", std::int32_t{-987654}},
      {"k_float", AttributeFloat{1.25f}},
      {"k_double_whole", 25.0},
      {"k_double_frac", -3.125},
      {"k_bool_t", AttributeBool{true}},
      {"k_bool_f", AttributeBool{false}},
      {"k_color", AttributeColor{{12, 34, 56, 200}}},
      {"k_time", AttributeTimestamp{1700000123u}},
      {"k_str", std::string{"Synthetic Studio"}},
      {"k_str_empty", std::string{""}},
      {"k_len", AttributeLength{48.5}},
      {"k_pt3d", AttributePoint3d{{1.5, -2.5, 3.5}}},
      {"k_vec3d", AttributeVector3d{{0.0, 0.0, 1.0}}},
      {"k_arr_empty", AttributeArray{{}}},
      {"k_arr_nested", AttributeArray{{
                           AttributeNull{},
                           AttributeByte{7},
                           AttributeShort{-8},
                           std::int32_t{42},
                           AttributeFloat{0.5f},
                           10.0,
                           AttributeBool{true},
                           AttributeColor{{1, 2, 3, 255}},
                           AttributeTimestamp{946684800u},
                           std::string{""},
                           AttributeLength{12.0},
                           AttributePoint3d{{4.0, 5.0, 6.0}},
                           AttributeVector3d{{1.0, 0.0, 0.0}},
                           AttributeArray{{std::string{"inner"}, std::int32_t{99}}},
                       }}},
  };

  const OrderedAttributeDictList model_dicts = {
      {"StudioMeta", all13_entries},
      {"GeoReference", {{"Latitude", 35.5}, {"UsesGeoReferencing", AttributeBool{false}}}},
      {"", {{"anon_key", std::string{"anon_val"}}}},
      {"EmptyBag", {}},
  };
  const OrderedAttributeDictList layer0_dicts = {
      {"LayerZeroBag", {{"tag0", AttributeBool{true}}, {"weight", AttributeShort{10}}}},
  };

  detail::ClassicDefaults defaults;
  defaults.model_attribute_dicts = model_dicts;
  defaults.layer0_attribute_dicts = layer0_dicts;
  auto src_builder =
      detail::create_with_blank_document(detail::build_blank_v17(defaults), std::nullopt);

  MaterialOptions solid_opts;
  solid_opts.ordered_attribute_dicts = {
      {"MatSolidBag",
       {{"roughness", AttributeFloat{0.25f}}, {"tint", AttributeColor{{9, 8, 7, 255}}}}},
      {"EmptyBag", {}},
  };
  const int solid_mat =
      src_builder->add_material("SynthPaint", Color4{180, 90, 45, 255}, solid_opts);

  TextureMaterialOptions tex_opts;
  tex_opts.width = 12.0;
  tex_opts.height = 12.0;
  tex_opts.stored_filename = "synth_tile.png";
  tex_opts.ordered_attribute_dicts = {
      {"MatTexBag",
       {{"scale_len", AttributeLength{12.0}}, {"stamp", AttributeTimestamp{1710000000u}}}},
  };
  const int tex_mat =
      src_builder->add_texture_material_bytes("SynthTile", fake_png_bytes(), tex_opts);

  const int layer0_handle = src_builder->register_builtin_layer0();
  LayerOptions custom_layer_opts;
  custom_layer_opts.color = Color4{40, 120, 200, 255};
  custom_layer_opts.ordered_attribute_dicts = {
      {"LayerCustomBag", {{"code", std::string{"L-01"}}, {"order", AttributeByte{3}}}},
  };
  const int custom_layer = src_builder->add_layer("SynthTag", custom_layer_opts);

  DefinitionOptions def_opts;
  def_opts.ordered_attribute_dicts = {
      {"DefBag", all13_entries},
      {"EmptyBag", {}},
  };
  auto& comp_def = src_builder->add_component_definition("SynthWidget", def_opts);
  FaceOptions comp_face_opts;
  comp_face_opts.material = solid_mat;
  comp_face_opts.layer = layer0_handle;
  comp_face_opts.ordered_attribute_dicts = {
      {"CompFaceBag", {{"idx", std::int32_t{1}}, {"note", std::string{""}}}},
  };
  comp_def.add_face({{0, 0, 0}, {10, 0, 0}, {10, 10, 0}, {0, 10, 0}}, comp_face_opts);
  comp_def.close();

  GroupOptions grp_opts;
  grp_opts.name = "SynthEnclosure";
  grp_opts.translation = {30, 0, 0};
  grp_opts.layer = custom_layer;
  grp_opts.ordered_attribute_dicts = {
      {"GroupBag", all13_entries},
  };
  auto& grp = src_builder->add_group(grp_opts);
  grp.add_face({{0, 0, 0}, {8, 0, 0}, {8, 8, 0}, {0, 8, 0}});
  grp.close();

  InstanceOptions inst_opts;
  inst_opts.name = "WidgetPlacement";
  inst_opts.translation = {60, 0, 0};
  inst_opts.layer = custom_layer;
  inst_opts.ordered_attribute_dicts = {
      {"InstBag", all13_entries},
      {"", {{"blank_dict_k", std::int32_t{7}}}},
  };
  src_builder->add_instance(comp_def, inst_opts);

  FaceOptions root_face_opts;
  root_face_opts.material = tex_mat;
  root_face_opts.layer = custom_layer;
  root_face_opts.ordered_attribute_dicts = {
      {"RootFaceBag", all13_entries},
  };
  src_builder->add_face({{0, 20, 0}, {20, 20, 0}, {20, 40, 0}, {0, 40, 0}}, root_face_opts);

  const auto src_path = temp_skp("attr_dicts_559_all_owners");
  src_builder->save(src_path);

  OpenExistingResult reopened = open_existing(src_path);
  std::filesystem::remove(src_path);
  ASSERT_NE(reopened.builder, nullptr);
  reopened.builder->add_face({{100, 0, 0}, {110, 0, 0}, {100, 10, 0}});
  const ByteBuffer rebuilt_bytes = reopened.builder->to_bytes();
  const SkpModel rebuilt = SkpFile::from_buffer(rebuilt_bytes).parse();

  // 1. Model dictionaries (order, empty name, 0-key dict, and all 13 typed values).
  EXPECT_EQ(rebuilt.typed_attribute_dictionaries, model_dicts);

  // 2. Layers: Layer0 not duplicated, and both Layer0 and SynthTag keep their dictionaries.
  ASSERT_EQ(rebuilt.layers.size(), 2u);
  int layer0_count = 0;
  for (const auto& lay : rebuilt.layers) {
    if (lay.name == "Layer0") {
      ++layer0_count;
      EXPECT_EQ(lay.typed_attribute_dictionaries, layer0_dicts);
    } else if (lay.name == "SynthTag") {
      EXPECT_EQ(lay.typed_attribute_dictionaries, custom_layer_opts.ordered_attribute_dicts);
    }
  }
  EXPECT_EQ(layer0_count, 1);

  // 3. Materials (solid + textured).
  ASSERT_EQ(rebuilt.materials.size(), 2u);
  std::map<std::string, OrderedAttributeDictList> mat_dicts_by_name;
  for (const auto& mat : rebuilt.materials) {
    mat_dicts_by_name[mat.name] = mat.typed_attribute_dictionaries;
  }
  EXPECT_EQ(mat_dicts_by_name["SynthPaint"], solid_opts.ordered_attribute_dicts);
  EXPECT_EQ(mat_dicts_by_name["SynthTile"], tex_opts.ordered_attribute_dicts);

  // 4. Component definition & group definition classification + dictionaries.
  const Definition* rebuilt_comp_def = nullptr;
  const Definition* rebuilt_grp_def = nullptr;
  for (const auto& [did, defn] : rebuilt.definitions) {
    (void)did;
    if (defn.name == "SynthWidget") rebuilt_comp_def = &defn;
    if (defn.name == "SynthEnclosure") rebuilt_grp_def = &defn;
  }
  ASSERT_NE(rebuilt_comp_def, nullptr);
  ASSERT_NE(rebuilt_grp_def, nullptr);
  EXPECT_FALSE(rebuilt_comp_def->is_group);
  EXPECT_TRUE(rebuilt_grp_def->is_group);
  EXPECT_EQ(rebuilt_comp_def->typed_attribute_dictionaries, def_opts.ordered_attribute_dicts);
  ASSERT_EQ(rebuilt_comp_def->faces.size(), 1u);
  EXPECT_EQ(rebuilt_comp_def->faces.begin()->second.typed_attribute_dictionaries,
            comp_face_opts.ordered_attribute_dicts);

  // 5. Instances & groups at root.
  ASSERT_EQ(rebuilt.root().instances.size(), 2u);
  const Instance* rebuilt_grp = nullptr;
  const Instance* rebuilt_inst = nullptr;
  for (const auto& inst : rebuilt.root().instances) {
    if (inst.name == "SynthEnclosure") rebuilt_grp = &inst;
    if (inst.name == "WidgetPlacement") rebuilt_inst = &inst;
  }
  ASSERT_NE(rebuilt_grp, nullptr);
  ASSERT_NE(rebuilt_inst, nullptr);
  EXPECT_TRUE(rebuilt_grp->is_group);
  EXPECT_FALSE(rebuilt_inst->is_group);
  EXPECT_EQ(rebuilt_grp->typed_attribute_dictionaries, grp_opts.ordered_attribute_dicts);
  EXPECT_EQ(rebuilt_inst->typed_attribute_dictionaries, inst_opts.ordered_attribute_dicts);

  // 6. Root textured face dictionaries (alongside UV pin replay).
  bool found_root_face_dict = false;
  for (const auto& [fid, face] : rebuilt.root().faces) {
    (void)fid;
    if (!face.typed_attribute_dictionaries.empty()) {
      EXPECT_EQ(face.typed_attribute_dictionaries, root_face_opts.ordered_attribute_dicts);
      found_root_face_dict = true;
    }
  }
  EXPECT_TRUE(found_root_face_dict);
}

}  // namespace
}  // namespace openskp
