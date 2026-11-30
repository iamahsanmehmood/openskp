#include <cmath>
#include <gtest/gtest.h>
#include <optional>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

namespace openskp {
namespace {

// Text labels attached to a vertex inside nested components, and what a label's leader holds.
//
// Fixtures text_labels_2018.skp and text_labels_2027.skp: one model built in SketchUp 2027 through
// its Ruby API and saved in the SketchUp 2018 (classic) and the current format. An "Outer"
// component at the root holds an "Inner" component with a square face, both rotated and moved.
// Four labels at the root: "Free view" and "Free pin" at a point of their own, "Attached view" and
// "Attached pin" attached to the square's (10, 10, 0) vertex through both instances; the "view"
// ones with a view-based leader (type 1), the "pin" ones with a pushpin leader (type 2). The
// points and pushpin vectors below are what Text#point and Text#vector report. No private content.
//
// A classic file stores no point for an attached label, only the vertex and the instances it is
// reached through; the reader dropped both, so the label had no point. A view-based leader is
// stored in the camera's frame: reopened on the saved camera, SketchUp reports (5.4023, 5.5902,
// 14.9105) for "Free view" and (6.476, 8.0151, 27.257) for "Attached view", which is
// x * right + y * up of the stored values.

const TextEntity& label(const SkpModel& model, const char* text) {
  for (const auto& entity : model.root().texts)
    if (entity.text == text) return entity;
  ADD_FAILURE() << "no label " << text;
  return model.root().texts.front();
}

void expect_near(const std::optional<Vec3>& actual, Vec3 expected, double tolerance = 1e-3) {
  ASSERT_TRUE(actual);
  for (int axis = 0; axis < 3; ++axis) EXPECT_NEAR((*actual)[axis], expected[axis], tolerance);
}

Vec3 cross(const Vec3& a, const Vec3& b) {
  return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}

Vec3 unit(const Vec3& a) {
  const double length = std::sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]);
  return {a[0] / length, a[1] / length, a[2] / length};
}

// A view-based leader in model space, for the camera the model was saved on.
Vec3 on_saved_view(const SkpModel& model, const Vec3& leader) {
  const auto& camera = *model.camera;
  const Vec3 sight = unit({camera.target[0] - camera.eye[0], camera.target[1] - camera.eye[1],
                           camera.target[2] - camera.eye[2]});
  const Vec3 right = unit(cross(sight, camera.up));
  const Vec3 up = cross(right, sight);
  return {leader[0] * right[0] + leader[1] * up[0], leader[0] * right[1] + leader[1] * up[1],
          leader[0] * right[2] + leader[1] * up[2]};
}

TEST(TextLabelLeaders, AttachedLabelsAndLeadersMatchSketchUp) {
  for (const char* name : {"text_labels_2018.skp", "text_labels_2027.skp"}) {
    SCOPED_TRACE(name);
    const auto model = SkpFile::open(test::fixture(name)).parse();
    ASSERT_EQ(model.root().texts.size(), 4u);
    ASSERT_TRUE(model.camera);
    expect_near(model.camera->eye, {189.1816, -240.1043, 74.0176});
    EXPECT_FALSE(model.camera->parallel);

    expect_near(label(model, "Free view").point, {30, 0, 0});
    expect_near(label(model, "Free pin").point, {40, -20, 5});
    expect_near(label(model, "Attached view").point, {110, 66.3205, 21.7321});
    expect_near(label(model, "Attached pin").point, {110, 66.3205, 21.7321});

    EXPECT_EQ(label(model, "Free pin").leader_type, 2);
    expect_near(label(model, "Free pin").leader, {-10, -5, 30});
    expect_near(label(model, "Attached pin").leader, {12, -8, 18});

    EXPECT_EQ(label(model, "Free view").leader_type, 1);
    ASSERT_TRUE(label(model, "Free view").leader && label(model, "Attached view").leader);
    expect_near(on_saved_view(model, *label(model, "Free view").leader), {5.4023, 5.5902, 14.9105});
    expect_near(on_saved_view(model, *label(model, "Attached view").leader),
                {6.476, 8.0151, 27.257});
  }
}

}  // namespace
}  // namespace openskp
