#include <algorithm>
#include <gtest/gtest.h>

#include <openskp/openskp.hpp>

#include "test_helpers.hpp"

// SkpModel::units_options - the length unit, format and precision of Model Info > Units. A classic
// (SketchUp 2020 and older) file stores them as int32 variants after their wide-string keys, a
// newer one as TLV records of model.dat. The expected values are what SketchUp's own
// SUOptionsProviderGetValue reports for these fixtures.

namespace openskp::test {
namespace {

// One fixture with its unit, format and precision.
struct Expected {
  const char* fixture;
  int unit;
  int format;
  int precision;
};

void expect_units(const Expected& expected) {
  SCOPED_TRACE(expected.fixture);
  const auto model = SkpFile::open(fixture(expected.fixture)).parse();
  ASSERT_TRUE(model.units_options.has_value());
  EXPECT_EQ(model.units_options->length_unit, expected.unit);
  EXPECT_EQ(model.units_options->length_format, expected.format);
  EXPECT_EQ(model.units_options->length_precision, expected.precision);
}

TEST(UnitsOptions, ReadsAClassicFile) {
  // architectural, to 1/16"
  expect_units({"text_labels_2018.skp", 0, 1, 4});
  expect_units({"nesting_v6.skp", 0, 1, 4});
  expect_units({"nesting_2013.skp", 0, 1, 4});
  expect_units({"arcs_2020.skp", 0, 1, 4});
  // decimal: meters with two digits, centimeters and millimeters with one
  expect_units({"capilla_quiroz_v17.skp", 4, 0, 2});
  expect_units({"gondola_v20.skp", 3, 0, 1});
  expect_units({"zero_material_custom_layer_v18.skp", 2, 0, 1});
}

TEST(UnitsOptions, ReadsACurrentFile) {
  // architectural, to 1/16" and to 1/2"
  expect_units({"text_labels_2027.skp", 0, 1, 4});
  expect_units({"coedge_orientation_regression.skp", 0, 1, 1});
  // decimal millimeters without digits
  expect_units({"Untitled.skp", 2, 0, 0});
}

TEST(UnitsOptions, AgreesWithTheUnitsOfTheMetadata) {
  const auto model = SkpFile::open(fixture("Untitled.skp")).parse();
  ASSERT_TRUE(model.units.has_value());
  ASSERT_TRUE(model.units_options.has_value());
  EXPECT_EQ(model.units_options->length_unit, 2);
  EXPECT_NE(model.units->find("illimeter"), std::string::npos);
}

TEST(UnitsOptions, UnsetWhenAnOptionIsMissing) {
  // The provider cut off after its first two options.
  auto data = read_fixture("text_labels_2018.skp");
  const ByteBuffer key{0xFF, 0xFE, 0xFF, 10, 'L', 0, 'e', 0, 'n', 0, 'g', 0,
                       't',  0,    'h',  0,  'U', 0, 'n', 0, 'i', 0, 't', 0};
  const auto at = std::search(data.begin(), data.end(), key.begin(), key.end());
  ASSERT_NE(at, data.end());
  // Another key of the same length, so the file still parses.
  *(at + 4) = 'X';
  const auto model = SkpFile::from_buffer(data).parse();
  EXPECT_FALSE(model.units_options.has_value());
}

}  // namespace
}  // namespace openskp::test
