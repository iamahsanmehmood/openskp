#include <gtest/gtest.h>

#include "internal.hpp"
#include "test_helpers.hpp"

namespace openskp {
namespace {

using test::concat;
using test::tlv;

GeometryBuilder geometry(ByteBuffer bytes) {
  GeometryBuilder builder;
  collect_geometry(parse_tlv_recursive(bytes, 0, bytes.size()), builder);
  return builder;
}

ByteBuffer uv_payload(const std::vector<double>* front, const std::vector<double>* back) {
  const auto side = [](const char* tag, const std::vector<double>& matrix) {
    return tlv(tag, tlv("1327", concat({tlv("1427", {1}), tlv("1527", test::f64s(matrix))})));
  };

  ByteBuffer sides;
  if (front) sides = concat({std::move(sides), side("1127", *front)});
  if (back) sides = concat({std::move(sides), side("1227", *back)});
  return concat({tlv("DE05", {0x2a}), tlv("DD05", tlv("B136", tlv("B236", tlv("1027", sides))))});
}

TEST(Geometry, ScaleMaskIsFixedWidthAndDefaultsToZero) {
  std::map<EntityId, RawDefinition> definitions;
  const auto bytes = concat(
      {tlv("7C15", concat({tlv("DE05", {1}), tlv("581B", tlv("5A1B", {0x78, 0x56, 0x34, 0x12}))})),
       tlv("7C15", tlv("DE05", {2}))});
  collect_definitions(parse_tlv_recursive(bytes, 0, bytes.size()), definitions);
  EXPECT_EQ(definitions.at(1).no_scale_mask, 0x12345678u);
  EXPECT_EQ(definitions.at(2).no_scale_mask, 0u);
}

TEST(Geometry, ReadsInstanceMaterialAndDefault) {
  auto painted =
      geometry(tlv("6419", concat({tlv("6719", {5}), tlv("D007", tlv("D107", {0x33, 0x73}))})));
  ASSERT_EQ(painted.instances.size(), 1);
  EXPECT_EQ(painted.instances[0].ref_idx, 5);
  EXPECT_EQ(painted.instances[0].material_id, 0x7333);

  auto unpainted = geometry(tlv("6419", tlv("6719", {5})));
  ASSERT_EQ(unpainted.instances.size(), 1);
  EXPECT_FALSE(unpainted.instances[0].material_id.has_value());
}

TEST(Geometry, ExtractsFrontAndBackUvTransforms) {
  const std::vector<double> front{0, 1, 0, -1, 0, 0, 96, -96, 1};
  auto back = front;
  for (double& value : back) value *= 2;

  const auto face_data =
      concat({tlv("DE05", {0x2a}), tlv("D007", tlv("DC05", uv_payload(&front, &back)))});
  auto builder = geometry(tlv("AC0D", face_data));
  const auto& face = builder.faces.at(0x2a);
  ASSERT_TRUE(face.uv_transform.has_value());
  ASSERT_TRUE(face.uv_transform_back.has_value());
  for (std::size_t i = 0; i < front.size(); ++i) {
    EXPECT_DOUBLE_EQ((*face.uv_transform)[i], front[i]);
    EXPECT_DOUBLE_EQ((*face.uv_transform_back)[i], back[i]);
  }
}

TEST(Geometry, LeavesUvTransformsEmptyWithoutMappingBlock) {
  auto builder = geometry(
      tlv("AC0D", concat({tlv("DE05", {0x2a}), tlv("D007", tlv("DC05", tlv("DE05", {0x2a})))})));
  const auto& face = builder.faces.at(0x2a);
  EXPECT_FALSE(face.uv_transform.has_value());
  EXPECT_FALSE(face.uv_transform_back.has_value());
}

TEST(Geometry, ExtractsWrappedImagePlacement) {
  auto builder = geometry(tlv("9013", tlv("401F", tlv("6419", tlv("6719", {7})))));
  ASSERT_EQ(builder.instances.size(), 1);
  EXPECT_EQ(builder.instances[0].ref_idx, 7);
}

TEST(Geometry, MarksImageAndAlwaysFacesCameraDefinitions) {
  const auto image = tlv(
      "7C15", concat({tlv("DE05", {1}), tlv("7E15", test::bytes("imagen#1")), tlv("8315", {2})}));
  const auto billboard =
      tlv("7C15", concat({tlv("DE05", {2}), tlv("7E15", test::bytes("Susan")),
                          tlv("581B", concat({tlv("5D1B", {1}), tlv("5E1B", {1})}))}));
  const auto ordinary =
      tlv("7C15", concat({tlv("DE05", {3}), tlv("7E15", test::bytes("Chair")),
                          tlv("581B", concat({tlv("5D1B", {0}), tlv("5E1B", {0})}))}));

  const auto bytes = concat({image, billboard, ordinary});
  std::map<EntityId, RawDefinition> definitions;
  collect_definitions(parse_tlv_recursive(bytes, 0, bytes.size()), definitions);

  EXPECT_TRUE(definitions.at(1).is_image);
  EXPECT_FALSE(definitions.at(2).is_image);
  EXPECT_TRUE(definitions.at(2).always_faces_camera);
  EXPECT_TRUE(definitions.at(2).shadows_face_sun);
  EXPECT_FALSE(definitions.at(3).always_faces_camera);
  EXPECT_FALSE(definitions.at(3).shadows_face_sun);
}

TEST(Geometry, ExtractsBackMaterialAndEdgeFlags) {
  auto face_builder =
      geometry(tlv("AC0D", concat({tlv("DE05", {0x2a}), tlv("AF0D", {0x85, 0x8b, 0x06})})));
  const auto& face = face_builder.faces.at(0x2a);
  EXPECT_FALSE(face.material_id.has_value());
  EXPECT_EQ(face.back_material_id, 0x068b85);

  const auto edge = [](std::uint8_t id, std::uint8_t flags) {
    return tlv("B80B", concat({tlv("DE05", {id}), tlv("D007", tlv("D307", {flags}))}));
  };
  auto edge_builder = geometry(concat({edge(1, 0x06), edge(2, 0x07), edge(3, 0x1e)}));
  EXPECT_EQ(edge_builder.edge_flags.at(1), 0x06);
  EXPECT_EQ(edge_builder.edge_flags.at(2), 0x07);
  EXPECT_EQ(edge_builder.edge_flags.at(3), 0x1e);
}

TEST(Geometry, SectionPlaneTextDimensionDefaultsEmpty) {
  GeometryBuilder builder;
  EXPECT_TRUE(builder.section_planes.empty());
  EXPECT_TRUE(builder.texts.empty());
  EXPECT_TRUE(builder.dimensions.empty());
}

// Multi-value-type decoding for attribute dictionaries (openskp#285's VFF
// 9-value-type item). Byte shapes mirror Python's TestVffAttributeDictionaries
// exactly (also mirrored in .NET/TypeScript/Dart's own ports): a 6419
// instance's D007/DC05 payload holds a B436 (dictionary name) node followed
// by a sibling B536 (entries) node holding B636 (key)/A438 (type-tagged
// value) pairs.

ByteBuffer i32_bytes(std::int32_t value) {
  std::uint32_t bits = static_cast<std::uint32_t>(value);
  return {static_cast<std::uint8_t>(bits), static_cast<std::uint8_t>(bits >> 8),
          static_cast<std::uint8_t>(bits >> 16), static_cast<std::uint8_t>(bits >> 24)};
}

ByteBuffer entry_value(ByteBuffer inner_tlv) { return tlv("A438", std::move(inner_tlv)); }

ByteBuffer entry(const char* key, ByteBuffer inner_value_tlv) {
  return concat({tlv("B636", test::bytes(key)), entry_value(std::move(inner_value_tlv))});
}

ByteBuffer named_dict(const char* name, ByteBuffer entries_payload) {
  return concat({tlv("B436", test::bytes(name)), tlv("B536", std::move(entries_payload))});
}

ParsedAttrDictionaries attribute_dicts_for(ByteBuffer dc05_payload) {
  auto builder = geometry(tlv("6419", tlv("D007", tlv("DC05", std::move(dc05_payload)))));
  return builder.instances.at(0).attribute_dicts;
}

TEST(Geometry, AttributeDictionariesGroupEntriesByDictionaryName) {
  auto dicts =
      attribute_dicts_for(named_dict("fbd-einfo", entry("code", tlv("AD38", test::bytes("Ks")))));
  EXPECT_EQ(dicts.at("fbd-einfo").at("code"), "Ks");
}

TEST(Geometry, AttributeDictionariesKeepTwoDictionariesDistinct) {
  // Every named dictionary lands on attribute_dicts with native types.
  // properties remains the existing stringified view of a dictionary
  // named dynamic_attributes when that name happens to be present.
  auto builder = geometry(tlv(
      "6419",
      tlv("D007",
          tlv("DC05",
              concat({
                  named_dict("dynamic_attributes", entry("width", tlv("AD38", test::bytes("10")))),
                  named_dict("SU_InstanceSet", entry("Owner", tlv("AD38", test::bytes("")))),
                  named_dict("FrameBuilder", entry("name", tlv("AD38", test::bytes("W-2")))),
              })))));
  const auto& instance = builder.instances.at(0);
  EXPECT_EQ(instance.properties.at("width"), "10");
  EXPECT_EQ(instance.attribute_dicts.at("FrameBuilder").at("name"), "W-2");
  ASSERT_EQ(instance.attribute_dicts.count("dynamic_attributes"), 1u);
  EXPECT_EQ(instance.attribute_dicts.at("dynamic_attributes").at("width"), "10");
  ASSERT_EQ(instance.attribute_dicts.count("SU_InstanceSet"), 1u);
  EXPECT_EQ(instance.attribute_dicts.at("SU_InstanceSet").at("Owner"), "");
}

TEST(Geometry, AttributeDictionariesDecodeLengthAndFloatAsDistinctTagsBothF64) {
  auto entries = concat({
      entry("depth", tlv("AF38", test::f64s({15.5}))),
      entry("price", tlv("A938", test::f64s({120.0}))),
  });
  auto dicts = attribute_dicts_for(named_dict("fbd-einfo", entries));
  const auto& depth = dicts.at("fbd-einfo").at("depth");
  const auto& price = dicts.at("fbd-einfo").at("price");
  // Same f64 payload; AF38 keeps its Length kind so it can be written back as one.
  EXPECT_EQ(depth.kind, ParsedAttribute::Kind::Length);
  EXPECT_DOUBLE_EQ(depth.number, 15.5);
  EXPECT_EQ(price.kind, ParsedAttribute::Kind::Float);
  EXPECT_DOUBLE_EQ(price.number, 120.0);
  EXPECT_EQ(depth.to_string(), "15.5");
  EXPECT_EQ(price.to_string(), "120");
}

TEST(Geometry, AttributeDictionariesDecodeBooleanValue) {
  // SketchUp 2024 `set_attribute(..., true)` / `false` on a face or instance: A438 { AA38 01 }.
  auto entries = concat({entry("is_a_face", tlv("AA38", {1})), entry("flag", tlv("AA38", {0}))});
  auto dicts = attribute_dicts_for(named_dict("SPIRIT_ELEMENT_DICT", entries));
  const auto& yes = dicts.at("SPIRIT_ELEMENT_DICT").at("is_a_face");
  const auto& no = dicts.at("SPIRIT_ELEMENT_DICT").at("flag");
  EXPECT_EQ(yes.kind, ParsedAttribute::Kind::Boolean);
  EXPECT_EQ(yes.integer, 1);
  EXPECT_EQ(no.kind, ParsedAttribute::Kind::Boolean);
  EXPECT_EQ(no.integer, 0);
  EXPECT_EQ(yes.to_string(), "1");
}

TEST(Geometry, AttributeDictionariesDecodeTimeValue) {
  // SketchUp 2025 `set_attribute(..., Time.at(1700000000))`: A438 { AC38 u32 }.
  auto entries = concat({entry("time", tlv("AC38", {0x00, 0xF1, 0x53, 0x65})),
                         entry("late", tlv("AC38", {0xFF, 0xFF, 0xFF, 0xFF})),
                         entry("short", tlv("AC38", {1, 2, 3}))});
  auto dicts = attribute_dicts_for(named_dict("d", entries));
  const auto& time = dicts.at("d").at("time");
  EXPECT_EQ(time.kind, ParsedAttribute::Kind::Integer);
  EXPECT_EQ(time.integer, 1700000000);
  EXPECT_EQ(dicts.at("d").at("late").integer, 4294967295);
  EXPECT_EQ(dicts.at("d").at("late").to_string(), "4294967295");
  EXPECT_EQ(dicts.at("d").at("short").kind, ParsedAttribute::Kind::Null);
}

TEST(Geometry, AttributeDictionariesDecodeIntegerValue) {
  auto dicts =
      attribute_dicts_for(named_dict("fbd-einfo", entry("angle", tlv("A738", i32_bytes(-7)))));
  const auto& angle = dicts.at("fbd-einfo").at("angle");
  EXPECT_EQ(angle.kind, ParsedAttribute::Kind::Integer);
  EXPECT_EQ(angle.integer, -7);
  EXPECT_EQ(angle.to_string(), "-7");
}

TEST(Geometry, AttributeDictionariesDecodeEmptyA438AsNull) {
  auto dicts = attribute_dicts_for(named_dict("fbd-einfo", entry("child_thickness", {})));
  EXPECT_EQ(dicts.at("fbd-einfo").at("child_thickness").kind, ParsedAttribute::Kind::Null);
  EXPECT_EQ(dicts.at("fbd-einfo").at("child_thickness").to_string(), "");
}

TEST(Geometry, AttributeDictionariesDecodePoint3dAndVector3d) {
  auto point_bytes = tlv("B438", test::f64s({0.0, 0.807085, 14.6551}));
  auto vector_bytes = tlv("B538", test::f64s({1.0, 0.0, 0.0}));
  auto entries = concat({entry("end_pos", point_bytes), entry("vector_new", vector_bytes)});
  auto dicts = attribute_dicts_for(named_dict("fbd-einfo", entries));
  const auto& end_pos = dicts.at("fbd-einfo").at("end_pos");
  const auto& vector_new = dicts.at("fbd-einfo").at("vector_new");
  EXPECT_EQ(end_pos.kind, ParsedAttribute::Kind::Vec);
  EXPECT_DOUBLE_EQ(end_pos.vec[0], 0.0);
  EXPECT_DOUBLE_EQ(end_pos.vec[1], 0.807085);
  EXPECT_DOUBLE_EQ(end_pos.vec[2], 14.6551);
  EXPECT_EQ(vector_new.kind, ParsedAttribute::Kind::Vec);
  EXPECT_DOUBLE_EQ(vector_new.vec[0], 1.0);
  EXPECT_EQ(end_pos.to_string(), "0,0.807085,14.6551");
  EXPECT_EQ(vector_new.to_string(), "1,0,0");
}

TEST(Geometry, AttributeDictionariesDecodeEmptyArray) {
  auto dicts =
      attribute_dicts_for(named_dict("fbd-einfo", entry("added_bolt_holes", tlv("AE38", {}))));
  const auto& holes = dicts.at("fbd-einfo").at("added_bolt_holes");
  EXPECT_EQ(holes.kind, ParsedAttribute::Kind::Array);
  EXPECT_TRUE(holes.array.empty());
  EXPECT_EQ(holes.to_string(), "");
}

TEST(Geometry, AttributeDictionariesDecodeArrayOfFloats) {
  auto elems = concat({
      entry_value(tlv("A938", test::f64s({0.728}))),
      entry_value(tlv("A938", test::f64s({11.358}))),
      entry_value(tlv("A938", test::f64s({14.655}))),
  });
  auto dicts =
      attribute_dicts_for(named_dict("fbd-einfo", entry("flangeholes", tlv("AE38", elems))));
  const auto& holes = dicts.at("fbd-einfo").at("flangeholes");
  ASSERT_EQ(holes.kind, ParsedAttribute::Kind::Array);
  ASSERT_EQ(holes.array.size(), 3u);
  EXPECT_DOUBLE_EQ(holes.array[0].number, 0.728);
  EXPECT_EQ(holes.to_string(), "0.728,11.358,14.655");
}

TEST(Geometry, AttributeDictionariesDecodeNestedArray) {
  // openskp#253's motivating case mirrored on the read side: fbd-profile-
  // cords style [[x, y], [x, y]] - an array whose elements are themselves
  // arrays.
  auto inner1 = concat({entry_value(tlv("A938", test::f64s({25.17}))),
                        entry_value(tlv("A938", test::f64s({0.07})))});
  auto inner2 = concat({entry_value(tlv("A938", test::f64s({25.17}))),
                        entry_value(tlv("A938", test::f64s({15.35})))});
  auto outer = concat({entry_value(tlv("AE38", inner1)), entry_value(tlv("AE38", inner2))});
  auto dicts =
      attribute_dicts_for(named_dict("fbd-einfo", entry("lip_side1_cords", tlv("AE38", outer))));
  const auto& cords = dicts.at("fbd-einfo").at("lip_side1_cords");
  ASSERT_EQ(cords.kind, ParsedAttribute::Kind::Array);
  ASSERT_EQ(cords.array.size(), 2u);
  EXPECT_EQ(cords.array[0].kind, ParsedAttribute::Kind::Array);
  EXPECT_EQ(cords.to_string(), "25.17,0.07,25.17,15.35");
}

TEST(Geometry, AttributeDictionariesKeepCommasForLeadingEmptyArrayElements) {
  auto leading_null = concat({entry_value({}), entry_value(tlv("AD38", test::bytes("x")))});
  auto two_nulls = concat({entry_value({}), entry_value({})});
  auto leading_empty_str =
      concat({entry_value(tlv("AD38", {})), entry_value(tlv("AD38", test::bytes("x")))});
  auto leading_empty_arr =
      concat({entry_value(tlv("AE38", {})), entry_value(tlv("AD38", test::bytes("x")))});
  auto middle_null = concat({entry_value(tlv("A738", i32_bytes(1))), entry_value({}),
                             entry_value(tlv("AD38", test::bytes("x")))});
  auto trailing_null = concat({entry_value(tlv("AD38", test::bytes("x"))), entry_value({})});
  auto entries = concat({
      entry("leading_null", tlv("AE38", leading_null)),
      entry("two_nulls", tlv("AE38", two_nulls)),
      entry("leading_empty_str", tlv("AE38", leading_empty_str)),
      entry("leading_empty_arr", tlv("AE38", leading_empty_arr)),
      entry("middle_null", tlv("AE38", middle_null)),
      entry("trailing_null", tlv("AE38", trailing_null)),
  });
  auto dicts = attribute_dicts_for(named_dict("dynamic_attributes", entries));
  auto props = stringify_attr_dict(dicts.at("dynamic_attributes"));
  EXPECT_EQ(props.at("leading_null"), ",x");
  EXPECT_EQ(props.at("two_nulls"), ",");
  EXPECT_EQ(props.at("leading_empty_str"), ",x");
  EXPECT_EQ(props.at("leading_empty_arr"), ",x");
  EXPECT_EQ(props.at("middle_null"), "1,,x");
  EXPECT_EQ(props.at("trailing_null"), "x,");
}

TEST(Geometry, AttributeDictionariesLeaveUnrecognizedValueTagAsNull) {
  // A type tag this decoder doesn't (yet) know is left as Null rather than
  // misinterpreted - safer than a wrong guess.
  auto dicts = attribute_dicts_for(
      named_dict("fbd-einfo", entry("mystery", tlv("EE99", ByteBuffer{0x01, 0x02}))));
  EXPECT_EQ(dicts.at("fbd-einfo").at("mystery").kind, ParsedAttribute::Kind::Null);
  EXPECT_EQ(dicts.at("fbd-einfo").at("mystery").to_string(), "");
}

TEST(Geometry, ExtractsTheFromPositionOfAVffConstructionPoint) {
  using test::f64s;
  auto builder = geometry(concat({
      tlv("9213", concat({tlv("6C42", concat({tlv("6D42", f64s({-10, 40, 0})),
                                              tlv("6E42", f64s({20, 25, 0})), tlv("6F42", {1})})),
                          // From the origin: a zero from position, but still drawn as a line.
                          tlv("6C42", concat({tlv("6D42", f64s({-10, 25, 0})),
                                              tlv("6E42", f64s({0, 0, 0})), tlv("6F42", {1})}))})),
  }));
  ASSERT_EQ(builder.construction_points.size(), 2u);
  EXPECT_TRUE(builder.construction_points[0].display_as_line);
  EXPECT_NEAR(builder.construction_points[0].from_position[0], 20.0, 1e-9);
  EXPECT_NEAR(builder.construction_points[0].from_position[1], 25.0, 1e-9);
  EXPECT_TRUE(builder.construction_points[1].display_as_line);
  EXPECT_NEAR(builder.construction_points[1].from_position[0], 0.0, 1e-9);
}

TEST(Geometry, ExtractsVffConstructionPointAndLine) {
  using test::f64s;
  auto builder = geometry(concat({
      tlv("9213", tlv("6C42", concat({tlv("6D42", f64s({1, 2, 3})), tlv("6E42", f64s({0, 0, 0})),
                                      tlv("6F42", {0})}))),
      tlv("9113", concat({tlv("6942", tlv("6A42", f64s({0, 0, 0, 1, 0, 0, 0, 12}))),
                          tlv("6942", tlv("6A42", f64s({0, 0, 4, 0, 0, 1, -1e30, 1e30})))})),
  }));
  ASSERT_EQ(builder.construction_points.size(), 1u);
  // A clear 6F42 flag: not drawn as a line.
  EXPECT_FALSE(builder.construction_points[0].display_as_line);
  EXPECT_NEAR(builder.construction_points[0].position[0], 1.0, 1e-9);
  EXPECT_NEAR(builder.construction_points[0].position[1], 2.0, 1e-9);
  EXPECT_NEAR(builder.construction_points[0].position[2], 3.0, 1e-9);
  // No drawing-element base: visible, default layer.
  EXPECT_FALSE(builder.construction_points[0].hidden);
  EXPECT_TRUE(builder.construction_points[0].layer.empty());
  ASSERT_EQ(builder.construction_lines.size(), 2u);
  ASSERT_TRUE(builder.construction_lines[0].start && builder.construction_lines[0].end);
  EXPECT_NEAR((*builder.construction_lines[0].end)[0], 12.0, 1e-9);
  EXPECT_FALSE(builder.construction_lines[1].start);
  EXPECT_FALSE(builder.construction_lines[1].end);
  EXPECT_NEAR(builder.construction_lines[1].point[2], 4.0, 1e-9);
  EXPECT_FALSE(builder.construction_lines[0].hidden);
  EXPECT_TRUE(builder.construction_lines[0].layer.empty());
}

TEST(Geometry, ReadsVffGuideHiddenFlagAndLayer) {
  using test::f64s;
  // 6842 > D007 > D307 display flags (0x06 base, +0x01 hidden), D207 layer id.
  const auto drawbase = [](std::uint8_t flags, std::optional<std::uint8_t> layer) {
    ByteBuffer d007 = tlv("D307", {flags});
    if (layer) d007 = concat({tlv("D207", {*layer}), std::move(d007)});
    return tlv("6842", tlv("D007", d007));
  };
  auto builder = geometry(concat({
      tlv("9213",
          concat({tlv("6C42", concat({drawbase(0x07, std::nullopt), tlv("6D42", f64s({1, 2, 3}))})),
                  tlv("6C42",
                      concat({drawbase(0x06, std::uint8_t{4}), tlv("6D42", f64s({4, 5, 6}))}))})),
      tlv("9113", tlv("6942", concat({drawbase(0x07, std::uint8_t{3}),
                                      tlv("6A42", f64s({0, 0, 0, 1, 0, 0, 0, 12}))}))),
  }));
  ASSERT_EQ(builder.construction_points.size(), 2u);
  EXPECT_TRUE(builder.construction_points[0].hidden);
  EXPECT_TRUE(builder.construction_points[0].layer.empty());
  EXPECT_FALSE(builder.construction_points[1].hidden);
  EXPECT_EQ(builder.construction_points[1].layer, "4");
  ASSERT_EQ(builder.construction_lines.size(), 1u);
  EXPECT_TRUE(builder.construction_lines[0].hidden);
  EXPECT_EQ(builder.construction_lines[0].layer, "3");
}

TEST(Geometry, ReadsVffGuideAttributeDictionaries) {
  using test::f64s;
  // Same place as on edges and faces: 6842 > D007 > DC05, beside the display flags and layer.
  const auto drawbase = [](const std::string& tag) {
    const auto dicts = named_dict("MyPlugin", entry("tag", tlv("AD38", test::bytes(tag))));
    return tlv("6842", tlv("D007", concat({tlv("DC05", dicts), tlv("D307", {0x07})})));
  };
  auto builder = geometry(concat({
      tlv("9213", concat({tlv("6C42", concat({drawbase("point"), tlv("6D42", f64s({1, 2, 3}))})),
                          tlv("6C42", tlv("6D42", f64s({4, 5, 6})))})),
      tlv("9113",
          tlv("6942", concat({drawbase("line"), tlv("6A42", f64s({0, 0, 0, 1, 0, 0, 0, 12}))}))),
  }));
  ASSERT_EQ(builder.construction_points.size(), 2u);
  EXPECT_EQ(builder.construction_points[0].attribute_dictionaries.at("MyPlugin").at("tag").text,
            "point");
  EXPECT_TRUE(builder.construction_points[0].hidden);
  EXPECT_TRUE(builder.construction_points[1].attribute_dictionaries.empty());
  ASSERT_EQ(builder.construction_lines.size(), 1u);
  EXPECT_EQ(builder.construction_lines[0].attribute_dictionaries.at("MyPlugin").at("tag").text,
            "line");
}

TEST(Geometry, VffDefinitionAndInstanceGuidsUseCanonicalUuidOrder) {
  // SDK's decoded Shelf UUID vs the same 16 bytes stored by classic and VFF SKP.
  const ByteBuffer native{0xc5, 0xe9, 0x14, 0x16, 0x0b, 0x8c, 0x33, 0x40,
                          0x88, 0x81, 0xdd, 0xe6, 0x2e, 0x6e, 0x2d, 0x80};
  const std::string canonical = "1614E9C58C0B40338881DDE62E6E2D80";
  const auto bytes = tlv(
      "7C15", concat({tlv("DE05", {1}), tlv("7D15", native), tlv("7E15", test::bytes("Shelf"))}));
  RawParsed raw;
  collect_definitions(parse_tlv_recursive(bytes, 0, bytes.size()), raw.definitions);
  // No numeric definition reference: consumers must match by ref_guid alone.
  raw.root.builder = geometry(tlv("6419", tlv("6819", native)));
  ASSERT_EQ(raw.definitions.size(), 1u);
  EXPECT_EQ(raw.definitions.at(1).guid, canonical);
  ASSERT_EQ(raw.root.builder.instances.size(), 1u);
  EXPECT_EQ(raw.root.builder.instances[0].ref_guid, canonical);
  EXPECT_FALSE(raw.root.builder.instances[0].ref_idx);
  const auto model = build_model(std::move(raw));
  EXPECT_EQ(model.root().instances[0].guid, model.definitions.at(1).guid);
}

TEST(Geometry, DefinitionDictionariesKeepNativeTypesWithoutChildAttributes) {
  const auto values = concat({
      entry("flag", tlv("AA38", {1})),
      entry("count", tlv("A738", i32_bytes(-7))),
      entry("nothing", {}),
      entry("values", tlv("AE38", concat({entry_value(tlv("A938", test::f64s({2.5}))),
                                          entry_value(tlv("AD38", test::bytes("abc")))}))),
  });
  const auto own = tlv("8813", tlv("D007", tlv("DC05", named_dict("Plugin", values))));
  const auto child = tlv(
      "6419",
      concat({tlv("6719", {2}),
              tlv("D007", tlv("DC05", named_dict("Plugin", entry("flag", tlv("AA38", {0})))))}));
  const auto bytes = concat({
      tlv("7C15", concat({tlv("DE05", {1}), own, child})),
      tlv("7C15", concat({tlv("DE05", {2}), child})),
  });
  RawParsed raw;
  collect_definitions(parse_tlv_recursive(bytes, 0, bytes.size()), raw.definitions);
  ASSERT_EQ(raw.definitions.size(), 2u);
  const auto model = build_model(std::move(raw));
  const auto& attrs = model.definitions.at(1).parsed_dictionaries.at("Plugin");
  EXPECT_EQ(attrs.at("flag").kind, ParsedAttribute::Kind::Boolean);
  EXPECT_EQ(attrs.at("flag").integer, 1);
  EXPECT_EQ(attrs.at("count").kind, ParsedAttribute::Kind::Integer);
  EXPECT_EQ(attrs.at("count").integer, -7);
  EXPECT_EQ(attrs.at("nothing").kind, ParsedAttribute::Kind::Null);
  const auto& array = attrs.at("values");
  ASSERT_EQ(array.kind, ParsedAttribute::Kind::Array);
  ASSERT_EQ(array.array.size(), 2u);
  EXPECT_EQ(array.array[0].kind, ParsedAttribute::Kind::Float);
  EXPECT_DOUBLE_EQ(array.array[0].number, 2.5);
  EXPECT_EQ(array.array[1].kind, ParsedAttribute::Kind::String);
  EXPECT_EQ(array.array[1].to_string(), "abc");
  EXPECT_TRUE(model.definitions.at(2).parsed_dictionaries.empty());
  ASSERT_EQ(model.definitions.at(1).instances.size(), 1u);
  EXPECT_EQ(
      model.definitions.at(1).instances[0].attribute_dictionaries.at("Plugin").at("flag").integer,
      0);
}

}  // namespace
}  // namespace openskp
