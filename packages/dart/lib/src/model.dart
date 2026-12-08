import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'curves.dart' as curves;

/// Classic `CAttributeNamed` `0x00` (`SUTypedValueType_Empty` / `nil`) value.
class AttrNull {
  const AttrNull();
  static const AttrNull instance = AttrNull();

  @override
  bool operator ==(Object other) => other is AttrNull;

  @override
  int get hashCode => 0x5A170000;

  @override
  String toString() => 'AttrNull()';
}

/// Classic `CAttributeNamed` `0x02` (`SUTypedValueType_Byte`, unsigned `0..255`).
class AttrByte {
  final int value;
  const AttrByte(this.value);

  @override
  bool operator ==(Object other) => other is AttrByte && other.value == value;

  @override
  int get hashCode => Object.hash(AttrByte, value);

  @override
  String toString() => 'AttrByte($value)';
}

/// Classic `CAttributeNamed` `0x03` (`SUTypedValueType_Short`, signed `-32768..32767`).
class AttrShort {
  final int value;
  const AttrShort(this.value);

  @override
  bool operator ==(Object other) => other is AttrShort && other.value == value;

  @override
  int get hashCode => Object.hash(AttrShort, value);

  @override
  String toString() => 'AttrShort($value)';
}

/// Classic `CAttributeNamed` `0x04` (`SUTypedValueType_Int32`, signed 32-bit int).
class AttrInt32 {
  final int value;
  const AttrInt32(this.value);

  @override
  bool operator ==(Object other) => other is AttrInt32 && other.value == value;

  @override
  int get hashCode => Object.hash(AttrInt32, value);

  @override
  String toString() => 'AttrInt32($value)';
}

/// Classic `CAttributeNamed` `0x05` (`SUTypedValueType_Float`, IEEE-754 binary32).
class AttrFloat {
  final double value;
  const AttrFloat(this.value);

  double get f32Value =>
      (ByteData(4)..setFloat32(0, value, Endian.little)).getFloat32(0, Endian.little);

  @override
  bool operator ==(Object other) =>
      other is AttrFloat && other.f32Value == f32Value;

  @override
  int get hashCode => Object.hash(AttrFloat, f32Value);

  @override
  String toString() => 'AttrFloat($value)';
}

/// Classic `CAttributeNamed` `0x06` (`SUTypedValueType_Double`, IEEE-754 binary64).
class AttrDouble {
  final double value;
  const AttrDouble(this.value);

  @override
  bool operator ==(Object other) => other is AttrDouble && other.value == value;

  @override
  int get hashCode => Object.hash(AttrDouble, value);

  @override
  String toString() => 'AttrDouble($value)';
}

/// Classic `CAttributeNamed` `0x07` (`SUTypedValueType_Bool`).
class AttrBool {
  final bool value;
  const AttrBool(this.value);

  @override
  bool operator ==(Object other) => other is AttrBool && other.value == value;

  @override
  int get hashCode => Object.hash(AttrBool, value);

  @override
  String toString() => 'AttrBool($value)';
}

/// Classic `CAttributeNamed` `0x08` (`SUTypedValueType_Color`, 4-byte RGBA `0..255`).
class AttrColor {
  final int r, g, b, a;
  const AttrColor(this.r, this.g, this.b, [this.a = 255]);

  @override
  bool operator ==(Object other) =>
      other is AttrColor &&
      other.r == r &&
      other.g == g &&
      other.b == b &&
      other.a == a;

  @override
  int get hashCode => Object.hash(AttrColor, r, g, b, a);

  @override
  String toString() => 'AttrColor($r, $g, $b, $a)';
}

/// Classic `CAttributeNamed` `0x09` (`SUTypedValueType_Time`, unsigned 32-bit `time_t`).
class AttrTimestamp {
  final int value;
  const AttrTimestamp(this.value);

  @override
  bool operator ==(Object other) =>
      other is AttrTimestamp && other.value == value;

  @override
  int get hashCode => Object.hash(AttrTimestamp, value);

  @override
  String toString() => 'AttrTimestamp($value)';
}

/// Classic `CAttributeNamed` `0x0A` (`SUTypedValueType_String`).
class AttrString {
  final String value;
  const AttrString(this.value);

  @override
  bool operator ==(Object other) => other is AttrString && other.value == value;

  @override
  int get hashCode => Object.hash(AttrString, value);

  @override
  String toString() => 'AttrString($value)';
}

/// Classic `CAttributeNamed` `0x0B` (`SUTypedValueType_Array`).
class AttrArray {
  final List<Object> items;
  const AttrArray(this.items);

  @override
  bool operator ==(Object other) {
    if (identical(this, other)) return true;
    if (other is! AttrArray || other.items.length != items.length) return false;
    for (var i = 0; i < items.length; i++) {
      if (items[i] != other.items[i]) return false;
    }
    return true;
  }

  @override
  int get hashCode => Object.hash(AttrArray, Object.hashAll(items));

  @override
  String toString() => 'AttrArray($items)';
}

/// Classic `CAttributeNamed` `0x0C` (`Length`, double in inches, `SUTypedValueType_Double` in C API).
class AttrLength {
  final double value;
  const AttrLength(this.value);

  @override
  bool operator ==(Object other) => other is AttrLength && other.value == value;

  @override
  int get hashCode => Object.hash(AttrLength, value);

  @override
  String toString() => 'AttrLength($value)';
}

/// Classic `CAttributeNamed` `0x11` (`Geom::Point3d`, 3 doubles in inches).
class AttrPoint3d {
  final double x, y, z;
  const AttrPoint3d(this.x, this.y, this.z);

  @override
  bool operator ==(Object other) =>
      other is AttrPoint3d && other.x == x && other.y == y && other.z == z;

  @override
  int get hashCode => Object.hash(AttrPoint3d, x, y, z);

  @override
  String toString() => 'AttrPoint3d($x, $y, $z)';
}

/// Classic `CAttributeNamed` `0x12` (`Geom::Vector3d`, 3 doubles).
class AttrVector3d {
  final double x, y, z;
  const AttrVector3d(this.x, this.y, this.z);

  @override
  bool operator ==(Object other) =>
      other is AttrVector3d && other.x == x && other.y == y && other.z == z;

  @override
  int get hashCode => Object.hash(AttrVector3d, x, y, z);

  @override
  String toString() => 'AttrVector3d($x, $y, $z)';
}

/// Ordered attribute dictionary with lossless typed values for every entry.
class TypedAttributeDict {
  final String name;
  final List<(String, Object)> entries;
  const TypedAttributeDict(this.name, [this.entries = const []]);

  @override
  bool operator ==(Object other) {
    if (identical(this, other)) return true;
    if (other is! TypedAttributeDict ||
        other.name != name ||
        other.entries.length != entries.length) {
      return false;
    }
    for (var i = 0; i < entries.length; i++) {
      if (entries[i].$1 != other.entries[i].$1 ||
          entries[i].$2 != other.entries[i].$2) {
        return false;
      }
    }
    return true;
  }

  @override
  int get hashCode => Object.hash(
        name,
        Object.hashAll([for (final e in entries) Object.hash(e.$1, e.$2)]),
      );

  @override
  String toString() => 'TypedAttributeDict($name, $entries)';
}

class Vertex {
  final int id;
  final double x, y, z;
  Vertex({required this.id, required this.x, required this.y, required this.z});
}

class Edge {
  final int id;
  final int v1Id;
  final int v2Id;
  final bool soft;
  final bool smooth;
  final bool hidden;

  /// Whether the edge casts shadows (`D307` bit `0x02` in 2021+ files,
  /// `CDrawBase` byte 3 in SketchUp 4–2020 classic files; `true` when absent
  /// or in files older than SketchUp 4).
  final bool castsShadows;

  /// SketchUp's own `Edge#curve` grouping: the id of the Curve this edge
  /// belongs to, or null when it belongs to none. Edges sharing a [curveId]
  /// were drawn as one continuous multi-segment line or arc; if the curve is
  /// an arc, [Definition.arcs] has it under the same id.
  final int? curveId;

  /// SketchUp's persistent entity ID (`0` when the file predates SketchUp
  /// 2017 persistent IDs). Matches entries in [Page.hiddenEntityIds].
  final int persistentId;

  /// Name of the layer (tag) this edge is assigned to, or `""` when the edge
  /// carries no explicit layer reference.
  final String layer;
  Edge({
    required this.id,
    required this.v1Id,
    required this.v2Id,
    this.soft = false,
    this.smooth = false,
    this.hidden = false,
    this.castsShadows = true,
    this.curveId,
    this.persistentId = 0,
    this.layer = '',
  });
}

/// The analytic arc behind a curve: SketchUp's own `ArcCurve`.
///
/// A curve SketchUp drew as an arc or a circle is a run of straight edges
/// ([Edge.curveId]) and also this exact description. The arc is the set of
/// points `center + cos(t) * xAxis + sin(t) * yAxis` for `t` from [startAngle]
/// to [endAngle]. For a circle [xAxis] and [yAxis] are perpendicular and both
/// of length [radius]; an arc scaled non-uniformly keeps its arc identity and
/// stores an affine image of a circle, where they are not (then [radius] is
/// the length of [xAxis] only). Arcs and circles that bound a face are arcs
/// too. Lengths are in the model's units (inches), in the definition's local
/// space, like [Vertex.x].
class ArcCurve {
  final (double, double, double) center;

  /// Unit normal of the arc's plane.
  final (double, double, double) normal;

  /// Vector from the centre to the arc's start (length = radius).
  final (double, double, double) xAxis;

  /// `normal x xAxis`.
  final (double, double, double) yAxis;

  /// Start parameter in radians.
  final double startAngle;

  /// End parameter in radians. A full circle has `endAngle == startAngle` in
  /// a classic (pre-2021) file and `startAngle + 2 pi` in a 2021+ file;
  /// [isFullCircle] covers both.
  final double endAngle;
  ArcCurve({
    required this.center,
    required this.normal,
    required this.xAxis,
    required this.yAxis,
    required this.startAngle,
    required this.endAngle,
  });

  double get radius =>
      math.sqrt(xAxis.$1 * xAxis.$1 + xAxis.$2 * xAxis.$2 + xAxis.$3 * xAxis.$3);

  bool get isFullCircle {
    final twoPi = 2 * math.pi;
    final sweep = (endAngle - startAngle) % twoPi;
    return math.min(sweep, twoPi - sweep) < 1e-9;
  }
}

class Face {
  final int id;

  /// Ordered list of loops; each loop is a list of (edgeId, orientation)
  /// pairs where orientation is 1 for forward or -1 for reversed.
  final List<List<(int edgeId, int orientation)>> loops;

  final (double, double, double)? normal;
  final int? materialId;
  final int? backMaterialId;

  /// Per-face texture mapping for a positioned/photo-fitted texture
  /// (SketchUp's pins), or null when the default projection applies. A
  /// 9-element row-major 3x3 matrix mapping texture space to the face plane.
  final List<double>? uvTransform;
  final List<double>? uvTransformBack;

  /// The texture is PROJECTED (e.g. the Add Location terrain drape): its
  /// UVs run in the projection plane's frame, not the face frame.
  final bool uvProjected;

  /// Same for the face's back side.
  final bool uvProjectedBack;

  /// Whether the face is hidden (SketchUp's "Hide" on this specific face,
  /// not a layer/tag visibility toggle).
  final bool hidden;

  /// SketchUp's persistent entity ID (`0` when the file predates SketchUp
  /// 2017 persistent IDs). Matches entries in [Page.hiddenEntityIds].
  final int persistentId;

  /// Name of the layer (tag) this face is assigned to, or `""` when the face
  /// carries no explicit layer reference (default layer).
  final String layer;

  /// Attribute dictionaries attached directly to this face.
  final Map<String, Map<String, Object?>> attributeDictionaries;

  /// Ordered attribute dictionaries with lossless classic value types.
  final List<TypedAttributeDict> typedAttributeDictionaries;

  Face({
    required this.id,
    this.loops = const [],
    this.normal,
    this.materialId,
    this.backMaterialId,
    this.uvTransform,
    this.uvTransformBack,
    this.uvProjected = false,
    this.uvProjectedBack = false,
    this.hidden = false,
    this.persistentId = 0,
    this.layer = '',
    this.attributeDictionaries = const {},
    this.typedAttributeDictionaries = const [],
  });
}

class Layer {
  final String name;
  final int colorR, colorG, colorB;

  /// Whether the layer's visibility is switched off.
  final bool hidden;

  /// Name of the tag's line style (e.g. `"Dash"`, `"Dot"`), or `""` when the
  /// tag has no line style.
  final String lineStyle;

  /// Attribute dictionaries attached directly to this layer (tag).
  final Map<String, Map<String, Object?>> attributeDictionaries;

  /// Ordered attribute dictionaries with lossless classic value types.
  final List<TypedAttributeDict> typedAttributeDictionaries;

  Layer(
      {required this.name,
      this.colorR = 200,
      this.colorG = 200,
      this.colorB = 200,
      this.hidden = false,
      this.lineStyle = '',
      this.attributeDictionaries = const {},
      this.typedAttributeDictionaries = const []});
}

class StyleItem {
  final int type;
  final String value;
  const StyleItem({this.type = 0, this.value = ''});
}

class Style {
  final String name;
  final String description;
  final (int, int, int)? frontColor;
  final (int, int, int)? backColor;
  final Map<int, StyleItem> items;
  final String folder;
  final bool active;
  final bool workingCopy;
  final bool modified;
  Style({
    this.name = '',
    this.description = '',
    this.frontColor,
    this.backColor,
    this.items = const {},
    this.folder = '',
    this.active = false,
    this.workingCopy = false,
    this.modified = false,
  });
}

class Texture {
  final String filename;
  final double width;
  final double height;
  final Uint8List? data;
  Texture({this.filename = '', this.width = 0.0, this.height = 0.0, this.data});

  File save(String filepath) {
    final d = data;
    if (d == null) {
      throw StateError("Texture '$filename' has no image data");
    }
    return File(filepath)..writeAsBytesSync(d);
  }
}

class Material {
  final String name;
  final (int, int, int, int) color;
  final double transparency;

  /// Numeric material ID from the TLV stream - the value that
  /// [Face.materialId] references. Null when the file assigns the material
  /// no ID.
  int? id;

  final Texture? texture;
  final bool colorized;
  final int colorizeType;

  /// Attribute dictionaries attached directly to this material.
  final Map<String, Map<String, Object?>> attributeDictionaries;

  /// Ordered attribute dictionaries with lossless classic value types.
  final List<TypedAttributeDict> typedAttributeDictionaries;

  Material({
    required this.name,
    this.color = (200, 200, 200, 255),
    this.transparency = 1.0,
    this.id,
    this.texture,
    this.colorized = false,
    this.colorizeType = 0,
    this.attributeDictionaries = const {},
    this.typedAttributeDictionaries = const [],
  });
}

class Instance {
  final int? id;
  final String name;
  final int? refIdx;
  final String guid;

  /// 4x4 transform stored as a flat 16-element list in column-major order
  /// (empty when the entity carried none).
  final List<double> matrix;

  /// This instance's own explicit layer override, or "" when it has
  /// none. An instance without an explicit override inherits its
  /// *placement's* layer, which can only be resolved once the scene
  /// graph is flattened - see SkpFile.buildScene()'s InstanceNode.layer
  /// for that resolved value.
  final String layer;

  /// Arbitrary key/value dynamic attributes attached directly to this
  /// instance (SketchUp's Dynamic Components).
  final Map<String, String> properties;
  final int? materialId;

  /// Whether the instance itself is hidden (SketchUp's "Hide" on this
  /// specific component/group placement, not a layer/tag visibility
  /// toggle).
  final bool hidden;

  /// True when this placement was serialized as a `CGroup` rather than a
  /// `CComponentInstance`.
  final bool isGroup;

  /// Every attribute dictionary attached directly to this instance or group.
  final Map<String, Map<String, Object?>> attributeDictionaries;

  /// Ordered attribute dictionaries with lossless classic value types.
  final List<TypedAttributeDict> typedAttributeDictionaries;

  Instance({
    this.id,
    this.name = '',
    this.refIdx,
    this.guid = '',
    this.matrix = const [],
    this.layer = '',
    this.properties = const {},
    this.materialId,
    this.hidden = false,
    this.isGroup = false,
    this.attributeDictionaries = const {},
    this.typedAttributeDictionaries = const [],
  });
}

class SectionPlane {
  final List<double> plane;
  final String name;
  final String label;
  final bool hidden;
  final String layer;

  const SectionPlane({
    this.plane = const [0.0, 0.0, 1.0, 0.0],
    this.name = '',
    this.label = '',
    this.hidden = false,
    this.layer = '',
  });
}

class TextEntity {
  final String text;
  final bool hidden;
  final String layer;
  final (double, double, double)? point;
  /// Same stored 3-vector as [leader] in inches, or `null` when unresolved;
  /// kept for compatibility (earlier OpenSKP writers stored `point + leader`
  /// here).
  final (double, double, double)? labelPoint;
  /// The leader as SketchUp stores it (the same stored value as [labelPoint]),
  /// in inches, or `null` when unresolved. With a pushpin leader
  /// (`leaderType == 2`) it is the vector from [point] to the label, in
  /// owner-local space. With a view-based leader (`leaderType == 1`) it is in
  /// the saved camera's frame, `x` to the right and `y` up on screen (`z`
  /// zero): the label is at `point + x * right + y * up` independent of zoom
  /// or projection.
  final (double, double, double)? leader;
  final (double, double)? screenPosition;
  final int leaderType;
  final int arrowType;
  final bool displayLeader;

  /// ID of the material painted on the label ([Material.id]), which colors its
  /// text and leader, or null when it has SketchUp's default color.
  final int? materialId;

  const TextEntity({
    this.text = '',
    this.hidden = false,
    this.layer = '',
    this.point,
    this.labelPoint,
    this.leader,
    this.screenPosition,
    this.leaderType = 2,
    this.arrowType = 3,
    this.displayLeader = true,
    this.materialId,
  });
}

/// A linear dimension (SketchUp's Dimension tool).
///
/// Both VFF (2021+) and legacy (pre-2021) readers expose owner-local geometry
/// and drawing properties on `root.dimensions` and `Definition.dimensions`;
/// [SkpModel.dimensions] also retains the world-space VFF compatibility list.
class Dimension {
  /// The displayed text. Empty when the dimension shows its auto-computed
  /// measured value (the caller formats `|b - a|`).
  final String text;
  final bool hidden;

  /// First measured point (x, y, z) in inches, or null when unresolved.
  final (double, double, double)? a;

  /// Second measured point.
  final (double, double, double)? b;

  /// Offset distance (inches) - how far the dimension line sits from the
  /// a-b segment, along the in-plane perpendicular.
  final double offset;

  /// Historical name: for a VFF dimension this is tag 5BCF, which is the plane
  /// NORMAL (SketchUp's SUDimensionLinearGetNormal equals it); for a legacy
  /// dimension this is the plane's X axis, or null.
  final (double, double, double)? planeX;

  /// Historical name: for a VFF dimension this is tag 5BD0, the plane's X
  /// axis; for a legacy dimension this is the plane normal, or null.
  final (double, double, double)? normal;

  /// Explicit offset vector (inches) for legacy or VFF dimensions constrained
  /// to a plane axis, preserving the side of the line independently of
  /// endpoint ordering, or null.
  final (double, double, double)? offsetVector;

  /// Explicit tag name, or empty string for the default tag (Layer0).
  final String layer;

  /// ID of the material painted on the dimension ([Material.id]), which colors
  /// its text and lines, or null when it has SketchUp's default color.
  final int? materialId;

  const Dimension({
    this.text = '',
    this.hidden = false,
    this.a,
    this.b,
    this.offset = 0.0,
    this.planeX,
    this.normal,
    this.offsetVector,
    this.layer = '',
    this.materialId,
  });
}

/// A construction/guide line (SketchUp's Construction Line tool). Read from
/// both legacy (pre-2021) and VFF (2021+) files.
///
/// Stored internally (and here, unchanged) as a point + normalized
/// direction + two signed distance parameters along that direction
/// marking where the visible segment starts/ends - the same shape
/// `Sketchup::ConstructionLine`'s own `start`/`end`/`direction`
/// properties expose. A parameter magnitude of `1e30` means unbounded
/// in that direction (SketchUp draws this as an infinite guide line
/// through [point]) - [start]/[end] come back null in that case,
/// matching the real API returning `nil`.
class ConstructionLine {
  /// A point on the line, in inches (world space) - matches the bounded
  /// case's own [start], or the anchor point given for an infinite line.
  final (double, double, double) point;

  /// The line's normalized direction vector.
  final (double, double, double) direction;

  /// The bounded segment's start point, or null if unbounded in this
  /// direction.
  final (double, double, double)? start;

  /// The bounded segment's end point, or null if unbounded.
  final (double, double, double)? end;

  /// Name of the layer (tag) the guide is assigned to, or "" for the
  /// default layer (Layer0).
  final String layer;

  /// Whether the guide itself is hidden.
  final bool hidden;

  const ConstructionLine({
    this.point = (0.0, 0.0, 0.0),
    this.direction = (1.0, 0.0, 0.0),
    this.start,
    this.end,
    this.layer = '',
    this.hidden = false,
  });
}

/// A construction/guide point (SketchUp's Construction Point tool).
/// Both legacy and VFF (2021+) files are supported.
class ConstructionPoint {
  /// The point's position, in inches (world space).
  final (double, double, double) position;

  /// Name of the layer (tag) the guide is assigned to, or "" for the
  /// default layer (Layer0).
  final String layer;

  /// Whether the guide itself is hidden.
  final bool hidden;

  const ConstructionPoint({
    this.position = (0.0, 0.0, 0.0),
    this.layer = '',
    this.hidden = false,
  });
}

/// Bits of [Page.captureFlags], named after SketchUp's public Ruby API
/// (`Sketchup::Page#use_camera?` and so on).
const int pageUseCamera = 0x001;
const int pageUseRenderingOptions = 0x002;
const int pageUseShadowInfo = 0x004;
const int pageUseAxes = 0x008;
const int pageUseHidden = 0x010; // before SketchUp 2020.1: geometry + objects
const int pageUseHiddenLayers = 0x020;
const int pageUseSectionPlanes = 0x040;
const int pageUseHiddenGeometry = 0x080;
const int pageUseHiddenObjects = 0x100;

/// A saved scene (SketchUp's "Scenes" tabs; "pages" in the SDK).
class Page {
  /// Scene name as shown on its tab.
  final String name;

  /// Camera position (x, y, z) in inches, or null.
  final (double, double, double)? eye;

  /// Point the camera looks at, in inches.
  final (double, double, double)? target;

  /// Camera up vector.
  final (double, double, double)? up;

  /// Field of view in degrees (SketchUp default 35).
  final double fov;

  /// True when the scene uses parallel (orthographic) projection; [fov]
  /// still holds the stored perspective angle.
  final bool parallel;

  /// Visible height in inches when [parallel].
  final double orthoHeight;

  /// Names of the layers this scene hides.
  final List<String> hiddenLayers;

  /// Persistent entity IDs of the entities this scene hides (matching
  /// [Instance.id], [Edge.persistentId] and [Face.persistentId]).
  final List<int> hiddenEntityIds;

  /// True for the scene selected when the model was saved (at most one).
  final bool selected;

  /// Which properties the scene saves ("Properties to save" in SketchUp's
  /// Scenes panel), as the u32 the file stores, or null when unknown.
  final int? captureFlags;

  const Page({
    this.name = '',
    this.eye,
    this.target,
    this.up,
    this.fov = 35.0,
    this.parallel = false,
    this.orthoHeight = 0.0,
    this.hiddenLayers = const [],
    this.hiddenEntityIds = const [],
    this.selected = false,
    this.captureFlags,
  });

  bool? _flag(int bit) {
    final flags = captureFlags;
    if (flags == null) return null;
    return (flags & bit) != 0;
  }

  /// The scene saves its camera ("Camera Location"), `0x001`.
  bool? get useCamera => _flag(pageUseCamera);

  /// The scene saves its style ("Style and Fog"), `0x002`.
  bool? get useRenderingOptions => _flag(pageUseRenderingOptions);

  /// The scene saves its shadows ("Shadow Settings"), `0x004`.
  bool? get useShadowInfo => _flag(pageUseShadowInfo);

  /// The scene saves the axes ("Axes Location"), `0x008`.
  bool? get useAxes => _flag(pageUseAxes);

  /// The scene saves which layers it hides ("Visible Tags"), `0x020`.
  bool? get useHiddenLayers => _flag(pageUseHiddenLayers);

  /// The scene saves the active section ("Active Section Planes"), `0x040`.
  bool? get useSectionPlanes => _flag(pageUseSectionPlanes);

  bool? _hidden(int bit) {
    final flags = captureFlags;
    if (flags == null) return null;
    if ((flags & (pageUseHiddenGeometry | pageUseHiddenObjects)) != 0) {
      return (flags & bit) != 0;
    }
    return (flags & pageUseHidden) != 0;
  }

  /// The scene saves which edges and faces it hides ("Hidden Geometry"), `0x080`.
  bool? get useHiddenGeometry => _hidden(pageUseHiddenGeometry);

  /// The scene saves which groups and components it hides ("Hidden Objects"), `0x100`.
  bool? get useHiddenObjects => _hidden(pageUseHiddenObjects);

  @override
  bool operator ==(Object other) {
    if (identical(this, other)) return true;
    if (other is! Page) return false;
    if (name != other.name ||
        eye != other.eye ||
        target != other.target ||
        up != other.up ||
        fov != other.fov ||
        parallel != other.parallel ||
        orthoHeight != other.orthoHeight ||
        selected != other.selected ||
        captureFlags != other.captureFlags ||
        hiddenLayers.length != other.hiddenLayers.length ||
        hiddenEntityIds.length != other.hiddenEntityIds.length) {
      return false;
    }
    for (var i = 0; i < hiddenLayers.length; i++) {
      if (hiddenLayers[i] != other.hiddenLayers[i]) return false;
    }
    for (var i = 0; i < hiddenEntityIds.length; i++) {
      if (hiddenEntityIds[i] != other.hiddenEntityIds[i]) return false;
    }
    return true;
  }

  @override
  int get hashCode => Object.hash(
        name,
        eye,
        target,
        up,
        fov,
        parallel,
        orthoHeight,
        selected,
        captureFlags,
        Object.hashAll(hiddenLayers),
        Object.hashAll(hiddenEntityIds),
      );
}

/// A view camera (VFF `34BC` record or classic prefix `CCamera`), as scenes and
/// the model's current view store it.
class ViewCamera {
  /// Camera position (x, y, z) in inches.
  final (double, double, double) eye;

  /// Point the camera looks at, in inches.
  final (double, double, double) target;

  /// Camera up vector.
  final (double, double, double) up;

  /// Field of view in degrees (SketchUp default 35).
  final double fov;

  /// True for parallel (orthographic) projection.
  final bool parallel;

  /// Visible height in inches when [parallel].
  final double orthoHeight;

  const ViewCamera({
    this.eye = (0.0, 0.0, 1.0),
    this.target = (0.0, 0.0, 0.0),
    this.up = (0.0, 0.0, 1.0),
    this.fov = 35.0,
    this.parallel = false,
    this.orthoHeight = 0.0,
  });

  @override
  bool operator ==(Object other) {
    if (identical(this, other)) return true;
    return other is ViewCamera &&
        eye == other.eye &&
        target == other.target &&
        up == other.up &&
        fov == other.fov &&
        parallel == other.parallel &&
        orthoHeight == other.orthoHeight;
  }

  @override
  int get hashCode => Object.hash(
        eye,
        target,
        up,
        fov,
        parallel,
        orthoHeight,
      );
}

class Definition {
  final int id;
  final String guid;
  final String name;
  final Map<int, Vertex> vertices = {};
  final Map<int, Edge> edges = {};
  final Map<int, Face> faces = {};
  final List<Instance> instances = [];
  final List<SectionPlane> sectionPlanes = [];
  final List<TextEntity> texts = [];
  final List<Dimension> dimensions = [];
  final List<ConstructionLine> constructionLines = [];
  final List<ConstructionPoint> constructionPoints = [];

  /// The analytic arc of every curve that is one, keyed by curve id - the
  /// [Edge.curveId] of the edges that form it. A curve that is not an arc (a
  /// freehand or polygon curve) has no entry.
  final Map<int, ArcCurve> arcs = {};
  final bool alwaysFacesCamera;
  final bool shadowsFaceSun;
  final bool isImage;

  /// True when SketchUp made this definition for a group rather than a
  /// component (what its own API reports as `SUComponentType_Group`). Groups
  /// and component instances are both [Instance] placements of a
  /// [Definition]; this is the only thing that tells them apart. It comes from
  /// the file itself - the definition kind in a 2021+ file, a flag in the
  /// definition record in an older one - not from how often the definition is
  /// placed.
  final bool isGroup;

  /// Native definition attribute dictionaries from VFF and classic pre-2021
  /// files, preserving typed values.
  final Map<String, Map<String, Object?>> attributeDictionaries;

  /// Ordered definition attribute dictionaries with lossless classic value types.
  final List<TypedAttributeDict> typedAttributeDictionaries;

  Definition({
    this.id = 0,
    this.guid = '',
    this.name = '',
    this.alwaysFacesCamera = false,
    this.shadowsFaceSun = false,
    this.isImage = false,
    this.isGroup = false,
    Map<String, Map<String, Object?>>? attributeDictionaries,
    List<TypedAttributeDict>? typedAttributeDictionaries,
  })  : attributeDictionaries = attributeDictionaries ?? {},
        typedAttributeDictionaries = typedAttributeDictionaries ?? const [];

  /// Groups this definition's LOOSE edges (edges no face uses) into ordered
  /// polyline runs, using the file's own `Edge#curve` ([Edge.curveId])
  /// grouping.
  List<curves.LooseEdgeRun> looseEdgeRuns() => curves.looseEdgeRuns(this);
}

/// Complete parsed representation of a SketchUp file, mirroring the shape
/// of Python's public SkpFile.parse() result.
class SkpModel {
  String version = 'unknown';

  /// The model's unit-system string (e.g. "Millimeter"), read from
  /// meta/meta.dat in modern (VFF) files. Null for legacy (pre-2021 MFC)
  /// files, which carry no equivalent container, or when the tag isn't
  /// found.
  String? units;

  /// Component/group definitions keyed by their numeric TLV entity ID. The
  /// implicit root definition (Python's "ROOT" dict entry, which has no
  /// numeric ID) is exposed separately via [root] instead of living in this
  /// map.
  final Map<int, Definition> definitions = {};

  /// The implicit top-level model definition: its instances are the
  /// entities placed directly in the model (not inside any
  /// component/group). Corresponds to Python's defsDict['ROOT'].
  Definition root = Definition(name: 'ROOT_MODEL');

  final List<Layer> layers = [];

  /// The file's saved scenes, from VFF files and from classic pre-2021 files.
  final List<Page> pages = [];

  /// The view the model was saved with (VFF `FA01` > `34BC`; in a classic
  /// pre-2021 file, the document prefix's `CCamera`). SketchUp reopens the file
  /// at this view whichever scene is selected, even when the scene was not
  /// updated.
  ViewCamera? camera;

  /// Model-level linear dimensions with world-space endpoints (VFF
  /// files). Legacy files surface text-only dimensions per definition
  /// instead ([Definition.dimensions]).
  final List<Dimension> dimensions = [];

  final List<Material> materials = [];

  /// Join table for Face.materialId / Instance.materialId: TLV material ID
  /// -> Material. Several IDs may alias the same Material instance.
  final Map<int, Material> materialsById = {};

  final List<Style> styles = [];

  /// The colour SketchUp shows on the front side of a face with no paint on
  /// that side, `(r, g, b)` 0-255: the model's current rendering options, which
  /// is what SketchUp displays even when the style was changed and not saved
  /// (so it can differ from every entry in [styles]). Read from 2021+ files and
  /// from classic files of SketchUp 4 to 2020; null when the file does not give
  /// it (SketchUp 3).
  (int, int, int)? faceFrontColor;

  /// The same for the back side of a face.
  (int, int, int)? faceBackColor;

  /// Whether SketchUp's "Color by Tag" (`DisplayColorByLayer`) style setting is
  /// enabled in the model's active rendering options. Read from 2021+ files and
  /// from classic files of SketchUp 4 to 2020; `false` when off or when the
  /// file does not give it (SketchUp 3).
  bool colorByTag = false;

  /// Every attribute dictionary attached to the model itself (Ruby's
  /// `Sketchup::Model#attribute_dictionaries`), keyed by the dictionary's own
  /// declared name, preserving native value types. Populated for both modern
  /// (VFF) and classic (pre-2021 MFC) files, and shared on
  /// `root.attributeDictionaries`.
  Map<String, Map<String, Object?>> attributeDictionaries = {};

  /// Ordered model attribute dictionaries with lossless classic value types.
  List<TypedAttributeDict> typedAttributeDictionaries = [];

  /// How many top-level entities of a classic (pre-2021) file the reader
  /// couldn't read. It keeps what it read before the first root record it
  /// can't parse and drops that record and everything after it, so a nonzero
  /// count means the model lost geometry, components, groups, text or
  /// dimensions. Phantom entries the root count includes but the file never
  /// writes are not counted. Always 0 for VFF files.
  int unreadRootEntities = 0;
}
