/// Create native VFF (SketchUp 2021+) `.skp` files from scratch or an existing
/// VFF template.
///
/// By default, the empty VFF document (69-byte file header, `meta/meta.dat`,
/// `material.xml`, `style.xml`, OpenSKP's own minimal placeholder PNG,
/// `model.dat`'s 27 top-level TLV sections, and the deterministic ZIP archive)
/// is constructed in code field by field by [buildBlankVff] - no bundled `.skp`
/// file, rendered SketchUp thumbnail, or byte blob is shipped or read at run
/// time. Callers may also pass an existing VFF file path, byte buffer, or
/// [BlankDocumentVff] via `template:` to extend an existing document while
/// preserving its archive entries, definitions, materials, tags, and unknown
/// sections.
///
/// Coordinates are in **inches** (SketchUp's native internal unit).
///
/// Ported from `openskp.create_vff` (Python).
library;

import 'dart:io';
import 'dart:math' show Random, max, min, sqrt;
import 'dart:typed_data';

import 'blank_document_vff.dart' show BlankDocumentVff, VffRgb, buildBlankVff;
import 'create.dart'
    show
        DocumentOptions,
        Matrix3x3,
        Point3,
        Rotation,
        SkpWriteError,
        rotationMatrix3x3;
import 'vff_writer/archive.dart'
    show
        integrityWord,
        readZip,
        storedIntegrityWord,
        verifyIntegrity,
        zipLocal;
import 'vff_writer/template.dart'
    show VffEntityEditor, VffTemplate, VffTemplateOptions;
import 'vff_writer/tlv.dart' show findSublist;

// ── Public integrity helpers ─────────────────────────────────────────────

/// The 32-bit integrity word implied by the embedded ZIP archive in [data].
int computeIntegrityWord(Uint8List data) {
  try {
    final offset = findSublist(data, zipLocal);
    if (offset < 0) {
      throw const FormatException('not a VFF file: no embedded ZIP archive');
    }
    return integrityWord(readZip(data, offset));
  } on SkpWriteError {
    rethrow;
  } catch (exc) {
    throw SkpWriteError('$exc');
  }
}

/// The integrity word stored in [data]'s 13-byte VFF header block.
int readStoredIntegrityWord(Uint8List data) {
  try {
    return storedIntegrityWord(data);
  } on SkpWriteError {
    rethrow;
  } catch (exc) {
    throw SkpWriteError('$exc');
  }
}

/// Whether [data]'s stored header word matches the archive it describes.
bool checkIntegrity(Uint8List data) {
  try {
    return verifyIntegrity(data);
  } on SkpWriteError {
    rethrow;
  } catch (exc) {
    throw SkpWriteError('$exc');
  }
}

// ── Validation & geometry helpers ────────────────────────────────────────

final Random _uuidRandom = Random.secure();

const List<int> _windowsGuidOrder = [
  3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15,
];

Uint8List _uuid4Bytes() {
  final wire = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    wire[i] = _uuidRandom.nextInt(256);
  }
  wire[6] = (wire[6] & 0x0F) | 0x40;
  wire[8] = (wire[8] & 0x3F) | 0x80;
  final out = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    out[i] = wire[_windowsGuidOrder[i]];
  }
  return out;
}

Uint8List _archiveUuid([String? value]) {
  if (value == null || value.isEmpty) {
    return _uuid4Bytes();
  }
  String hex;
  if (value.length == 32) {
    hex = value;
  } else if (value.length == 36 &&
      value[8] == '-' &&
      value[13] == '-' &&
      value[18] == '-' &&
      value[23] == '-') {
    final sb = StringBuffer();
    for (var i = 0; i < value.length; i++) {
      if (i != 8 && i != 13 && i != 18 && i != 23) sb.write(value[i]);
    }
    hex = sb.toString();
  } else {
    throw SkpWriteError(
      'GUID must contain 32 hex digits or use 8-4-4-4-12 notation',
    );
  }
  int hexDigit(int code) {
    if (code >= 0x30 && code <= 0x39) return code - 0x30;
    if (code >= 0x61 && code <= 0x66) return code - 0x61 + 10;
    if (code >= 0x41 && code <= 0x46) return code - 0x41 + 10;
    return -1;
  }

  final wire = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    final hi = hexDigit(hex.codeUnitAt(2 * i));
    final lo = hexDigit(hex.codeUnitAt(2 * i + 1));
    if (hi < 0 || lo < 0) {
      throw SkpWriteError('GUID contains a non-hex digit');
    }
    wire[i] = (hi << 4) | lo;
  }
  final out = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    out[i] = wire[_windowsGuidOrder[i]];
  }
  return out;
}

(int, int, int, int) _validatedRgba(List<int> rgba, [double? opacity]) {
  if (rgba.length != 3 && rgba.length != 4) {
    throw SkpWriteError('rgba must be 3 or 4 integers in 0-255');
  }
  final r = rgba[0];
  final g = rgba[1];
  final b = rgba[2];
  final a = rgba.length == 4 ? rgba[3] : 255;
  if (r < 0 ||
      r > 255 ||
      g < 0 ||
      g > 255 ||
      b < 0 ||
      b > 255 ||
      a < 0 ||
      a > 255) {
    throw SkpWriteError('rgba must be 3 or 4 integers in 0-255');
  }
  if (opacity != null && !opacity.isFinite) {
    throw SkpWriteError('material opacity must be finite');
  }
  return (r, g, b, a);
}

int _edgeFlags(bool hidden, bool soft, bool smooth) =>
    0x06 | (hidden ? 0x01 : 0) | (soft ? 0x08 : 0) | (smooth ? 0x10 : 0);

List<double> _matrix13(
  Point3 translation,
  Matrix3x3? matrix3x3,
  Rotation? rotation,
) {
  if (matrix3x3 != null && rotation != null) {
    throw SkpWriteError(
      'pass at most one of matrix3x3/rotation - rotation is just a '
      'convenience for matrix3x3',
    );
  }
  Matrix3x3 resolved;
  if (rotation != null) {
    final (axis, angle) = rotation;
    if (!axis.$1.isFinite ||
        !axis.$2.isFinite ||
        !axis.$3.isFinite ||
        !angle.isFinite) {
      throw SkpWriteError(
        'rotation axis and angle must contain only finite numbers',
      );
    }
    resolved = rotationMatrix3x3(axis, angle);
  } else {
    resolved = matrix3x3 ??
        (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0);
  }
  if (!resolved.$1.isFinite ||
      !resolved.$2.isFinite ||
      !resolved.$3.isFinite ||
      !resolved.$4.isFinite ||
      !resolved.$5.isFinite ||
      !resolved.$6.isFinite ||
      !resolved.$7.isFinite ||
      !resolved.$8.isFinite ||
      !resolved.$9.isFinite) {
    throw SkpWriteError('matrix3x3 must contain only finite numbers');
  }
  if (!translation.$1.isFinite ||
      !translation.$2.isFinite ||
      !translation.$3.isFinite) {
    throw SkpWriteError('translation must contain only finite numbers');
  }
  return [
    resolved.$1,
    resolved.$2,
    resolved.$3,
    resolved.$4,
    resolved.$5,
    resolved.$6,
    resolved.$7,
    resolved.$8,
    resolved.$9,
    translation.$1,
    translation.$2,
    translation.$3,
    1.0,
  ];
}

List<Point3> _validatePoints(List<Point3> points, String label) {
  final out = <Point3>[];
  for (final p in points) {
    if (!p.$1.isFinite || !p.$2.isFinite || !p.$3.isFinite) {
      throw SkpWriteError('$label point coordinate must be finite, got $p');
    }
    out.add(p);
  }
  return out;
}

double _spanOf(List<Point3> points) {
  var minX = points[0].$1, maxX = points[0].$1;
  var minY = points[0].$2, maxY = points[0].$2;
  var minZ = points[0].$3, maxZ = points[0].$3;
  for (var i = 1; i < points.length; i++) {
    final p = points[i];
    minX = min(minX, p.$1);
    maxX = max(maxX, p.$1);
    minY = min(minY, p.$2);
    maxY = max(maxY, p.$2);
    minZ = min(minZ, p.$3);
    maxZ = max(maxZ, p.$3);
  }
  return max(maxX - minX, max(maxY - minY, maxZ - minZ));
}

(double, double, double, double) _planeFromPolygon(List<Point3> points) {
  final n = points.length;
  var nx = 0.0, ny = 0.0, nz = 0.0;
  for (var i = 0; i < n; i++) {
    final (x0, y0, z0) = points[i];
    final (x1, y1, z1) = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  final length = sqrt(nx * nx + ny * ny + nz * nz);
  if (!length.isFinite || length < 1e-9) {
    throw SkpWriteError(
      'face points are collinear or degenerate; cannot compute a plane',
    );
  }
  nx /= length;
  ny /= length;
  nz /= length;
  var cx = 0.0, cy = 0.0, cz = 0.0;
  for (final p in points) {
    cx += p.$1;
    cy += p.$2;
    cz += p.$3;
  }
  cx /= n;
  cy /= n;
  cz /= n;
  final d = nx * cx + ny * cy + nz * cz;
  final span = _spanOf(points);
  final tol = (span > 1.0 ? span : 1.0) * 1e-6;
  for (final p in points) {
    final dist = nx * p.$1 + ny * p.$2 + nz * p.$3 - d;
    if (dist.abs() > tol) {
      throw SkpWriteError(
        'face points are not coplanar (point $p is ${dist.abs()} units off '
        'the fitted plane) - openskp.createVff only supports planar faces',
      );
    }
  }
  return (nx, ny, nz, d);
}

bool _isCoplanar(List<Point3> points) {
  final n = points.length;
  var nx = 0.0, ny = 0.0, nz = 0.0;
  for (var i = 0; i < n; i++) {
    final (x0, y0, z0) = points[i];
    final (x1, y1, z1) = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  final length = sqrt(nx * nx + ny * ny + nz * nz);
  if (!length.isFinite || length < 1e-9) {
    throw SkpWriteError(
      'face points are collinear or degenerate; cannot compute a plane',
    );
  }
  nx /= length;
  ny /= length;
  nz /= length;
  var cx = 0.0, cy = 0.0, cz = 0.0;
  for (final p in points) {
    cx += p.$1;
    cy += p.$2;
    cz += p.$3;
  }
  cx /= n;
  cy /= n;
  cz /= n;
  final d = nx * cx + ny * cy + nz * cz;
  final span = _spanOf(points);
  final tol = (span > 1.0 ? span : 1.0) * 1e-6;
  return points.every(
    (p) => (nx * p.$1 + ny * p.$2 + nz * p.$3 - d).abs() <= tol,
  );
}

class _GroupPlacementSpec {
  final Point3 translation;
  final Matrix3x3? matrix3x3;
  final Rotation? rotation;
  final int? material;
  final int? layer;
  final bool hidden;
  String name;

  _GroupPlacementSpec({
    required this.translation,
    required this.matrix3x3,
    required this.rotation,
    required this.material,
    required this.layer,
    required this.hidden,
  }) : name = '';
}

// ── Component definitions & groups ───────────────────────────────────────

/// A VFF component definition under construction.
///
/// Construct via [VffBuilder.addComponentDefinition] (callback style, matching
/// classic `create()`) or [VffBuilder.openComponentDefinition] (explicit
/// [close]). A definition can hold its own faces and nested component instances
/// or groups.
class VffComponentDefinitionBuilder {
  final VffBuilder _builder;
  final String name;
  final int kind;
  final VffEntityEditor? _owner;
  final VffComponentDefinitionBuilder? _parent;
  final Set<VffComponentDefinitionBuilder> _children = {};
  final _GroupPlacementSpec? _placement;
  final int _containerId;
  late final VffEntityEditor _editor;
  final bool _alwaysFacesCamera;
  final bool _shadowsFaceSun;
  final Uint8List? _guid;

  bool _closed = false;
  int? _instanceId;

  VffComponentDefinitionBuilder._(
    this._builder,
    this.name, {
    this.kind = 0,
    VffEntityEditor? owner,
    _GroupPlacementSpec? placement,
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
    Uint8List? guid,
    VffComponentDefinitionBuilder? parent,
  })  : _owner = owner,
        _placement = placement,
        _alwaysFacesCamera = alwaysFacesCamera,
        _shadowsFaceSun = shadowsFaceSun,
        _guid = guid,
        _parent = parent,
        _containerId = _builder._template.allocId() {
    _builder._openDefinitions.add(this);
    parent?._children.add(this);
    _editor = VffEntityEditor(
      _builder._template,
      containerId: _containerId,
    );
  }

  /// Persistent container ID of this closed definition.
  int get id {
    if (!_closed) {
      throw SkpWriteError('definition is still open');
    }
    return _containerId;
  }

  /// Placed instance ID if this builder was created by `addGroup` / `openGroup`.
  int? get instanceId => _instanceId;

  /// Whether this definition is a group (`kind == 1`).
  bool get isGroup => kind == 1;

  /// Whether this definition has been closed.
  bool get isClosed => _closed;

  /// Bounding box `[minX, minY, minZ, maxX, maxY, maxZ]` of this definition's
  /// geometry, or `null` if empty.
  List<double>? get bounds =>
      _editor.bounds == null ? null : List<double>.unmodifiable(_editor.bounds!);

  void _ensureOpen() {
    if (_closed) {
      throw SkpWriteError('this definition is already closed');
    }
  }

  /// Add one planar face (with optional holes, materials, layer, edge flags,
  /// or `autoTriangulate`) inside this definition.
  void addFace(
    List<Point3> points, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    bool softEdges = false,
    bool smoothEdges = false,
    bool hiddenEdges = false,
    bool autoTriangulate = false,
    List<List<Point3>> holes = const [],
  }) {
    _ensureOpen();
    _builder._addFaceTo(
      _editor,
      points,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
      hiddenEdges: hiddenEdges,
      autoTriangulate: autoTriangulate,
      holes: holes,
    );
  }

  /// Place an instance of a closed [definition] inside this definition.
  void addInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _editor.addInstance(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
    );
  }

  /// Place a group instance referencing a closed [definition] inside this
  /// definition.
  void addGroupInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _editor.addGroup(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
    );
  }

  /// Start a nested group inside this definition, run [body], then close and
  /// place it immediately.
  VffGroupBuilder addGroup(
    void Function(VffGroupBuilder group) body, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    final grp = openGroup(
      name: name,
      translation: translation,
      matrix3x3: matrix3x3,
      rotation: rotation,
      material: material,
      layer: layer,
      hidden: hidden,
    );
    body(grp);
    grp.close();
    return grp;
  }

  /// Open a nested group inside this definition for explicit [close] lifecycle.
  VffGroupBuilder openGroup({
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._validateMaterial(material);
    _builder._validateLayer(layer);
    _matrix13(translation, matrix3x3, rotation);
    return VffGroupBuilder._(
      _builder,
      name,
      owner: _editor,
      parent: this,
      placement: _GroupPlacementSpec(
        translation: translation,
        matrix3x3: matrix3x3,
        rotation: rotation,
        material: material,
        layer: layer,
        hidden: hidden,
      ),
    );
  }

  /// Finalize this definition, register it in `0x01F9`, and (for groups) place
  /// its instance in the owner container.
  VffComponentDefinitionBuilder close() {
    if (!_closed) {
      if (_children.isNotEmpty) {
        final child = _children.first;
        throw SkpWriteError(
          "component definition '$name' has an open group or definition "
          "'${child.name}' - close it before closing '$name'",
        );
      }
      final parent = _parent;
      if (parent != null && parent._closed) {
        throw SkpWriteError(
          "component definition '${parent.name}' is already closed - "
          "cannot close '$name' after it",
        );
      }
      _editor.finalize();
      _builder._template.addDefinition(
        _editor.container,
        name,
        _containerId,
        kind: kind,
        guid: _guid,
        alwaysFacesCamera: _alwaysFacesCamera,
        shadowsFaceSun: _shadowsFaceSun,
      );
      _closed = true;
      _builder._openDefinitions.remove(this);
      parent?._children.remove(this);
      final placement = _placement;
      if (placement != null) {
        _instanceId = _owner!.addGroup(
          _containerId,
          _matrix13(
            placement.translation,
            placement.matrix3x3,
            placement.rotation,
          ),
          definitionBounds: _editor.bounds,
          name: placement.name,
          material: placement.material,
          layer: placement.layer,
          hidden: placement.hidden,
        );
      }
    }
    return this;
  }
}

/// A VFF group: a definition (`kind == 1`) plus the placement created on close.
class VffGroupBuilder extends VffComponentDefinitionBuilder {
  VffGroupBuilder._(
    VffBuilder builder,
    String? name, {
    required VffEntityEditor owner,
    required _GroupPlacementSpec placement,
    VffComponentDefinitionBuilder? parent,
  }) : super._(
          builder,
          builder._uniqueDefinitionName(
            (name == null || name.isEmpty) ? 'Group' : name,
          ),
          kind: 1,
          owner: owner,
          placement: placement,
          parent: parent,
        ) {
    placement.name = this.name;
  }
}

// ── VffBuilder ───────────────────────────────────────────────────────────

/// Native VFF (SketchUp 2021+) `.skp` file builder.
class VffBuilder {
  late final VffTemplate _template;
  late final VffEntityEditor _root;

  /// Registered materials by name -> persistent entity ID.
  late final Map<String, int> materialsByName;

  /// Registered tags/layers by name -> persistent entity ID.
  late final Map<String, int> layersByName;

  final Set<VffComponentDefinitionBuilder> _openDefinitions = {};
  late final Set<String> _definitionNames;

  /// Create a builder starting from [buildBlankVff] (when [template] is `null`)
  /// or an existing VFF file path (`String`), raw bytes (`Uint8List` /
  /// `List<int>`), or [BlankDocumentVff].
  VffBuilder({
    Object? template,
    int? guidSeed,
    int? saveTime,
    int? definitionTime,
    Object? modelGuid,
  }) {
    final opts = VffTemplateOptions(
      guidSeed: guidSeed,
      saveTime: saveTime,
      definitionTime: definitionTime,
      modelGuid: modelGuid,
    );
    try {
      if (template == null) {
        _template = VffTemplate.fromBlankDocument(buildBlankVff(), opts);
      } else if (template is BlankDocumentVff) {
        _template = VffTemplate.fromBlankDocument(template, opts);
      } else if (template is Uint8List) {
        _template = VffTemplate.fromBytes(template, opts);
      } else if (template is List<int>) {
        _template = VffTemplate.fromBytes(Uint8List.fromList(template), opts);
      } else if (template is String) {
        Uint8List raw;
        try {
          raw = File(template).readAsBytesSync();
        } on FileSystemException catch (exc) {
          throw SkpWriteError("cannot read VFF template '$template': $exc");
        }
        _template = VffTemplate.fromBytes(raw, opts);
      } else {
        throw SkpWriteError(
          'unsupported VFF template source: ${template.runtimeType}',
        );
      }
      _root = VffEntityEditor(_template, container: _template.rootContainer);
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('cannot use VFF template: $exc');
    }

    materialsByName = Map<String, int>.from(_template.materials);
    layersByName = Map<String, int>.from(_template.layers);
    _definitionNames = {
      for (final def in _template.definitions)
        if (def.name.isNotEmpty) def.name.toLowerCase(),
    };
  }

  String _uniqueDefinitionName(String name) {
    if (!_definitionNames.contains(name.toLowerCase())) {
      _definitionNames.add(name.toLowerCase());
      return name;
    }
    var counter = 1;
    while (_definitionNames.contains('$name#$counter'.toLowerCase())) {
      counter += 1;
    }
    final unique = '$name#$counter';
    _definitionNames.add(unique.toLowerCase());
    return unique;
  }

  // -- materials & layers -------------------------------------------------

  /// Register a solid-colour material and return its handle for [addFace] /
  /// [addInstance].
  ///
  /// [rgba] is `[r, g, b]` or `[r, g, b, a]` in `0..255`. An alpha below 255
  /// without an explicit [opacity] sets the material's opacity to `a / 255`;
  /// an explicit [opacity] wins.
  int addMaterial(
    String name,
    List<int> rgba, {
    double? opacity,
  }) {
    final existing = materialsByName[name];
    if (existing != null) return existing;
    final (red, green, blue, alpha) = _validatedRgba(rgba, opacity);
    var resolvedOpacity = opacity;
    if (resolvedOpacity == null && alpha < 255) {
      resolvedOpacity = alpha / 255.0;
    }
    try {
      final id = _template.addMaterial(
        name,
        (red, green, blue),
        opacity: resolvedOpacity ?? 1.0,
      );
      materialsByName[name] = id;
      return id;
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  /// Register a tag/layer and return its handle for [addFace] / [addInstance].
  int addLayer(
    String name, {
    List<int>? color,
    bool hidden = false,
  }) {
    final existing = layersByName[name];
    if (existing != null) return existing;
    VffRgb? rgb;
    if (color != null) {
      final (r, g, b, _) = _validatedRgba(color);
      rgb = (r, g, b);
    }
    try {
      final id = _template.addLayer(name, color: rgb, hidden: hidden);
      layersByName[name] = id;
      return id;
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  // -- validation ---------------------------------------------------------

  void _validateMaterial(int? material) {
    if (material != null &&
        material != 0 &&
        !_template.materialIds.containsKey(material)) {
      throw SkpWriteError('unknown material handle: $material');
    }
  }

  void _validateLayer(int? layer) {
    if (layer != null &&
        layer != 0 &&
        !_template.layerIds.containsKey(layer)) {
      throw SkpWriteError('unknown layer handle: $layer');
    }
  }

  void _checkPlacement(
    VffComponentDefinitionBuilder definition,
    Point3 translation,
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
  ) {
    if (!identical(definition._builder, this)) {
      throw SkpWriteError('the definition belongs to a different builder');
    }
    if (!definition._closed) {
      throw SkpWriteError('close the definition before placing instances');
    }
    _validateMaterial(material);
    _validateLayer(layer);
    _matrix13(translation, matrix3x3, rotation);
  }

  // -- geometry -----------------------------------------------------------

  void _addFaceTo(
    VffEntityEditor editor,
    List<Point3> points, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    bool softEdges = false,
    bool smoothEdges = false,
    bool hiddenEdges = false,
    bool autoTriangulate = false,
    List<List<Point3>> holes = const [],
  }) {
    _validateMaterial(material);
    _validateMaterial(backMaterial);
    _validateLayer(layer);
    final outer = _validatePoints(points, 'face');
    if (outer.length < 3) {
      throw SkpWriteError('a face needs at least 3 points');
    }
    final rings = <List<Point3>>[];
    for (final hole in holes) {
      final ring = _validatePoints(hole, 'hole');
      if (ring.length < 3) {
        throw SkpWriteError('a hole needs at least 3 points');
      }
      rings.add(ring);
    }
    final flags = _edgeFlags(hiddenEdges, softEdges, smoothEdges);
    if (rings.isNotEmpty || !autoTriangulate) {
      final (nx, ny, nz, planeD) = _planeFromPolygon(outer);
      final span = _spanOf(outer);
      final tol = (span > 1.0 ? span : 1.0) * 1e-6;
      for (final ring in rings) {
        for (final p in ring) {
          final dist = nx * p.$1 + ny * p.$2 + nz * p.$3 - planeD;
          if (dist.abs() > tol) {
            throw SkpWriteError(
              'hole point $p is ${dist.abs()} units off the face\'s own plane - '
              'a hole must lie on the same plane as the outer boundary',
            );
          }
        }
      }
    }
    final coplanar = _isCoplanar(outer);
    if (rings.isNotEmpty ||
        !autoTriangulate ||
        outer.length == 3 ||
        coplanar) {
      try {
        editor.addFace(
          outer,
          material: material,
          layer: layer,
          backMaterial: backMaterial,
          hidden: hidden,
          holes: rings,
          edgeFlags: flags,
        );
      } on SkpWriteError {
        rethrow;
      } catch (exc) {
        throw SkpWriteError('$exc');
      }
      return;
    }
    for (var i = 1; i < outer.length - 1; i++) {
      final triangle = [outer[0], outer[i], outer[i + 1]];
      try {
        editor.addFace(
          triangle,
          material: material,
          layer: layer,
          backMaterial: backMaterial,
          hidden: hidden,
          edgeFlags: flags,
        );
      } on SkpWriteError {
        rethrow;
      } catch (exc) {
        throw SkpWriteError('$exc');
      }
    }
  }

  /// Add one planar face (in inches) to the model root.
  void addFace(
    List<Point3> points, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    bool softEdges = false,
    bool smoothEdges = false,
    bool hiddenEdges = false,
    bool autoTriangulate = false,
    List<List<Point3>> holes = const [],
  }) {
    _addFaceTo(
      _root,
      points,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
      hiddenEdges: hiddenEdges,
      autoTriangulate: autoTriangulate,
      holes: holes,
    );
  }

  // -- definitions, groups & instances ------------------------------------

  /// Create a reusable component definition, run [body] to populate its
  /// geometry, and close it before returning its handle for [addInstance].
  VffComponentDefinitionBuilder addComponentDefinition(
    String name,
    void Function(VffComponentDefinitionBuilder def) body, {
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
    String? guid,
    bool isGroup = false,
  }) {
    final def = openComponentDefinition(
      name,
      alwaysFacesCamera: alwaysFacesCamera,
      shadowsFaceSun: shadowsFaceSun,
      guid: guid,
      isGroup: isGroup,
    );
    body(def);
    def.close();
    return def;
  }

  /// Open a reusable component definition for explicit [VffComponentDefinitionBuilder.close].
  VffComponentDefinitionBuilder openComponentDefinition(
    String name, {
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
    String? guid,
    bool isGroup = false,
  }) {
    final guidBytes = (guid != null && guid.isNotEmpty) ? _archiveUuid(guid) : null;
    return VffComponentDefinitionBuilder._(
      this,
      _uniqueDefinitionName(name),
      kind: isGroup ? 1 : 0,
      alwaysFacesCamera: alwaysFacesCamera,
      shadowsFaceSun: shadowsFaceSun,
      guid: guidBytes,
    );
  }

  /// Create a root-level group (`kind == 1`), run [body], then close and place
  /// it immediately.
  VffGroupBuilder addGroup(
    void Function(VffGroupBuilder group) body, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    final grp = openGroup(
      name: name,
      translation: translation,
      matrix3x3: matrix3x3,
      rotation: rotation,
      material: material,
      layer: layer,
      hidden: hidden,
    );
    body(grp);
    grp.close();
    return grp;
  }

  /// Open a root-level group for explicit [VffComponentDefinitionBuilder.close].
  VffGroupBuilder openGroup({
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    _validateMaterial(material);
    _validateLayer(layer);
    _matrix13(translation, matrix3x3, rotation);
    return VffGroupBuilder._(
      this,
      name,
      owner: _root,
      placement: _GroupPlacementSpec(
        translation: translation,
        matrix3x3: matrix3x3,
        rotation: rotation,
        material: material,
        layer: layer,
        hidden: hidden,
      ),
    );
  }

  /// Place one instance of a closed [definition] in the model root.
  void addInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    _checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _root.addInstance(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
    );
  }

  /// Place one root-level group instance referencing a closed [definition].
  void addGroupInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    bool hidden = false,
  }) {
    _checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _root.addGroup(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
    );
  }

  // -- document settings & output -----------------------------------------

  /// Set the file/model UUID (canonical 32 hex digits or 8-4-4-4-12).
  void setGuid(String guid) {
    _template.options.modelGuid = _archiveUuid(guid);
  }

  /// Accept the default document settings; non-default values throw
  /// [SkpWriteError] until VFF document-option patching is implemented.
  void setDocumentOptions(DocumentOptions options) {
    if (options.lengthUnit != 0 ||
        options.lengthPrecision != 3 ||
        options.styleItems.isNotEmpty) {
      throw SkpWriteError(
        'VFF document options are not supported by the VFF writer yet',
      );
    }
  }

  /// Serialize and return the finished VFF `.skp` bytes.
  Uint8List toBytes() {
    if (_openDefinitions.isNotEmpty) {
      final openDef = _openDefinitions.first;
      throw SkpWriteError(
        "component definition '${openDef.name}' is still open - close it "
        'before saving the file',
      );
    }
    _root.finalize();
    try {
      return _template.build();
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  /// Write the finished VFF `.skp` file to [path].
  void save(String path) {
    File(path).writeAsBytesSync(toBytes());
  }
}

/// Start building a new SketchUp 2021+ (VFF) `.skp` file from scratch or from
/// an existing VFF [template].
VffBuilder createVff({
  Object? template,
  int? guidSeed,
  int? saveTime,
  int? definitionTime,
  Object? modelGuid,
}) {
  return VffBuilder(
    template: template,
    guidSeed: guidSeed,
    saveTime: saveTime,
    definitionTime: definitionTime,
    modelGuid: modelGuid,
  );
}
