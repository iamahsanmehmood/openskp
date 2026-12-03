#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <gtest/gtest.h>
#include <miniz.h>
#include <regex>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include <openskp/dae_export.hpp>
#include <openskp/kmz_export.hpp>
#include <openskp/parser.hpp>

namespace openskp {
namespace {

std::filesystem::path fixture_path(const char* name) {
  return std::filesystem::path(OPENSKP_FIXTURES) / name;
}

std::size_t scene_triangles(const Scene& scene) {
  std::size_t sum = 0;
  for (const auto& prim : scene.glb_primitives) {
    sum += prim.indices.size();
  }
  return sum / 3;
}

TEST(DaeKmzExport, DaeIsWellFormedAndComplete) {
  const Scene scene = SkpFile::open(fixture_path("instance_textured_paint_2021.skp")).build_scene();
  const DaeDocument doc = to_dae(scene);

  EXPECT_NE(doc.xml.find("version=\"1.4.1\""), std::string::npos);
  EXPECT_NE(doc.xml.find("<up_axis>Z_UP</up_axis>"), std::string::npos);
  EXPECT_NE(doc.xml.find("<unit name=\"meter\" meter=\"1\"/>"), std::string::npos);

  const std::regex tri_re("<triangles\\b[^>]*\\bcount=\"(\\d+)\"");
  std::size_t written = 0;
  for (std::sregex_iterator it(doc.xml.begin(), doc.xml.end(), tri_re), end; it != end; ++it) {
    written += static_cast<std::size_t>(std::stoull((*it)[1].str()));
  }
  EXPECT_EQ(written, doc.triangle_count);
  EXPECT_EQ(doc.triangle_count, scene_triangles(scene));

  const std::regex geom_re("<geometry\\b[\\s\\S]*?</geometry>");
  const std::regex acc_re("<accessor\\b[^>]*\\bcount=\"(\\d+)\"");
  const std::regex p_re("<p>([\\s\\S]*?)</p>");
  for (std::sregex_iterator it(doc.xml.begin(), doc.xml.end(), geom_re), end; it != end; ++it) {
    const std::string block = (*it)[0].str();
    std::smatch acc_m;
    ASSERT_TRUE(std::regex_search(block, acc_m, acc_re));
    const std::uint64_t count = std::stoull(acc_m[1].str());
    std::smatch p_m;
    ASSERT_TRUE(std::regex_search(block, p_m, p_re));
    std::istringstream iss(p_m[1].str());
    std::uint64_t idx = 0;
    std::uint64_t max_idx = 0;
    std::size_t n = 0;
    while (iss >> idx) {
      max_idx = std::max(max_idx, idx);
      ++n;
    }
    EXPECT_GT(n, 0U);
    EXPECT_LT(max_idx, count);
  }

  const std::regex img_re("<image\\b[^>]*><init_from>([^<]+)</init_from></image>");
  std::set<std::string> referenced;
  for (std::sregex_iterator it(doc.xml.begin(), doc.xml.end(), img_re), end; it != end; ++it) {
    referenced.insert((*it)[1].str());
  }
  std::set<std::string> shipped;
  for (const auto& [rel, data] : doc.textures) {
    shipped.insert(rel);
    const bool is_png = data.size() >= 4 && data[0] == 0x89 && data[1] == 0x50 && data[2] == 0x4E &&
                        data[3] == 0x47;
    const bool is_jpeg = data.size() >= 3 && data[0] == 0xFF && data[1] == 0xD8 && data[2] == 0xFF;
    EXPECT_TRUE(is_png || is_jpeg);
  }
  EXPECT_EQ(referenced, shipped);
  EXPECT_FALSE(referenced.empty());
}

TEST(DaeKmzExport, DaeConvertsYUpToZUp) {
  const Scene scene = SkpFile::open(fixture_path("instance_textured_paint_2021.skp")).build_scene();
  const DaeDocument doc = to_dae(scene);
  double min_y = 1e30, max_y = -1e30, min_z = 1e30, max_z = -1e30;
  for (const auto& p : scene.glb_primitives) {
    for (std::size_t i = 0; i + 2 < p.positions.size(); i += 3) {
      min_y = std::min(min_y, static_cast<double>(p.positions[i + 1]));
      max_y = std::max(max_y, static_cast<double>(p.positions[i + 1]));
      min_z = std::min(min_z, static_cast<double>(p.positions[i + 2]));
      max_z = std::max(max_z, static_cast<double>(p.positions[i + 2]));
    }
  }
  ASSERT_TRUE(doc.bounds.has_value());
  const auto& [lo, hi] = *doc.bounds;
  EXPECT_NEAR(lo[2], min_y, 1e-5);
  EXPECT_NEAR(hi[2], max_y, 1e-5);
  EXPECT_NEAR(lo[1], -max_z, 1e-5);
  EXPECT_NEAR(hi[1], -min_z, 1e-5);
}

TEST(DaeKmzExport, DaeIncludeFilterAndExportWritesTextures) {
  const Scene scene = SkpFile::open(fixture_path("instance_textured_paint_2021.skp")).build_scene();
  const std::string first = scene.glb_primitives[0].geom_name;
  const auto tmp = std::filesystem::temp_directory_path() / "openskp_cpp_dae_test";
  std::filesystem::remove_all(tmp);

  DaeOptions opts;
  opts.include = [&](const GlbPrimitive& prim, const MeshMetadata*) {
    return prim.geom_name != first;
  };
  const auto out_path = tmp / "out" / "model.dae";
  const DaeDocument doc = export_dae(scene, out_path, opts);
  EXPECT_EQ(doc.triangle_count,
            scene_triangles(scene) - scene.glb_primitives[0].indices.size() / 3);

  std::string disk_xml;
  {
    std::ifstream in(out_path, std::ios::binary);
    disk_xml.assign((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
  }
  EXPECT_EQ(disk_xml, doc.xml);
  for (const auto& [rel, _] : doc.textures) {
    EXPECT_TRUE(std::filesystem::is_regular_file(tmp / "out" / rel));
  }
  std::error_code ec;
  std::filesystem::remove_all(tmp, ec);
}

TEST(DaeKmzExport, DaeEscapesNamesAndOmitsEmptyLibraries) {
  EXPECT_EQ(dae_xml_attr("a<b>&\"c\"\n\x01"), "a&lt;b&gt;&amp;&quot;c&quot;&#10;");
  EXPECT_EQ(dae_ncname("[0037_SandyBrown]"), "_0037_SandyBrown_");
  EXPECT_EQ(dae_ncname("01 Wall\x01"), "_01_Wall");
  EXPECT_EQ(dae_ncname("SketchUp model"), "SketchUp_model");

  const Scene untextured = SkpFile::open(fixture_path("SU_File.skp")).build_scene();
  const DaeDocument u_doc = to_dae(untextured);
  EXPECT_NE(u_doc.xml.find("<created>1970-01-01T00:00:00Z</created>"), std::string::npos);
  EXPECT_NE(u_doc.xml.find("<modified>1970-01-01T00:00:00Z</modified>"), std::string::npos);
  EXPECT_EQ(u_doc.xml.find("<library_images>"), std::string::npos);

  const DaeDocument empty_doc = to_dae(Scene{});
  EXPECT_EQ(empty_doc.triangle_count, 0U);
  EXPECT_FALSE(empty_doc.bounds.has_value());
  EXPECT_EQ(empty_doc.xml.find("<library_geometries>"), std::string::npos);
  EXPECT_EQ(empty_doc.xml.find("<scene>"), std::string::npos);
}

TEST(DaeKmzExport, LocationRequiresUsesGeoReferencing) {
  const SkpModel model = SkpFile::open(fixture_path("SU_File.skp")).parse();
  ASSERT_NE(model.attribute_dictionaries.count("GeoReference"), 0U);
  ASSERT_NE(model.attribute_dictionaries.at("GeoReference").count("Latitude"), 0U);
  EXPECT_FALSE(location_from_model(model).has_value());
}

TEST(DaeKmzExport, LocationHeadingFromNorthAngle) {
  const std::vector<ParsedAttribute> flags = {
      ParsedAttribute::from_boolean(true),
      ParsedAttribute::from_integer(1),
      ParsedAttribute::from_string("true"),
      ParsedAttribute::from_string("1"),
  };
  for (const auto& flag : flags) {
    ParsedAttrDictionaries dicts;
    dicts["GeoReference"]["UsesGeoReferencing"] = flag;
    dicts["GeoReference"]["Latitude"] = ParsedAttribute::from_float(39.62);
    dicts["GeoReference"]["Longitude"] = ParsedAttribute::from_float(118.17);
    dicts["GeoReference"]["GeoReferenceNorthAngle"] = ParsedAttribute::from_float(359.25);

    const auto loc = location_from_attributes(dicts);
    ASSERT_TRUE(loc.has_value());
    EXPECT_NEAR(loc->latitude, 39.62, 1e-6);
    EXPECT_NEAR(loc->longitude, 118.17, 1e-6);
    EXPECT_NEAR(loc->heading, 0.75, 1e-6);
  }
}

TEST(DaeKmzExport, GeoLocationValidatesRange) {
  EXPECT_THROW(GeoLocation(91.0, 0.0), std::invalid_argument);
  EXPECT_THROW(GeoLocation(0.0, 181.0), std::invalid_argument);
}

TEST(DaeKmzExport, DefaultIncludeSkipsLocationGroundAndHiddenTags) {
  Scene scene;
  scene.layer_hidden["Layer0"] = false;
  scene.layer_hidden["Hidden tag"] = true;
  const auto include = default_kmz_include(scene);
  GlbPrimitive dummy;
  MeshMetadata layer0;
  layer0.layer = "Layer0";
  EXPECT_TRUE(include(dummy, &layer0));
  EXPECT_TRUE(include(dummy, nullptr));

  for (const char* tag : {"Location Terrain", "Location Snapshot", "Google Earth Terrain",
                          "Google Earth Snapshot", "Hidden tag"}) {
    MeshMetadata meta;
    meta.layer = tag;
    EXPECT_FALSE(include(dummy, &meta));
  }
}

TEST(DaeKmzExport, KmzNeedsALocation) {
  EXPECT_THROW(to_kmz_bytes(SkpFile::open(fixture_path("SU_File.skp"))), std::invalid_argument);
}

TEST(DaeKmzExport, KmzArchivePlacesTheModel) {
  const auto tmp = std::filesystem::temp_directory_path() / "openskp_cpp_kmz_test";
  std::filesystem::remove_all(tmp);
  const auto out_path = tmp / "model.kmz";

  KmzOptions opts;
  opts.location = GeoLocation(39.6243, 118.1117, 0.75);
  export_kmz(SkpFile::open(fixture_path("instance_textured_paint_2021.skp")), out_path, opts);

  std::vector<char> raw;
  {
    std::ifstream in(out_path, std::ios::binary);
    raw.assign((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
  }
  mz_zip_archive zip{};
  ASSERT_TRUE(mz_zip_reader_init_mem(&zip, raw.data(), raw.size(), 0));

  const mz_uint num_files = mz_zip_reader_get_num_files(&zip);
  ASSERT_GE(num_files, 2U);
  std::vector<std::string> names;
  for (mz_uint i = 0; i < num_files; ++i) {
    mz_zip_archive_file_stat st{};
    ASSERT_TRUE(mz_zip_reader_file_stat(&zip, i, &st));
    names.emplace_back(st.m_filename);
  }
  EXPECT_EQ(names[0], "doc.kml");

  auto extract_str = [&](const char* entry_name) -> std::string {
    std::size_t sz = 0;
    void* p = mz_zip_reader_extract_file_to_heap(&zip, entry_name, &sz, 0);
    EXPECT_NE(p, nullptr);
    if (!p) return "";
    std::string s(static_cast<const char*>(p), sz);
    mz_free(p);
    return s;
  };

  const std::string kml = extract_str("doc.kml");
  EXPECT_NE(kml.find("<href>models/model.dae</href>"), std::string::npos);
  EXPECT_NE(kml.find("<altitudeMode>relativeToGround</altitudeMode>"), std::string::npos);
  EXPECT_NE(kml.find("<latitude>39.62430000</latitude>"), std::string::npos);
  EXPECT_NE(kml.find("<longitude>118.11170000</longitude>"), std::string::npos);
  EXPECT_NE(kml.find("<heading>0.750000</heading>"), std::string::npos);

  const std::string collada = extract_str("models/model.dae");
  const std::regex img_re("<image\\b[^>]*><init_from>([^<]+)</init_from></image>");
  for (std::sregex_iterator it(collada.begin(), collada.end(), img_re), end; it != end; ++it) {
    const std::string expected = "models/" + (*it)[1].str();
    EXPECT_NE(std::find(names.begin(), names.end(), expected), names.end());
  }

  mz_zip_reader_end(&zip);
  std::error_code ec;
  std::filesystem::remove_all(tmp, ec);
}

TEST(DaeKmzExport, KmzRejectsUnknownAltitudeMode) {
  KmlOptions opts;
  opts.altitude_mode = "onTheMoon";
  EXPECT_THROW(to_kml("x", GeoLocation(0.0, 0.0), "models/model.dae", opts), std::invalid_argument);
}

}  // namespace
}  // namespace openskp
