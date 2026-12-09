#include <filesystem>
#include <gtest/gtest.h>
#include <string>
#include <vector>

#include <openskp/openskp.hpp>

namespace openskp {
namespace {

std::filesystem::path python_fixture(const char* name) {
  return std::filesystem::path(OPENSKP_FIXTURES) / "../../../python/tests/fixtures" / name;
}

const Definition* find_definition(const SkpModel& model, const std::string& name) {
  const Definition* match = nullptr;
  for (const auto& [id, def] : model.definitions) {
    (void)id;
    if (def.name == name) {
      EXPECT_EQ(match, nullptr);
      match = &def;
    }
  }
  return match;
}

TEST(FaceAttributeDictionaries, Vff2025FaceAttributeDictionaries) {
  const auto model = SkpFile::open(python_fixture("attribute_bool_time_2025.skp")).parse();

  ASSERT_EQ(model.root().faces.size(), 1u);
  const auto& face = model.root().faces.begin()->second;
  ASSERT_EQ(face.attribute_dictionaries.size(), 2u);
  ASSERT_TRUE(face.attribute_dictionaries.count("stage3") == 1u);
  ASSERT_TRUE(face.attribute_dictionaries.count("stage3_other") == 1u);

  const auto& stage3 = face.attribute_dictionaries.at("stage3");
  EXPECT_EQ(stage3.at("string"), ParsedAttribute::from_string("hello"));
  EXPECT_EQ(stage3.at("int"), ParsedAttribute::from_integer(42));
  EXPECT_EQ(stage3.at("float"), ParsedAttribute::from_float(1.5));
  EXPECT_EQ(stage3.at("bool_true"), ParsedAttribute::from_boolean(true));
  EXPECT_EQ(stage3.at("bool_false"), ParsedAttribute::from_boolean(false));
  EXPECT_EQ(stage3.at("nothing"), ParsedAttribute::null());
  EXPECT_EQ(stage3.at("length"), ParsedAttribute::from_length(60.0));
  EXPECT_EQ(stage3.at("point"), ParsedAttribute::from_vec({1.0, 2.0, 3.0}));
  EXPECT_EQ(stage3.at("vector"), ParsedAttribute::from_vec({4.0, 5.0, 6.0}));
  EXPECT_EQ(stage3.at("timestamp"), ParsedAttribute::from_integer(1700000000));
  EXPECT_EQ(stage3.at("array"), ParsedAttribute::from_array({
                                    ParsedAttribute::from_integer(1),
                                    ParsedAttribute::from_string("two"),
                                    ParsedAttribute::from_float(3.5),
                                    ParsedAttribute::from_boolean(true),
                                }));
  EXPECT_EQ(stage3.at("nested"), ParsedAttribute::from_array({
                                     ParsedAttribute::from_integer(1),
                                     ParsedAttribute::from_array({
                                         ParsedAttribute::from_integer(2),
                                         ParsedAttribute::from_array({
                                             ParsedAttribute::from_integer(3),
                                             ParsedAttribute::from_integer(4),
                                         }),
                                     }),
                                 }));
  EXPECT_EQ(face.attribute_dictionaries.at("stage3_other").at("key"),
            ParsedAttribute::from_string("value"));

  for (const auto& [did, defn] : model.definitions) {
    (void)did;
    EXPECT_FALSE(defn.faces.empty());
    for (const auto& [fid, def_face] : defn.faces) {
      (void)fid;
      EXPECT_TRUE(def_face.attribute_dictionaries.empty());
    }
  }
}

TEST(FaceAttributeDictionaries, VffFaceUvMultipleDictsEmptyDictAndComponentFace) {
  const auto model = SkpFile::open(python_fixture("face_attribute_dictionaries_vff.skp")).parse();

  ASSERT_EQ(model.root().faces.size(), 2u);
  std::vector<const Face*> attributed;
  std::vector<const Face*> plain;
  for (const auto& [fid, f] : model.root().faces) {
    (void)fid;
    if (!f.attribute_dictionaries.empty()) {
      attributed.push_back(&f);
    } else {
      plain.push_back(&f);
    }
  }
  ASSERT_EQ(attributed.size(), 1u);
  ASSERT_EQ(plain.size(), 1u);

  const Face& uv_face = *attributed[0];
  EXPECT_TRUE(uv_face.uv_transform.has_value());
  ASSERT_EQ(uv_face.attribute_dictionaries.size(), 3u);
  ASSERT_TRUE(uv_face.attribute_dictionaries.count("panel_info") == 1u);
  ASSERT_TRUE(uv_face.attribute_dictionaries.count("qa_notes") == 1u);
  ASSERT_TRUE(uv_face.attribute_dictionaries.count("empty_bag") == 1u);

  const auto& panel_info = uv_face.attribute_dictionaries.at("panel_info");
  EXPECT_EQ(panel_info.at("code"), ParsedAttribute::from_string("P-101"));
  EXPECT_EQ(panel_info.at("count"), ParsedAttribute::from_integer(7));
  EXPECT_EQ(panel_info.at("ratio"), ParsedAttribute::from_float(0.75));
  EXPECT_EQ(panel_info.at("flag"), ParsedAttribute::from_boolean(true));
  EXPECT_EQ(panel_info.at("span"), ParsedAttribute::from_length(12.5));
  EXPECT_EQ(panel_info.at("origin"), ParsedAttribute::from_vec({1.0, 2.0, 3.0}));
  EXPECT_EQ(panel_info.at("axis"), ParsedAttribute::from_vec({0.0, 0.0, 1.0}));
  EXPECT_EQ(panel_info.at("stamp"), ParsedAttribute::from_integer(1700000100));
  EXPECT_EQ(panel_info.at("tags"), ParsedAttribute::from_array({
                                       ParsedAttribute::from_string("a"),
                                       ParsedAttribute::from_integer(2),
                                       ParsedAttribute::from_boolean(false),
                                   }));
  EXPECT_EQ(panel_info.at("empty_val"), ParsedAttribute::null());
  EXPECT_EQ(uv_face.attribute_dictionaries.at("qa_notes").at("grade"),
            ParsedAttribute::from_string("A"));
  EXPECT_TRUE(uv_face.attribute_dictionaries.at("empty_bag").empty());

  const Definition* panel_def = find_definition(model, "PanelDef");
  ASSERT_NE(panel_def, nullptr);
  ASSERT_EQ(panel_def->faces.size(), 1u);
  const auto& comp_face = panel_def->faces.begin()->second;
  ASSERT_EQ(comp_face.attribute_dictionaries.size(), 1u);
  const auto& comp_dict = comp_face.attribute_dictionaries.at("comp_face");
  EXPECT_EQ(comp_dict.at("side"), ParsedAttribute::from_string("front"));
  EXPECT_EQ(comp_dict.at("index"), ParsedAttribute::from_integer(3));
}

TEST(FaceAttributeDictionaries, ClassicFaceAttributeDictionariesRegression) {
  const auto model =
      SkpFile::open(python_fixture("legacy_attribute_dictionaries_2017.skp")).parse();

  const Definition* sree = find_definition(model, "Sree");
  ASSERT_NE(sree, nullptr);
  ASSERT_EQ(sree->faces.size(), 110u);
  std::size_t marked = 0;
  for (const auto& [fid, f] : sree->faces) {
    (void)fid;
    if (!f.attribute_dictionaries.empty()) {
      marked++;
      ASSERT_EQ(f.attribute_dictionaries.size(), 1u);
      ASSERT_TRUE(f.attribute_dictionaries.count("TT_Vertex2") == 1u);
      const auto& d = f.attribute_dictionaries.at("TT_Vertex2");
      ASSERT_EQ(d.size(), 1u);
      EXPECT_TRUE(d.count("uv_marker") == 1u);
    }
  }
  EXPECT_EQ(marked, 76u);

  const Definition* box = find_definition(model, "dc_fixture_box");
  ASSERT_NE(box, nullptr);
  ASSERT_EQ(box->faces.size(), 6u);
  for (const auto& [fid, f] : box->faces) {
    (void)fid;
    EXPECT_TRUE(f.attribute_dictionaries.empty());
  }
}

}  // namespace
}  // namespace openskp
