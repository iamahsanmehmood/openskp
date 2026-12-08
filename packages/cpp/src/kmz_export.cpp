#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <miniz.h>
#include <set>
#include <stdexcept>
#include <string>

#include <openskp/kmz_export.hpp>

namespace openskp {
namespace {

bool attr_is_truthy(const ParsedAttribute& v) {
  switch (v.kind) {
    case ParsedAttribute::Kind::Null:
      return false;
    case ParsedAttribute::Kind::Boolean:
    case ParsedAttribute::Kind::Integer:
      return v.integer != 0;
    case ParsedAttribute::Kind::Float:
    case ParsedAttribute::Kind::Length:
      return v.number != 0.0 && !std::isnan(v.number);
    case ParsedAttribute::Kind::String: {
      std::size_t a = 0;
      std::size_t b = v.text.size();
      while (a < b && std::isspace(static_cast<unsigned char>(v.text[a]))) ++a;
      while (b > a && std::isspace(static_cast<unsigned char>(v.text[b - 1]))) --b;
      std::string s;
      s.reserve(b - a);
      for (std::size_t i = a; i < b; ++i) {
        s.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(v.text[i]))));
      }
      return s == "1" || s == "true" || s == "yes";
    }
    case ParsedAttribute::Kind::Array:
      return !v.array.empty();
    case ParsedAttribute::Kind::Vec:
      return true;
  }
  return false;
}

std::optional<double> attr_to_double(const ParsedAttribute& v) {
  switch (v.kind) {
    case ParsedAttribute::Kind::Float:
    case ParsedAttribute::Kind::Length:
      return std::isfinite(v.number) ? std::optional<double>(v.number) : std::nullopt;
    case ParsedAttribute::Kind::Integer:
    case ParsedAttribute::Kind::Boolean:
      return static_cast<double>(v.integer);
    case ParsedAttribute::Kind::String: {
      std::size_t a = 0;
      std::size_t b = v.text.size();
      while (a < b && std::isspace(static_cast<unsigned char>(v.text[a]))) ++a;
      while (b > a && std::isspace(static_cast<unsigned char>(v.text[b - 1]))) --b;
      if (a == b) return std::nullopt;
      const std::string sub = v.text.substr(a, b - a);
      char* end = nullptr;
      const double parsed = std::strtod(sub.c_str(), &end);
      if (end != sub.c_str() + sub.size() || !std::isfinite(parsed)) return std::nullopt;
      return parsed;
    }
    default:
      return std::nullopt;
  }
}

struct ZipHeapWriter {
  mz_zip_archive zip{};
  bool active = false;

  ZipHeapWriter() {
    if (!mz_zip_writer_init_heap(&zip, 0, 0)) {
      throw std::runtime_error("Failed to initialize KMZ ZIP writer");
    }
    active = true;
  }

  ~ZipHeapWriter() {
    if (active) {
      mz_zip_writer_end(&zip);
    }
  }

  void add(const std::string& name, const void* data, std::size_t size) {
    if (!mz_zip_writer_add_mem(&zip, name.c_str(), data, size,
                               static_cast<mz_uint>(MZ_DEFAULT_COMPRESSION))) {
      throw std::runtime_error("Failed to add entry to KMZ archive: " + name);
    }
  }

  ByteBuffer finish() {
    void* buf = nullptr;
    std::size_t size = 0;
    if (!mz_zip_writer_finalize_heap_archive(&zip, &buf, &size)) {
      throw std::runtime_error("Failed to finalize KMZ archive");
    }
    mz_zip_writer_end(&zip);
    active = false;
    ByteBuffer out(static_cast<const std::uint8_t*>(buf),
                   static_cast<const std::uint8_t*>(buf) + size);
    mz_free(buf);
    return out;
  }
};

}  // namespace

GeoLocation::GeoLocation(double lat, double lon, double head)
    : latitude(lat), longitude(lon), heading(head) {
  if (!std::isfinite(lat) || lat < -90.0 || lat > 90.0) {
    throw std::invalid_argument("latitude must be within [-90, 90]");
  }
  if (!std::isfinite(lon) || lon < -180.0 || lon > 180.0) {
    throw std::invalid_argument("longitude must be within [-180, 180]");
  }
}

bool is_kmz_location_tag(const std::string& layer_name) {
  return layer_name == "Location Terrain" || layer_name == "Location Snapshot" ||
         layer_name == "Google Earth Terrain" || layer_name == "Google Earth Snapshot";
}

std::optional<GeoLocation> location_from_attributes(
    const ParsedAttrDictionaries& attribute_dictionaries) {
  const auto geo_it = attribute_dictionaries.find("GeoReference");
  if (geo_it == attribute_dictionaries.end()) return std::nullopt;
  const auto& geo = geo_it->second;

  const auto uses_it = geo.find("UsesGeoReferencing");
  if (uses_it == geo.end() || !attr_is_truthy(uses_it->second)) return std::nullopt;

  const auto lat_it = geo.find("Latitude");
  const auto lon_it = geo.find("Longitude");
  if (lat_it == geo.end() || lon_it == geo.end()) return std::nullopt;
  const auto lat = attr_to_double(lat_it->second);
  const auto lon = attr_to_double(lon_it->second);
  if (!lat.has_value() || !lon.has_value()) return std::nullopt;

  double north = 0.0;
  const auto north_it = geo.find("GeoReferenceNorthAngle");
  if (north_it != geo.end() && attr_is_truthy(north_it->second)) {
    if (const auto parsed_north = attr_to_double(north_it->second)) {
      north = *parsed_north;
    }
  }
  double heading = std::fmod(std::fmod(360.0 - north, 360.0) + 360.0, 360.0);
  if (heading > 180.0) heading -= 360.0;
  return GeoLocation(*lat, *lon, heading);
}

std::optional<GeoLocation> location_from_model(const SkpModel& model) {
  return location_from_attributes(model.attribute_dictionaries);
}

PrimitiveFilter default_kmz_include(const Scene& scene) {
  std::set<std::string> hidden;
  for (const auto& [name, is_hidden] : scene.layer_hidden) {
    if (is_hidden) hidden.insert(name);
  }
  return [hidden = std::move(hidden)](const GlbPrimitive&, const MeshMetadata* meta) -> bool {
    const std::string& layer = meta != nullptr ? meta->layer : "";
    return !(is_kmz_location_tag(layer) || hidden.count(layer) > 0);
  };
}

std::string to_kml(const std::string& name, const GeoLocation& location,
                   const std::string& model_href, const KmlOptions& options) {
  const bool valid_mode = std::find(kKmzAltitudeModes.begin(), kKmzAltitudeModes.end(),
                                    options.altitude_mode) != kKmzAltitudeModes.end();
  if (!valid_mode) {
    throw std::invalid_argument(
        "altitude_mode must be one of ('relativeToGround', 'absolute', 'clampToGround'), not '" +
        options.altitude_mode + "'");
  }

  char lat_buf[64];
  char lon_buf[64];
  char range_buf[64];
  char alt_buf[64];
  char head_buf[64];
  const double lat_val = location.latitude == 0.0 ? 0.0 : location.latitude;
  const double lon_val = location.longitude == 0.0 ? 0.0 : location.longitude;
  const double alt_val = options.altitude == 0.0 ? 0.0 : options.altitude;
  const double head_val = location.heading == 0.0 ? 0.0 : location.heading;
  const double view_range = std::max(200.0, 4.0 * options.height);
  std::snprintf(lat_buf, sizeof(lat_buf), "%.8f", lat_val);
  std::snprintf(lon_buf, sizeof(lon_buf), "%.8f", lon_val);
  std::snprintf(range_buf, sizeof(range_buf), "%.0f", view_range);
  std::snprintf(alt_buf, sizeof(alt_buf), "%g", alt_val);
  std::snprintf(head_buf, sizeof(head_buf), "%.6f", head_val);

  const std::string escaped_name = dae_xml_attr(name);
  return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
         "<kml xmlns=\"http://www.opengis.net/kml/2.2\"><Document>"
         "<name>" +
         escaped_name + "</name><Placemark><name>" + escaped_name + "</name><LookAt><longitude>" +
         lon_buf + "</longitude><latitude>" + lat_buf +
         "</latitude><altitude>0</altitude><heading>0</heading><tilt>60</tilt><range>" + range_buf +
         "</range><altitudeMode>relativeToGround</altitudeMode></LookAt><Model>"
         "<altitudeMode>" +
         options.altitude_mode + "</altitudeMode><Location><longitude>" + lon_buf +
         "</longitude><latitude>" + lat_buf + "</latitude><altitude>" + alt_buf +
         "</altitude></Location><Orientation><heading>" + head_buf +
         "</heading><tilt>0</tilt><roll>0</roll></Orientation>"
         "<Scale><x>1</x><y>1</y><z>1</z></Scale><Link><href>" +
         dae_xml_attr(model_href) + "</href></Link></Model></Placemark></Document></kml>\n";
}

ByteBuffer to_kmz_bytes(const SkpFile& skp, const KmzOptions& options) {
  std::optional<GeoLocation> location = options.location;
  if (!location.has_value()) {
    location = location_from_model(skp.parse(options.parse_options));
    if (!location.has_value()) {
      const std::string target = skp.path().empty() ? "<buffer>" : skp.path().string();
      throw std::invalid_argument(
          target +
          " is not geo-located in SketchUp; pass location=GeoLocation(latitude, longitude)");
    }
  }

  std::optional<Scene> built_scene;
  const Scene* scene_ptr = options.scene;
  if (scene_ptr == nullptr) {
    built_scene = skp.build_scene(options.parse_options);
    scene_ptr = &*built_scene;
  }

  std::string label = options.name;
  if (label.empty()) {
    const std::string stem = skp.path().stem().string();
    label = stem.empty() ? "model" : stem;
  }

  DaeOptions dae_opts;
  dae_opts.texture_dir = "textures";
  dae_opts.include = options.include ? options.include : default_kmz_include(*scene_ptr);
  dae_opts.name = label;
  DaeDocument doc = to_dae(*scene_ptr, dae_opts);

  KmlOptions kml_opts;
  kml_opts.altitude = options.altitude;
  kml_opts.altitude_mode = options.altitude_mode;
  kml_opts.height = doc.bounds.has_value() ? doc.bounds->second[2] : 0.0;
  const std::string kml = to_kml(label, *location, "models/model.dae", kml_opts);

  ZipHeapWriter writer;
  // Google Earth opens the first .kml in the archive, so it goes first.
  writer.add("doc.kml", kml.data(), kml.size());
  writer.add("models/model.dae", doc.xml.data(), doc.xml.size());
  for (const auto& [rel, data] : doc.textures) {
    writer.add("models/" + rel, data.data(), data.size());
  }
  return writer.finish();
}

void export_kmz(const SkpFile& skp, const std::filesystem::path& output_path,
                const KmzOptions& options) {
  const ByteBuffer bytes = to_kmz_bytes(skp, options);
  const auto parent = output_path.parent_path();
  if (!parent.empty() && !std::filesystem::exists(parent)) {
    std::filesystem::create_directories(parent);
  }
  std::ofstream out(output_path, std::ios::binary);
  if (!out) {
    throw std::runtime_error("Cannot open KMZ output file: " + output_path.string());
  }
  if (!bytes.empty()) {
    out.write(reinterpret_cast<const char*>(bytes.data()),
              static_cast<std::streamsize>(bytes.size()));
  }
  if (!out) {
    throw std::runtime_error("Failed to write KMZ output file: " + output_path.string());
  }
}

}  // namespace openskp
