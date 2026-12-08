import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:archive/archive.dart';

import 'dae_export.dart';
import 'model.dart';
import 'parser.dart';
import 'scene.dart';

/// Tags SketchUp creates for the ground it imports with a geo-location.
final RegExp locationTags =
    RegExp(r'^(Location|Google Earth) (Terrain|Snapshot)$');

/// Supported KML `<altitudeMode>` values.
const List<String> altitudeModes = <String>[
  'relativeToGround',
  'absolute',
  'clampToGround',
];

/// Geographic origin placement (WGS84 latitude, longitude, and clockwise north heading).
class GeoLocation {
  /// Latitude in degrees (`[-90, 90]`, WGS84).
  final double latitude;

  /// Longitude in degrees (`[-180, 180]`, WGS84).
  final double longitude;

  /// Degrees clockwise from true north that the model's green (+Y) axis points to.
  final double heading;

  /// Creates a validated [GeoLocation].
  GeoLocation(this.latitude, this.longitude, [this.heading = 0.0]) {
    if (!latitude.isFinite || latitude < -90.0 || latitude > 90.0) {
      throw RangeError('latitude must be within [-90, 90], not $latitude');
    }
    if (!longitude.isFinite || longitude < -180.0 || longitude > 180.0) {
      throw RangeError('longitude must be within [-180, 180], not $longitude');
    }
  }

  @override
  bool operator ==(Object other) =>
      identical(this, other) ||
      (other is GeoLocation &&
          latitude == other.latitude &&
          longitude == other.longitude &&
          heading == other.heading);

  @override
  int get hashCode => Object.hash(latitude, longitude, heading);

  @override
  String toString() =>
      'GeoLocation(latitude: $latitude, longitude: $longitude, heading: $heading)';
}

bool _isTruthy(Object? value) {
  if (value == null) return false;
  if (value is bool) return value;
  if (value is num) return value != 0 && !value.isNaN;
  if (value is String) {
    final s = value.trim().toLowerCase();
    return s == '1' || s == 'true' || s == 'yes';
  }
  if (value is Iterable) return value.isNotEmpty;
  if (value is Map) return value.isNotEmpty;
  return true;
}

double? _toDouble(Object? value) {
  if (value == null) return null;
  if (value is num) {
    final d = value.toDouble();
    return d.isFinite ? d : null;
  }
  if (value is bool) return value ? 1.0 : 0.0;
  if (value is String) {
    final trimmed = value.trim();
    if (trimmed.isEmpty) return null;
    final parsed = double.tryParse(trimmed);
    return (parsed != null && parsed.isFinite) ? parsed : null;
  }
  return null;
}

/// Reads a [GeoLocation] from a model's attribute dictionaries, returning `null`
/// unless `GeoReference.UsesGeoReferencing` is set.
GeoLocation? locationFromAttributes(
  Map<String, Map<String, Object?>>? attributeDictionaries,
) {
  final geo = attributeDictionaries?['GeoReference'];
  if (geo == null || !_isTruthy(geo['UsesGeoReferencing'])) {
    return null;
  }
  final latitude = _toDouble(geo['Latitude']);
  final longitude = _toDouble(geo['Longitude']);
  if (latitude == null || longitude == null) {
    return null;
  }
  final northRaw = geo['GeoReferenceNorthAngle'];
  final north = _isTruthy(northRaw) ? (_toDouble(northRaw) ?? 0.0) : 0.0;
  var heading = ((360.0 - north) % 360.0 + 360.0) % 360.0;
  if (heading > 180.0) {
    heading -= 360.0;
  }
  return GeoLocation(latitude, longitude, heading);
}

/// Reads the model's own geo-location, or `null` when it is not geo-located.
GeoLocation? locationFromModel(SkpModel model) {
  return locationFromAttributes(model.attributeDictionaries);
}

/// Default KMZ primitive filter: skips SketchUp's imported location ground and
/// anything on a hidden tag.
PrimitiveFilter defaultKmzInclude(Scene scene) {
  final hidden = <String>{
    for (final e in scene.layerHidden.entries)
      if (e.value) e.key,
  };
  return (GlbPrimitive _, MeshMetadata? meta) {
    final layer = meta?.layer ?? '';
    return !(locationTags.hasMatch(layer) || hidden.contains(layer));
  };
}

String _formatGeneral(double v) {
  if (v == 0.0) return '0';
  if (!v.isFinite) return v.toString();
  final abs = v.abs();
  final exp = (math.log(abs) / math.ln10).floor();
  if (exp >= -4 && exp < 6) {
    final decimals = math.max(0, 5 - exp);
    final s = v.toStringAsFixed(decimals);
    if (decimals == 0) return s;
    var end = s.length;
    while (end > 0 && s.codeUnitAt(end - 1) == 0x30) {
      end--;
    }
    if (end > 0 && s.codeUnitAt(end - 1) == 0x2E) {
      end--;
    }
    return s.substring(0, end);
  }
  final sci = v.toStringAsExponential(5);
  final ePos = sci.indexOf('e');
  var mant = sci.substring(0, ePos);
  var mEnd = mant.length;
  while (mEnd > 0 && mant.codeUnitAt(mEnd - 1) == 0x30) {
    mEnd--;
  }
  if (mEnd > 0 && mant.codeUnitAt(mEnd - 1) == 0x2E) {
    mEnd--;
  }
  mant = mant.substring(0, mEnd);
  final expPart = sci.substring(ePos + 1);
  final sign = expPart.startsWith('-') ? '-' : '+';
  final digits = expPart.replaceFirst(RegExp(r'^[+-]'), '').padLeft(2, '0');
  return '${mant}e$sign$digits';
}

/// Builds the KML 2.2 document placing one COLLADA model at [location].
String toKml(
  String name,
  GeoLocation location,
  String modelHref, {
  double altitude = 0.0,
  String altitudeMode = 'relativeToGround',
  double height = 0.0,
}) {
  if (!altitudeModes.contains(altitudeMode)) {
    throw ArgumentError.value(
      altitudeMode,
      'altitudeMode',
      'must be one of $altitudeModes',
    );
  }
  final lat =
      (location.latitude == 0.0 ? 0.0 : location.latitude).toStringAsFixed(8);
  final lon =
      (location.longitude == 0.0 ? 0.0 : location.longitude).toStringAsFixed(8);
  final viewRange = math.max(200.0, 4.0 * height).toStringAsFixed(0);
  final heading =
      (location.heading == 0.0 ? 0.0 : location.heading).toStringAsFixed(6);

  return '<?xml version="1.0" encoding="UTF-8"?>\n'
      '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
      '<name>${daeXmlAttr(name)}</name><Placemark><name>${daeXmlAttr(name)}</name>'
      '<LookAt><longitude>$lon</longitude><latitude>$lat</latitude>'
      '<altitude>0</altitude><heading>0</heading><tilt>60</tilt>'
      '<range>$viewRange</range><altitudeMode>relativeToGround</altitudeMode></LookAt>'
      '<Model><altitudeMode>$altitudeMode</altitudeMode>'
      '<Location><longitude>$lon</longitude><latitude>$lat</latitude>'
      '<altitude>${_formatGeneral(altitude)}</altitude></Location>'
      '<Orientation><heading>$heading</heading><tilt>0</tilt><roll>0</roll></Orientation>'
      '<Scale><x>1</x><y>1</y><z>1</z></Scale>'
      '<Link><href>${daeXmlAttr(modelHref)}</href></Link></Model></Placemark></Document></kml>\n';
}

String _stemFromSkpPath(String skpPath) {
  if (skpPath == '<memory>' || skpPath.isEmpty) return 'model';
  final base = skpPath.replaceAll(RegExp(r'^.*[/\\]'), '');
  final dot = base.lastIndexOf('.');
  final stem = dot > 0 ? base.substring(0, dot) : base;
  return stem.isNotEmpty ? stem : 'model';
}

/// Builds a KMZ archive (ZIP bytes) for an [SkpFile].
Uint8List toKmzBytes(
  SkpFile skp, {
  GeoLocation? location,
  double altitude = 0.0,
  String altitudeMode = 'relativeToGround',
  PrimitiveFilter? include,
  Scene? scene,
  String? name,
}) {
  var resolvedLocation = location;
  if (resolvedLocation == null) {
    resolvedLocation = locationFromModel(skp.parse());
    if (resolvedLocation == null) {
      throw ArgumentError(
        '${skp.path} is not geo-located in SketchUp; pass location: GeoLocation(latitude, longitude)',
      );
    }
  }
  final resolvedScene = scene ?? skp.buildScene();
  final label =
      (name != null && name.isNotEmpty) ? name : _stemFromSkpPath(skp.path);
  final doc = toDae(
    resolvedScene,
    textureDir: 'textures',
    include: include ?? defaultKmzInclude(resolvedScene),
    name: label,
  );
  final height = doc.bounds != null ? doc.bounds!.$2.$3 : 0.0;
  final kml = toKml(
    label,
    resolvedLocation,
    'models/model.dae',
    altitude: altitude,
    altitudeMode: altitudeMode,
    height: height,
  );

  final archive = Archive();
  // Google Earth opens the first .kml in the archive, so it goes first.
  archive
      .add(ArchiveFile.bytes('doc.kml', Uint8List.fromList(utf8.encode(kml))));
  archive.add(
    ArchiveFile.bytes(
        'models/model.dae', Uint8List.fromList(utf8.encode(doc.xml))),
  );
  for (final entry in doc.textures.entries) {
    archive.add(ArchiveFile.bytes('models/${entry.key}', entry.value));
  }
  return ZipEncoder().encodeBytes(archive);
}

/// Writes a Google Earth `.kmz` file for an [SkpFile].
void exportKmz(
  SkpFile skp,
  String outputPath, {
  GeoLocation? location,
  double altitude = 0.0,
  String altitudeMode = 'relativeToGround',
  PrimitiveFilter? include,
  Scene? scene,
  String? name,
}) {
  final bytes = toKmzBytes(
    skp,
    location: location,
    altitude: altitude,
    altitudeMode: altitudeMode,
    include: include,
    scene: scene,
    name: name,
  );
  final outFile = File(outputPath);
  outFile.parent.createSync(recursive: true);
  outFile.writeAsBytesSync(bytes);
}
