#ifndef OPENSKP_KMZ_EXPORT_HPP
#define OPENSKP_KMZ_EXPORT_HPP

#include <array>
#include <filesystem>
#include <optional>
#include <string>

#include <openskp/dae_export.hpp>
#include <openskp/export.hpp>
#include <openskp/model.hpp>
#include <openskp/parser.hpp>
#include <openskp/scene.hpp>

namespace openskp {

/// Supported KML `<altitudeMode>` values.
inline constexpr std::array<const char*, 3> kKmzAltitudeModes = {
    "relativeToGround",
    "absolute",
    "clampToGround",
};

/// Geographic origin placement (WGS84 latitude, longitude, and clockwise north heading).
struct OPENSKP_EXPORT GeoLocation {
  double latitude{};
  double longitude{};
  double heading{};

  /// Creates a validated `GeoLocation`.
  /// @throws std::invalid_argument if `latitude` is outside `[-90, 90]` or `longitude` is outside
  /// `[-180, 180]`.
  GeoLocation(double lat, double lon, double head = 0.0);

  bool operator==(const GeoLocation& other) const noexcept {
    return latitude == other.latitude && longitude == other.longitude && heading == other.heading;
  }

  bool operator!=(const GeoLocation& other) const noexcept { return !(*this == other); }
};

/// Options for `to_kml()`.
struct KmlOptions {
  double altitude = 0.0;
  std::string altitude_mode = "relativeToGround";
  double height = 0.0;
};

/// Options for `to_kmz_bytes()` and `export_kmz()`.
struct KmzOptions {
  std::optional<GeoLocation> location;
  double altitude = 0.0;
  std::string altitude_mode = "relativeToGround";
  PrimitiveFilter include = nullptr;
  const Scene* scene = nullptr;
  std::string name;
  ParseOptions parse_options{};
};

/// True if `layer_name` is one of SketchUp's imported location terrain/snapshot tags.
OPENSKP_EXPORT bool is_kmz_location_tag(const std::string& layer_name);

/// Reads a `GeoLocation` from a model's attribute dictionaries, returning `std::nullopt`
/// unless `GeoReference.UsesGeoReferencing` is truthy.
OPENSKP_EXPORT std::optional<GeoLocation> location_from_attributes(
    const ParsedAttrDictionaries& attribute_dictionaries);

/// Reads the model's own geo-location, or `std::nullopt` if it is not geo-located.
OPENSKP_EXPORT std::optional<GeoLocation> location_from_model(const SkpModel& model);

/// Default KMZ primitive filter: skips SketchUp's imported location ground and hidden tags.
OPENSKP_EXPORT PrimitiveFilter default_kmz_include(const Scene& scene);

/// Builds the KML 2.2 document placing one COLLADA model at `location`.
OPENSKP_EXPORT std::string to_kml(const std::string& name, const GeoLocation& location,
                                  const std::string& model_href, const KmlOptions& options = {});

/// Builds a KMZ archive (ZIP bytes) for an `SkpFile`.
OPENSKP_EXPORT ByteBuffer to_kmz_bytes(const SkpFile& skp, const KmzOptions& options = {});

/// Writes a Google Earth `.kmz` file for an `SkpFile`.
OPENSKP_EXPORT void export_kmz(const SkpFile& skp, const std::filesystem::path& output_path,
                               const KmzOptions& options = {});

}  // namespace openskp

#endif  // OPENSKP_KMZ_EXPORT_HPP
