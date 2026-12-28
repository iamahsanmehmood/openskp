#pragma once

#include <array>
#include <cstdint>
#include <deque>
#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <unordered_map>
#include <utility>
#include <variant>
#include <vector>

#include <openskp/export.hpp>
#include <openskp/observability.hpp>

namespace openskp {

using EntityId = std::int64_t;
using ByteBuffer = std::vector<std::uint8_t>;
using Vec3 = std::array<double, 3>;
using Color3 = std::array<std::uint8_t, 3>;
using Color4 = std::array<std::uint8_t, 4>;

/// One attribute-dictionary value, matching Python's
/// `_decode_vff_attr_value` / `_read_attr_named`: `None`, `str`, `int`,
/// `float`, a 3-tuple for Point3d/Vector3d, or a nested list - plus the two
/// SketchUp types the writer can also emit, so they survive a read:
/// `Boolean` (VFF `AA38`, legacy type 7) and `Length` (VFF `AF38`, legacy
/// type 12; `A938` / type 6 stay `Float`). Both stringify exactly as the
/// integer / float they used to decode to, so every stringified view
/// (`properties`, scene, JSON, IFC) is unchanged. Scene / JSON / IFC stringify
/// every named dictionary; the model keeps types.
/// `Instance::properties` stays a `map<string,string>` view of a
/// dictionary named `dynamic_attributes` when that name is present
/// (existing OpenSKP API).
struct ParsedAttribute {
  enum class Kind : std::uint8_t { Null, String, Integer, Float, Vec, Array, Boolean, Length };
  Kind kind = Kind::Null;
  std::string text;
  std::int64_t integer = 0;
  double number = 0;
  Vec3 vec{};
  std::vector<ParsedAttribute> array;

  static ParsedAttribute null() { return {}; }

  static ParsedAttribute from_string(std::string s) {
    ParsedAttribute v;
    v.kind = Kind::String;
    v.text = std::move(s);
    return v;
  }

  static ParsedAttribute from_integer(std::int64_t n) {
    ParsedAttribute v;
    v.kind = Kind::Integer;
    v.integer = n;
    return v;
  }

  static ParsedAttribute from_float(double n) {
    ParsedAttribute v;
    v.kind = Kind::Float;
    v.number = n;
    return v;
  }

  /// SketchUp `true`/`false`; `integer` holds 1/0.
  static ParsedAttribute from_boolean(bool b) {
    ParsedAttribute v;
    v.kind = Kind::Boolean;
    v.integer = b ? 1 : 0;
    return v;
  }

  /// SketchUp `Length` (inches); `number` holds the value.
  static ParsedAttribute from_length(double inches) {
    ParsedAttribute v;
    v.kind = Kind::Length;
    v.number = inches;
    return v;
  }

  static ParsedAttribute from_vec(Vec3 p) {
    ParsedAttribute v;
    v.kind = Kind::Vec;
    v.vec = p;
    return v;
  }

  static ParsedAttribute from_array(std::vector<ParsedAttribute> items) {
    ParsedAttribute v;
    v.kind = Kind::Array;
    v.array = std::move(items);
    return v;
  }

  /// Same formatting as Python's `_stringify_vff_attr_value`.
  std::string to_string() const;
  bool operator==(const ParsedAttribute& o) const;

  bool operator!=(const ParsedAttribute& o) const { return !(*this == o); }
};

inline bool operator==(const ParsedAttribute& a, const std::string& s) {
  return a.kind == ParsedAttribute::Kind::String && a.text == s;
}

inline bool operator==(const std::string& s, const ParsedAttribute& a) { return a == s; }

inline bool operator==(const ParsedAttribute& a, const char* s) {
  return s != nullptr && a == std::string(s);
}

inline bool operator==(const char* s, const ParsedAttribute& a) { return a == s; }

inline bool operator!=(const ParsedAttribute& a, const std::string& s) { return !(a == s); }

inline bool operator!=(const std::string& s, const ParsedAttribute& a) { return !(a == s); }

inline bool operator!=(const ParsedAttribute& a, const char* s) { return !(a == s); }

inline bool operator!=(const char* s, const ParsedAttribute& a) { return !(a == s); }

using ParsedAttrDict = std::map<std::string, ParsedAttribute>;
using ParsedAttrDictionaries = std::map<std::string, ParsedAttrDict>;

std::map<std::string, std::string> stringify_attr_dict(const ParsedAttrDict& src);
std::map<std::string, std::map<std::string, std::string>> stringify_attr_dictionaries(
    const ParsedAttrDictionaries& src);

/// A SketchUp `Empty`/`Null` classic attribute value (`CAttributeNamed` tag `0x00`).
struct AttributeNull {};

inline bool operator==(const AttributeNull&, const AttributeNull&) noexcept { return true; }

inline bool operator!=(const AttributeNull&, const AttributeNull&) noexcept { return false; }

/// A SketchUp unsigned 8-bit `Byte` classic attribute value (tag `0x02`).
struct AttributeByte {
  std::uint8_t value = 0;
};

inline bool operator==(const AttributeByte& a, const AttributeByte& b) noexcept {
  return a.value == b.value;
}

inline bool operator!=(const AttributeByte& a, const AttributeByte& b) noexcept {
  return !(a == b);
}

/// A SketchUp signed 16-bit `Short` classic attribute value (tag `0x03`).
struct AttributeShort {
  std::int16_t value = 0;
};

inline bool operator==(const AttributeShort& a, const AttributeShort& b) noexcept {
  return a.value == b.value;
}

inline bool operator!=(const AttributeShort& a, const AttributeShort& b) noexcept {
  return !(a == b);
}

/// A SketchUp 32-bit IEEE-754 `Float` classic attribute value (tag `0x05`).
struct AttributeFloat {
  float value = 0.0f;
};

inline bool operator==(const AttributeFloat& a, const AttributeFloat& b) noexcept {
  return a.value == b.value;
}

inline bool operator!=(const AttributeFloat& a, const AttributeFloat& b) noexcept {
  return !(a == b);
}

/// A SketchUp boolean attribute value (tag `0x07`), Python's `bool`. A distinct type, not `bool`
/// itself, so a string literal or an integer can never silently convert into it.
struct AttributeBool {
  bool value = false;
};

inline bool operator==(const AttributeBool& a, const AttributeBool& b) noexcept {
  return a.value == b.value;
}

inline bool operator!=(const AttributeBool& a, const AttributeBool& b) noexcept {
  return !(a == b);
}

/// A SketchUp RGBA `Color` classic attribute value (tag `0x08`).
struct AttributeColor {
  Color4 rgba{0, 0, 0, 255};
};

inline bool operator==(const AttributeColor& a, const AttributeColor& b) noexcept {
  return a.rgba == b.rgba;
}

inline bool operator!=(const AttributeColor& a, const AttributeColor& b) noexcept {
  return !(a == b);
}

/// A SketchUp unsigned 32-bit Unix `Time` classic attribute value (tag `0x09`).
struct AttributeTimestamp {
  std::uint32_t value = 0;
};

inline bool operator==(const AttributeTimestamp& a, const AttributeTimestamp& b) noexcept {
  return a.value == b.value;
}

inline bool operator!=(const AttributeTimestamp& a, const AttributeTimestamp& b) noexcept {
  return !(a == b);
}

/// A SketchUp `Length` attribute value in inches (tag `0x0C`), Python's `create.Length`; a plain
/// `double` is written as `Double` (tag `0x06`).
struct AttributeLength {
  double value = 0;
};

inline bool operator==(const AttributeLength& a, const AttributeLength& b) noexcept {
  return a.value == b.value;
}

inline bool operator!=(const AttributeLength& a, const AttributeLength& b) noexcept {
  return !(a == b);
}

/// A SketchUp 3D `Point3d` classic attribute value in inches (tag `0x11`).
struct AttributePoint3d {
  Vec3 coords{0.0, 0.0, 0.0};
};

inline bool operator==(const AttributePoint3d& a, const AttributePoint3d& b) noexcept {
  return a.coords == b.coords;
}

inline bool operator!=(const AttributePoint3d& a, const AttributePoint3d& b) noexcept {
  return !(a == b);
}

/// A SketchUp 3D `Vector3d` classic attribute value (tag `0x12`).
struct AttributeVector3d {
  Vec3 coords{0.0, 0.0, 0.0};
};

inline bool operator==(const AttributeVector3d& a, const AttributeVector3d& b) noexcept {
  return a.coords == b.coords;
}

inline bool operator!=(const AttributeVector3d& a, const AttributeVector3d& b) noexcept {
  return !(a == b);
}

struct AttributeArray;

/// Lossless classic `CAttributeNamed` attribute value across all 13 SketchUp typed-value tags.
using AttributeValue =
    std::variant<std::string, std::int32_t, double, AttributeBool, AttributeLength, AttributeNull,
                 AttributeByte, AttributeShort, AttributeFloat, AttributeColor, AttributeTimestamp,
                 AttributePoint3d, AttributeVector3d, AttributeArray>;

/// A SketchUp possibly-nested `Array` classic attribute value (tag `0x0B`).
struct AttributeArray {
  std::vector<AttributeValue> items;
};

inline bool operator==(const AttributeArray& a, const AttributeArray& b) {
  return a.items == b.items;
}

inline bool operator!=(const AttributeArray& a, const AttributeArray& b) { return !(a == b); }

using OrderedAttributeEntry = std::pair<std::string, AttributeValue>;

/// One named `CAttributeNamed` dictionary preserving exact entry order and all 13 typed-value tags.
struct OrderedAttributeDict {
  std::string name;
  std::vector<OrderedAttributeEntry> entries;
};

inline bool operator==(const OrderedAttributeDict& a, const OrderedAttributeDict& b) {
  return a.name == b.name && a.entries == b.entries;
}

inline bool operator!=(const OrderedAttributeDict& a, const OrderedAttributeDict& b) {
  return !(a == b);
}

using OrderedAttributeDictList = std::vector<OrderedAttributeDict>;

// 1 metre = 39.37007874015748 inches (SketchUp native unit). Shared by
// every exporter that takes a coordinate scale factor (dxf_export.hpp,
// ifc_export.hpp, ...) - defined once here rather than duplicated per
// header, since two same-named constexprs in the same namespace collide
// as a redefinition error in any translation unit that includes both.
constexpr double METRES_TO_INCHES = 39.37007874015748;

/// 3D point coordinate in raw SketchUp space.
struct Vertex {
  /// Unique TLV entity ID.
  EntityId id{};
  /// X coordinate in raw model space (Z-up, inches).
  double x{};
  /// Y coordinate in raw model space (Z-up, inches).
  double y{};
  /// Z coordinate in raw model space (Z-up, inches).
  double z{};
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
};

/// Straight line segment connecting two vertices.
struct Edge {
  /// Unique TLV entity ID.
  EntityId id{};
  /// Start vertex ID.
  EntityId v1_id{};
  /// End vertex ID.
  EntityId v2_id{};
  /// Soft edge flag (suppresses edge rendering across coplanar faces).
  bool soft{};
  /// Smooth edge flag (enables vertex normal interpolation).
  bool smooth{};
  /// Hidden edge flag (explicit "Hide" bit on this edge).
  bool hidden{};
  /// SketchUp's own Edge#curve grouping: the id of the Curve this edge belongs to, or nullopt when
  /// it belongs to none. Edges sharing a curve_id were drawn as one continuous multi-segment line
  /// or arc; if the curve is an arc, Definition::arcs has it under the same id.
  std::optional<EntityId> curve_id;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  bool locked{};
  bool casts_shadows{true};
  bool receives_shadows{true};
  ParsedAttrDictionaries attribute_dictionaries;
  /// Name of the layer (tag) the edge is assigned to, resolved like Face::layer; "" when the edge
  /// carries no layer reference. An edge's layer is its own: it can differ from the layers of the
  /// faces it bounds, as on a sky dome whose rim edges sit on its layer.
  std::string layer;
};

/// The analytic arc behind a curve: SketchUp's own ArcCurve.
///
/// A curve SketchUp drew as an arc or a circle is a run of straight edges (Edge::curve_id) and also
/// this exact description. The arc is the set of points center + cos(t) * x_axis + sin(t) * y_axis
/// for t from start_angle to end_angle. For a circle x_axis and y_axis are perpendicular and both
/// of length radius(); an arc scaled non-uniformly keeps its arc identity and stores an affine
/// image of a circle, where they are not (then radius() is the length of x_axis only). Arcs and
/// circles that bound a face are arcs too. Lengths are in the model's units (inches), in the
/// definition's local space, like Vertex::x.
struct ArcCurve {
  Vec3 center{};
  /// Unit normal of the arc's plane.
  Vec3 normal{};
  /// Vector from the centre to the arc's start (length = radius).
  Vec3 x_axis{};
  /// Independent affine y basis (normal x x_axis for an untransformed circle).
  Vec3 y_axis{};
  /// Start parameter in radians.
  double start_angle{};
  /// End parameter in radians. A full circle has end_angle == start_angle in a classic (pre-2021)
  /// file and start_angle + 2 pi in a 2021+ file; is_full_circle() covers both.
  double end_angle{};
  /// Length of x_axis.
  double radius() const;
  bool is_full_circle() const;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
};

/// Oriented edge reference within a face loop.
struct CoEdge {
  /// Target edge ID.
  EntityId edge_id{};
  /// Orientation relative to edge (+1 = same direction, -1 = reversed).
  std::int64_t orientation{};
};

/// Planar polygon bounded by outer and inner (hole) edge loops.
struct Face {
  /// Unique TLV entity ID.
  EntityId id{};
  /// Polygonal loops (loops[0] = outer boundary, loops[1..N] = holes).
  std::vector<std::vector<CoEdge>> loops;
  /// Unit surface normal vector [nx, ny, nz].
  std::optional<Vec3> normal;
  /// Front-face material ID (references SkpModel::materials).
  std::optional<EntityId> material_id;
  /// Back-face material ID (references SkpModel::materials).
  std::optional<EntityId> back_material_id;
  /// Front-face 3x3 row-major UV transform matrix.
  std::optional<std::array<double, 9>> uv_transform;
  /// Back-face 3x3 row-major UV transform matrix.
  std::optional<std::array<double, 9>> uv_transform_back;
  /// The texture is PROJECTED (e.g. the Add Location terrain drape): its
  /// UVs run in the projection plane's frame, not the face frame.
  bool uv_projected{};
  /// Same for the face's back side.
  bool uv_projected_back{};
  /// Whether the face is hidden (SketchUp's "Hide" on this specific face,
  /// not a layer/tag visibility toggle).
  bool hidden{};
  /// Name of the layer (tag) the face is assigned to, or "" when the face carries no explicit
  /// layer reference (default layer).
  std::string layer;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  bool locked{};
  bool casts_shadows{true};
  bool receives_shadows{true};
  ParsedAttrDictionaries attribute_dictionaries;
  OrderedAttributeDictList typed_attribute_dictionaries;
};

/// Organization layer (tag) for model elements.
struct Layer {
  /// Layer name (e.g. "Layer0", "Walls").
  std::string name;
  /// Display color RGB [0..255].
  Color3 color{200, 200, 200};
  /// Whether the layer's visibility is switched off. Only populated for
  /// legacy (pre-2021 MFC) files, where the byte is read directly from the
  /// layer record - modern (VFF) files derive layers from
  /// Layer_<name>-prefixed materials, which carry no visibility data, so
  /// this is always false there.
  bool hidden{};
  /// Named `CAttributeNamed` dictionaries on this `CLayer` (legacy). Empty on VFF,
  /// which has no equivalent slot. Callers own the dictionary names; the reader
  /// does not special-case any of them.
  std::map<std::string, std::map<std::string, std::string>> attribute_dictionaries;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  std::string line_style;
  ParsedAttrDictionaries parsed_dictionaries;
  /// Native records coalesced by the name-keyed layer API, in ascending ID order.
  /// Some files contain multiple Layer0 records. Clients needing native identity
  /// can resolve these without relying on whichever record supplied display fields.
  std::vector<std::uint64_t> persistent_id_aliases;
  OrderedAttributeDictList typed_attribute_dictionaries;
};

/// Embedded texture image data and metadata.
struct Texture {
  /// Original image filename inside the SKP ZIP archive.
  std::string filename;
  /// Horizontal scale factor.
  double width{};
  /// Vertical scale factor.
  double height{};
  /// Raw image file bytes (PNG/JPG/BMP).
  std::optional<ByteBuffer> data;
  /// Save texture image bytes to disk.
  OPENSKP_EXPORT void save(const std::filesystem::path& path) const;
};

/// Surface material properties (color, transparency, texture).
struct Material {
  /// Material name (e.g. "FrontColor", "Layer_Layer0").
  std::string name;
  /// Color channels RGBA [0..255].
  Color4 color{200, 200, 200, 255};
  /// Opacity factor [0.0 = fully transparent, 1.0 = fully opaque].
  double transparency{1.0};
  /// Unique TLV entity ID.
  std::optional<EntityId> id;
  /// Embedded texture reference.
  std::optional<Texture> texture;
  /// Whether material uses colorization.
  bool colorized{};
  /// Colorize mode enum identifier.
  std::int32_t colorize_type{};
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  ParsedAttrDictionaries attribute_dictionaries;
  OrderedAttributeDictList typed_attribute_dictionaries;
};

/// One `<sty:item>` of a style.xml: the raw `<t:variant>` of a style setting.
struct StyleItem {
  /// Variant type attribute: 1 bool, 3/4 int32, 5 ABGR color in older files
  /// (current SketchUp writes colors as type 4), 6 float, 7 double, 13 nested
  /// XML such as the watermark list.
  int type{};
  /// Variant text, trimmed; nested XML is kept verbatim.
  std::string value;
};

/// One watermark of a style (style.xml item 5001, a `<screenimage>`), in
/// file order. The "<MODEL SPACE>" separator entry is not included.
struct StyleWatermark {
  /// Watermark name.
  std::string name;
  /// Raw `<screenimage>` attributes, entity-decoded: e.g. `position`,
  /// `scale`, `alphaScale` (blend), `tiled`, `stretched`, `maintainAR`,
  /// `background`.
  std::map<std::string, std::string> attributes;
  /// Image path as the style names it: relative to the style's folder
  /// ("./2.jpg") or, for the current style, from the ZIP root
  /// ("watermarks/Watermark1.jpg").
  std::string image_path;
  /// Original image file name.
  std::string file_name;
  /// Raw image file bytes, when the ZIP has the entry.
  std::optional<ByteBuffer> image;
};

/// Bundled rendering style settings.
struct Style {
  /// Style name.
  std::string name;
  /// Style description (`desc` attribute).
  std::string description;
  /// Default front face color (item 2002).
  std::optional<Color3> front_color;
  /// Default back face color (item 2003).
  std::optional<Color3> back_color;
  /// Every item of the style.xml, keyed by item id (e.g. 1007 profile
  /// width, 2008 X-ray opacity). Ids are SketchUp's own and undocumented;
  /// callers map the ones they understand.
  std::map<int, StyleItem> items;
  /// Watermarks parsed from item 5001, with their image bytes.
  std::vector<StyleWatermark> watermarks;
  /// Folder of this style in the SKP ZIP ("styles/<folder>/style.xml").
  /// Empty for a classic (SketchUp 2020 and older) file, which has no folders.
  std::string folder;
  /// The model's current style in its list of styles (SketchUp's
  /// `Styles#active_style`).
  bool active{};
  /// Working copy of the current style, folder "<folder>_1": the settings the
  /// model displays, including edits not yet updated into the style. It is
  /// not a style of its own in SketchUp's list.
  bool working_copy{};
  /// On the current style: edited in SketchUp without updating the style, so
  /// the working copy differs from it.
  bool modified{};
};

/// Component or group placement instance within a definition.
struct Instance {
  /// Instance name.
  std::string name;
  /// Reference index to the target definition.
  std::optional<EntityId> ref_idx;
  /// Canonical instance/reference UUID (uppercase, without hyphens).
  std::string guid;
  /// 4x4 column-major affine transformation matrix (16 floats).
  std::vector<double> matrix;
  /// This instance's own explicit layer override, or "" when it has
  /// none. An instance without an explicit override inherits its
  /// *placement's* layer, which can only be resolved once the scene
  /// graph is flattened - see build_scene()'s InstanceNode::layer for
  /// that resolved value.
  std::string layer;
  /// Arbitrary key/value dynamic attributes attached directly to this
  /// instance (SketchUp's Dynamic Components) - a backward-compatible
  /// view of attribute_dictionaries["dynamic_attributes"].
  std::map<std::string, std::string> properties;
  /// Every custom attribute dictionary attached to this instance, keyed
  /// by the dictionary's own declared name - not just the one
  /// SketchUp's own Dynamic Components extension uses. A real instance
  /// routinely carries several at once (a plugin's own dictionary
  /// alongside SketchUp's, or several of the plugin's own).
  /// Unlike `properties`, values keep their real type (`String` /
  /// `Integer` / `Float` / `Null` / a 3-vector / a possibly-nested
  /// `Array`) rather than being stringified - matching Python's
  /// `Instance.attribute_dictionaries`.
  ParsedAttrDictionaries attribute_dictionaries;
  /// Instance material override ID.
  std::optional<EntityId> material_id;
  /// Whether the instance itself is hidden (SketchUp's "Hide" on this
  /// specific component/group placement, not a layer/tag visibility
  /// toggle).
  bool hidden{};
  /// Unique TLV entity ID of the placement itself (the ID SketchUp persists
  /// across sessions, `Sketchup::Entity#persistent_id`). Populated when the
  /// file records one (VFF files and the legacy files that carry one).
  std::optional<EntityId> id;
  bool locked{};
  bool casts_shadows{true};
  bool receives_shadows{true};
  /// True when the classic archive serialized this placement as a `CGroup` rather than
  /// `CComponentInstance`.
  bool is_group{};
  OrderedAttributeDictList typed_attribute_dictionaries;
};

/// Section plane entity.
struct SectionPlane {
  std::array<double, 4> plane{0.0, 0.0, 1.0, 0.0};
  std::string name;
  std::string label;
  bool hidden{false};
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  std::string layer;
  bool active{};
};

/// Text annotation entity.
struct TextEntity {
  std::string text;
  bool hidden{false};
  /// Explicit tag name, or empty for the default tag.
  std::string layer;
  /// Anchor position in owner-local inches; unset when unresolved. For a label
  /// attached to a vertex it is that vertex's position, taken out through the
  /// instances the label reaches it through.
  std::optional<Vec3> point;
  /// The stored leader value read as the label's position, which it is only in
  /// files this library's writer made. Files SketchUp writes hold the leader
  /// there: use `leader` for those.
  std::optional<Vec3> label_point;
  /// The leader as SketchUp stores it (the same stored value as `label_point`),
  /// in inches. With a pushpin leader (leader_type 2) it is the vector from
  /// `point` to the label, in owner-local space. With a view-based leader
  /// (leader_type 1) it is in the camera's frame, x to the right and y up on
  /// screen (z has only been seen zero): the label is at
  /// `point + x * right + y * up` for the camera looking at the model, whatever
  /// its zoom or projection, so the leader keeps its direction on screen as the
  /// view turns. Checked against SketchUp 2027's Text#vector on files it saved
  /// in the 2018 and the current format.
  std::optional<Vec3> leader;
  /// Normalized screen fractions (used when leader_type is zero).
  std::optional<std::array<double, 2>> screen_position;
  int leader_type{2};
  int arrow_type{3};
  bool display_leader{true};
  /// ID of the material painted on the label (`Material::id`), which colors its
  /// text and leader; unset when it has SketchUp's default color.
  std::optional<EntityId> material_id;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
};

/// A linear dimension (SketchUp's Dimension tool).
///
/// The legacy reader recovers free endpoints and vertex attachments in the
/// owning entities. Unresolved attachments remain unset. See `SkpModel::dimensions`
/// for the VFF model-level, world-space list.
struct Dimension {
  /// The displayed text. Empty when the dimension shows its auto-computed
  /// measured value (the caller formats |b - a|).
  std::string text;
  bool hidden{false};
  /// First measured point (x, y, z) in inches in the owning entities' space
  /// (definition-local, or world at the model root), or unset when unresolved.
  std::optional<Vec3> a;
  /// Second measured point.
  std::optional<Vec3> b;
  /// Offset distance (inches) - how far the dimension line sits from the
  /// a-b segment, along the in-plane perpendicular.
  double offset{};
  /// Historical frame field: VFF 5BCF (plane normal), legacy X axis, or unset.
  std::optional<Vec3> plane_x;
  /// Historical frame field: VFF 5BD0 (X axis), legacy plane normal, or unset.
  std::optional<Vec3> normal;
  /// Explicit offset for legacy or VFF dimensions constrained to a plane axis. This
  /// preserves the side of the line independently of endpoint ordering.
  std::optional<Vec3> offset_vector;
  /// Explicit tag name, or empty for the default tag.
  std::string layer;
  /// ID of the material painted on the dimension (`Material::id`), which colors
  /// its text and lines; unset when it has SketchUp's default color.
  std::optional<EntityId> material_id;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  /// Native axis constraint (VFF 5BD1 / legacy axis word): 0 measures `b - a` (aligned), 1 the
  /// plane X axis and 2 the plane Y axis (normal x X), as SketchUp's X/Y/Z dimensions do.
  int axis{};
  /// Unit direction a constrained dimension (`axis` 1 or 2) measures along, resolved from the
  /// native frame in the space of `offset_vector`: its length is |(b - a) . axis_direction|, and
  /// it need not be parallel to `b - a`. Unset for aligned dimensions or an incomplete frame.
  std::optional<Vec3> axis_direction;
};

/// A construction/guide line (SketchUp's Construction Line tool).
/// Legacy `CConstructionLine` and VFF list `9113` → entity `6942` /
/// leaf `6A42` (same 8 doubles).
///
/// Stored internally (and here, unchanged) as a point + normalized
/// direction + two signed distance parameters along that direction
/// marking where the visible segment starts/ends - the same shape
/// `Sketchup::ConstructionLine`'s own `start`/`end`/`direction`
/// properties expose. A parameter magnitude of `1e30` means unbounded
/// in that direction (SketchUp draws this as an infinite guide line
/// through `point`) - `start`/`end` come back unset in that case,
/// matching the real API returning `nil`.
struct ConstructionLine {
  /// A point on the line, in inches (world space) - matches the bounded
  /// case's own `start`, or the anchor point given for an infinite line.
  Vec3 point{0.0, 0.0, 0.0};
  /// The line's normalized direction vector.
  Vec3 direction{1.0, 0.0, 0.0};
  /// The bounded segment's start point, or unset if unbounded in this
  /// direction.
  std::optional<Vec3> start;
  /// The bounded segment's end point, or unset if unbounded.
  std::optional<Vec3> end;
  /// Name of the layer (tag) the guide is assigned to, or "" for the
  /// default layer (Layer0).
  std::string layer;
  /// Whether the guide is hidden (SketchUp's "Hide" on this specific
  /// guide, not a layer/tag visibility toggle).
  bool hidden{};
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  /// Every custom attribute dictionary attached to the guide, keyed by name, with values keeping
  /// their real type.
  ParsedAttrDictionaries attribute_dictionaries;
  /// The same dictionaries in file order with writer-ready values. Classic files only, like the
  /// other entities' typed dictionaries.
  OrderedAttributeDictList typed_attribute_dictionaries;
};

/// A construction/guide point (SketchUp's Construction Point tool).
/// Legacy `CConstructionPoint` and VFF list `9213` → entity `6C42` /
/// leaf `6D42` (3 doubles).
struct ConstructionPoint {
  /// The point's position, in inches (world space).
  Vec3 position{0.0, 0.0, 0.0};
  /// The point the guide was measured from, in inches: where the Tape
  /// Measure started, such as the origin or an edge's endpoint. Zeros for a
  /// point made without one, as by Ruby's `add_cpoint`. VFF only.
  Vec3 from_position{0.0, 0.0, 0.0};
  /// True when SketchUp draws the point with a dashed leader back to
  /// `from_position`, as for a Tape Measure point. VFF only.
  bool display_as_line = false;
  /// Name of the layer (tag) the guide is assigned to, or "" for the
  /// default layer (Layer0).
  std::string layer;
  /// Whether the guide is hidden (SketchUp's "Hide" on this specific
  /// guide, not a layer/tag visibility toggle).
  bool hidden{};
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  /// Every custom attribute dictionary attached to the guide, keyed by name, with values keeping
  /// their real type.
  ParsedAttrDictionaries attribute_dictionaries;
  /// The same dictionaries in file order with writer-ready values. Classic files only, like the
  /// other entities' typed dictionaries.
  OrderedAttributeDictList typed_attribute_dictionaries;
};

/// Bits of `Page::capture_flags`, named after SketchUp's public Ruby API
/// (`Sketchup::Page#use_camera?` and so on).
inline constexpr std::uint32_t PAGE_USE_CAMERA = 0x001u;
inline constexpr std::uint32_t PAGE_USE_RENDERING_OPTIONS = 0x002u;
inline constexpr std::uint32_t PAGE_USE_SHADOW_INFO = 0x004u;
inline constexpr std::uint32_t PAGE_USE_AXES = 0x008u;
inline constexpr std::uint32_t PAGE_USE_HIDDEN =
    0x010u;  // before SketchUp 2020.1: geometry + objects
inline constexpr std::uint32_t PAGE_USE_HIDDEN_LAYERS = 0x020u;
inline constexpr std::uint32_t PAGE_USE_SECTION_PLANES = 0x040u;
inline constexpr std::uint32_t PAGE_USE_HIDDEN_GEOMETRY = 0x080u;
inline constexpr std::uint32_t PAGE_USE_HIDDEN_OBJECTS = 0x100u;

/// Shadow and sun settings (SketchUp's `ShadowInfo`), of the model or of a scene.
struct ShadowInfo {
  bool display_shadows{};
  bool display_north{};
  bool display_on_all_faces{true};
  bool display_on_ground_plane{true};
  bool edges_cast_shadows{};
  /// "Use sun for shading" while shadows are off.
  bool use_sun_for_all_shading{};
  bool daylight_savings{};
  /// Brightness of lit and of shaded surfaces, 0-100.
  std::uint32_t light{80};
  std::uint32_t dark{45};
  /// Location of the model, in degrees; east and north are positive.
  double latitude{};
  double longitude{};
  /// Hours from UTC, without daylight saving.
  double tz_offset{};
  /// Degrees from the green axis (+Y) to north, clockwise seen from above, in [0, 360).
  double north_angle{};
  /// Local date and time as a Unix time: the clock reading taken as if it were UTC.
  std::uint32_t shadow_time{};
  std::string city;
  std::string country;

  bool operator==(const ShadowInfo& o) const {
    return display_shadows == o.display_shadows && display_north == o.display_north &&
           display_on_all_faces == o.display_on_all_faces &&
           display_on_ground_plane == o.display_on_ground_plane &&
           edges_cast_shadows == o.edges_cast_shadows &&
           use_sun_for_all_shading == o.use_sun_for_all_shading &&
           daylight_savings == o.daylight_savings && light == o.light && dark == o.dark &&
           latitude == o.latitude && longitude == o.longitude && tz_offset == o.tz_offset &&
           north_angle == o.north_angle && shadow_time == o.shadow_time && city == o.city &&
           country == o.country;
  }

  bool operator!=(const ShadowInfo& o) const { return !(*this == o); }
};

/// A saved scene (SketchUp's "Scenes" tabs; "pages" in the SDK).
struct Page {
  /// Scene name as shown on its tab.
  std::string name;
  /// Camera position (x, y, z) in inches, or unset.
  std::optional<Vec3> eye;
  /// Point the camera looks at, in inches.
  std::optional<Vec3> target;
  /// Camera up vector.
  std::optional<Vec3> up;
  /// Field of view in degrees (SketchUp default 35).
  double fov{35.0};
  /// True when the scene uses parallel (orthographic) projection; `fov`
  /// still holds the stored perspective angle.
  bool parallel{};
  /// Visible height in inches when `parallel`.
  double ortho_height{};
  /// Names of the layers this scene hides.
  std::vector<std::string> hidden_layers;
  /// Persistent ids of the entities this scene hides (SketchUp's "Hidden Objects" and "Hidden
  /// Geometry" scene properties), in file order: groups and component instances, and edges or
  /// faces a scene hides as geometry. They resolve through Instance::id and the entities'
  /// persistent_id, nested placements included. Empty when the scene saves no hidden objects,
  /// and in a pre-2017 file, which stores no persistent ids. SketchUp 2017 to 2019 files keep
  /// only the model-level entities a scene hides (SketchUp itself reads no more from them).
  std::vector<EntityId> hidden_entity_ids;
  /// The scene selected when the model was saved (at most one).
  bool selected{};
  /// Which properties the scene saves ("Properties to save" in SketchUp's Scenes panel), as the
  /// u32 the file stores, or unset when unknown.
  std::optional<std::uint32_t> capture_flags;
  /// The scene's shadow settings; unset when it doesn't save them (`use_shadow_info()`).
  std::optional<ShadowInfo> shadow_info;

  /// The scene saves its camera ("Camera Location"), `0x001`.
  std::optional<bool> use_camera() const noexcept { return flag_(PAGE_USE_CAMERA); }

  /// The scene saves its style ("Style and Fog"), `0x002`.
  std::optional<bool> use_rendering_options() const noexcept {
    return flag_(PAGE_USE_RENDERING_OPTIONS);
  }

  /// The scene saves its shadows ("Shadow Settings"), `0x004`.
  std::optional<bool> use_shadow_info() const noexcept { return flag_(PAGE_USE_SHADOW_INFO); }

  /// The scene saves the axes ("Axes Location"), `0x008`.
  std::optional<bool> use_axes() const noexcept { return flag_(PAGE_USE_AXES); }

  /// The scene saves which layers it hides ("Visible Tags"), `0x020`.
  std::optional<bool> use_hidden_layers() const noexcept { return flag_(PAGE_USE_HIDDEN_LAYERS); }

  /// The scene saves the active section ("Active Section Planes"), `0x040`.
  std::optional<bool> use_section_planes() const noexcept { return flag_(PAGE_USE_SECTION_PLANES); }

  /// The scene saves which edges and faces it hides ("Hidden Geometry"), `0x080`.
  std::optional<bool> use_hidden_geometry() const noexcept {
    return hidden_(PAGE_USE_HIDDEN_GEOMETRY);
  }

  /// The scene saves which groups and components it hides ("Hidden Objects"), `0x100`.
  std::optional<bool> use_hidden_objects() const noexcept {
    return hidden_(PAGE_USE_HIDDEN_OBJECTS);
  }

  bool operator==(const Page& o) const {
    return name == o.name && eye == o.eye && target == o.target && up == o.up && fov == o.fov &&
           parallel == o.parallel && ortho_height == o.ortho_height &&
           hidden_layers == o.hidden_layers && hidden_entity_ids == o.hidden_entity_ids &&
           selected == o.selected && capture_flags == o.capture_flags &&
           shadow_info == o.shadow_info;
  }

  bool operator!=(const Page& o) const { return !(*this == o); }

 private:
  std::optional<bool> flag_(std::uint32_t bit) const noexcept {
    if (!capture_flags) return std::nullopt;
    return (*capture_flags & bit) != 0u;
  }

  std::optional<bool> hidden_(std::uint32_t bit) const noexcept {
    if (!capture_flags) return std::nullopt;
    if (*capture_flags & (PAGE_USE_HIDDEN_GEOMETRY | PAGE_USE_HIDDEN_OBJECTS)) {
      return (*capture_flags & bit) != 0u;
    }
    return (*capture_flags & PAGE_USE_HIDDEN) != 0u;
  }
};

/// A view camera (VFF `34BC` record), as scenes and the model's current view
/// store it.
struct ViewCamera {
  /// Camera position, in inches.
  Vec3 eye{0.0, 0.0, 1.0};
  /// Point the camera looks at, in inches.
  Vec3 target{0.0, 0.0, 0.0};
  /// Camera up vector.
  Vec3 up{0.0, 0.0, 1.0};
  /// Field of view in degrees (SketchUp default 35).
  double fov{35.0};
  /// True for parallel (orthographic) projection.
  bool parallel{};
  /// Visible height in inches when `parallel`.
  double ortho_height{};
};

/// Camera behind a definition's thumbnail.
struct ThumbnailCamera {
  Vec3 eye{0.0, 0.0, 1.0};
  Vec3 target{0.0, 0.0, 0.0};
  Vec3 up{0.0, 1.0, 0.0};
  double fov_y_deg = 35.0;
  bool perspective = true;
  /// Visible height in inches for parallel projection, independent of eye/target.
  double ortho_height = 1.0;
};

/// One chained run of loose edges: its edges in walk order, the vertex ids
/// along it, and whether it returns to its first vertex (which is then NOT
/// repeated at the end).
struct LooseEdgeRun {
  std::vector<EntityId> edge_ids;
  std::vector<EntityId> vertex_ids;
  bool closed{};

  bool operator==(const LooseEdgeRun& other) const {
    return edge_ids == other.edge_ids && vertex_ids == other.vertex_ids && closed == other.closed;
  }

  bool operator!=(const LooseEdgeRun& other) const { return !(*this == other); }
};

/// Reusable geometry container (component definition or group).
struct Definition {
  /// Unique TLV entity ID.
  EntityId id{};
  /// Canonical UUID identifier (uppercase, without hyphens) in classic and VFF files.
  std::string guid;
  /// Definition name.
  std::string name;
  /// Vertices in local definition space.
  std::map<EntityId, Vertex> vertices;
  /// Edges in local definition space.
  std::map<EntityId, Edge> edges;
  /// Faces in local definition space.
  std::map<EntityId, Face> faces;
  /// Child component/group instances placed inside this definition.
  std::vector<Instance> instances;
  /// Section planes placed inside this definition.
  std::vector<SectionPlane> section_planes;
  /// Text annotations placed inside this definition.
  std::vector<TextEntity> texts;
  /// Dimensions placed inside this definition.
  std::vector<Dimension> dimensions;
  /// Construction/guide lines placed inside this definition.
  std::vector<ConstructionLine> construction_lines;
  /// Construction/guide points placed inside this definition.
  std::vector<ConstructionPoint> construction_points;
  /// Always faces camera behavior flag.
  bool always_faces_camera{};
  /// Shadows face sun behavior flag.
  bool shadows_face_sun{};
  /// The analytic arc of every curve that is one, keyed by curve id - the Edge::curve_id of the
  /// edges that form it. A curve that is not an arc (a freehand or polygon curve) has no entry.
  std::map<EntityId, ArcCurve> arcs;
  /// Image entity flag.
  bool is_image{};
  /// True when SketchUp made this definition for a group rather than a component
  /// (what its own API reports as SUComponentType_Group). Groups and component
  /// instances are both Instance placements of a Definition; this is the only thing
  /// that tells them apart. It comes from the file itself - the definition kind in a
  /// 2021+ file, a flag in the definition record in an older one - not from how often
  /// the definition is placed.
  bool is_group{};
  /// Native definition attribute dictionaries from VFF and classic pre-2021 files, preserving
  /// booleans, nil and arrays.
  ParsedAttrDictionaries parsed_dictionaries;
  /// Native persistent ID; zero when absent. Legacy archive slots are not persistent IDs.
  std::uint64_t persistent_id{};
  std::string description;
  std::string path;
  std::uint32_t load_time{};
  bool hidden{};
  std::optional<ThumbnailCamera> thumbnail_camera;
  /// Whether the file explicitly supplied component/group type information.
  bool type_known{};
  /// Native scale-grip suppression bits: X, Y, Z, XZ, YZ, XY, XYZ (bits 0-6).
  std::uint32_t no_scale_mask{};
  OrderedAttributeDictList typed_attribute_dictionaries;

  /// Groups this definition's loose edges (edges no face uses) into ordered
  /// polyline runs using SketchUp's own Edge#curve (Edge::curve_id) grouping.
  OPENSKP_EXPORT std::vector<LooseEdgeRun> loose_edge_runs() const;
};

/// Free-function form of Definition::loose_edge_runs().
OPENSKP_EXPORT std::vector<LooseEdgeRun> loose_edge_runs(const Definition& definition);

/// How the model shows lengths: SketchUp's Model Info > Units, stored as the "UnitsOptions"
/// options provider. The values are SketchUp's own numbers, unchecked.
struct UnitsOptions {
  /// 0 inches, 1 feet, 2 millimeters, 3 centimeters, 4 meters, 5 yards.
  int length_unit{};
  /// 0 decimal, 1 architectural (feet and fractional inches), 2 engineering (decimal feet),
  /// 3 fractional (fractional inches). Architectural, engineering and fractional models keep
  /// length_unit 0.
  int length_format{};
  /// The digits after the decimal point for the decimal and engineering formats. For the
  /// architectural and fractional formats the smallest fraction of an inch shown is
  /// 1 / 2^length_precision, so 4 is 1/16".
  int length_precision{};
};

/// Top-level model container holding all definitions, layers, materials, and styles.
class OPENSKP_EXPORT SkpModel {
 public:
  /// SketchUp version string (e.g. "{25.0.575}").
  std::string version{"unknown"};
  /// The model's unit-system string (e.g. "Millimeter"), read from
  /// meta/meta.dat in modern (VFF) files. Unset for legacy (pre-2021 MFC)
  /// files, which carry no equivalent container, or when the tag isn't
  /// found.
  std::optional<std::string> units;
  /// The length unit, format and precision of Model Info > Units, from files of either format.
  /// Unset when the file doesn't hold all three.
  std::optional<UnitsOptions> units_options;
  /// Geometry definitions map keyed by numeric entity ID.
  std::map<EntityId, Definition> definitions;
  /// Model layers.
  std::vector<Layer> layers;
  /// The file's saved scenes, from VFF files and from classic pre-2021 files.
  std::vector<Page> pages;
  /// The view the model was saved with (VFF `FA01` > `34BC`; in a classic
  /// pre-2021 file, the document prefix's `CCamera`). SketchUp reopens
  /// the file at this view whichever scene is selected, even when the scene
  /// was not updated.
  std::optional<ViewCamera> camera;
  /// The model's current shadow and sun settings, from files of either format. Unset when the
  /// file's record can't be read. `display_shadows` stays false for files of SketchUp 3.
  std::optional<ShadowInfo> shadow_info;
  /// How many top-level entities of a classic (pre-2021) file the reader
  /// couldn't read. It keeps what it read before the first root record it
  /// can't parse and drops that record and everything after it, so a nonzero
  /// count means the model lost geometry, components, groups, text or
  /// dimensions. Phantom entries the root count includes but the file never
  /// writes are not counted. Always 0 for VFF files.
  std::size_t unread_root_entities{};
  /// All VFF linear dimensions with world-space endpoints (compatibility view).
  /// Both VFF and legacy also expose owner-local geometry and drawing properties
  /// through `root().dimensions` and `Definition::dimensions`.
  std::vector<Dimension> dimensions;
  /// Model materials sequence.
  std::deque<Material> materials;
  /// Model rendering styles.
  std::vector<Style> styles;
  /// The colour SketchUp shows on the front side of a face with no paint on
  /// that side, `(r, g, b)` 0-255: the model's current rendering options, which
  /// is what SketchUp displays even when the style was changed and not saved
  /// (so it can differ from every entry in `styles`). Read from 2021+ files and
  /// from classic files of SketchUp 4 to 2020; unset when the file does not
  /// give it (SketchUp 3).
  std::optional<Color3> face_front_color;
  /// The same for the back side of a face.
  std::optional<Color3> face_back_color;
  /// Whether SketchUp's "Color by Tag" (`DisplayColorByLayer`) style setting is
  /// enabled in the model's active rendering options. Read from 2021+ files and
  /// from classic files of SketchUp 4 to 2020; `false` when off or when the
  /// file does not give it (SketchUp 3).
  bool color_by_tag{false};
  /// Every attribute dictionary attached to the model itself (Ruby's
  /// `Sketchup::Model#attribute_dictionaries`), keyed by the dictionary's
  /// own declared name - where extensions typically persist model-wide
  /// settings. Values keep their native types, same as
  /// `Instance::attribute_dictionaries`. Populated for both modern (VFF) and
  /// classic (pre-2021 MFC) files, and shared on `root().parsed_dictionaries`.
  ParsedAttrDictionaries attribute_dictionaries;
  OrderedAttributeDictList typed_attribute_dictionaries;

  /// Access the implicit root model definition.
  Definition& root() noexcept;
  /// Access the implicit root model definition (const).
  const Definition& root() const noexcept;

  /// Look up a material by its TLV entity ID.
  Material* material_by_id(EntityId id) noexcept;
  /// Look up a material by its TLV entity ID (const).
  const Material* material_by_id(EntityId id) const noexcept;

  /// Enumerate all materials keyed by their TLV entity ID.
  std::map<EntityId, Material*> materials_by_id();
  /// Enumerate all materials keyed by their TLV entity ID (const).
  std::map<EntityId, const Material*> materials_by_id() const;

 private:
  Definition root_{0, "ROOT", "ROOT_MODEL"};
  std::unordered_map<EntityId, std::size_t> material_indices_;
  friend SkpModel build_model(struct RawParsed&&, const ParseOptions&);
};
}  // namespace openskp
