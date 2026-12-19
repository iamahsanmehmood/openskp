/// Minimal record-tree primitives for the SketchUp VFF `model.dat` format.
///
/// A VFF `model.dat` is a single record tree: every record is a 16-bit tag, a
/// 32-bit payload length, and the payload; a container's payload is exactly a
/// sequence of child records. Tags are stored little-endian, so the two bytes
/// `f4 01` are the tag written here as `0x01f4`.
///
/// Ported from `openskp._vff_writer.tlv`.
library;

import 'dart:math' show max, min, sqrt;
import 'dart:typed_data';

import '../create.dart' show Point3;

const int _headerSize = 6;
const int _maxRecordDepth = 64;

/// One TLV record.
///
/// A record is either a leaf ([payload] holds its bytes) or a container
/// ([children] holds its sub-records, and the payload is re-derived when the
/// tree is encoded). Exactly one of the two is active.
class VffRecord {
  final int tag;
  Uint8List payload;
  List<VffRecord>? children;

  VffRecord(
    this.tag, {
    Uint8List? payload,
    this.children,
  }) : payload = children != null
            ? Uint8List(0)
            : (payload != null ? Uint8List.fromList(payload) : Uint8List(0)) {
    if (tag < 0 || tag > 0xFFFF) {
      throw ArgumentError.value(tag, 'tag', 'record tag out of range');
    }
  }

  bool get isContainer => children != null;

  /// Return the encoded payload (children encoded first, when any).
  Uint8List value() {
    final kids = children;
    if (kids == null) return payload;
    return encodeRecords(kids);
  }

  /// Encode this record (6-byte header + body).
  Uint8List encode() {
    final body = value();
    if (body.length > 0xFFFFFFFF) {
      throw StateError('VFF record 0x${tag.toRadixString(16)} body exceeds 4 GiB');
    }
    final out = Uint8List(_headerSize + body.length);
    final view = ByteData.sublistView(out);
    view.setUint16(0, tag, Endian.little);
    view.setUint32(2, body.length, Endian.little);
    out.setRange(_headerSize, out.length, body);
    return out;
  }

  /// First direct child with [childTag], or `null`.
  VffRecord? child(int childTag) {
    final kids = children;
    if (kids == null) return null;
    for (final candidate in kids) {
      if (candidate.tag == childTag) return candidate;
    }
    return null;
  }

  /// All direct children with [childTag].
  List<VffRecord> childrenWith(int childTag) {
    final kids = children;
    if (kids == null) return const [];
    return [
      for (final candidate in kids)
        if (candidate.tag == childTag) candidate,
    ];
  }

  @override
  String toString() {
    final kind = isContainer ? 'container' : 'leaf';
    final hex = tag.toRadixString(16).padLeft(4, '0');
    return 'VffRecord(0x$hex, $kind, ${value().length} bytes)';
  }
}

List<VffRecord>? _tryParse(
  Uint8List data,
  int start,
  int end,
  Set<int> containers,
  int depth,
) {
  if (depth > _maxRecordDepth) return null;
  final view = ByteData.sublistView(data);
  final records = <VffRecord>[];
  var pos = start;
  while (pos < end) {
    if (end - pos < _headerSize) return null;
    final tag = view.getUint16(pos, Endian.little);
    final size = view.getUint32(pos + 2, Endian.little);
    final bodyStart = pos + _headerSize;
    if (size > end - bodyStart) return null;
    final bodyEnd = bodyStart + size;
    List<VffRecord>? children;
    if (size > 0 && containers.contains(tag)) {
      children = _tryParse(data, bodyStart, bodyEnd, containers, depth + 1);
    }
    if (children == null) {
      records.add(
        VffRecord(tag, payload: Uint8List.sublistView(data, bodyStart, bodyEnd)),
      );
    } else {
      records.add(VffRecord(tag, children: children));
    }
    pos = bodyEnd;
  }
  return records;
}

/// Parse [data] as a sequence of VFF records.
///
/// [containers] names the tags whose payload should be walked into; every
/// other tag is kept as opaque bytes. With [strict] the whole buffer has to
/// decode as records; a container whose payload does not decode cleanly is
/// kept as an opaque leaf instead of throwing.
List<VffRecord> parseRecords(
  Uint8List data, {
  Set<int> containers = const {},
  bool strict = true,
}) {
  final records = _tryParse(data, 0, data.length, containers, 0);
  if (records == null) {
    if (strict) {
      throw const FormatException('data does not decode as VFF records');
    }
    return [VffRecord(0, payload: data)];
  }
  return records;
}

/// Encode a sequence of [VffRecord]s back to contiguous bytes.
Uint8List encodeRecords(List<VffRecord> records) {
  final builder = BytesBuilder(copy: false);
  for (final rec in records) {
    builder.add(rec.encode());
  }
  return builder.takeBytes();
}

/// Create a leaf [VffRecord].
VffRecord vffRecord(int tag, [Uint8List? payload]) =>
    VffRecord(tag, payload: payload);

/// Concatenate byte slices into a single [Uint8List].
Uint8List concatBytes(Iterable<Uint8List> chunks) {
  final builder = BytesBuilder(copy: false);
  for (final chunk in chunks) {
    builder.add(chunk);
  }
  return builder.takeBytes();
}

/// Find the first occurrence of [needle] in [haystack] starting at [fromIndex],
/// or `-1` if not found.
int findSublist(Uint8List haystack, Uint8List needle, [int fromIndex = 0]) {
  final nLen = needle.length;
  if (nLen == 0) return fromIndex < 0 ? 0 : fromIndex;
  final start = fromIndex < 0 ? 0 : fromIndex;
  final limit = haystack.length - nLen;
  for (var i = start; i <= limit; i++) {
    var match = true;
    for (var j = 0; j < nLen; j++) {
      if (haystack[i + j] != needle[j]) {
        match = false;
        break;
      }
    }
    if (match) return i;
  }
  return -1;
}

Uint8List vffU8(int value) => Uint8List.fromList([value & 0xFF]);

Uint8List vffU16(int value) {
  final out = Uint8List(2);
  ByteData.sublistView(out).setUint16(0, value & 0xFFFF, Endian.little);
  return out;
}

Uint8List vffU32(int value) {
  final out = Uint8List(4);
  ByteData.sublistView(out).setUint32(0, value & 0xFFFFFFFF, Endian.little);
  return out;
}

Uint8List vffI32(int value) {
  final out = Uint8List(4);
  ByteData.sublistView(out).setInt32(0, value, Endian.little);
  return out;
}

Uint8List vffU64(int value) {
  final out = Uint8List(8);
  ByteData.sublistView(out).setUint64(0, value, Endian.little);
  return out;
}

Uint8List vffF32(double value) {
  final out = Uint8List(4);
  ByteData.sublistView(out).setFloat32(0, value, Endian.little);
  return out;
}

Uint8List vffF64s(List<double> values) {
  final out = Uint8List(values.length * 8);
  final view = ByteData.sublistView(out);
  for (var i = 0; i < values.length; i++) {
    view.setFloat64(i * 8, values[i], Endian.little);
  }
  return out;
}

/// Little-endian id/integer, exactly as wide as the value needs (1-8 bytes).
Uint8List vffVarint(int value) {
  if (value < 0) {
    throw ArgumentError.value(value, 'value', 'ids are unsigned');
  }
  if (value == 0) return Uint8List.fromList([0]);
  final bytes = <int>[];
  var v = value;
  while (v > 0) {
    bytes.add(v & 0xFF);
    v = v >>> 8;
  }
  return Uint8List.fromList(bytes);
}

/// Decode a little-endian variable-width unsigned integer (1-8 bytes).
int vffReadVarint(Uint8List payload) {
  if (payload.length > 8) {
    throw const FormatException('varint wider than 8 bytes');
  }
  var result = 0;
  for (var i = payload.length - 1; i >= 0; i--) {
    result = (result << 8) | payload[i];
  }
  return result;
}

/// Encode the `<width:u8> <id>` list layout of a `0x138e` record.
Uint8List vffIdList(Iterable<int> ids) {
  final out = BytesBuilder(copy: false);
  for (final id in ids) {
    final encoded = vffVarint(id);
    out.addByte(encoded.length);
    out.add(encoded);
  }
  return out.takeBytes();
}

/// Decode the `<width:u8> <id>` list layout of a `0x138e` record.
List<int> vffDecodeIdList(Uint8List payload) {
  final ids = <int>[];
  var pos = 0;
  while (pos < payload.length) {
    final width = payload[pos];
    if (width < 1 || width > 8 || pos + 1 + width > payload.length) {
      throw const FormatException('malformed entity order list');
    }
    ids.add(vffReadVarint(Uint8List.sublistView(payload, pos + 1, pos + 1 + width)));
    pos += 1 + width;
  }
  return ids;
}

/// Polygon normal from vertex order (Newell's method).
Point3 vffNewellNormal(List<Point3> points) {
  var nx = 0.0;
  var ny = 0.0;
  var nz = 0.0;
  final count = points.length;
  for (var i = 0; i < count; i++) {
    final (x1, y1, z1) = points[i];
    final (x2, y2, z2) = points[(i + 1) % count];
    nx += (y1 - y2) * (z1 + z2);
    ny += (z1 - z2) * (x1 + x2);
    nz += (x1 - x2) * (y1 + y2);
  }
  return (nx, ny, nz);
}

const double _splitF64 = 134217729.0; // 2^27 + 1 (Veltkamp-Dekker split)

(double, double) _twoSum(double a, double b) {
  final s = a + b;
  final v = s - a;
  return (s, a - (s - v) + (b - v));
}

(double, double) _twoProd(double a, double b) {
  final p = a * b;
  final ca = _splitF64 * a;
  final ah = ca - (ca - a);
  final al = a - ah;
  final cb = _splitF64 * b;
  final bh = cb - (cb - b);
  final bl = b - bh;
  return (p, ah * bh - p + ah * bl + al * bh + al * bl);
}

double _pow2(int exp) {
  final bd = ByteData(8)..setUint64(0, (exp + 1023) << 52, Endian.little);
  return bd.getFloat64(0, Endian.little);
}

int _ilogbPositive(double v) {
  final bd = ByteData(8)..setFloat64(0, v, Endian.little);
  final rawExp = (bd.getUint64(0, Endian.little) >> 52) & 0x7FF;
  if (rawExp == 0) return -1022;
  return rawExp - 1023;
}

/// Neumaier compensated 3-term float64 sum (matches Python 3.12+ `sum`).
double vffSum3(double a, double b, double c) {
  if (!a.isFinite || !b.isFinite || !c.isFinite) {
    return a + b + c;
  }
  var s = a;
  var cs = 0.0;
  for (final x in [b, c]) {
    final t = s + x;
    cs += s.abs() >= x.abs() ? s - t + x : x - t + s;
    s = t;
  }
  return s + cs;
}

/// Compensated 3D Euclidean norm (matches Python `math.hypot(x, y, z)` to 0.5 ULP).
double vffHypot3(double x, double y, double z) {
  if (!x.isFinite || !y.isFinite || !z.isFinite) {
    if (x.isInfinite || y.isInfinite || z.isInfinite) return double.infinity;
    return double.nan;
  }
  final ax = x.abs();
  final ay = y.abs();
  final az = z.abs();
  final mx = max(ax, max(ay, az));
  if (mx == 0.0) return 0.0;
  final exp = max(-1022, min(1022, _ilogbPositive(mx)));
  final scale = _pow2(-exp);
  final sx = ax * scale;
  final sy = ay * scale;
  final sz = az * scale;
  final (p1, e1) = _twoProd(sx, sx);
  final (p2, e2) = _twoProd(sy, sy);
  final (p3, e3) = _twoProd(sz, sz);
  final (s1, se1) = _twoSum(p1, p2);
  final (s2, se2) = _twoSum(s1, p3);
  final lo = e1 + e2 + e3 + se1 + se2;
  final hi = sqrt(s2);
  final (h2, he2) = _twoProd(hi, hi);
  final rem = s2 - h2 - he2 + lo;
  return (hi + rem / (2.0 * hi)) * _pow2(exp);
}

/// Normalize a 3D vector, throwing [FormatException] on zero length.
Point3 vffUnitNormal(Point3 normal) {
  final (nx, ny, nz) = normal;
  final length = sqrt(vffSum3(nx * nx, ny * ny, nz * nz));
  if (!length.isFinite || length == 0.0) {
    throw const FormatException('degenerate polygon: zero-area normal');
  }
  return (nx / length, ny / length, nz / length);
}
