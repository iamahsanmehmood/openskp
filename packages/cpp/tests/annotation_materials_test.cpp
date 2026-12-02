#include <gtest/gtest.h>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

// The material painted on a text label or a dimension, which gives it its color in SketchUp.
//
// Fixtures annotation_colors_2018.skp and annotation_colors_2027.skp: one model built in SketchUp
// 2027 through its Ruby API and saved in the SketchUp 2018 (classic) and the current format. At
// the root: a rectangle, the labels "red label" (material "Label Red", 218, 0, 0) and "plain
// label", and two dimensions, the first with the material "Dimension Green" (14, 137, 30).
// SketchUp gives the label and the dimension that were not painted a material of their own,
// named "*", with its default annotation color (63, 63, 63). No private content.

const Material* material(const SkpModel& model, const std::optional<EntityId>& id) {
  if (!id) return nullptr;
  for (const auto& candidate : model.materials)
    if (candidate.id == id) return &candidate;
  return nullptr;
}

TEST(AnnotationMaterials, ReadsTheMaterialOfLabelsAndDimensionsInBothFormats) {
  for (const char* name : {"annotation_colors_2018.skp", "annotation_colors_2027.skp"}) {
    SCOPED_TRACE(name);
    const auto model = SkpFile::open(test::fixture(name)).parse();
    const auto& root = model.root();

    ASSERT_EQ(root.texts.size(), 2U);
    ASSERT_EQ(root.texts[0].text, "red label");
    const auto* red = material(model, root.texts[0].material_id);
    ASSERT_NE(red, nullptr);
    EXPECT_EQ(red->name, "Label Red");
    EXPECT_EQ(red->color, (Color4{218, 0, 0, 255}));
    const auto* plain = material(model, root.texts[1].material_id);
    ASSERT_NE(plain, nullptr);
    EXPECT_EQ(plain->color, (Color4{63, 63, 63, 255}));

    ASSERT_EQ(root.dimensions.size(), 2U);
    const auto* green = material(model, root.dimensions[0].material_id);
    ASSERT_NE(green, nullptr);
    EXPECT_EQ(green->name, "Dimension Green");
    EXPECT_EQ(green->color, (Color4{14, 137, 30, 255}));
    const auto* unpainted = material(model, root.dimensions[1].material_id);
    ASSERT_NE(unpainted, nullptr);
    EXPECT_EQ(unpainted->color, (Color4{63, 63, 63, 255}));

    if (!model.dimensions.empty()) {
      ASSERT_EQ(model.dimensions.size(), 2U);
      EXPECT_EQ(model.dimensions[0].material_id, root.dimensions[0].material_id);
      EXPECT_EQ(model.dimensions[1].material_id, root.dimensions[1].material_id);
    }
  }
}

}  // namespace
}  // namespace openskp
