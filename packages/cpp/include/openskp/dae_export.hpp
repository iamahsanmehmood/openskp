#ifndef OPENSKP_DAE_EXPORT_HPP
#define OPENSKP_DAE_EXPORT_HPP

#include <array>
#include <filesystem>
#include <functional>
#include <map>
#include <optional>
#include <string>
#include <utility>

#include <openskp/export.hpp>
#include <openskp/model.hpp>
#include <openskp/scene.hpp>

namespace openskp {

/// Filter deciding whether a baked primitive is written.
/// `mesh_metadata` points to `scene.mesh_index.find(prim.geom_name)->second`, or `nullptr`.
using PrimitiveFilter = std::function<bool(const GlbPrimitive&, const MeshMetadata*)>;

/// A COLLADA 1.4.1 document and the companion texture files it references.
struct DaeDocument {
  /// The COLLADA 1.4.1 XML document text (UTF-8 when written).
  std::string xml;
  /// Relative path (as referenced from the document) -> raw image bytes.
  std::map<std::string, ByteBuffer> textures;
  /// Total number of triangles written.
  std::size_t triangle_count{};
  /// `((min_x, min_y, min_z), (max_x, max_y, max_z))` in Z-up metres, or `std::nullopt` when empty.
  std::optional<std::pair<std::array<double, 3>, std::array<double, 3>>> bounds;
};

/// Options for `to_dae()` and `export_dae()`.
struct DaeOptions {
  /// Directory relative to the document where textures are referenced (`""` for next to it).
  std::string texture_dir = "textures";
  /// Optional filter deciding which baked primitives are written.
  PrimitiveFilter include = nullptr;
  /// Name of the document's visual scene.
  std::string name = "SketchUp model";
};

/// Escapes element text for XML 1.0, stripping forbidden C0 control characters.
OPENSKP_EXPORT std::string dae_xml_text(const std::string& value);

/// Escapes an attribute value for XML 1.0, stripping forbidden C0 control characters.
OPENSKP_EXPORT std::string dae_xml_attr(const std::string& value);

/// Sanitizes a COLLADA `name` attribute to a valid XML Schema 1.0 `xs:NCName`.
OPENSKP_EXPORT std::string dae_ncname(const std::string& value, const std::string& fallback = "_");

/// Build a COLLADA 1.4.1 document for a baked `Scene`: one `<geometry>` per
/// material, Z-up, in metres, with per-vertex normals and texture coordinates.
OPENSKP_EXPORT DaeDocument to_dae(const Scene& scene, const DaeOptions& options = {});

/// Write a baked `Scene` to a COLLADA `.dae` file and its companion textures.
OPENSKP_EXPORT DaeDocument export_dae(const Scene& scene, const std::filesystem::path& output_path,
                                      const DaeOptions& options = {});

}  // namespace openskp

#endif  // OPENSKP_DAE_EXPORT_HPP
