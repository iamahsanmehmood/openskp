#pragma once

/// \file create.hpp
/// Create new legacy-format (v17) `.skp` files from scratch.
///
/// This is a C++ port of `openskp.create` (packages/python/src/openskp/create.py) - a genuine,
/// from-scratch binary writer for the same MFC `CArchive` object-stream format \ref legacy.cpp
/// reads, built by inverting that reader's own, already-proven decoding logic (the class-ref/
/// back-ref protocol, entity preambles, drawbase records), then validated against the Python
/// port's own SketchUp-SDK-cross-checked output. No SketchUp SDK is called at runtime; this
/// module never links against or shells out to any proprietary library.
///
/// **Scope (matches the Python writer this ports):** faces built directly from vertex
/// coordinates, sharing vertices/edges automatically wherever coordinates coincide exactly;
/// solid-color and PNG/JPEG-textured materials; named layers; reusable component definitions
/// with multiple positioned instances; groups (self-placing, structurally almost identical to a
/// component instance); nested definitions and nested group instances (built inside another
/// definition's own body via `ComponentDefinitionBuilder::add_instance` /
/// `add_group_instance` - a nested group can't be declared inline the way `SkpBuilder::
/// add_group` is at the root level, since this format has no way to embed one definition's
/// declaration inside another's); per-instance rotation (axis+angle convenience) and hidden
/// state; explicit per-side texture positioning (`FaceOptions::front_uv`/`back_uv`) on a face of
/// any orientation; custom attribute dictionaries on definitions/instances/faces/groups/layers
/// (the same mechanism SketchUp's own "dynamic component" attributes use - a group only pays for
/// a real attribute container when it actually has one, unlike a component instance, which always
/// carries a real, if often empty, one); real, editable-by-radius
/// `CArcCurve` circles/arcs (`add_circle`/`add_arc`) and freeform `CCurve` polylines
/// (`add_polyline`); faces with one or more holes; `auto_triangulate` fan-splitting a
/// non-coplanar polygon into real, always-planar triangles instead of raising (mirrors real
/// SketchUp's own UI behavior for a not-quite-flat quad).
///
/// Coordinates are in **inches** - SketchUp's own native internal unit for this era of the
/// format. Converting from another unit is the caller's responsibility.
///
/// Every file opens to OpenSKP's default perspective three-quarter start view (`eye = (90, -120,
/// 80)`, `target = (0, 0, 0)`, `fov = 35` degrees) and the `"OpenSKP Default"` style (plain white
/// background, neutral front/back face shading, sky and ground disabled).
///
/// This module only ever builds a brand-new file starting from the empty classic v17 document
/// synthesized in code by `src/blank_document.hpp` - it has no notion of an existing input file at
/// all (real SketchUp re-serializes the whole document on every save, so there is no stable
/// "original bytes + appended bytes" structure to target). \ref edit.hpp builds on top of this
/// module and the legacy reader to load an *existing* legacy file by fully parsing it and
/// replaying its content back through this module's own API - see that header's docstring for the
/// exact scope and gaps.
///
/// **Empty-document construction.** `openskp::detail::build_blank_v17()` in
/// `src/blank_document.hpp` constructs the entire classic SketchUp 2017 empty document field by
/// field in C++ and returns both its serialized bytes and every named splice offset, option
/// offset, length, and MFC store-map slot needed by `create.cpp`. No SketchUp-written file or byte
/// blob is bundled.

#include <array>
#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <variant>
#include <vector>

#include <openskp/export.hpp>
#include <openskp/model.hpp>

namespace openskp {

/// Raised when a `.skp` file cannot be constructed by `SkpBuilder`/`ComponentDefinitionBuilder`.
class OPENSKP_EXPORT SkpWriteError : public std::runtime_error {
 public:
  explicit SkpWriteError(const std::string& message) : std::runtime_error(message) {}
};

/// A 3D point (x, y, z) in inches - SketchUp's native unit for this format era.
using Point3 = std::array<double, 3>;

/// Row-major 3x3 transform matrix (rotation/scale) - same convention `InstanceOptions::
/// matrix3x3` and `GroupOptions::matrix3x3` use.
using Matrix3x3 = std::array<double, 9>;

/// A rotation given as (axis, angle_radians), right-hand rule - axis need not be a unit vector.
/// An alternative to hand-deriving `Matrix3x3` for the common case of a pure rotation.
using Rotation = std::pair<Point3, double>;

/// One (world point, (u, v)) correspondence for explicit texture positioning.
using UvPoint = std::pair<Point3, std::array<double, 2>>;

/// Exactly 3 `UvPoint` correspondences - the minimum that fully determines an affine UV mapping
/// (scale/rotation/shear/translation, no perspective) - see `FaceOptions::front_uv`/`back_uv`.
using UvCorrespondence = std::vector<UvPoint>;

/// A named dictionary of custom key/value metadata, attached to a definition/instance/face via
/// each of their `attributes`/`attribute_dict_name` options - the same mechanism SketchUp's own
/// "dynamic component" attributes use.
using AttributeDict = std::map<std::string, AttributeValue>;
/// An ordered sequence of `(dict_name, entries)` attribute dictionaries attached to an entity.
using AttributeDictList = std::vector<std::pair<std::string, AttributeDict>>;

class ComponentDefinitionBuilder;

/// Options for `add_construction_line` / `add_construction_point` on `SkpBuilder` and
/// `ComponentDefinitionBuilder`.
struct GuideOptions {
  /// Layer slot (from `add_layer`); unset = default (Layer0).
  std::optional<int> layer;
  /// Hides the guide itself (SketchUp's "Hide" on this specific guide).
  bool hidden = false;
  /// Custom key/value metadata attached to this guide, under a dictionary named
  /// `attribute_dict_name`.
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  /// Named dictionaries; when nonempty, take precedence over attributes.
  std::map<std::string, AttributeDict> dictionaries;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Drawing properties for linear dimensions.
struct DimensionOptions {
  /// Layer slot (from add_layer); unset = Layer0.
  std::optional<int> layer;
  bool hidden = false;
  /// Text shown instead of the measured length (SketchUp's Dimension#text); empty = the
  /// auto-computed measurement.
  std::string text;
  /// Direction the dimension measures along, like SketchUp's X/Y/Z dimensions; unset = p2 - p1.
  /// Written as the native frame X axis with the plane-X constraint, so the dimension line runs
  /// this way and shows the span's component along it. Needs an offset vector; only the offset's
  /// component perpendicular to this axis places the line.
  std::optional<Point3> measure_axis;
};

/// Drawing properties for section planes.
struct SectionPlaneOptions {
  /// Layer slot (from add_layer); unset = Layer0.
  std::optional<int> layer;
  bool hidden = false;
  bool locked = false;
};

/// Text placement and drawing properties; point/leader are in owner-local inches.
struct TextOptions {
  std::optional<int> layer;
  bool hidden = false;
  /// Zero with no screen position writes model text with a hidden leader (native type 2).
  int leader_type = 2;
  int arrow_type = 3;
  /// Normalized screen fractions for screen text; overrides the leader type.
  std::optional<std::array<double, 2>> screen_position;
  /// Hide the leader without turning owner-local text into screen text.
  bool display_leader = true;
};

/// Options for `SkpBuilder::add_face` / `ComponentDefinitionBuilder::add_face`.
struct FaceOptions {
  /// Front-side material slot (from `add_material`/`add_texture_material`); unset = default.
  std::optional<int> material;
  /// Layer slot (from `add_layer`); unset = default (Layer0).
  std::optional<int> layer;
  /// Back-side material slot; unset = default.
  std::optional<int> back_material;
  /// Hides the face itself (SketchUp's "Hide" on this specific face).
  bool hidden = false;
  /// Applied to any edge NEWLY declared by this call (not one already shared with a previous
  /// face, which keeps whatever flags it was first declared with).
  bool soft_edges = false;
  bool smooth_edges = false;
  bool hidden_edges = false;
  /// Explicit front-side texture positioning - exactly 3 (point, (u, v)) correspondences -
  /// instead of the default planar projection. Works on a face of any orientation.
  std::optional<UvCorrespondence> front_uv;
  std::optional<UvCorrespondence> back_uv;
  /// Custom key/value metadata attached to this face, under a dictionary named
  /// `attribute_dict_name`.
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  /// If `points` is not coplanar, fan-triangulate from `points[0]` into real, always-planar
  /// triangles (2 for a quad) instead of raising - mirrors real SketchUp's own UI behavior for a
  /// not-quite-flat polygon. Each triangle gets its own copy of `attributes`. Not compatible with
  /// `front_uv`/`back_uv` or `holes`. Already-planar input is written as a single face either
  /// way - this only changes behavior for input that would otherwise be rejected.
  bool auto_triangulate = false;
  /// Independent closed polygons cut out of the face (e.g. a window in a wall). Pass a hole
  /// wound either way: it is saved wound opposite to the outer boundary, as SketchUp saves it.
  /// Every hole's points must lie on the same plane as the outer boundary. Not combined with
  /// `auto_triangulate`.
  std::vector<std::vector<Point3>> holes;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  /// Named dictionaries; when nonempty, take precedence over attributes.
  std::map<std::string, AttributeDict> dictionaries;
  /// Ordered sequence of named attribute dictionaries attached to this face (mutually exclusive
  /// with `attributes`).
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_circle` / `ComponentDefinitionBuilder::add_circle`.
struct CircleOptions {
  /// Tessellation segment count (3-255); matches SketchUp's own circle tool default of 24.
  int num_segments = 24;
  std::optional<int> material;
  std::optional<int> layer;
  std::optional<int> back_material;
  bool hidden = false;
  std::optional<UvCorrespondence> front_uv;
  std::optional<UvCorrespondence> back_uv;
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  /// Optional zero-angle reference direction in the arc plane.
  std::optional<Point3> xaxis;
  /// Optional original tessellation, preserving edited/rounded vertex positions.
  /// Circle: num_segments points; arc: num_segments + 1 points in curve order.
  std::vector<Point3> vertices;
  /// Optional in-plane y basis, multiplied by radius. Defaults to normal cross the
  /// normalized xaxis. Its length, shear and handedness are preserved, allowing
  /// affine circles/ellipses and reflected arcs without losing analytic metadata.
  std::optional<Point3> yaxis;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_arc` / `ComponentDefinitionBuilder::add_arc`.
struct ArcOptions {
  int num_segments = 24;
  bool hidden_edges = false;
  bool soft_edges = false;
  bool smooth_edges = false;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  /// Optional zero-angle reference direction in the arc plane.
  std::optional<Point3> xaxis;
  /// Optional original tessellation, preserving edited/rounded vertex positions.
  /// Circle: num_segments points; arc: num_segments + 1 points in curve order.
  std::vector<Point3> vertices;
  /// Optional in-plane y basis, multiplied by radius. Defaults to normal cross the
  /// normalized xaxis. Its length, shear and handedness are preserved, allowing
  /// affine circles/ellipses and reflected arcs without losing analytic metadata.
  std::optional<Point3> yaxis;
};

/// Options for `SkpBuilder::add_polyline` / `ComponentDefinitionBuilder::add_polyline`.
struct PolylineOptions {
  /// Also connects the last point back to the first.
  bool closed = false;
  /// Layer slot (from add_layer) for every edge of the polyline; unset = Layer0.
  std::optional<int> layer;
  bool hidden_edges = false;
  bool soft_edges = false;
  bool smooth_edges = false;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  std::map<std::string, AttributeDict> dictionaries;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_component_definition`.
struct DefinitionOptions {
  /// Custom key/value metadata attached to the definition itself, under a dictionary named
  /// `attribute_dict_name`.
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  /// Canonical UUID: 32 hex digits or 8-4-4-4-12, case-insensitive. Empty creates a new identity.
  /// Invalid non-empty values throw SkpWriteError before the definition is added.
  std::string guid;
  /// Named dictionaries; when nonempty, take precedence over attributes.
  std::map<std::string, AttributeDict> dictionaries;
  std::string description;
  std::string path;
  std::uint32_t load_time = 0;
  bool hidden = false;
  bool always_faces_camera = false;
  bool shadows_face_sun = false;
  std::optional<ThumbnailCamera> thumbnail_camera;
  bool is_group = false;
  /// Native scale-grip suppression mask; unknown bits are preserved.
  std::uint32_t no_scale_mask = 0;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_material`.
struct MaterialOptions {
  std::optional<double> opacity;
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_texture_material`.
struct TextureMaterialOptions {
  /// Material paint/tint RGB. Opacity and colorization are stored separately below.
  Color3 color{255, 255, 255};
  /// Opacity factor (1 = opaque), as in `Material::transparency`. Written through the CMaterial
  /// opacity flag.
  double transparency = 1.0;
  bool colorized = false;
  /// SketchUp `Material#colorize_type` (`COLORIZE_SHIFT=0`, `COLORIZE_TINT=1`).
  /// Second u32 of the CMaterial extra blob; the first u32 is the material type.
  std::int32_t colorize_type = 0;
  /// Texture tile size in inches (`Sketchup::Texture#width` / `height`).
  double width = 1.0;
  /// Texture tile height in inches. Unset is 1 inch, like `width`.
  std::optional<double> height;
  /// Stored `CTexture` path. Empty = the file name of the image passed to
  /// `add_texture_material`, without its folder.
  std::string filename;
  /// Explicit stored `CTexture` path override (including `""`) for `add_texture_material_bytes`.
  std::optional<std::string> stored_filename;
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_layer`.
struct LayerOptions {
  /// This layer's own display color; unset keeps the previous all-zero-byte default.
  std::optional<Color4> color;
  /// Sets the layer's own visibility (SketchUp's layer-panel checkbox).
  bool hidden = false;
  /// Named `CAttributeNamed` dictionaries written onto this `CLayer`. Callers own
  /// the dictionary names; the writer does not reserve any.
  std::map<std::string, AttributeDict> extra_dictionaries;
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_instance` / `ComponentDefinitionBuilder::add_instance`.
struct InstanceOptions {
  std::optional<std::string> name;
  Point3 translation{0.0, 0.0, 0.0};
  /// Row-major 3x3 rotation/scale matrix (identity if unset). Pass at most one of `matrix3x3`/
  /// `rotation`.
  std::optional<Matrix3x3> matrix3x3;
  std::optional<Rotation> rotation;
  /// Applied to the instance itself (not its contents).
  std::optional<int> material;
  std::optional<int> layer;
  /// Custom key/value metadata attached to this instance specifically (as opposed to its
  /// definition), under a dictionary named `attribute_dict_name`.
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  /// Hides this specific placement (SketchUp's "Hide" on the instance) - its contents still
  /// exist in the file, just not shown by default.
  bool hidden = false;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_group`.
struct GroupOptions {
  /// Defaults to "Group" if unset.
  std::optional<std::string> name;
  Point3 translation{0.0, 0.0, 0.0};
  std::optional<Matrix3x3> matrix3x3;
  std::optional<Rotation> rotation;
  std::optional<int> material;
  std::optional<int> layer;
  /// Custom key/value metadata attached to this group, under a dictionary named
  /// `attribute_dict_name`. A group only gets a real attribute container when this is
  /// non-empty - matching `FaceOptions::attributes`' own conditional pattern (openskp#261).
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  bool hidden = false;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `ComponentDefinitionBuilder::add_group_instance`. Same shape as `GroupOptions`.
struct GroupInstanceOptions {
  std::optional<std::string> name;
  Point3 translation{0.0, 0.0, 0.0};
  std::optional<Matrix3x3> matrix3x3;
  std::optional<Rotation> rotation;
  std::optional<int> material;
  std::optional<int> layer;
  AttributeDict attributes;
  std::string attribute_dict_name = "attributes";
  bool hidden = false;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  AttributeDictList attribute_dicts;
  OrderedAttributeDictList ordered_attribute_dicts;
};

/// Options for `SkpBuilder::add_image`.
struct ImageOptions {
  Point3 translation{0.0, 0.0, 0.0};
  /// Row-major 3x3 rotation/scale matrix (identity if unset). Pass at most one of `matrix3x3`/
  /// `rotation`.
  std::optional<Matrix3x3> matrix3x3;
  std::optional<Rotation> rotation;
  std::optional<int> layer;
  bool hidden = false;
  bool locked = false;
  bool casts_shadows = true;
  bool receives_shadows = true;
  /// Stored `CTexture` path. Unset = the image file path passed to `add_image`.
  std::optional<std::string> filename;
};

/// Accumulates one component/group definition's geometry. Construct via
/// `SkpBuilder::add_component_definition` or `SkpBuilder::add_group`, not directly.
///
/// The Python port this mirrors uses a `with` context manager: geometry is added between
/// `add_component_definition(...)` and the `with` block's exit, which both finalizes the
/// definition's entity count and (for a group) places it. C++ has no directly equivalent
/// language construct, so this class exposes that same two-phase lifecycle explicitly via
/// `close()`: add geometry/instances, then call `close()` exactly once before the definition can
/// be placed (`SkpBuilder::add_instance`) or the file finalized (`SkpBuilder::to_bytes`/`save`,
/// which close it implicitly if you forget - see their own docs). Every mutating method throws
/// `SkpWriteError` if called after `close()`.
///
/// \code
/// auto& chair = builder->add_component_definition("Chair");
/// chair.add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
/// chair.close();
/// builder->add_instance(chair, {.translation = {100, 0, 0}});
/// \endcode
class OPENSKP_EXPORT ComponentDefinitionBuilder {
 public:
  ~ComponentDefinitionBuilder();
  ComponentDefinitionBuilder(const ComponentDefinitionBuilder&) = delete;
  ComponentDefinitionBuilder& operator=(const ComponentDefinitionBuilder&) = delete;
  ComponentDefinitionBuilder(ComponentDefinitionBuilder&&) = delete;
  ComponentDefinitionBuilder& operator=(ComponentDefinitionBuilder&&) = delete;

  /// This definition's own name.
  const std::string& name() const noexcept;
  /// True once `close()` has been called - no further geometry/instances may be added.
  bool closed() const noexcept;
  /// This definition's own archive slot number. Not normally needed directly - `add_instance`/
  /// `add_group_instance` take the `ComponentDefinitionBuilder` itself - but exposed for parity
  /// with the Python port's public `.slot` attribute.
  int slot() const noexcept;

  /// Add one planar face to this definition - same behavior as `SkpBuilder::add_face`, except
  /// vertices/edges are shared only within this definition, never with the root model or other
  /// definitions.
  void add_face(const std::vector<Point3>& points, const FaceOptions& options = {});
  /// Add one circular face - same behavior as `SkpBuilder::add_circle`.
  void add_circle(Point3 center, Point3 normal, double radius, const CircleOptions& options = {});
  /// Add one partial (open) arc - same behavior as `SkpBuilder::add_arc`.
  void add_arc(Point3 center, Point3 normal, double radius, double start_angle, double end_angle,
               const ArcOptions& options = {});
  /// Add one freeform polyline curve - same behavior as `SkpBuilder::add_polyline`.
  void add_polyline(const std::vector<Point3>& points, const PolylineOptions& options = {});

  /// Add a free linear dimension - same behavior as `SkpBuilder::add_dimension`.
  void add_dimension(Point3 p1, Point3 p2, double offset = 10.0);
  /// Place the line using an offset vector (inches, in the same space as the endpoints).
  /// Its component perpendicular to p1->p2 determines the plane and side of the line.
  /// Coordinates must be finite and endpoints distinct. Zero offset is supported.
  void add_dimension(Point3 p1, Point3 p2, Point3 offset_vector);
  void add_dimension(Point3 p1, Point3 p2, Point3 offset_vector, const DimensionOptions& options);

  /// Add owner-local leader or screen text, with optional tag and hidden state.
  void add_text(const std::string& text, Point3 point, Point3 leader,
                const TextOptions& options = {});
  /// Add a construction/guide line - same behavior as `SkpBuilder::add_construction_line`
  /// (coordinates are definition-local inches, like `add_face`).
  void add_construction_line(Point3 point, std::optional<Point3> point2 = std::nullopt,
                             std::optional<Point3> direction = std::nullopt,
                             const GuideOptions& options = {});
  /// Add a construction/guide point - same behavior as `SkpBuilder::add_construction_point`
  /// (coordinates are definition-local inches, like `add_face`).
  void add_construction_point(Point3 position, const GuideOptions& options = {});
  /// Raw normalized guide parameters, including half-bounded guides.
  void add_construction_line(Point3 point, Point3 direction, double start_param, double end_param,
                             const GuideOptions& options = {});
  /// Add a section plane inside this component definition.
  void add_section_plane(Point3 point, Point3 normal, const SectionPlaneOptions& options = {});

  /// Place one instance of another, already-closed component definition inside this one - the
  /// same nesting real SketchUp supports (an assembly definition containing instances of its own
  /// sub-part definitions). `definition` must come from the same `SkpBuilder`, must already be
  /// closed, and must not be `*this` (this format's definitions are strictly ordered - a
  /// definition can only nest others fully built strictly before it was opened, which also rules
  /// out cycles).
  void add_instance(const ComponentDefinitionBuilder& definition,
                    const InstanceOptions& options = {});
  /// Place `definition` inside this one as a *group* (`CGroup`) rather than a component
  /// instance - otherwise identical to `add_instance`, including the same already-closed/
  /// same-builder/no-self-reference requirements. A nested group can't be declared inline (this
  /// format has no way to embed one definition's declaration inside another's) - build its
  /// geometry with a normal `add_component_definition` first, then place it here.
  void add_group_instance(const ComponentDefinitionBuilder& definition,
                          const GroupInstanceOptions& options = {});

  /// Finalize this definition: patches its entity count, writes its tail (GUID/name/thumbnail),
  /// and - if this definition was started via `SkpBuilder::add_group` - places it immediately at
  /// its group translation/matrix. Throws `SkpWriteError` if this definition has no geometry, or
  /// if it is already closed.
  void close();

 private:
  friend class SkpBuilder;
  struct Impl;
  explicit ComponentDefinitionBuilder(std::unique_ptr<Impl> impl);
  /// Throws if this definition is already closed - shared by every add_*
  /// method below. A member function (not a free function) specifically so
  /// it can name the private nested `Impl` type in its own signature -
  /// only SkpBuilder and ComponentDefinitionBuilder itself have that
  /// access, and a free function doesn't inherit either friendship even
  /// when every one of its callers already has it.
  void check_writable(const std::string& action) const;
  std::unique_ptr<Impl> impl_;
};

/// Display settings supported by the legacy document scaffold.
struct DocumentOptions {
  /// Native UnitsOptions values: inches=0, feet=1, mm=2, cm=3, metres=4, yards=5.
  int length_unit = 0;
  int length_precision = 3;
  /// Native style item IDs and scalar values (colors are packed ABGR uint32 values).
  /// Only items present in the bundled legacy style are updated; newer items are ignored.
  std::map<int, double> style_items;
  /// Reserve IDs below this bound for imported entities; configure before adding content.
  std::uint64_t next_persistent_id = 0;
  /// Root model behavior, used when a file is loaded as a component.
  std::uint32_t no_scale_mask = 0;
  /// Shadow and sun settings; unset keeps the blank document's (shadows off, no location).
  std::optional<ShadowInfo> shadow_info;
};

/// Active model camera configuration for `SkpBuilder::set_camera`.
struct CameraOptions {
  /// Camera position in inches.
  Point3 eye{100.0, -100.0, 100.0};
  /// Point the camera looks at, in inches.
  Point3 target{0.0, 0.0, 0.0};
  /// Camera up vector; unset computes world Z made orthogonal to the view direction (+Y when
  /// looking straight down).
  std::optional<Point3> up;
  /// `false` for a parallel (orthographic) projection.
  bool perspective = true;
  /// Vertical field of view in degrees (0 < fov < 180), used for perspective views.
  double fov = 35.0;
  /// Visible height in inches (> 0), used for parallel (orthographic) views.
  double ortho_height = 200.0;
};

/// Scene (page tab) configuration for `SkpBuilder::add_scene`.
struct SceneOptions {
  /// Camera position in inches.
  Point3 eye{100.0, -100.0, 100.0};
  /// Point the camera looks at, in inches.
  Point3 target{0.0, 0.0, 0.0};
  /// Camera up vector; unset computes world Z made orthogonal to the view direction (+Y when
  /// looking straight down).
  std::optional<Point3> up;
  /// `false` for a parallel (orthographic) projection.
  bool perspective = true;
  /// Vertical field of view in degrees (0 < fov < 180), used for perspective views.
  double fov = 35.0;
  /// Visible height in inches (> 0), used for parallel (orthographic) views.
  double ortho_height = 200.0;
  /// Layer handles (from `add_layer`) hidden when this scene is active.
  std::vector<int> hidden_layers;
  /// The scene's shadow and sun settings; unset uses the model's.
  std::optional<ShadowInfo> shadow_info;
};

/// Accumulates geometry and writes it into a new legacy-format (v17) `.skp` file. Construct via
/// `create()`, not directly.
class OPENSKP_EXPORT SkpBuilder {
 public:
  SkpBuilder();
  ~SkpBuilder();
  SkpBuilder(const SkpBuilder&) = delete;
  SkpBuilder& operator=(const SkpBuilder&) = delete;
  SkpBuilder(SkpBuilder&&) = delete;
  SkpBuilder& operator=(SkpBuilder&&) = delete;

  /// Set decimal display units and basic working/saved style values without scaling geometry.
  void set_document_options(const DocumentOptions& options);
  /// Set the native identity of the next entity of this archive class. Zero allocates.
  /// Configure DocumentOptions::next_persistent_id first, above every preserved ID.
  /// IDs must be unique across entity classes. Structural records are allocated separately.
  void set_next_persistent_id(const std::string& entity_class, std::uint64_t id);
  /// Replace the current owner's vertex/edge identity map. Edge endpoints must be
  /// lexicographically sorted. Exact positions are used; no coordinate welding occurs.
  void set_geometry_persistent_ids(const std::map<Point3, std::uint64_t>& vertices,
                                   const std::map<std::pair<Point3, Point3>, std::uint64_t>& edges);

  /// Set the file/model UUID (also its identity when imported as a component).
  /// Accepts 32 hex digits or 8-4-4-4-12, case-insensitive; invalid values throw SkpWriteError.
  /// Empty generates a new UUID. By default each builder gets its own UUID, stable across writes.
  void set_guid(const std::string& guid);

  /// Set the model's active camera (replaces the blank document's default view on open).
  void set_camera(const CameraOptions& options);

  /// Add a named SketchUp scene tab (`CViewPage`) with a camera and hidden layer handles.
  /// Scenes keep the order they were added in, with the first scene selected.
  void add_scene(const std::string& name, const SceneOptions& options = {});

  /// Every material registered so far, by name - populated by `add_material`/
  /// `add_texture_material` as a side effect (they already de-dupe by name through this same
  /// map), not something a caller needs to maintain separately.
  std::map<std::string, int> materials_by_name;
  /// Every layer registered so far, by name - same pattern as `materials_by_name`.
  std::map<std::string, int> layers_by_name;

  /// Register a solid-color material and return a handle to pass as `FaceOptions::material`.
  /// `rgba` channels are 0-255. Calling this again with a name already registered returns the
  /// same handle rather than creating a duplicate material.
  ///
  /// All materials must be added before the first `add_face` call - the geometry section's slot
  /// numbering is fixed once writing begins, and depends on the final material count. They must
  /// also come before any `add_layer` or `add_component_definition` call - materials are
  /// spliced in earlier in the file, so both of those sections' own slot numbering depends on
  /// the final material count too.
  int add_material(const std::string& name, Color4 rgba,
                   std::optional<double> opacity = std::nullopt);
  int add_material(const std::string& name, Color4 rgba, const MaterialOptions& options);
  /// Overload taking an opaque (alpha = 255) RGB color.
  int add_material(const std::string& name, Color3 rgb,
                   std::optional<double> opacity = std::nullopt);

  /// Register an image-textured material from a local PNG, JPEG, or TIFF file and return a handle
  /// to pass as `FaceOptions::material`. The format is detected from the file's own magic bytes,
  /// not its extension. Same ordering rules as `add_material`.
  ///
  /// `applied_height`/`applied_width`, if given, are the applied size in INCHES - how much model
  /// space one tile of the image covers. Both default to 1.0. A texture applied without
  /// positioning carries no per-face UV record, so this pair IS its mapping - see
  /// `write_textured_material`'s own note in create.cpp for why it matters even for
  /// `FaceOptions::front_uv`/`back_uv` pinning (a positioned mapping still divides by it).
  /// `applied_width` and `opacity` sit after `applied_height` (not alongside it) so an existing
  /// positional call passing `applied_height` as the 3rd argument keeps meaning what it always
  /// meant.
  int add_texture_material(const std::string& name, const std::filesystem::path& image_path,
                           std::optional<double> applied_height = std::nullopt,
                           std::optional<double> applied_width = std::nullopt,
                           std::optional<double> opacity = std::nullopt,
                           std::optional<std::string> filename = std::nullopt);
  int add_texture_material(const std::string& name, const std::filesystem::path& image_path,
                           const TextureMaterialOptions& options);
  /// Same as `add_texture_material`, but from PNG, JPEG, or TIFF bytes already in memory (an image
  /// taken from another file, generated, or downloaded) instead of a file on disk. An empty
  /// `options.filename` stores `name` plus ".png", ".jpg", or ".tif", from the bytes' own format.
  int add_texture_material_bytes(const std::string& name, const ByteBuffer& image_bytes,
                                 const TextureMaterialOptions& options = {});

  /// Register a layer and return a handle to pass as `FaceOptions::layer`. Calling this again
  /// with a name already registered returns the same handle (`options` are ignored on a repeat
  /// call - only the first registration sets them). Must be added before the first `add_face`
  /// call and before any `add_component_definition` call, for the same reasons as `add_material`.
  int add_layer(const std::string& name, const LayerOptions& options = {});
  /// Bind `"Layer0"` in `layers_by_name` to the built-in `Layer0` archive slot (shifted by
  /// registered materials) without emitting a duplicate `CLayer` record.
  int register_builtin_layer0();

  /// Start a new reusable component definition. Add its geometry via the returned builder's
  /// `add_face`/etc., then call `.close()` on it, then pass it to `add_instance` to place copies
  /// of it in the model. Must be called before any `add_face`/`add_instance` call on this
  /// builder itself - component definitions splice in after materials and layers, before
  /// root-level geometry, so their slot numbering depends on the final material and layer
  /// counts. The returned reference remains valid for the lifetime of this `SkpBuilder`.
  ComponentDefinitionBuilder& add_component_definition(const std::string& name,
                                                       const DefinitionOptions& options = {});

  /// Start a new group. Add its geometry via the returned builder's `add_face`/etc.; the group
  /// is placed at `options.translation`/`matrix3x3` automatically when `.close()` is called on
  /// it (unlike `add_component_definition`, there is no separate placement call). Same ordering
  /// rule as `add_component_definition`.
  ComponentDefinitionBuilder& add_group(const GroupOptions& options = {});

  /// Place one instance of `definition` (already closed) in the model. `options.matrix3x3` is a
  /// row-major 3x3 rotation/scale matrix (identity if unset); `options.translation` is applied
  /// after it, in inches.
  void add_instance(const ComponentDefinitionBuilder& definition,
                    const InstanceOptions& options = {});
  void add_group_instance(const ComponentDefinitionBuilder& definition,
                          const GroupInstanceOptions& options = {});

  /// Place a SketchUp Image entity (File > Import > Image) - a picture placed as its own object,
  /// distinct from painting a texture material onto an ordinary face (an Image gets its own
  /// Outliner classification and explode behavior a plain textured face doesn't).
  ///
  /// `width`/`height` size the image's quad in inches; the image covers it edge to edge,
  /// undistorted regardless of the source file's own pixel aspect ratio (get the ratio right
  /// yourself if that matters - this does not auto-derive it). `options.translation`/
  /// `matrix3x3`/`rotation`/`hidden` place it exactly like `add_instance` - the quad starts in
  /// the XY plane; rotate it to stand upright (e.g. on a wall) the same way you would any other
  /// placement. `options.layer`, if given, is a handle from `add_layer`.
  ///
  /// \code
  /// builder->add_image("photo.jpg", 48, 36,
  ///                    {.translation = {0, 0, 40}, .rotation = Rotation{{1, 0, 0}, M_PI / 2}});
  /// \endcode
  ///
  /// Must be called before any `add_layer`/`add_component_definition`/`add_group`/`add_face`/
  /// `add_instance` call - like `add_texture_material` (which this calls internally to register
  /// the image itself), it needs a material, and this writer's file format requires every
  /// material to be registered before any geometry section begins.
  ///
  /// The image's quad and UV mapping are pinned explicitly (`FaceOptions::front_uv`), not left
  /// to the default per-material tile-size projection - the read-side UV formula divides by the
  /// material's applied height even for a pinned mapping, and `add_texture_material`'s default
  /// height (1.0) makes that division a no-op against this method's own 0..1 pins.
  ///
  /// Unlike every other entity this writer produces, CImage's exact binary schema version (see
  /// `kImageSchema` in create.cpp) is a best-effort guess, not calibrated against a real
  /// SketchUp-authored Image entity - none was available. This project's own reader round-trips
  /// the result correctly, but real SketchUp's acceptance of the file is unverified beyond the
  /// Python port's own real-SketchUp test (placement/orientation/texture all confirmed correct
  /// there - see CHECKLIST.md).
  void add_image(const std::filesystem::path& image_path, double width, double height,
                 const ImageOptions& options = {});

  /// Add one planar face, defined by 3+ coplanar points (inches) forming a closed polygon in
  /// order - do not repeat the first point at the end. Vertices/edges are automatically shared
  /// with previously-added faces wherever a point's (x, y, z) coordinates match exactly (same
  /// float values).
  void add_face(const std::vector<Point3>& points, const FaceOptions& options = {});

  /// Add one circular face - a true SketchUp circle (editable by radius, re-tessellatable,
  /// selectable as a single "Curve" entity), not `num_segments` disconnected straight edges that
  /// merely happen to trace that shape. `normal` need not be a unit vector.
  void add_circle(Point3 center, Point3 normal, double radius, const CircleOptions& options = {});

  /// Add one partial (open) arc - a genuine SketchUp arc entity, not disconnected straight edges
  /// that merely trace that shape. Unlike `add_circle`, this creates edges only, no face.
  /// `start_angle`/`end_angle` (radians) measure the sweep from an arbitrary but fixed 0-angle
  /// reference direction in the arc's plane (chosen automatically, consistently for a given
  /// `normal`) - sweeps in either direction, and sweeps beyond a full turn, are both valid.
  void add_arc(Point3 center, Point3 normal, double radius, double start_angle, double end_angle,
               const ArcOptions& options = {});

  /// Add one freeform polyline curve - a chain of straight edges (`points` in order, at least 2)
  /// grouped into one genuine SketchUp "Curve" entity, not disconnected individual edges that
  /// merely happen to connect end-to-end. No face, unlike `add_face`.
  void add_polyline(const std::vector<Point3>& points, const PolylineOptions& options = {});

  /// Add a FREE linear dimension between two explicit points (inches, world space). `offset` is
  /// the dimension line's offset from the measured segment, in inches (signed).
  void add_dimension(Point3 p1, Point3 p2, double offset = 10.0);
  /// Place the line using an offset vector (inches, in the same space as the endpoints).
  /// Its component perpendicular to p1->p2 determines the plane and side of the line.
  /// Coordinates must be finite and endpoints distinct. Zero offset is supported.
  void add_dimension(Point3 p1, Point3 p2, Point3 offset_vector);
  void add_dimension(Point3 p1, Point3 p2, Point3 offset_vector, const DimensionOptions& options);

  /// Add a leader text (SketchUp's Text tool) anchored at `point` (inches, world space), with the
  /// label floating at `point + leader` and a leader line joining them.
  void add_text(const std::string& text, Point3 point, Point3 leader = {15.0, 15.0, 15.0});
  void add_text(const std::string& text, Point3 point, Point3 leader, const TextOptions& options);

  /// Add a construction/guide line (SketchUp's Construction Line tool). Pass exactly one of
  /// `point2` (a bounded segment between `point` and `point2`, matching
  /// `Entities#add_cline(p1, p2)`) or `direction` (an unbounded guide line through `point`,
  /// matching `Entities#add_cline(point, vector)`). `options` places the guide on a layer and/or
  /// hides it.
  void add_construction_line(Point3 point, std::optional<Point3> point2 = std::nullopt,
                             std::optional<Point3> direction = std::nullopt,
                             const GuideOptions& options = {});

  /// Add a construction/guide point (SketchUp's Construction Point tool) at `position` (inches,
  /// world space). `options` places the guide on a layer and/or hides it.
  void add_construction_point(Point3 position, const GuideOptions& options = {});
  /// Raw normalized guide parameters, including half-bounded guides.
  void add_construction_line(Point3 point, Point3 direction, double start_param, double end_param,
                             const GuideOptions& options = {});

  /// Add a section plane (SketchUp's Section Plane tool) through `point` with the given `normal`
  /// (need not be unit length), matching `Entities#add_section_plane([point, normal])`.
  void add_section_plane(Point3 point, Point3 normal, const SectionPlaneOptions& options = {});

  /// Return the finished file's bytes.
  ByteBuffer to_bytes();
  /// Write the finished file to `path`.
  void save(const std::filesystem::path& path);

 private:
  friend class ComponentDefinitionBuilder;
  struct Impl;
  std::unique_ptr<Impl> impl_;
};

/// Start building a new legacy-format (v17) `.skp` file from scratch.
///
/// \code
/// auto builder = create();
/// int red = builder->add_material("Red", Color3{255, 0, 0});
/// int roof = builder->add_layer("Roof");
/// FaceOptions opts;
/// opts.material = red;
/// opts.layer = roof;
/// builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, opts);
/// builder->save("output.skp");
/// \endcode
OPENSKP_EXPORT std::unique_ptr<SkpBuilder> create();
OPENSKP_EXPORT std::unique_ptr<SkpBuilder> create(
    const OrderedAttributeDictList& model_attribute_dicts);

}  // namespace openskp
