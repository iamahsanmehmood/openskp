import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'core.dart';
import 'errors.dart';
import 'geometry.dart';
import 'legacy_pages.dart';
import 'legacy_styles.dart';
import 'model.dart';
import 'observability.dart';
import 'pages_dimensions.dart' show RawPage;
import 'tlv.dart';
import 'transforms.dart';

/// Legacy (classic MFC) SketchUp .skp parser - SketchUp 3 to 2020 era.
///
/// Pre-2021 .skp files are not VFF/ZIP containers: after the same UTF-16
/// header records, the body is one uncompressed MFC CArchive object stream
/// with a single global 1-based store map. This module walks that stream
/// and adapts the result to the same RawParsed shape the VFF path produces
/// (core.dart), so Parser handles both eras transparently.
///
/// Ported line-for-line from openskp/legacy.py (via the already-verified
/// TypeScript and C# ports). See that module's docstring for the full list
/// of format details that differ from the public 2017 format notes.
class LegacyParseError implements Exception {
  final String message;
  LegacyParseError(this.message);
  @override
  String toString() => 'LegacyParseError: $message';
}

const List<int> _strMarker = [0xFF, 0xFE, 0xFF];

String _decodeUtf16Le(Uint8List bytes) {
  final sb = StringBuffer();
  final count = bytes.length >> 1;
  for (int i = 0; i < count; i++) {
    final c = bytes[i * 2] | (bytes[i * 2 + 1] << 8);
    if (c >= 0xD800 && c <= 0xDFFF) {
      if (c <= 0xDBFF && i + 1 < count) {
        final low = bytes[(i + 1) * 2] | (bytes[(i + 1) * 2 + 1] << 8);
        if (low >= 0xDC00 && low <= 0xDFFF) {
          sb.writeCharCode(c);
          sb.writeCharCode(low);
          i++;
          continue;
        }
      }
      sb.writeCharCode(0xFFFD);
    } else {
      sb.writeCharCode(c);
    }
  }
  return sb.toString();
}

bool _bytesEqualAt(Uint8List a, int aOff, List<int> b) {
  if (aOff + b.length > a.length) return false;
  for (int i = 0; i < b.length; i++) {
    if (a[aOff + i] != b[i]) return false;
  }
  return true;
}

int _findBytes(Uint8List data, List<int> needle, [int start = 0, int? end]) {
  final e = end ?? data.length;
  final limit = e - needle.length;
  for (int i = start < 0 ? 0 : start; i <= limit; i++) {
    bool ok = true;
    for (int j = 0; j < needle.length; j++) {
      if (data[i + j] != needle[j]) {
        ok = false;
        break;
      }
    }
    if (ok) return i;
  }
  return -1;
}

/// Search for a byte pattern where null entries are wildcards.
int _findPattern(Uint8List data, List<int?> pattern,
    [int start = 0, int? end]) {
  final e = end ?? data.length;
  final limit = e - pattern.length;
  for (int i = start < 0 ? 0 : start; i <= limit; i++) {
    bool ok = true;
    for (int j = 0; j < pattern.length; j++) {
      final want = pattern[j];
      if (want != null && data[i + j] != want) {
        ok = false;
        break;
      }
    }
    if (ok) return i;
  }
  return -1;
}

bool _matchesAscii(Uint8List data, int offset, String str) {
  if (offset + str.length > data.length) return false;
  for (int i = 0; i < str.length; i++) {
    if (data[offset + i] != str.codeUnitAt(i)) return false;
  }
  return true;
}

/// SketchUp 2020 (v20) writes an extra, undocumented record ahead of some
/// counts that v17 does not have, which leaves the reader a few bytes early
/// and makes it read garbage as the count. The filler is an empty UTF-16
/// string record followed by zero padding:
///
///   <ff fe ff> <u8 0>        empty string
///   <zero padding>           runs up to the real count
///
/// Rather than hard-code an offset (the number of bytes before the marker
/// differs per call site), locate the marker in the short window ahead,
/// then take the first non-zero u32 that follows the padding. Only the
/// EMPTY-string form counts as filler: a real string here would mean
/// genuine data, and moving the cursor past it would corrupt the parse.
///
/// This only ever runs after a count came back implausible (or zero), so
/// files that were already parsing (v17, and the VFF path) never reach it.
///
/// [countPos] is the offset the count was read FROM (i.e. r.pos - 4).
/// Returns the corrected count, or null when this is not the v20 layout.
/// Widest zero padding seen between the v20 filler's empty string and the
/// count that follows it (9 and 13 bytes occur in real files; the ceiling
/// leaves room without letting the probe wander into unrelated records).
const int _maxV20FillerPad = 29;

/// Locates the count that follows a v20 filler record, given the offset the
/// bad count was read from. Pure byte logic, exported for tests; see
/// [retryCountAfterV20Filler] for how it is used.
///
/// Returns the count and the offset just past it, or null when the bytes do
/// not match the filler layout.
({int count, int next})? findCountAfterV20Filler(
  Uint8List data,
  int countPos,
  int limit, [
  Archive? ar,
]) {
  int markerAt = -1;
  for (int i = countPos; i < countPos + 12 && i + 4 <= data.length; i++) {
    if (data[i] == 0xFF && data[i + 1] == 0xFE && data[i + 2] == 0xFF) {
      markerAt = i;
      break;
    }
  }
  if (markerAt < 0) return null;
  if (data[markerAt + 3] != 0) return null; // non-empty string: real data

  // The count sits past a run of zero padding whose length varies per call
  // site (9 and 13 bytes both occur in real files), but always lands at
  // markerAt + 4 + pad with pad % 4 == 1. Step through those candidate
  // offsets and take the first plausible u32.
  //
  // Deliberately NOT "scan forward to the first non-zero byte": a count
  // that is an exact multiple of 256 has a 0x00 low byte, which such a scan
  // cannot tell apart from padding, so it would skip into the count and
  // misalign every later read. Probing whole u32s at 4-byte strides never
  // inspects an individual byte, so those counts round-trip correctly.
  for (int pad = 1; pad <= _maxV20FillerPad; pad += 4) {
    final at = markerAt + 4 + pad;
    if (at + 4 > data.length) break;
    final count = Tlv.readU32(data, at);
    if (count > 0 &&
        count <= limit &&
        (ar == null || _plausibleListTag(ar, data, at + 4))) {
      return (count: count, next: at + 4);
    }
  }
  return null;
}

int? retryCountAfterV20Filler(LR r, int countPos, int limit, [Archive? ar]) {
  final hit = findCountAfterV20Filler(r.data, countPos, limit, ar);
  if (hit == null) return null;
  r.pos = hit.next;
  return hit.count;
}

/// The SketchUp 2020 layout of a model with NO component definitions AND no
/// root entities. [findCountAfterV20Filler] cannot see it: behind the filler
/// (an empty string record, then 13 bytes of padding) the only count is the
/// ROOT entity count, and it is 0, which that search skips as "no count".
///
/// Returns the offset of that root count (so the caller can put the cursor
/// there and read the zero), or null when the bytes are not that layout: the
/// empty string record has to sit within 12 bytes of [countPos], and the 13
/// padding bytes and the count behind it have to be all zero.
int? findEmptyRootAfterV20Filler(Uint8List data, int countPos) {
  var markerAt = -1;
  for (var i = countPos; i < countPos + 12 && i + 4 <= data.length; i++) {
    if (data[i] == 0xFF && data[i + 1] == 0xFE && data[i + 2] == 0xFF) {
      markerAt = i;
      break;
    }
  }
  // none, or a non-empty string: real data
  if (markerAt < 0 || data[markerAt + 3] != 0) return null;
  final rootCountAt = markerAt + 4 + 13;
  if (rootCountAt + 4 > data.length) return null;
  for (var i = markerAt + 3; i < rootCountAt + 4; i++) {
    if (data[i] != 0) return null;
  }
  return rootCountAt;
}

/// True when the u16 at [at] can legally start an object read: a null, an
/// escape, a class definition, a class-ref to a KNOWN class, or an object
/// back-ref within the allocated range.
bool _plausibleListTag(Archive ar, Uint8List data, int at) {
  if (at + 2 > data.length) return false;
  final t = Tlv.readU16(data, at);
  if (t == 0x0000 || t == 0x7FFF || t == 0xFFFF) return true;
  if ((t & 0x8000) != 0) {
    final ent = ar.slots[t & 0x7FFF];
    return ent != null && ent.kind == 'class';
  }
  return t < ar.nextSlot;
}

/// True when the bytes at [p] are an MFC class-ref to class [slot]. Mirrors
/// both encodings Archive.readObject decodes: the short 16-bit form
/// (0x8000|slot) and, for slots past 0x7FFF, the big-tag escape (0x7FFF
/// followed by a u32 of 0x80000000|slot).
bool isClassRef(Uint8List data, int p, int slot) {
  if (slot < 0x7FFF) {
    return p + 2 <= data.length && Tlv.readU16(data, p) == (0x8000 | slot);
  }
  return p + 6 <= data.length &&
      Tlv.readU16(data, p) == 0x7FFF &&
      Tlv.readU32(data, p + 2) == (0x80000000 | slot);
}

/// True when the bytes at [at] begin a CComponentDefinition entry: its
/// first-use class declaration, a class-ref to its known slot, or an object
/// back-reference to a CComponentDefinition already in the store map.
bool definitionStartsAt(Archive ar, Uint8List data, int at) {
  if (at + 26 <= data.length &&
      data[at] == 0xFF &&
      data[at + 1] == 0xFF &&
      _matchesAscii(data, at + 6, 'CComponentDefinition')) {
    return true;
  }
  final defCls = ar.classSlot['CComponentDefinition'];
  if (defCls != null && isClassRef(data, at, defCls)) {
    return true;
  }
  if (at + 2 > data.length) return false;
  final tag = Tlv.readU16(data, at);
  int slot;
  if (tag == 0x7FFF) {
    if (at + 6 > data.length) return false;
    final big = Tlv.readU32(data, at + 2);
    if ((big & 0x80000000) != 0) return false;
    slot = big;
  } else if (tag == 0 || (tag & 0x8000) != 0) {
    return false;
  } else {
    slot = tag;
  }
  final walker = ar.burns.isNotEmpty && slot >= ar.burns.first.$1
      ? ar._translateRef(slot)
      : slot;
  if (walker == null) return false;
  final ent = ar.slots[walker];
  return ent != null && ent.kind == 'obj' && ent.name == 'CComponentDefinition';
}

/// Byte cursor, matching Python's _R.
class LR {
  final Uint8List data;
  int pos;

  LR(this.data, [this.pos = 0]);

  int u8() {
    final v = data[pos];
    pos += 1;
    return v;
  }

  int u16() {
    final v = Tlv.readU16(data, pos);
    pos += 2;
    return v;
  }

  int i16() {
    final v = ByteData.sublistView(data, pos, pos + 2).getInt16(0, Endian.little);
    pos += 2;
    return v;
  }

  int u32() {
    final v = Tlv.readU32(data, pos);
    pos += 4;
    return v;
  }

  int i32() {
    final v = Tlv.readI32(data, pos);
    pos += 4;
    return v;
  }

  double f32() {
    final v = ByteData.sublistView(data, pos, pos + 4).getFloat32(0, Endian.little);
    pos += 4;
    return v;
  }

  double f64() {
    final v = Tlv.readF64(data, pos);
    pos += 8;
    return v;
  }

  List<double> f64s(int n) {
    return [for (int i = 0; i < n; i++) f64()];
  }

  Uint8List raw(int n) {
    final v = Uint8List.sublistView(data, pos, pos + n);
    pos += n;
    return v;
  }

  Uint8List peek(int n) {
    final len = (pos + n <= data.length) ? n : (data.length - pos);
    return Uint8List.sublistView(data, pos, pos + (len < 0 ? 0 : len));
  }

  int peekU16() => Tlv.readU16(data, pos);

  String utf16() {
    if (!_bytesEqualAt(data, pos, _strMarker)) {
      throw LegacyParseError('expected a string record ${ctx()}');
    }
    pos += 3;
    int n = u8();
    if (n == 0xFF) {
      n = u16();
      if (n == 0xFFFF) {
        n = u32();
      }
    }
    return _decodeUtf16Le(raw(2 * n));
  }

  String ctx([int back = 16, int fwd = 32]) {
    final p = pos;
    final bstart = p - back < 0 ? 0 : p - back;
    final before = Uint8List.sublistView(data, bstart, p);
    final flen = (p + fwd <= data.length) ? fwd : (data.length - p);
    final after = Uint8List.sublistView(data, p, p + (flen < 0 ? 0 : flen));
    return '@0x${p.toRadixString(16)}: ...${Tlv.toHexUpper(before)} | ${Tlv.toHexUpper(after)}...';
  }
}

class SlotEntry {
  final String kind; // 'class' or 'obj'
  final String? name;
  final Object? value; // int? schema for 'class'; reader result for 'obj'
  SlotEntry({required this.kind, this.name, this.value});
}

typedef LegacyReader = Object? Function(Archive ar, LR r);

/// MFC CArchive store-map bookkeeping and object-graph walk, matching
/// Python's _Archive.
class Archive {
  final Uint8List data;
  final int ver;
  final bool hasPid;
  late final LR r;
  final Map<int, SlotEntry> slots = {};
  final Map<int, int> pids = {};
  final Map<String, int> classSlot = {};
  final Map<String, int> firstClassSlot = {};
  final Map<String, int> classSchema = {};
  String? currentClass;
  int? currentObjSlot;
  int nextSlot = 0;
  int walkBase = 0;
  int walkStart = 0;
  final Map<String, LegacyReader> readers = {};
  int? currentLoop;
  bool inEntityList = false;
  bool seenLineStyle = false;
  final Set<int> layerSlots = {};

  // Burned store-map indices (see readEdgeUse): the writer maps an
  // annotation's connection points into the store map WITHOUT writing
  // bytes, so file back-references beyond each burn run ahead of the
  // walker's numbering. Registrations always stay at WALKER indices - no
  // captured slot ever goes stale - and _backref translates file
  // references through the burn bands instead. [burns] holds
  // (fileBandStart, width) per event; [cumDelta] their total;
  // [annotWatermark] the walker slot right after the last annotation
  // record - the only place a band can start.
  final List<(int, int)> burns = [];
  int cumDelta = 0;
  int? annotWatermark;
  final List<int> burnStack = []; // per-entity-list burned-item credits
  // Set when the root list stopped at a record it couldn't read, and how many
  // of its declared entities that left out (see [SkpModel.unreadRootEntities]).
  bool rootStoppedEarly = false;
  int unreadRootEntities = 0;
  // per-entity-list instances an annotation's path wrote in full (see
  // _pathRef) that the list has not listed yet, in order
  final List<Set<int>> inlineStack = [];
  int? clineTail;
  static const int maxLegacyDepth = 64;
  int depth = 0;

  Archive(this.data, this.ver) : hasPid = ver >= 17 {
    r = LR(data);
  }

  int alloc(SlotEntry entry) {
    final s = nextSlot;
    slots[s] = entry;
    nextSlot += 1;
    return s;
  }

  (int?, String?, Object?) readObject(LR r, [String? expect]) {
    final tag = r.u16();
    if (tag == 0) {
      return (null, null, null);
    }
    if (tag == 0x7FFF) {
      final big = r.u32();
      if ((big & 0x80000000) != 0) {
        return _newOfClass(r, big & 0x7FFFFFFF, expect);
      }
      return _backref(big, r);
    }
    if (tag == 0xFFFF) {
      final schema = r.u16();
      final namelen = r.u16();
      if (namelen > 40) {
        throw LegacyParseError('implausible class name length ${r.ctx()}');
      }
      final nameBytes = r.raw(namelen);
      final name = ascii.decode(nameBytes);
      alloc(SlotEntry(kind: 'class', name: name, value: schema));
      classSlot[name] = nextSlot - 1;
      firstClassSlot.putIfAbsent(name, () => nextSlot - 1);
      classSchema[name] = schema;
      return _newObj(r, name);
    }
    if ((tag & 0x8000) != 0) {
      return _newOfClass(r, tag & 0x7FFF, expect);
    }
    return _backref(tag, r);
  }

  (int, String, Object?) _newOfClass(LR r, int cslot, String? expect) {
    var ent = slots[cslot];
    if (ent == null) {
      if (expect == null) {
        throw LegacyParseError('class-ref to unknown slot $cslot ${r.ctx()}');
      }
      ent = SlotEntry(kind: 'class', name: expect, value: null);
      slots[cslot] = ent;
      classSlot[expect] = cslot;
    }
    if (ent.kind != 'class') {
      throw LegacyParseError(
          'class-ref to non-class slot $cslot (${ent.name}) ${r.ctx()}');
    }
    return _newObj(r, ent.name!);
  }

  (int, String, Object?) _newObj(LR r, String name) {
    if (depth >= maxLegacyDepth) {
      throw SkpParseException(
        'legacy archive object nesting exceeds maximum depth ($maxLegacyDepth)',
        stage: 'legacy_walk',
        offset: r.pos,
      );
    }
    inEntityList = false;
    final slot = alloc(SlotEntry(kind: 'obj', name: name, value: null));
    final reader = readers[name];
    if (reader == null) {
      throw LegacyParseError('no reader for class $name ${r.ctx()}');
    }
    final prevClass = currentClass;
    final prevSlot = currentObjSlot;
    currentClass = name;
    currentObjSlot = slot;
    depth += 1;
    Object? value;
    try {
      value = reader(this, r);
    } finally {
      depth -= 1;
      currentClass = prevClass;
      currentObjSlot = prevSlot;
    }
    slots[slot] = SlotEntry(kind: 'obj', name: name, value: value);
    if (name == 'CDimensionLinear' || name == 'CText') {
      annotWatermark = nextSlot;
    }
    return (slot, name, value);
  }

  // 0xffff CLayer, a class-ref to a CLayer already in classSlot, or —
  // when [unmatchedClassRef] — any short 0x8000 class-ref. The last form
  // is only for the throwaway slot-base probe, which numbers from 1<<20 so
  // the file's 0x8000|real_slot will not match classSlot.
  bool clayerRecordAt(int at, {bool unmatchedClassRef = false}) {
    if (at + 2 > data.length) return false;
    final tag = Tlv.readU16(data, at);
    if (tag == 0xFFFF &&
        at + 12 <= data.length &&
        Tlv.readU16(data, at + 4) == 6 &&
        ascii.decode(data.sublist(at + 6, at + 12)) == 'CLayer') {
      return true;
    }
    final layCs = classSlot['CLayer'];
    if (layCs != null && isClassRef(data, at, layCs)) return true;
    if (unmatchedClassRef) {
      if ((tag & 0x8000) != 0 && tag != 0xFFFF) return true;
      if (tag == 0x7FFF && at + 6 <= data.length) {
        return (Tlv.readU32(data, at + 2) & 0x80000000) != 0;
      }
    }
    return false;
  }

  // A tag may point at a line style right after its 21-byte tail: nothing
  // (u16 0) for a plain tag, the style written in full on first use (a new
  // CCustomLineStyle class record, or a class-ref once the class is known),
  // or a back-ref to the style object a previous tag already wrote. Only
  // these forms are consumed; everything else is left for the callers below.
  //
  // The slot-base probe (single- and no-material files) numbers from 1<<20,
  // so the file's own class-refs and back-refs cannot be looked up there:
  // a class-ref is matched through its distance from the CLayer class-ref
  // (the same in both numberings), and once a style has been read, any
  // other plain object ref at this position is the style's back-ref.
  String readClayerLineStyle(LR r) {
    if (r.pos + 2 > data.length) return '';
    final tag = r.peekU16();
    const cls = 'CCustomLineStyle';
    final probing = walkBase >= (1 << 20);
    bool matchesClsSlot(int refSlot) {
      var cs = classSlot[cls];
      if (cs == null) return false;
      if (probing) {
        final cs0 = firstClassSlot[cls];
        final lay = classSlot['CLayer'];
        final lay0 = firstClassSlot['CLayer'];
        if (cs0 != null && cs == cs0 && lay != null && lay0 != null) {
          cs += lay - lay0;
        }
      }
      return cs == refSlot;
    }
    bool matchesObjSlot(int objSlot) {
      if (probing) return seenLineStyle;
      final slot = burns.isNotEmpty && objSlot >= burns.first.$1
          ? _translateRef(objSlot)
          : objSlot;
      if (slot == null) return false;
      final ent = slots[slot];
      return ent != null && ent.kind == 'obj' && ent.name == cls;
    }
    if (tag == 0xFFFF) {
      final at = r.pos + 4;
      if (at + 2 + cls.length > data.length ||
          Tlv.readU16(data, at) != cls.length ||
          !_matchesAscii(data, at + 2, cls)) {
        return '';
      }
    } else if (tag == 0) {
      return '';
    } else if (tag == 0x7FFF) {
      if (r.pos + 6 > data.length) return '';
      final big = Tlv.readU32(data, r.pos + 2);
      if ((big & 0x80000000) != 0) {
        if (!matchesClsSlot(big & 0x7FFFFFFF)) return '';
      } else if (!matchesObjSlot(big)) {
        return '';
      }
    } else if ((tag & 0x8000) != 0) {
      if (!matchesClsSlot(tag & 0x7FFF)) return '';
    } else if (!matchesObjSlot(tag)) {
      return '';
    }
    final (_, _, val) = readObject(r, cls);
    return val is LineStyleRec ? val.name : '';
  }

  // Colour CLayer ends in a 21-byte tail. Some v18 zero-material files
  // (custom tag listed first, then Layer0) write 12 zero bytes + u32 after
  // that, then another CLayer. Skip those 16 bytes only when they precede
  // a CLayer; leave a definition-list back-ref alone.
  void skipClayerColourExt() {
    const pad = 12;
    const ext = 16;
    if (r.pos + ext + 2 > data.length) return;
    for (int i = 0; i < pad; i++) {
      if (data[r.pos + i] != 0) return;
    }
    if (clayerRecordAt(r.pos + ext, unmatchedClassRef: true)) r.pos += ext;
  }

  // v18 template Layer0 after a custom tag: <parent u16><active u16><dc u32>.
  // Consume parent only when both u16s are already CLayer objects. A lone
  // back-ref then a definition count (usual layout) stays put.
  void skipClayerParentRef(int? selfSlot) {
    if (r.pos + 4 > data.length || selfSlot == null) return;
    final a = Tlv.readU16(data, r.pos);
    final b = Tlv.readU16(data, r.pos + 2);
    if (a == 0 || (a & 0x8000) != 0 || a == 0x7FFF || a == selfSlot) return;
    if (b == 0 || (b & 0x8000) != 0 || b == 0x7FFF) return;
    final ea = slots[a];
    final eb = slots[b];
    if (ea == null || eb == null) return;
    if (ea.kind == 'class' || eb.kind == 'class') return;
    if (ea.name != 'CLayer' || eb.name != 'CLayer') return;
    // <anchor u16><def_count u32><definition> is already the usual layout: a
    // def_count whose low u16 matches a CLayer slot is not a parent back-ref.
    if (r.pos + 6 < data.length &&
        definitionStartsAt(this, data, r.pos + 6)) {
      return;
    }
    r.pos += 2;
  }

  // Extra CLayer records past declared layerCount (v18: count=1 custom
  // tag, then Layer0). Skip null separators; stop at the definition-list
  // anchor. unmatchedClassRef only on the throwaway probe.
  void collectTrailingLayers(
      {List<int>? slotsOut,
      List<(int, Object?)>? layersOut,
      bool unmatchedClassRef = false}) {
    while (r.pos + 2 <= data.length) {
      final tag = r.peekU16();
      if (tag == 0) {
        r.pos += 2;
        continue;
      }
      if (!clayerRecordAt(r.pos, unmatchedClassRef: unmatchedClassRef)) {
        break;
      }
      final (s, _, v) = readObject(r, 'CLayer');
      if (v != null) {
        if (slotsOut != null && s != null) slotsOut.add(s);
        if (layersOut != null && s != null) layersOut.add((s, v));
      }
    }
  }

  /// Map a FILE store-map index to the walker's numbering through the burn
  /// bands. Returns the walker slot, or null when the reference points
  /// INTO a band (a phantom, never-serialized connection point).
  int? _translateRef(int slot) {
    int offset = 0;
    for (final (start, width) in burns) {
      if (slot < start) break;
      if (slot < start + width) return null;
      offset += width;
    }
    return slot - offset;
  }

  /// The walker slot of the back-reference at the cursor, without moving
  /// it; null when the next tag is anything else.
  int? peekBackref(LR r) {
    if (r.pos + 2 > r.data.length) return null;
    final tag = r.data[r.pos] | (r.data[r.pos + 1] << 8);
    int slot;
    if (tag == 0x7FFF) {
      if (r.pos + 6 > r.data.length) return null;
      slot = Tlv.readU32(r.data, r.pos + 2);
      if ((slot & 0x80000000) != 0) return null;
    } else if (tag == 0 || (tag & 0x8000) != 0) {
      return null;
    } else {
      slot = tag;
    }
    if (burns.isNotEmpty && slot >= burns[0].$1) {
      return _translateRef(slot);
    }
    return slot;
  }

  (int?, String?, Object?) _backref(int slot, LR r) {
    if (burns.isNotEmpty && slot >= burns[0].$1) {
      final walker = _translateRef(slot);
      if (walker == null) {
        // a phantom (burned) connection-point index - annotation metadata
        // only; nothing was ever serialized for it
        return (slot, 'reserved', null);
      }
      slot = walker;
    }
    final ent = slots[slot];
    if (ent == null) {
      if (slot < walkBase) {
        return (slot, 'premodel', null);
      }
      throw LegacyParseError('back-ref to unwalked slot $slot ${r.ctx()}');
    }
    if (ent.kind == 'class') {
      throw LegacyParseError('back-ref to class slot $slot ${r.ctx()}');
    }
    return (slot, ent.name, ent.value);
  }

  /// Resolve a file store-map slot from a scene's hidden-entity ref list to
  /// the entity's persistent ID (or `null` when unresolved / pre-2017).
  int? resolveEntityPid(int fileSlot) {
    var slot = fileSlot;
    if (burns.isNotEmpty && slot >= burns[0].$1) {
      final walker = _translateRef(slot);
      if (walker == null) return null;
      slot = walker;
    }
    final ent = slots[slot];
    if (ent == null || ent.kind != 'obj') return null;
    final pid = pids[slot];
    return (pid != null && pid != 0) ? pid : null;
  }
}

// ── shared record blocks ───────────────────────────────────────────────────

class DrawBase {
  int mat = 0,
      hidden = 0,
      castsShadows = 1,
      receivesShadows = 1,
      soft = 0,
      smooth = 0,
      layer = 0;
}

class PreambleResult {
  final Object? attrs;
  final int pid;
  final int? attrsSlot;
  PreambleResult(this.attrs, this.pid, [this.attrsSlot]);
}

class VertexRec {
  List<double> xyz;
  VertexRec(this.xyz);
}

class EdgeRec {
  DrawBase db;
  int? curve, v1, v2;

  /// The curve itself, on the edge that first points at it (a back-ref to a
  /// curve already read carries none).
  Object? curveValue;
  EdgeRec(
      {required this.db, this.curve, this.curveValue, this.v1, this.v2});
}

class CurveRec {
  int n;
  CurveRec(this.n);
}

/// A CArcCurve: the points `center + cos(t) * xAxis + sin(t) * yAxis` for `t`
/// from startAngle to endAngle.
class ArcCurveRec {
  final ArcFrame frame;
  ArcCurveRec(this.frame);
}

class EdgeUseRec {
  int? edge;
  int sense;
  EdgeUseRec({this.edge, required this.sense});
}

class LoopRec {
  List<EdgeUseRec> uses;
  LoopRec(this.uses);
}

class FaceRec {
  DrawBase db;
  List<double> plane;
  List<LoopRec> loops;
  int backMat;
  AttrsRec? attrs;
  FaceRec(
      {required this.db,
      required this.plane,
      required this.loops,
      required this.backMat,
      this.attrs});
}

class AttrsRec {
  List<(String?, Object?)> children;
  AttrsRec(this.children);
}

class DictRec {
  String name;
  Map<String, Object?> entries;
  List<(String, Object)> typedEntries;
  DictRec(this.name, this.entries, [List<(String, Object)>? typedEntries])
      : typedEntries = typedEntries ?? const [];
}

class LayerRec {
  String name;
  int hidden;
  Uint8List rgba;
  String lineStyle;
  AttrsRec? attrs;
  LayerRec(
      {required this.name,
      required this.hidden,
      required this.rgba,
      this.lineStyle = '',
      this.attrs});
}

class MaterialRec {
  String name;
  Uint8List rgba;
  double opacity = 0;
  int useOpacity = 0;
  int? texDib;
  Uint8List? texData;
  double texW = 0, texH = 0;
  String texFile = '';
  bool colorized = false;
  int colorizeType = 0;
  bool hasTexture = false;
  AttrsRec? attrs;
  MaterialRec({required this.name, required this.rgba, this.attrs});
}

class TextureBlockRec {
  Uint8List rgba;
  double opacity;
  int useOpacity;
  int? texDib;
  Uint8List? texData;
  double texW, texH;
  String texFile;
  bool colorized;
  int colorizeType;
  TextureBlockRec({
    required this.rgba,
    required this.opacity,
    required this.useOpacity,
    required this.texDib,
    this.texData,
    required this.texW,
    required this.texH,
    required this.texFile,
    required this.colorized,
    required this.colorizeType,
  });
}

class DibRec {
  int subtype;
  Uint8List data;
  DibRec(this.subtype, this.data);
}

class FtcRec {
  List<double> front, back;
  List<List<double>> frontPins, backPins;
  bool frontProjected, backProjected;
  FtcRec({
    required this.front,
    required this.back,
    required this.frontPins,
    required this.backPins,
    required this.frontProjected,
    required this.backProjected,
  });
}

class CameraRec {}

class ThumbnailRec {
  int? dib;
  ThumbnailRec(this.dib);
}

class ImageRec {
  DrawBase db;
  int? def;
  List<double> xform;
  String guid;
  ImageRec(
      {required this.db, this.def, required this.xform, required this.guid});
}

class RelationshipRec {}

class ConstructionLineRec {
  DrawBase db;
  List<double> point;
  List<double> direction;
  List<double>? start;
  List<double>? end;
  ConstructionLineRec(this.db, this.point, this.direction, this.start, this.end);
}

class ConstructionPointRec {
  DrawBase db;
  List<double> pos;
  ConstructionPointRec(this.db, this.pos);
}

class SectionPlaneRec {
  DrawBase db;
  List<double> plane;
  String name;
  String label;
  SectionPlaneRec(this.db, this.plane, this.name, this.label);
}

class FontRec {}

class LineStyleRec {
  String name;
  String pattern;
  List<double> values;
  LineStyleRec(this.name, this.pattern, this.values);
}

class DimConnectionRec {
  int kind;
  int targetSlot;
  bool targetWalker;
  List<(int, bool)> path;
  (double, double, double) params;
  DimConnectionRec({
    required this.kind,
    required this.targetSlot,
    required this.targetWalker,
    required this.path,
    required this.params,
  });
}

class DimLinearRec {
  DrawBase db;
  String text;
  (double, double, double)? a;
  (double, double, double)? b;
  int? connect1;
  int? connect2;
  DimConnectionRec? connection1;
  DimConnectionRec? connection2;
  double offset;
  (double, double, double)? planeX;
  (double, double, double)? normal;
  (double, double, double)? offsetVector;
  DimLinearRec(
    this.db,
    this.text, {
    this.a,
    this.b,
    this.connect1,
    this.connect2,
    this.connection1,
    this.connection2,
    this.offset = 0.0,
    this.planeX,
    this.normal,
    this.offsetVector,
  });
}

class TextRec {
  DrawBase db;
  String text;
  (double, double, double)? point;
  (double, double, double)? labelPoint;
  (double, double)? screenPosition;
  int leaderType = 2;
  int arrowType = 3;
  bool displayLeader = true;
  int? vertex;
  List<(int, bool)> vertexPath = [];
  (int, List<int>, (double, double, double))? faceAnchor;
  TextRec(this.db, this.text);
}

class DefinitionRec {
  String name;
  String guid;
  List<(int, String?, Object?)> ents;
  AttrsRec? attrs;
  bool facesCamera;
  bool shadowsFaceSun;
  bool isGroup;
  DefinitionRec(
      {required this.name,
      required this.guid,
      required this.ents,
      this.attrs,
      required this.facesCamera,
      required this.shadowsFaceSun,
      this.isGroup = false});
}

class InstanceRec {
  DrawBase db;
  int? def;
  List<double> xf;
  String name;
  String guid;
  AttrsRec? attrs;
  bool isGroup;
  InstanceRec(
      {required this.db,
      this.def,
      required this.xf,
      required this.name,
      required this.guid,
      this.attrs,
      this.isGroup = false});
}

class LegacyReaders {
  // SketchUp 3 (header "{3.0.x}") predates several fields every later file
  // carries. The differences are gated on `ar.ver < firstV4` and were
  // calibrated byte-by-byte on one real SketchUp-written V3 file (a
  // synthetic model saved down through SketchUp's own version export) - not
  // on a corpus - so they are exactly what that file proves and no more
  // (openskp#284, #407; matches Python's legacy.py `_FIRST_V4`). SketchUp 4
  // and 5 have layout differences of their own (openskp#284): see
  // firstDibObject, firstNamedInstance and the version checks in drawbase,
  // readCamera, readThumbnail, readDimLinear and readDefinition.
  static const int firstV4 = 4;

  /// The texture image became a first-class CDib object (store-map slot,
  /// entity preamble) in SketchUp 6. SketchUp 3, 4 and 5 write it as a bare
  /// inline subtype/length/bytes record straight after the material's flag
  /// word.
  static const int firstDibObject = 6;

  /// First version whose instances and groups carry a name string (SketchUp
  /// 3 and 4 files have none; where the name is optional the reader checks
  /// for one).
  static const int firstNamedInstance = 5;

  /// CCustomLineStyle was added with tag line styles in SketchUp 2019, which
  /// writes its entity preamble twice; SketchUp 2020 and later write it once.
  static const int firstSinglePreambleLineStyle = 20;

  /// [preamble] for the entity types that carry NO attribute-container
  /// pointer in a SketchUp 3 file: vertex, loop, edge-use, curve, arc-curve,
  /// font, material, layer, thumbnail. (Edge, face, definition and instance
  /// still open with one.)
  static PreambleResult earlyPreamble(Archive ar, LR r) {
    if (ar.ver < firstV4) return PreambleResult(null, 0);
    return preamble(ar, r);
  }

  static PreambleResult preamble(Archive ar, LR r) {
    final (attrsSlot, __, attrs) = ar.readObject(r, 'CAttributeContainer');
    int pid = 0;
    if (ar.hasPid) {
      final mask = r.u8();
      for (int bit = 0; bit < 8; bit++) {
        if ((mask & (1 << bit)) != 0) {
          pid |= r.u8() << (8 * bit);
        }
      }
      final cur = ar.currentObjSlot;
      if (pid != 0 && cur != null) {
        ar.pids.putIfAbsent(cur, () => pid);
      }
    }
    return PreambleResult(attrs, pid, attrsSlot);
  }

  static DrawBase drawbase(Archive ar, LR r) {
    // SketchUp 3's draw block is 5 bytes, and they were identical for every
    // entity in the calibration file - painted and unpainted faces, edges,
    // groups - so nothing in them is decodable from what we have. Material
    // comes from the face's own pointer instead (see readFace); report the
    // rest as unset rather than the meaningless 0x0100 / "hidden" the 8-byte
    // layout would read out of them.
    // 5 bytes in V3, 7 in V4, 8 from V5.
    final b = r.raw(ar.ver < firstV4 ? 5 : (ar.ver < 5 ? 7 : 8));
    // The layer field is normally a u16 id, but an entity can carry the
    // layer BY OBJECT instead (seen on real 2018 instances): a full inline
    // CLayer record on first use, an escaped back-ref to it on later
    // siblings. Layer ids never have the 0x8000 bit and never equal
    // 0x7FFF, so both object forms are unambiguous.
    final layCls = ar.classSlot['CLayer'];
    final tag = r.peekU16();
    int layer;
    if (layCls != null && isClassRef(r.data, r.pos, layCls)) {
      ar.readObject(r, 'CLayer');
      layer = 0; // by-object layer: keep the default id
    } else if (tag == 0x7FFF) {
      r.u16();
      final big = r.u32();
      if ((big & 0x80000000) != 0) {
        throw LegacyParseError('drawbase layer: unexpected class ${r.ctx()}');
      }
      final slot = ar.burns.isNotEmpty && big >= ar.burns.first.$1
          ? ar._translateRef(big)
          : big;
      layer = slot != null && ar.layerSlots.contains(slot) ? slot : 0;
    } else {
      layer = r.u16();
    }
    if (ar.ver < firstV4) return DrawBase()..layer = layer;
    return DrawBase()
      ..mat = Tlv.readU16(b, 0)
      ..hidden = b[2]
      ..castsShadows = b[3]
      ..receivesShadows = b[4]
      ..soft = b[5]
      ..smooth = b[6]
      ..layer = layer;
  }

  static Object readVertex(Archive ar, LR r) {
    earlyPreamble(ar, r);
    return VertexRec(r.f64s(3));
  }

  static Object readEdge(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    final (s1, n1, __) = ar.readObject(r, 'CVertex');
    if (n1 != 'CVertex') {
      throw LegacyParseError('edge vertex pointer resolved to $n1 ${r.ctx()}');
    }
    final (s2, n2, __2) = ar.readObject(r, 'CVertex');
    if (n2 != 'CVertex') {
      throw LegacyParseError('edge vertex pointer resolved to $n2 ${r.ctx()}');
    }
    final (cs, cn, cv) = ar.readObject(r);
    if (cn != null && cn != 'CCurve' && cn != 'CArcCurve') {
      throw LegacyParseError('edge curve pointer resolved to $cn ${r.ctx()}');
    }
    return EdgeRec(db: db, curve: cs, curveValue: cv, v1: s1, v2: s2);
  }

  static void _readCurveV3Edges(Archive ar, LR r) {
    // SketchUp 3 CCurve / CArcCurve records begin with two CEdge object
    // pointers (first and last edge; the last edge is serialized inline).
    for (var i = 0; i < 2; i++) {
      final (_, en, __) = ar.readObject(r, 'CEdge');
      if (en != null && en != 'CEdge') {
        throw LegacyParseError('curve edge pointer resolved to $en ${r.ctx()}');
      }
    }
  }

  static Object readCurve(Archive ar, LR r) {
    earlyPreamble(ar, r);
    if (ar.ver < firstV4) _readCurveV3Edges(ar, r);
    r.u8();
    final n = r.u32();
    return CurveRec(n);
  }

  static Object readArcCurve(Archive ar, LR r) {
    earlyPreamble(ar, r);
    if (ar.ver < firstV4) _readCurveV3Edges(ar, r);
    r.raw(5);
    // center[3], normal[3], x_axis[3], start_angle, end_angle, y_axis[3]
    final v = r.f64s(14);
    return ArcCurveRec(ArcFrame(
      center: (v[0], v[1], v[2]),
      normal: (v[3], v[4], v[5]),
      xAxis: (v[6], v[7], v[8]),
      startAngle: v[9],
      endAngle: v[10],
      yAxis: (v[11], v[12], v[13]),
    ));
  }

  /// Record that the writer burned [delta] store-map indices without
  /// serializing any bytes for them.
  ///
  /// SketchUp maps an annotation's connection-point objects into the MFC
  /// store map (CArchive::MapObject) when a dimension or leader text is
  /// attached to geometry - each mapping consumes an index, but nothing is
  /// written to the stream, so the file's later back-references run ahead
  /// of a byte-exact walk. The band starts right after the last annotation
  /// record (in FILE numbering); registrations never move - _backref
  /// translates file references through the recorded bands instead, so no
  /// slot value captured anywhere can go stale.
  static void _registerBurn(Archive ar, int delta) {
    ar.burns.add((ar.annotWatermark! + ar.cumDelta, delta));
    ar.cumDelta += delta;
    ar.annotWatermark = null;
    // each burn event corresponds to ONE phantom top-level entity that the
    // entity list's declared count includes but the stream never carries -
    // credit it so the list doesn't run past its real end
    if (ar.burnStack.isNotEmpty) {
      ar.burnStack[ar.burnStack.length - 1] += 1;
    }
  }

  static Object readEdgeUse(Archive ar, LR r) {
    earlyPreamble(ar, r);
    final (es, _, __) = ar.readObject(r, 'CEdge');
    final sense = r.u8();
    // parent-loop back-ref: the alignment oracle. Read as a RAW file index
    // - after annotations the claimed index can sit AHEAD of the walker's
    // numbering (burned MapObject indices, see _registerBurn), which is a
    // correction signal, not a mis-parse.
    final p0 = r.pos;
    final tag = r.u16();
    int? ps;
    if (tag == 0x7FFF) {
      final big = r.u32();
      if ((big & 0x80000000) != 0) {
        throw LegacyParseError('edge-use parent is a new object ${r.ctx()}');
      }
      ps = big;
    } else if (tag == 0xFFFF || (tag & 0x8000) != 0) {
      throw LegacyParseError('edge-use parent is a new object ${r.ctx()}');
    } else {
      ps = tag != 0 ? tag : null;
    }
    final expected =
        ar.currentLoop != null ? ar.currentLoop! + ar.cumDelta : null;
    if (ps != expected) {
      final delta = (ps != null && expected != null) ? ps - expected : 0;
      if (delta > 0 && delta <= 4096 && ar.annotWatermark != null) {
        _registerBurn(ar, delta);
      } else {
        r.pos = p0;
        throw LegacyParseError(
            'edge-use parent slot $ps != current loop $expected ${r.ctx()}');
      }
    }
    return EdgeUseRec(edge: es, sense: sense);
  }

  static Object readLoop(Archive ar, LR r) {
    final mySlot = ar.nextSlot - 1;
    final prev = ar.currentLoop;
    ar.currentLoop = mySlot;
    earlyPreamble(ar, r);
    r.raw(2);
    final uses = <EdgeUseRec>[];
    while (true) {
      if (r.peekU16() == 0) {
        r.pos += 2;
        break;
      }
      final (_, __, v) = ar.readObject(r, 'CEdgeUse');
      uses.add(v as EdgeUseRec);
    }
    ar.currentLoop = prev;
    return LoopRec(uses);
  }

  static Object readFace(Archive ar, LR r) {
    final pre = preamble(ar, r);
    final db = drawbase(ar, r);
    var attrs = pre.attrs;
    if (ar.ver < firstV4 && attrs is MaterialRec && pre.attrsSlot != null) {
      // SketchUp 3: the pointer that opens a face is its FRONT MATERIAL
      // (null for an unpainted face), not an attribute container.
      db.mat = pre.attrsSlot!;
      attrs = null;
    }
    final plane = r.f64s(4);
    final nloops = r.u32();
    if (nloops > 10000) {
      throw LegacyParseError('implausible loop count $nloops ${r.ctx()}');
    }
    final loops = <LoopRec>[];
    for (int i = 0; i < nloops; i++) {
      final (_, __, v) = ar.readObject(r, 'CLoop');
      loops.add(v as LoopRec);
    }
    final backMat = r.u16();
    return FaceRec(
        db: db,
        plane: plane,
        loops: loops,
        backMat: backMat,
        attrs: attrs as AttrsRec?);
  }

  static Object readAttrContainer(Archive ar, LR r) {
    preamble(ar, r);
    final children = <(String?, Object?)>[];
    while (true) {
      if (r.peekU16() == 0) {
        r.pos += 2;
        break;
      }
      final (_, n, v) = ar.readObject(r, 'CAttributeNamed');
      children.add((n, v));
    }
    return AttrsRec(children);
  }

  static (Object?, Object) _readTypedPair(LR r, int t, [int depth = 0]) {
    if (t == 0x00) return (null, const AttrNull());
    if (t == 0x02) {
      final v = r.u8();
      return (v, AttrByte(v));
    }
    if (t == 0x03) {
      final v = r.i16();
      return (v, AttrShort(v));
    }
    if (t == 0x04) {
      final v = r.i32();
      return (v, AttrInt32(v));
    }
    if (t == 0x05) {
      final v = r.f32();
      return (v, AttrFloat(v));
    }
    if (t == 0x06) {
      final v = r.f64();
      return (v, AttrDouble(v));
    }
    if (t == 0x07) {
      final v = r.u8();
      return (v, AttrBool(v != 0));
    }
    if (t == 0x08) {
      final rgba = r.raw(4);
      final plain = [rgba[0], rgba[1], rgba[2], rgba[3]];
      return (plain, AttrColor(rgba[0], rgba[1], rgba[2], rgba[3]));
    }
    if (t == 0x09) {
      final v = r.u32();
      return (v, AttrTimestamp(v));
    }
    if (t == 0x0a) {
      final v = r.utf16();
      return (v, AttrString(v));
    }
    if (t == 0x0c) {
      final v = r.f64(); // Length (a double, inches)
      return (v, AttrLength(v));
    }
    if (t == 0x0b) {
      if (depth >= Archive.maxLegacyDepth) {
        throw SkpParseException(
          'legacy attribute array nesting exceeds maximum depth (${Archive.maxLegacyDepth})',
          stage: 'legacy_walk',
          offset: r.pos,
        );
      }
      final n = r.u32();
      if (n > 100000) {
        throw LegacyParseError('implausible attr array count ${r.ctx()}');
      }
      final plainItems = <Object?>[];
      final typedItems = <Object>[];
      for (int i = 0; i < n; i++) {
        final (p, tv) = _readTypedPair(r, r.u8(), depth + 1);
        plainItems.add(p);
        typedItems.add(tv);
      }
      return (plainItems, AttrArray(typedItems));
    }
    if (t == 0x11) {
      final v = r.f64s(3); // 3D point (Geom::Point3d)
      return (v, AttrPoint3d(v[0], v[1], v[2]));
    }
    if (t == 0x12) {
      final v = r.f64s(3); // 3D vector (Geom::Vector3d)
      return (v, AttrVector3d(v[0], v[1], v[2]));
    }
    throw LegacyParseError(
        'unknown attribute value type 0x${t.toRadixString(16)} ${r.ctx()}');
  }

  static Object readAttrNamed(Archive ar, LR r) {
    preamble(ar, r);
    r.raw(4);
    final dictname = r.utf16();
    final entries = <String, Object?>{};
    final typedEntries = <(String, Object)>[];
    while (true) {
      final key = r.utf16();
      if (key == '') break;
      final (plain, typed) = _readTypedPair(r, r.u8());
      entries[key] = plain;
      typedEntries.add((key, typed));
    }
    // CAttributeNamed's own trailing u32 is a v7+ addition: a real SketchUp
    // 6 file ends the record at the empty-key terminator with nothing after
    // it. Reading it unconditionally eats 4 bytes belonging to the next
    // sibling's own tag, which surfaces many reads later as an unrelated
    // "back-ref to unwalked slot" (openskp#284 / #385). The class's own
    // schema is never observed (it is learned from the unwalked pre-model
    // region), so the file's version is the only signal available.
    if (ar.ver >= 7) r.u32();
    return DictRec(dictname, entries, typedEntries);
  }

  // SketchUp's Dynamic Components extension stores its data in an
  // attribute dictionary literally named "dynamic_attributes" - a stable,
  // publicly documented part of the SketchUp Ruby API
  // (Entity#attribute_dictionary("dynamic_attributes")). readAttrContainer/
  // readAttrNamed above already fully decode an entity's
  // CAttributeContainer into typed (dict-name, {key: value}) pairs for
  // other purposes (CFaceTextureCoords lookup on faces) - this just looks
  // up that one dictionary by name, mirroring what the VFF path's
  // Geometry.extractDynamicProperties does for D007/DC05 TLV data.
  static const String _dynamicAttributesDictName = 'dynamic_attributes';

  /// Render an already-typed legacy attribute value (num, string, list, or
  /// null) as a string, matching the string-valued Map<String, String>
  /// contract the VFF path's Geometry.extractDynamicProperties produces.
  static String stringifyAttrValue(Object? value) {
    if (value == null) return '';
    if (value is List) return value.map(stringifyAttrValue).join(',');
    return value.toString();
  }

  /// Extract Dynamic Component attribute key/value pairs from a legacy
  /// entity's already-parsed CAttributeContainer, or {} when the entity
  /// carries no attribute container or no dynamic_attributes dictionary.
  static Map<String, String> extractLegacyDynamicProperties(AttrsRec? attrs) {
    if (attrs == null) return {};
    // The tuple's first element is the entity CLASS NAME (always
    // 'CAttributeNamed', from readObject) - never the dictionary's own
    // declared name, which lives in DictRec.name.
    for (final (_, value) in attrs.children) {
      if (value is DictRec && value.name == _dynamicAttributesDictName) {
        return {
          for (final entry in value.entries.entries)
            entry.key: stringifyAttrValue(entry.value)
        };
      }
    }
    return {};
  }

  /// Extract every attribute dictionary attached to a legacy entity's
  /// already-parsed CAttributeContainer, keyed by the dictionary's own
  /// declared name.
  static Map<String, Map<String, Object?>> extractLegacyAttributeDictionaries(
      AttrsRec? attrs) {
    if (attrs == null) return {};
    final out = <String, Map<String, Object?>>{};
    for (final (_, value) in attrs.children) {
      if (value is DictRec) {
        out[value.name] = Map<String, Object?>.from(value.entries);
      }
    }
    return out;
  }

  /// Extract ordered attribute dictionaries with lossless typed values from a
  /// legacy entity's already-parsed CAttributeContainer.
  static List<TypedAttributeDict> extractLegacyTypedAttributeDictionaries(
      AttrsRec? attrs) {
    if (attrs == null) return const [];
    final out = <TypedAttributeDict>[];
    for (final (_, value) in attrs.children) {
      if (value is DictRec) {
        out.add(TypedAttributeDict(
          value.name,
          List<(String, Object)>.unmodifiable(value.typedEntries),
        ));
      }
    }
    return out;
  }

  static Object readLayer(Archive ar, LR r) {
    final pre = earlyPreamble(ar, r);
    final layerAttrs = pre.attrs is AttrsRec ? pre.attrs as AttrsRec : null;
    final name = r.utf16();
    final mid = <int>[];
    while (mid.length < 8 && !_bytesEqualAt(r.peek(3), 0, _strMarker)) {
      mid.add(r.raw(1)[0]);
    }
    r.utf16();
    final flags = r.u16();
    if ((flags & 0x00FF) != 0) {
      // Colour-by-layer with a TEXTURED material: instead of the flat
      // RGBA, the layer embeds the same texture block a CMaterial carries
      // (SketchUp Pro assigns full materials to layers). Low byte of the
      // flag word set = textured; a plain colour layer has 0 there (its
      // high byte carries an unrelated flag, so the word as a whole is
      // non-zero either way).
      final tex = _textureBlock(ar, r);
      r.raw(4); // trailing u32
      final lineStyle = ar.readClayerLineStyle(r);
      ar.skipClayerParentRef(ar.currentObjSlot);
      return LayerRec(
          name: name,
          hidden: mid.isNotEmpty ? mid[0] : 0,
          rgba: tex.rgba,
          lineStyle: lineStyle,
          attrs: layerAttrs);
    }
    final rgba = r.raw(4);
    r.utf16();
    r.raw(ar.ver < firstV4 ? 17 : 21); // SketchUp 3's tail is 4 bytes shorter
    final lineStyle = ar.readClayerLineStyle(r);
    ar.skipClayerColourExt();
    ar.skipClayerParentRef(ar.currentObjSlot);
    return LayerRec(
        name: name,
        hidden: mid.isNotEmpty ? mid[0] : 0,
        rgba: rgba,
        lineStyle: lineStyle,
        attrs: layerAttrs);
  }

  /// A tag's line style (SketchUp 2019 and 2020, "Dash", "Solid Basic", ...).
  /// Written inline at the point where a tag first uses it, so it is an object
  /// in the walk like any other and takes a store-map slot. SketchUp 2020 opens
  /// it with one entity preamble; SketchUp 2019 writes the preamble twice.
  /// After the preamble come the style's name, its dash pattern as text
  /// ("12.0, -6.0") and three doubles.
  static Object readCustomLineStyle(Archive ar, LR r) {
    earlyPreamble(ar, r);
    if (ar.ver < firstSinglePreambleLineStyle) {
      earlyPreamble(ar, r);
    }
    final name = r.utf16();
    final pattern = r.utf16();
    final values = [r.f64(), r.f64(), r.f64()];
    ar.seenLineStyle = true;
    return LineStyleRec(name, pattern, values);
  }

  /// The textured-material payload: an embedded CDib plus applied size,
  /// source file name, average colour, and opacity. Shared verbatim
  /// between a CMaterial with a texture and a colour-by-layer CLayer that
  /// carries a textured material.
  ///
  /// The texture is an entity in its own right, so right after the u8 "has
  /// texture" flag it opens with the standard entity preamble: an
  /// attribute-container ref (null unless an extension stored a dictionary
  /// on the Texture itself, as render plugins do) and, from v17 on, the
  /// persistent-id mask. Callers read the flag as a u16, so step back over
  /// its high byte - the first byte of that preamble.
  ///
  /// SketchUp 3 has neither: the image follows the flag directly as a bare
  /// subtype/length/bytes record - no preamble, no object tag, and so no
  /// store-map slot (`texDib` is null; the bytes ride along as `texData`).
  static TextureBlockRec _textureBlock(Archive ar, LR r) {
    int? s;
    Uint8List? inlineData;
    if (ar.ver < firstDibObject) {
      inlineData = (readDib(ar, r) as DibRec).data;
    } else {
      r.pos -= 1;
      preamble(ar, r);
      final (slot, _, dib) = ar.readObject(r, 'CDib');
      if (dib is! DibRec) {
        throw LegacyParseError('texture object is not a dib ${r.ctx()}');
      }
      s = slot;
    }
    // Defensive check for any trailing u32 before the 2 x f64 applied size
    // (JPEG CDib's trailing quality u32 is now consumed in readDib).
    final marker = _findBytes(r.data, _strMarker, r.pos, r.pos + 28);
    if (marker - r.pos == 20) {
      r.u32();
    } else if (marker - r.pos != 16) {
      throw LegacyParseError('texture size block misaligned ${r.ctx()}');
    }
    final w = r.f64();
    final h = r.f64();
    final fname = r.utf16();
    // Image average RGBA + 00 + the material's paint RGBA.
    final avg = r.raw(9);
    r.utf16();
    // u32 material type (1 textured, 2 colorized) + u32 colorize mode.
    final blob = r.raw(8);
    final opacity = r.f64();
    final useOp = r.u8();
    // Checked against materials written by SketchUp's own library: the first
    // blob u32 is SUMaterialGetType (2 = a colorized texture, which keeps the
    // ORIGINAL image and stores the tint as the paint colour) and the second
    // is SUMaterialGetColorizeType (0 shift, 1 tint). The alpha byte of the
    // image average says nothing about either - it is 0xFF on plain textures
    // too.
    final colorized = blob[0] == 2;
    return TextureBlockRec(
      rgba: Uint8List.fromList([avg[5], avg[6], avg[7], 255]),
      opacity: opacity,
      useOpacity: useOp,
      texDib: s,
      texData: inlineData,
      texW: w,
      texH: h,
      texFile: fname,
      colorized: colorized,
      colorizeType: blob[4] == 1 ? 1 : 0,
    );
  }

  static Object readMaterial(Archive ar, LR r) {
    final pre = earlyPreamble(ar, r);
    final matAttrs = pre.attrs is AttrsRec ? pre.attrs as AttrsRec : null;
    final name = r.utf16();
    final texflag = r.u16();
    final out = MaterialRec(
        name: name,
        rgba: Uint8List.fromList([128, 128, 128, 255]),
        attrs: matAttrs);
    if (texflag == 0) {
      final rgba = r.raw(4);
      r.utf16();
      r.raw(8);
      final opacity = r.f64();
      final useOp = r.u8();
      out.rgba = rgba;
      out.opacity = opacity;
      out.useOpacity = useOp;
    } else {
      final tex = _textureBlock(ar, r);
      out.rgba = tex.rgba;
      out.opacity = tex.opacity;
      out.useOpacity = tex.useOpacity;
      out.texDib = tex.texDib;
      out.texData = tex.texData;
      out.texW = tex.texW;
      out.texH = tex.texH;
      out.texFile = tex.texFile;
      out.colorized = tex.colorized;
      out.colorizeType = tex.colorizeType;
      out.hasTexture = true;
    }
    return out;
  }

  static Object readDib(Archive ar, LR r) {
    final subtype = r.u32();
    final length = r.u32();
    if (length > r.data.length) {
      throw LegacyParseError('implausible dib length $length ${r.ctx()}');
    }
    final data = r.raw(length);
    // SketchUp 6+ (CDib schema 3, firstDibObject) appends a trailing u32
    // JPEG quality value (e.g. 90 = 0x5a, 70 = 0x46) to JPEG CDib payloads
    // (subtype 1) wherever CDib appears — both textured materials and
    // CThumbnail / CViewPage thumbnails. SketchUp 3-5 omit it, as do PNG (4),
    // TIFF (3) and TGA (7) payloads in every version.
    if (subtype == 1 && ar.ver >= firstDibObject) {
      r.u32();
    }
    return DibRec(subtype, data);
  }

  static Object readFtc(Archive ar, LR r) {
    preamble(ar, r);
    r.u32();
    final ks = r.f64s(24);
    final frontPinsCount = r.u32();
    final frontPins = <List<double>>[];
    for (int i = 0; i < frontPinsCount; i++) frontPins.add(r.f64s(4));
    final backPinsCount = r.u32();
    final backPins = <List<double>>[];
    for (int i = 0; i < backPinsCount; i++) backPins.add(r.f64s(4));
    final fflags = r.u32();
    final bflags = r.u32();
    return FtcRec(
      front: ks.sublist(0, 9),
      back: ks.sublist(12, 21),
      frontPins: frontPins,
      backPins: backPins,
      frontProjected: (fflags & 2) != 0,
      backProjected: (bflags & 2) != 0,
    );
  }

  static Object readCamera(Archive ar, LR r) {
    r.raw(137);
    r.u16();
    r.utf16();
    r.raw(ar.ver >= 6 ? 33 : 8);
    return CameraRec();
  }

  static Object readThumbnail(Archive ar, LR r) {
    if (ar.ver < firstV4) {
      // SketchUp 3: no entity preamble; a fixed 129-byte inline camera block
      // followed by the CDib thumbnail pointer (null or a CDib).
      r.raw(129);
    } else {
      preamble(ar, r);
      ar.readObject(r, 'CCamera');
    }
    final (dibSlot, _, __) = ar.readObject(r, 'CDib');
    return ThumbnailRec(dibSlot);
  }

  /// CImage: an Image entity - instance-shaped: a back-ref to the (already
  /// walked) CComponentDefinition holding the image's face and texture, a
  /// 3x4 placement, a constant 1.0, an optional source path string
  /// (SketchUp 5+), and a 16-byte GUID (SketchUp 2014+ / ver >= 14,
  /// matching CComponentInstance and CGroup; #853).
  static Object readImage(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    final (ds, _, __) = ar.readObject(r); // the image's definition
    final xform = r.f64s(12);
    r.f64(); // constant 1.0
    if (ar.ver >= firstNamedInstance ||
        _bytesEqualAt(r.peek(3), 0, _strMarker)) {
      r.utf16(); // source path (SketchUp 5+)
    }
    final guid = ar.ver >= 14 ? r.raw(16) : Uint8List(0);
    return ImageRec(
        db: db,
        def: ds,
        xform: xform,
        guid: guid.length == 16 ? Geometry.guidFromWindowsBytes(guid) : '');
  }

  /// A reference-to-entity tag: dimension connection points and text
  /// leader attachments. Unlike readObject's back-ref path, this tolerates
  /// a slot the walk has not reached yet - SketchUp serializes a
  /// label/dimension BEFORE the entity it anchors to when both live in the
  /// same entity list, so the reference can legitimately point forward.
  /// Returns the slot number, or null for a null reference.
  static int? _entityRef(Archive? ar, LR r) {
    final tag = r.u16();
    if (tag == 0) return null;
    if (tag == 0x7FFF) {
      final big = r.u32();
      if ((big & 0x80000000) != 0) {
        throw LegacyParseError('entity ref is a new object ${r.ctx()}');
      }
      return big;
    }
    if (tag == 0xFFFF || (tag & 0x8000) != 0) {
      throw LegacyParseError('entity ref is a new object ${r.ctx()}');
    }
    return tag;
  }

  static Object readRelationship(Archive ar, LR r) {
    // two object pointers (small maps: two u16 back-refs - which read like
    // the "u32" of the public notes; big maps escalate them to big-tags).
    // They bind an annotation to the entity it labels, and the annotation
    // side is routinely serialized BEFORE the geometry side - so these can
    // point forward, past the walk cursor; _entityRef tolerates that where
    // readObject's back-ref path (rightly) does not.
    preamble(ar, r);
    _entityRef(ar, r);
    _entityRef(ar, r);
    return RelationshipRec();
  }

  /// True when the u16 at [at] starts an object read in one of the
  /// UNAMBIGUOUS forms: null, escape, class definition, or a class-ref to
  /// a class already known. Plain object back-refs are excluded on
  /// purpose - any 2-byte junk below 0x8000 would qualify, which is
  /// exactly the ambiguity this check exists to avoid.
  static bool _strictNextTag(Archive ar, Uint8List data, int at,
      [bool allowNull = true]) {
    if (at + 2 > data.length) return false;
    final t = Tlv.readU16(data, at);
    if (t == 0x0000) return allowNull;
    if (t == 0x7FFF || t == 0xFFFF) return true;
    if ((t & 0x8000) != 0) {
      final ent = ar.slots[t & 0x7FFF];
      return ent != null && ent.kind == 'class';
    }
    return false;
  }

  static Object readConstructionLine(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    final point = r.f64s(3);
    final direction = r.f64s(3);
    if (ar.ver < firstV4) {
      return ConstructionLineRec(db, point, direction, null, null);
    }
    // Signed distance along `direction` from `point` marking where the visible segment
    // starts/ends - ground truth (real SketchUp 2025, SDK/Ruby cross-checked): a bounded
    // segment's start/end exactly equal point/direction scaled by these two parameters
    // (verified against Sketchup::ConstructionLine#start/#end/#direction byte-for-byte,
    // including the segment LENGTH as end_param); an unbounded direction uses a +-1e30
    // sentinel, matching Sketchup::ConstructionLine#start/#end returning nil for that side.
    final lineParams = r.f64s(2); // line params (+-~4.4e29 = infinite)
    final startParam = lineParams[0];
    final endParam = lineParams[1];
    // The trailing block varies by the WRITING BUILD, not cleanly by
    // version: 7 bytes on the v17 calibration corpus, 4 on v16 and on a
    // real v18, 0 on another real v17. Self-calibrate on the first guide
    // line of the file - the length that lands on a legitimate next tag
    // (strict forms only) - and cache it for the rest of the file.
    int? k = ar.clineTail;
    if (k == null) {
      final dflt = ar.ver == 17 ? 7 : 4;
      final order = [
        dflt,
        ...[0, 4, 7].where((c) => c != dflt)
      ];
      // Strong tags first (escape / known class / class definition). A
      // construction line that is the last entity in a CComponentDefinition
      // is followed by nrel=0, which looks like a null tag at every candidate
      // including v17's preferred 7; preferring 7 on the weak pass swallows
      // 3 bytes of the definition tail and caches 7 for later guides, so
      // prefer 4.
      for (final cand in order) {
        if (_strictNextTag(ar, r.data, r.pos + cand, false)) {
          k = cand;
          break;
        }
      }
      if (k == null) {
        for (final cand in const [4, 0, 7]) {
          if (_strictNextTag(ar, r.data, r.pos + cand, true)) {
            k = cand;
            break;
          }
        }
      }
      k ??= 4;
      ar.clineTail = k;
    }
    r.raw(k);

    const huge = 1e20; // well below the real +-1e30 sentinel, far above any real geometry extent
    final start = startParam.abs() >= huge
        ? null
        : [
            point[0] + direction[0] * startParam,
            point[1] + direction[1] * startParam,
            point[2] + direction[2] * startParam,
          ];
    final end = endParam.abs() >= huge
        ? null
        : [
            point[0] + direction[0] * endParam,
            point[1] + direction[1] * endParam,
            point[2] + direction[2] * endParam,
          ];
    return ConstructionLineRec(db, point, direction, start, end);
  }

  static Object readConstructionPoint(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    final pos = r.f64s(3);
    r.f64s(3);
    r.u8();
    return ConstructionPointRec(db, pos);
  }

  static Object readSectionPlane(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    final first = Tlv.readF64(r.data, r.pos);
    if (!(first.abs() <= 1.0001)) {
      ar.readObject(r);
    }
    final plane = r.f64s(4);
    var name = '';
    var label = '';
    if (_bytesEqualAt(r.peek(3), 0, _strMarker)) {
      name = r.utf16();
      label = r.utf16();
    }
    return SectionPlaneRec(db, plane, name, label);
  }

  static Object readSkFont(Archive ar, LR r) {
    if (ar.ver >= firstV4) {
      ar.readObject(r, 'CAttributeContainer');
      if (ar.hasPid) {
        // the mask byte says how many pid bytes follow (SketchUp 2017+ writes
        // two or more here)
        final mask = r.u8();
        var n = 0;
        for (var bit = 0; bit < 8; bit++) {
          if ((mask & (1 << bit)) != 0) n++;
        }
        r.raw(n);
      }
    }
    r.utf16();
    r.raw(ar.ver < firstV4 ? 6 : 15);
    return FontRec();
  }

  static Object readDimLinear(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    final text = r.utf16();
    if (ar.ver >= 6) ar.readObject(r, 'CSkFont');
    // The tail is NOT a fixed 165-byte blob: it embeds two object
    // references (the dimension's connection points into the geometry).
    // Each is a normal MFC tag - 2 bytes in small files, but 6 bytes once
    // the archive holds more than 0x7FFE objects and the 0x7FFF big-tag
    // escape kicks in - so a fixed-size skip walks off the rails exactly
    // on large models.
    //
    // Each connection ref is followed by a second entity ref and two ref
    // lists, [ref][u32 n1][n1 refs][u32 n2][n2 refs] - the INSTANCE PATHS of
    // the anchored entity: the groups/components it lives in. A dimension on
    // loose geometry has a null ref and two empty lists (the zeros the fixed
    // 42/82-byte blocks used to skip); one anchored to a vertex inside nested
    // groups carries a ref per group, and the fixed-size read slid off the
    // record by exactly those refs - silently truncating the ROOT entity list
    // after it, because the root reader stops at the first unreadable item.
    // Every record is 161 fixed bytes plus its refs (openskp#384, the Python
    // fix; found again on a real SketchUp 2017 cabinet, openskp#412).
    // SketchUp 4 and 5 write neither the font object above nor the 5 bytes in
    // front of the first connection block, nor the trailing u32 of the last
    // one.
    if (ar.ver >= 6) r.raw(5);
    ((double, double, double)?, int?, DimConnectionRec?) readConnection() {
      final block = r.raw(32);
      final connKind = Tlv.readU32(block, 0);
      final parms = (
        Tlv.readF64(block, 8),
        Tlv.readF64(block, 16),
        Tlv.readF64(block, 24),
      );
      final (cref, crefNew) = _pathRefFull((rr) => ar.readObject(rr).$1, r);
      final paths = _connectionPathsFull((rr) => ar.readObject(rr).$1, r, ar);
      if (paths.$1 != null || paths.$3.isNotEmpty) {
        return (null, null, null);
      }
      if (connKind == 1) {
        if (paths.$2.isNotEmpty) return (null, null, null);
        return (parms, null, null);
      }
      if (cref == null) return (null, null, null);
      final path = <(int, bool)>[];
      for (var i = 0; i < paths.$2.length; i++) {
        final s = paths.$2[i];
        if (s == null) return (null, null, null);
        path.add((s, paths.$4[i]));
      }
      final conn = DimConnectionRec(
        kind: connKind,
        targetSlot: cref,
        targetWalker: crefNew,
        path: path,
        params: parms,
      );
      return (null, path.isEmpty ? cref : null, conn);
    }

    final (a, c1, conn1) = readConnection();
    final (b, c2, conn2) = readConnection();
    final placement = r.raw(ar.ver >= 6 ? 72 : 68);
    final normal = (
      Tlv.readF64(placement, 0),
      Tlv.readF64(placement, 8),
      Tlv.readF64(placement, 16),
    );
    final planeX = (
      Tlv.readF64(placement, 24),
      Tlv.readF64(placement, 32),
      Tlv.readF64(placement, 40),
    );
    final axis = Tlv.readU32(placement, 48);
    final offset = Tlv.readF64(placement, 52);
    (double, double, double)? offsetVector;
    if (axis == 1) {
      offsetVector = (
        (normal.$2 * planeX.$3 - normal.$3 * planeX.$2) * offset + 0.0,
        (normal.$3 * planeX.$1 - normal.$1 * planeX.$3) * offset + 0.0,
        (normal.$1 * planeX.$2 - normal.$2 * planeX.$1) * offset + 0.0,
      );
    } else if (axis == 2) {
      offsetVector = (
        -planeX.$1 * offset + 0.0,
        -planeX.$2 * offset + 0.0,
        -planeX.$3 * offset + 0.0,
      );
    }
    return DimLinearRec(
      db,
      text,
      a: a,
      b: b,
      connect1: c1,
      connect2: c2,
      connection1: conn1,
      connection2: conn2,
      offset: offset,
      planeX: planeX,
      normal: normal,
      offsetVector: offsetVector,
    );
  }

  static (int?, List<int?>, List<int?>, List<bool>) _connectionPathsFull(
      int? Function(LR r) readNewObject, LR r,
      [Archive? ar]) {
    final extra = _entityRef(null, r);
    final count1 = r.u32();
    if (count1 > 1000) {
      throw LegacyParseError('implausible dimension path length ${r.ctx()}');
    }
    final first = <int?>[];
    final firstNew = <bool>[];
    for (int i = 0; i < count1; i++) {
      final (s, isNew) = _pathRefFull(readNewObject, r, i == 0 ? ar : null);
      first.add(s);
      firstNew.add(isNew);
    }
    final count2 = r.u32();
    if (count2 > 1000) {
      throw LegacyParseError('implausible dimension path length ${r.ctx()}');
    }
    final second = <int?>[
      for (int i = 0; i < count2; i++)
        _pathRef(readNewObject, r, i == 0 ? ar : null),
    ];
    return (extra, first, second, firstNew);
  }

  /// What follows a dimension connection ref (see [readDimLinear]):
  /// `[entity ref][u32 n1][n1 refs][u32 n2][n2 refs]`. [readNewObject] reads a
  /// path entry that MFC wrote in full (the first time anything pointed at it)
  /// and returns its slot; [ar], when given, notes such an entry for the
  /// entity list being read (see [_pathRef]).
  static (int?, List<int?>, List<int?>) connectionPaths(
      int? Function(LR r) readNewObject, LR r,
      [Archive? ar]) {
    final (extra, first, second, _) =
        _connectionPathsFull(readNewObject, r, ar);
    return (extra, first, second);
  }

  static (int?, bool) _pathRefFull(int? Function(LR r) readNewObject, LR r,
      [Archive? member]) {
    final tag = r.peekU16();
    var isNew = tag == 0xFFFF || (tag != 0x7FFF && (tag & 0x8000) != 0);
    if (tag == 0x7FFF) {
      isNew = (Tlv.readU32(r.data, r.pos + 2) & 0x80000000) != 0;
    }
    if (!isNew) return (_entityRef(null, r), false);
    final slot = readNewObject(r);
    if (member != null && slot != null && member.inlineStack.isNotEmpty) {
      member.inlineStack.last.add(slot);
    }
    return (slot, true);
  }

  /// One instance of a dimension's path. Usually a reference, but MFC writes
  /// an object IN FULL the first time anything points at it - and a dimension
  /// serialized before the group it is anchored in carries that whole group
  /// right here (the root list later holds a back-reference). Read it like
  /// any object then, so it is registered and the stream stays aligned;
  /// return its slot either way. A path runs from the outermost instance in,
  /// so its first one is an entity of the list the annotation is in: [member]
  /// is given for it, and one written here in full is noted for that list
  /// (see [readEntityList]).
  static int? _pathRef(int? Function(LR r) readNewObject, LR r,
      [Archive? member]) {
    return _pathRefFull(readNewObject, r, member).$1;
  }

  /// The text's string start: the variable-length variant middle ends in an
  /// 11-byte block `01 00 00 00 ?? 00 <arrow type> 00 00 00 <00|01>` right
  /// before it (`blk[10]` is boolean `display_leader`).
  static int _textDelimiter(LR r) {
    final start = r.pos;
    int p = start;
    while (true) {
      final idx = _findBytes(r.data, _strMarker, p, start + 512);
      if (idx < 0) {
        throw LegacyParseError('text delimiter not found ${r.ctx()}');
      }
      if (idx >= start + 11) {
        final blk = Uint8List.sublistView(r.data, idx - 11, idx);
        if (blk[0] == 0x01 &&
            blk[1] == 0x00 &&
            blk[2] == 0x00 &&
            blk[3] == 0x00 &&
            blk[6] <= 8 &&
            blk[7] == 0x00 &&
            blk[8] == 0x00 &&
            blk[9] == 0x00 &&
            blk[10] <= 1) {
          return idx;
        }
      }
      p = idx + 3;
    }
  }

  /// Whether the text whose font ends at [pos] is anchored to an entity:
  /// after the two screen-fraction f64s comes the connection block,
  /// `[u32 type][u32 4][point3d]`, and a type other than 0 or 1 (2, 4, 5 and
  /// 7 seen; see docs/dimension-record-notes.md) anchors the label.
  static bool _anchoredConnection(Uint8List data, int pos) {
    if (pos + 24 > data.length) return false;
    if (Tlv.readU32(data, pos + 20) != 4) return false;
    final kind = Tlv.readU32(data, pos + 16);
    return kind >= 2 && kind <= 15;
  }

  static Object readText(Archive ar, LR r) {
    preamble(ar, r);
    final db = drawbase(ar, r);
    ar.readObject(r, 'CSkFont');
    final fontEnd = r.pos;
    (double, double, double)? point;
    (double, double, double)? labelPoint;
    (double, double)? screenPosition;
    int? vertex;
    var vertexPath = <(int, bool)>[];
    (int, List<int>, (double, double, double))? faceAnchor;
    final anchored = _anchoredConnection(r.data, r.pos);
    if (anchored) {
      screenPosition =
          (Tlv.readF64(r.data, fontEnd), Tlv.readF64(r.data, fontEnd + 8));
      final connKind = Tlv.readU32(r.data, fontEnd + 16);
      final connParams = (
        Tlv.readF64(r.data, fontEnd + 24),
        Tlv.readF64(r.data, fontEnd + 32),
        Tlv.readF64(r.data, fontEnd + 40),
      );
      r.raw(16 + 32);
      final connect = _entityRef(ar, r);
      final paths = _connectionPathsFull((rr) => ar.readObject(rr).$1, r, ar);
      if (connKind == 2 &&
          paths.$1 == null &&
          paths.$2.isEmpty &&
          paths.$3.isEmpty) {
        vertex = connect;
      } else if (connKind == 2 &&
          connect != null &&
          paths.$1 == null &&
          paths.$3.isEmpty &&
          paths.$2.every((p) => p != null)) {
        vertex = connect;
        vertexPath = [
          for (var i = 0; i < paths.$2.length; i++)
            (paths.$2[i]!, paths.$4[i]),
        ];
      } else if (connKind == 7 &&
          connect != null &&
          paths.$1 == null &&
          paths.$3.isEmpty &&
          paths.$2.every((p) => p != null)) {
        faceAnchor = (
          connect,
          [for (final p in paths.$2) p!],
          connParams,
        );
      }
    }
    final idx = _textDelimiter(r);
    final displayLeader = r.data[idx - 1] != 0;
    var leaderType = 2;
    var arrowType = 3;
    if (idx >= r.pos + 63) {
      leaderType = Tlv.readU32(r.data, idx - 15);
      arrowType = Tlv.readU32(r.data, idx - 5);
      labelPoint = (
        Tlv.readF64(r.data, idx - 63),
        Tlv.readF64(r.data, idx - 55),
        Tlv.readF64(r.data, idx - 47),
      );
      if (!anchored) {
        for (int q = r.pos; q + 32 <= idx - 63; q++) {
          final ctype = Tlv.readU32(r.data, q);
          if (ctype > 2 || Tlv.readU32(r.data, q + 4) != 4) continue;
          if (q >= r.pos + 16) {
            screenPosition =
                (Tlv.readF64(r.data, q - 16), Tlv.readF64(r.data, q - 8));
          }
          if (ctype == 0 || ctype == 1) {
            point = (
              Tlv.readF64(r.data, q + 8),
              Tlv.readF64(r.data, q + 16),
              Tlv.readF64(r.data, q + 24),
            );
          } else if (q + 34 <= idx - 63) {
            final uref = r.data[q + 32] | (r.data[q + 33] << 8);
            if (uref > 0 && uref < 0x7FFF) {
              vertex = uref;
            } else if (uref == 0x7FFF && q + 38 <= idx - 63) {
              final large = Tlv.readU32(r.data, q + 34);
              if ((large & 0x80000000) == 0) vertex = large;
            }
          }
          break;
        }
      }
    }
    r.raw(idx - r.pos);
    final text = r.utf16();
    r.raw(5);
    while (true) {
      final head = r.peek(2);
      if (!(head.length == 2 && head[0] == 0xFF && head[1] == 0x7F)) break;
      final full = r.peek(6);
      if (full.length < 6) break;
      final val = Tlv.readU32(full, 2);
      if ((val & 0x80000000) != 0) break; // new-object tag - the next entity
      r.raw(6);
    }
    return TextRec(db, text)
      ..point = point
      ..labelPoint = labelPoint
      ..screenPosition = screenPosition
      ..leaderType = leaderType
      ..arrowType = arrowType
      ..displayLeader = displayLeader
      ..vertex = vertex
      ..vertexPath = vertexPath
      ..faceAnchor = faceAnchor;
  }

  static List<(int, String?, Object?)> readEntityList(
      Archive ar, LR r, int count, String owner) {
    final ents = <(int, String?, Object?)>[];
    if (owner == 'root') {
      ar.rootStoppedEarly = false;
      ar.unreadRootEntities = 0;
    }
    ar.burnStack.add(0);
    ar.inlineStack.add(<int>{});
    try {
      _readEntityListInner(ar, r, count, owner, ents);
      // An instance an annotation wrote in full (see _pathRef) is one of this
      // list's items, and the declared count holds it - but SketchUp does not
      // always list it again with a back-reference (labels anchored to the
      // loudspeakers of an auditorium: of five instances written in a
      // definition's labels, three were listed again, two not). Keep the ones
      // never listed, as the list's own entities.
      for (final slot in ar.inlineStack.last) {
        if (ents.length >= count) break;
        final ent = ar.slots[slot];
        ents.add((slot, ent?.name, ent?.value));
      }
      if (owner == 'root' && ar.rootStoppedEarly) {
        // Burned indices count phantom entries the stream never carries (see
        // _registerBurn); the rest of the shortfall is entities the reader
        // couldn't read and dropped.
        final phantoms = ar.burnStack.last > 0 ? ar.burnStack.last : 0;
        final missing = count > ents.length ? count - ents.length : 0;
        ar.unreadRootEntities = missing > phantoms ? missing - phantoms : 0;
      }
      return ents;
    } finally {
      ar.burnStack.removeLast();
      ar.inlineStack.removeLast();
    }
  }

  static List<(int, String?, Object?)> _readEntityListInner(Archive ar, LR r,
      int count, String owner, List<(int, String?, Object?)> ents) {
    final inline = ar.inlineStack.isNotEmpty ? ar.inlineStack.last : null;
    while (ents.length < count) {
      final p = r.pos;
      if (inline != null &&
          inline.isNotEmpty &&
          ents.length + inline.length >= count) {
        final next = ar.peekBackref(r);
        if (next == null || !inline.contains(next)) {
          // every item left is an instance an annotation already wrote in
          // full and the list does not list again (see readEntityList)
          break;
        }
      }
      final hasBurnCredit =
          owner == 'def' && ar.burnStack.isNotEmpty && ar.burnStack.last > 0;
      if (hasBurnCredit &&
          p + 25 <= r.data.length &&
          Tlv.readU32(r.data, p) == 0 &&
          _bytesEqualAt(r.data, p + 22, _strMarker)) {
        // burned MapObject indices (see _registerBurn) mean the declared
        // count includes phantom entities the stream never carries; the
        // definition tail signature (nrel=0 + pad + 16-byte GUID + name
        // marker at +22) marks the list's REAL end
        break;
      }
      final prevFlag = ar.inEntityList;
      ar.inEntityList = true;
      int? s;
      String? n;
      Object? v;
      try {
        (s, n, v) = ar.readObject(r);
      } on LegacyParseError catch (e) {
        ar.inEntityList = prevFlag;
        if (owner == 'root') {
          if (ents.isEmpty) {
            throw LegacyParseError(
              'root entity list unreadable (declared $count, read 0): ${e.message}',
            );
          }
          // over-declared root counts run into the document tail - stop
          r.pos = p;
          ar.rootStoppedEarly = true;
          break;
        }
        if (hasBurnCredit) {
          // this list had burned MapObject indices (see _registerBurn):
          // the phantom connection points were also counted as items, so
          // the declared count overshoots the real records. Stop at the
          // failed item - the definition tail that follows (nrel, GUID
          // anchor, thumbnail scan) validates the cut.
          r.pos = p;
          break;
        }
        rethrow;
      }
      ar.inEntityList = prevFlag;
      if (s != null) inline?.remove(s);
      ents.add((s ?? 0, n, v));
    }
    return ents;
  }

  static Object readDefinition(Archive ar, LR r) {
    final pre = preamble(ar, r);
    // undecoded base block: 13 bytes in SketchUp 3, 19 in 4, 20 from 5, 22
    // from 2017
    r.raw(ar.ver >= 17 ? 22 : (ar.ver >= 5 ? 20 : (ar.ver >= firstV4 ? 19 : 13)));
    final nlayers = r.u32();
    if (nlayers > 10000) {
      throw LegacyParseError('implausible def layer count ${r.ctx()}');
    }
    // like the model-level layer list, the count is REAL layers (new
    // records or back-refs); SketchUp 2020 interleaves null separators
    // between them
    int got = 0;
    while (got < nlayers) {
      if (r.peekU16() == 0) {
        r.pos += 2;
        continue;
      }
      ar.readObject(r, 'CLayer');
      got += 1;
    }
    if (ar.ver == 19 && nlayers > 0 && r.peekU16() == 0) {
      // SketchUp 2019 follows the LAST layer with a separator null too (2020
      // does as well, but its count recovery already absorbs it).
      r.pos += 2;
    }
    var decl = r.u16();
    if (decl == 0x7FFF) {
      decl = r.u32();
    }
    // v20 can drop its undocumented filler right here, swallowing the u32
    // field (and, behind a layer-separator null, even the decl itself): if
    // the empty-string marker sits in the next few bytes, the real count
    // is the first non-zero u32 after its padding.
    int? filled;
    if (ar.ver >= 20) {
      filled = retryCountAfterV20Filler(r, r.pos, 5000000, ar);
    }
    int count;
    if (filled != null) {
      count = filled;
    } else {
      r.u32();
      count = r.u32();
    }
    // A zero count is as much a symptom of the v20 filler as an implausibly
    // large one: the reader lands on the leading zero bytes of the filler
    // instead of the count. A genuinely empty definition reads zero with no
    // filler ahead, and retryCountAfterV20Filler leaves those alone.
    if (count > 5000000 || count == 0) {
      final retry = retryCountAfterV20Filler(r, r.pos - 4, 5000000, ar);
      if (retry != null) count = retry;
    }
    if (count > 5000000) {
      throw LegacyParseError('implausible def entity count ${r.ctx()}');
    }
    final ents = readEntityList(ar, r, count, 'def');
    var nrel = r.u32();
    if (nrel > 100000) {
      final retry = retryCountAfterV20Filler(r, r.pos - 4, 100000, ar);
      if (retry != null) nrel = retry;
    }
    if (nrel > 100000) {
      throw LegacyParseError('definition list misaligned ${r.ctx()}');
    }
    for (int i = 0; i < nrel; i++) {
      ar.readObject(r, 'CRelationship');
    }
    r.u16();
    // The GUID is followed immediately by the name string. Some files skew
    // the prefix by a few bytes in either direction; anchor on the string
    // marker that must follow the 16 GUID bytes, searching nearest offsets in
    // both directions like Python's _reanchor_on_string_marker.
    if (!_bytesEqualAt(r.data, r.pos + 16, _strMarker)) {
      for (final skip in const [-1, 1, -2, 2, -3, 3, -4, 4]) {
        final at = r.pos + skip;
        if (at >= 0 && _bytesEqualAt(r.data, at + 16, _strMarker)) {
          r.pos = at;
          break;
        }
      }
    }
    final guid = r.raw(16);
    final name = r.utf16();
    r.utf16();
    r.utf16();
    r.u32();

    int? tpos;
    final thumbSlot = ar.classSlot['CThumbnail'];
    for (int off = 0; off < 96; off++) {
      final p = r.pos + off;
      if (p + 16 <= r.data.length &&
          r.data[p] == 0xFF &&
          r.data[p + 1] == 0xFF &&
          r.data[p + 4] == 0x0a &&
          r.data[p + 5] == 0x00 &&
          _matchesAscii(r.data, p + 6, 'CThumbnail')) {
        tpos = p;
        break;
      }
      if (thumbSlot != null && isClassRef(r.data, p, thumbSlot)) {
        tpos = p;
        break;
      }
    }
    if (tpos == null) {
      throw LegacyParseError('definition tail: thumbnail not found ${r.ctx()}');
    }
    final gap = r.raw(tpos - r.pos);
    final behavior = gap.length >= 9 ? gap[gap.length - 9] : 0;
    // the last u32 before the thumbnail is 1 for the definition of a group
    // and 0 for a component's (what SketchUp's SUComponentDefinitionGetType
    // reports), measured against SketchUp 2025's own counts
    final isGroup = gap.length >= 4 &&
        (gap[gap.length - 4] |
                (gap[gap.length - 3] << 8) |
                (gap[gap.length - 2] << 16) |
                (gap[gap.length - 1] << 24)) ==
            1;
    ar.readObject(r, 'CThumbnail');
    return DefinitionRec(
      name: name,
      guid: Geometry.guidFromWindowsBytes(guid),
      ents: ents,
      attrs: pre.attrs is AttrsRec ? pre.attrs as AttrsRec : null,
      facesCamera: (behavior & 1) != 0,
      shadowsFaceSun: (behavior & 2) != 0,
      isGroup: isGroup,
    );
  }

  static Object readInstance(Archive ar, LR r) {
    final pre = preamble(ar, r);
    final db = drawbase(ar, r);
    var attrs = pre.attrs;
    if (ar.ver < firstV4 && attrs is MaterialRec && pre.attrsSlot != null) {
      // SketchUp 3: as on CFace, CDrawingElement opens with its material
      // pointer rather than an attribute container.
      db.mat = pre.attrsSlot!;
      attrs = null;
    }
    final (ds, dn, _) = ar.readObject(r, 'CComponentDefinition');
    if (dn != 'CComponentDefinition') {
      throw LegacyParseError('instance definition ref is $dn ${r.ctx()}');
    }
    final xf = r.f64s(13);
    // SketchUp 3 and 4 instances carry no name string (5 is the first to
    // write one); where it is optional, take it only if a string is there.
    final name = (ar.ver >= firstNamedInstance ||
            _bytesEqualAt(r.peek(3), 0, _strMarker))
        ? r.utf16()
        : '';

    // The trailing instance GUID is a version-14 (SketchUp 2014) addition for
    // BOTH CComponentInstance and CGroup - gated by the file's own version,
    // not by the class's reported schema. Schema doesn't generalize: a v7
    // file's CComponentInstance reports schema 6, and CGroup reports schema 1
    // on every version, so a schema gate is always true for it and forces a
    // phantom 16-byte read on every pre-2014 group (openskp#284 / #310).
    final guid = ar.ver >= 14 ? r.raw(16) : Uint8List(0);
    final guidHex = guid.length == 16
        ? Geometry.guidFromWindowsBytes(guid)
        : Tlv.toHexUpper(guid);

    return InstanceRec(
        db: db,
        def: ds,
        xf: xf,
        name: name,
        guid: guidHex,
        attrs: attrs as AttrsRec?,
        isGroup: ar.currentClass == 'CGroup');
  }

  static final Map<String, LegacyReader> readers = {
    'CVertex': readVertex,
    'CEdge': readEdge,
    'CCurve': readCurve,
    'CArcCurve': readArcCurve,
    'CEdgeUse': readEdgeUse,
    'CLoop': readLoop,
    'CFace': readFace,
    'CLayer': readLayer,
    'CMaterial': readMaterial,
    'CDib': readDib,
    'CAttributeContainer': readAttrContainer,
    'CAttributeNamed': readAttrNamed,
    'CCamera': readCamera,
    'CThumbnail': readThumbnail,
    'CRelationship': readRelationship,
    'CComponentDefinition': readDefinition,
    'CImage': readImage,
    'CComponentInstance': readInstance,
    'CGroup': readInstance,
    'CFaceTextureCoords': readFtc,
    'CConstructionLine': readConstructionLine,
    'CConstructionPoint': readConstructionPoint,
    'CSectionPlane': readSectionPlane,
    'CSkFont': readSkFont,
    'CDimensionLinear': readDimLinear,
    'CText': readText,
    'CCustomLineStyle': readCustomLineStyle,
  };
}

class Legacy {
  /// True when [data] is a classic (pre-2021) MFC-container .skp.
  static bool isLegacy(Uint8List data) {
    if (!(data.length >= 4 &&
        data[0] == 0xFF &&
        data[1] == 0xFE &&
        data[2] == 0xFF &&
        data[3] == 0x0E)) {
      return false;
    }
    final head100Len = data.length < 0x100 ? data.length : 0x100;
    if (_findBytes(data, [0x50, 0x4B, 0x03, 0x04], 0, head100Len) >= 0) {
      return false;
    }
    final head200Len = data.length < 0x200 ? data.length : 0x200;
    return _findBytes(data, ascii.encode('CVersionMap'), 0, head200Len) >= 0;
  }

  static final List<int?> _cMaterialPattern = [
    0xFF,
    0xFF,
    null,
    null,
    0x09,
    0x00,
    ...ascii.encode('CMaterial'),
  ];

  static final List<int?> _cLayerPattern = [
    0xFF,
    0xFF,
    null,
    null,
    0x06,
    0x00,
    ...ascii.encode('CLayer'),
  ];

  static int? _findVersionMajor(Uint8List data) {
    final headLen = data.length < 0x60 ? data.length : 0x60;
    final stripped = <int>[];
    for (int i = 0; i < headLen; i++) {
      if (data[i] != 0x00) stripped.add(data[i]);
    }
    final text = latin1.decode(stripped);
    final m = RegExp(r'\{(\d+)\.').firstMatch(text);
    if (m == null) return null;
    return int.parse(m.group(1)!);
  }

  /// Bootstrap the absolute slot base: parse material 1 with a throwaway
  /// archive; material 2's class-ref tag names CMaterial's true slot.
  static int _bootstrapTwoMaterials(Uint8List data, int ver, int matHdr) {
    final boot = Archive(data, ver);
    boot.readers.addAll(LegacyReaders.readers);
    boot.nextSlot = 1 << 20;
    boot.walkBase = 1 << 20;
    boot.r.pos = matHdr;
    boot.readObject(boot.r, 'CMaterial');
    final tag = boot.r.peekU16();
    if (tag == 0x7FFF) {
      boot.r.u16();
      final big = boot.r.u32();
      if ((big & 0x80000000) == 0) {
        throw LegacyParseError('cannot bootstrap the slot base');
      }
      return big & 0x7FFFFFFF;
    }
    if (tag == 0xFFFF || (tag & 0x8000) == 0) {
      throw LegacyParseError('cannot bootstrap the slot base');
    }
    return tag & 0x7FFF;
  }

  /// Slot-base candidates for files where the two-material trick is
  /// unavailable (0 or 1 materials).
  ///
  /// Parse the model prefix (materials, layer list) with a throwaway base;
  /// the object right after the layer list is the definition-list anchor -
  /// an ABSOLUTE back-ref to the active layer, an object we just allocated
  /// relatively. Each walked layer yields one candidate base; with a single
  /// layer (the common case) the answer is exact.
  static List<int> _probeLayerAnchorBases(
      Uint8List data, int ver, int start, int matCount) {
    final boot = Archive(data, ver);
    boot.readers.addAll(LegacyReaders.readers);
    const b0 = 1 << 20;
    boot.nextSlot = b0;
    boot.walkBase = b0;
    boot.r.pos = start;
    for (int i = 0; i < matCount; i++) {
      boot.readObject(boot.r, 'CMaterial');
    }
    boot.r.u32();
    if (ver >= 17) {
      boot.r.u8();
    }
    // SketchUp 3 writes no layer count: the layer records simply run until the
    // definition-list anchor, which collectTrailingLayers (below) already stops
    // at. Reading a count here would consume the first layer record and reject
    // every single-material V3 file.
    var layerCount = 0;
    if (ver >= LegacyReaders.firstV4) {
      layerCount = boot.r.u32();
      if (layerCount < 1 || layerCount > 100000) {
        throw LegacyParseError('implausible layer count in base probe');
      }
    }
    final layerSlots = <int>[];
    for (int i = 0; i < layerCount; i++) {
      final (s, _, __) = boot.readObject(boot.r, 'CLayer');
      // a null entry in the layer list has no slot, so it is no candidate
      // (files saved through SketchUp's C API as 2019 or 2020 have one)
      if (s != null) layerSlots.add(s);
    }
    boot.collectTrailingLayers(slotsOut: layerSlots, unmatchedClassRef: true);
    final (s, n, __) = boot.readObject(boot.r);
    if (n != 'premodel') {
      // under the throwaway base every absolute back-ref classifies as
      // premodel; anything else means the prefix did not parse
      throw LegacyParseError('base probe: anchor resolved to $n');
    }
    return [
      for (final rel in layerSlots)
        if (s! - (rel - b0) > 0 && s - (rel - b0) < b0) s - (rel - b0)
    ];
  }

  /// Public entry point for [_probeLayerAnchorBases] - exposed for
  /// openskp.create's scaffold-splicing bootstrap, which needs the exact
  /// same slot-base bootstrap this reader already performs for a
  /// zero/one-material legacy prefix (see that method's own doc comment).
  static List<int> probeLayerAnchorBases(
          Uint8List data, int ver, int start, int matCount) =>
      _probeLayerAnchorBases(data, ver, start, matCount);

  /// Public entry point for [_walk] so regression tests can inspect raw slot
  /// assignments across layers and entities.
  static ({
    Archive ar,
    List<(int, String?, Object?)> root,
    List<(int, Object?)> layers,
    List<(int, Object?)> materials
  }) walk(Uint8List data) => _walk(data);

  static ({
    Archive ar,
    List<(int, String?, Object?)> root,
    List<(int, Object?)> layers,
    List<(int, Object?)> materials
  }) _walk(Uint8List data) {
    final ver = _findVersionMajor(data);
    if (ver == null) {
      throw LegacyParseError('no version string in header');
    }

    // anchor: the material manager (u32 count right before the first
    // CMaterial new-class record); zero-material files have no CMaterial
    // record anywhere, so fall back to the first CLayer class record and
    // start at the layer-list marker just before it
    final matHdr = _findPattern(data, _cMaterialPattern);
    int start;
    int matCount;
    if (matHdr >= 0) {
      start = matHdr;
      matCount = Tlv.readU32(data, matHdr - 4);
      if (matCount > 100000) {
        throw LegacyParseError('implausible material count');
      }
    } else {
      final layerHdr = _findPattern(data, _cLayerPattern);
      if (layerHdr < 0) {
        throw LegacyParseError('no CMaterial or CLayer class record found');
      }
      matCount = 0;
      start = layerHdr - (ver >= 17 ? 9 : (ver < LegacyReaders.firstV4 ? 4 : 8));
    }

    final bases = matCount >= 2
        ? [_bootstrapTwoMaterials(data, ver, start)]
        : _probeLayerAnchorBases(data, ver, start, matCount);

    // Every candidate but the right one dies almost immediately (the slot
    // numbers it hands out disagree with the file's own class-refs), while
    // the right one only fails where the file really differs from what we
    // know. So report the failure that got FURTHEST into the file - not the
    // last candidate's, which is the earliest to fail and says nothing useful.
    LegacyParseError? bestExc;
    var bestAt = -1;
    for (final base in bases) {
      try {
        return _walkModel(data, ver, start, matCount, base);
      } on LegacyParseError catch (e) {
        final m = RegExp(r'@0x([0-9a-f]+)').firstMatch(e.message);
        final at = m != null ? int.parse(m.group(1)!, radix: 16) : -1;
        if (bestExc == null || at > bestAt) {
          bestExc = e;
          bestAt = at;
        }
      }
    }
    if (bestExc != null) throw bestExc;
    throw LegacyParseError('no viable slot base candidate');
  }

  static ({
    Archive ar,
    List<(int, String?, Object?)> root,
    List<(int, Object?)> layers,
    List<(int, Object?)> materials
  }) _walkModel(Uint8List data, int ver, int start, int matCount, int base) {
    final ar = Archive(data, ver);
    ar.readers.addAll(LegacyReaders.readers);
    ar.nextSlot = base;
    ar.walkBase = base;
    ar.walkStart = start;
    final r = ar.r;

    r.pos = start;
    final materials = <(int, Object?)>[];
    for (int i = 0; i < matCount; i++) {
      final (s, _, v) = ar.readObject(r, 'CMaterial');
      materials.add((s!, v));
    }

    r.u32();
    if (ver >= 17) {
      r.u8();
    }
    // SketchUp 3 writes no layer count: the layer records simply run until
    // the definition-list anchor, which the loop below already stops at (a
    // back-ref, not a layer record).
    final layerCount = ver < LegacyReaders.firstV4 ? (1 << 30) : r.u32();
    if (layerCount > 100000 && ver >= LegacyReaders.firstV4) {
      throw LegacyParseError('implausible layer count');
    }
    // layerCount counts REAL layers. SketchUp 2020 interleaves a null
    // object-ref after each layer record (a separator, not a layer), so
    // counting reads walks off mid-list on files with several layers;
    // count parsed layers instead, skip the separators, and stop early if
    // the next tag is a back-ref (the definition-list anchor) - a v20
    // variant where the count over-includes separators.
    final layers = <(int, Object?)>[];
    while (layers.length < layerCount) {
      final tag = r.peekU16();
      if (tag == 0) {
        r.pos += 2;
        continue;
      }
      if (tag != 0xFFFF && (tag & 0x8000) == 0) {
        if (!(tag == 0x7FFF &&
            r.pos + 6 <= data.length &&
            (Tlv.readU32(data, r.pos + 2) & 0x80000000) != 0)) {
          break;
        }
      }
      final (s, _, v) = ar.readObject(r, 'CLayer');
      if (v == null) continue;
      layers.add((s!, v));
    }
    // trailing separators (and any layer records past the declared count)
    ar.collectTrailingLayers(layersOut: layers);
    ar.layerSlots
      ..clear()
      ..addAll(layers.map((e) => e.$1));

    final (_, dn, __) = ar.readObject(r);
    if (dn != 'CLayer') {
      throw LegacyParseError('definition-list anchor is $dn, not a layer');
    }
    var defCount = r.u32();
    if (defCount > 1000000) {
      final retry = retryCountAfterV20Filler(r, r.pos - 4, 1000000, ar);
      if (retry != null) {
        defCount = retry;
        if (!definitionStartsAt(ar, r.data, r.pos)) {
          // A model with NO component definitions has no definition count to
          // find: SketchUp 2020 writes its filler where the count would be,
          // and the first count behind it is the ROOT entity count. The retry
          // cannot tell the two apart, so it handed the root count over as a
          // definition count - and the root entities were then read (and
          // silently dropped) as "definitions". A real definition count is
          // always followed by a definition record; anything else means this
          // is the root count, so put it back.
          defCount = 0;
          r.pos -= 4;
        }
      } else {
        // No count behind the filler at all: an entirely empty model, whose
        // root count is 0 (the retry only accepts counts > 0).
        final rootCountAt = findEmptyRootAfterV20Filler(r.data, r.pos - 4);
        if (rootCountAt != null) {
          defCount = 0;
          r.pos = rootCountAt;
        }
      }
    }
    if (defCount > 1000000) {
      throw LegacyParseError('implausible definition count');
    }
    // Older SketchUp files (e.g. v7) can write a definition count that is
    // higher than the definitions that actually follow, jumping straight to
    // the root entity count (#853). Stop once the cursor no longer points at
    // a CComponentDefinition record so the root count is not misread.
    for (int i = 0; i < defCount; i++) {
      if (!definitionStartsAt(ar, r.data, r.pos)) {
        break;
      }
      ar.readObject(r, 'CComponentDefinition');
    }

    final defCls = ar.classSlot['CComponentDefinition'];
    while (true) {
      final tag = r.peekU16();
      var isDef = defCls != null && tag == (0x8000 | defCls);
      if (!isDef &&
          tag == 0xFFFF &&
          _matchesAscii(r.peek(26), 6, 'CComponentDefinition')) {
        isDef = true;
      }
      if (!isDef) break;
      ar.readObject(r);
    }

    var rootCount = r.u32();
    if (rootCount > 5000000) {
      final retry = retryCountAfterV20Filler(r, r.pos - 4, 5000000, ar);
      if (retry != null) rootCount = retry;
    }
    if (rootCount > 5000000) {
      throw LegacyParseError('implausible root entity count');
    }
    final root = LegacyReaders.readEntityList(ar, r, rootCount, 'root');

    return (ar: ar, root: root, layers: layers, materials: materials);
  }

  /// Mirror of Geometry's GeometryBuilder, kept dependency-free from the
  /// VFF-specific TLV machinery.
  static void _addEdge(GeometryBuilder builder, int slot, EdgeRec e,
      Map<int, SlotEntry> slots, Map<int, int> pids) {
    if (builder.edges.containsKey(slot)) return;
    for (final vs in [e.v1, e.v2]) {
      if (vs == null) {
        throw LegacyParseError('edge $slot vertex pointer is null');
      }
      final ent = slots[vs];
      if (ent == null || ent.value is! VertexRec) {
        throw LegacyParseError(
            'edge $slot vertex pointer $vs resolved to ${ent?.name}');
      }
      if (!builder.vertices.containsKey(vs)) {
        final xyz = (ent.value as VertexRec).xyz;
        builder.vertices[vs] = (xyz[0], xyz[1], xyz[2]);
      }
    }
    builder.edges[slot] = (e.v1, e.v2);
    final edgePids = builder.edgePids;
    if (edgePids != null) {
      final pid = pids[slot];
      if (pid != null && pid != 0) {
        edgePids[slot] = pid;
      }
    }
    final db = e.db;
    final flags = (db.soft != 0 ? 0x08 : 0) |
        (db.smooth != 0 ? 0x10 : 0) |
        (db.castsShadows != 0 ? 0x02 : 0) |
        (db.receivesShadows != 0 ? 0x04 : 0) |
        (db.hidden != 0 ? 0x01 : 0);
    builder.edgeFlags[slot] = flags;
    if (db.layer != 0) {
      builder.edgeLayers[slot] = db.layer;
    }
    // The edge's parent Curve (the CCurve/CArcCurve slot) and, if that curve
    // is an analytic arc, its frame: it arrives on the edge that first
    // references the CArcCurve; every later edge on the arc back-refs it.
    final curve = e.curve;
    if (curve != null) {
      builder.edgeCurves[slot] = curve;
      final cv = e.curveValue;
      if (cv is ArcCurveRec) builder.arcCurves[curve] = cv.frame;
    }
  }

  static (double, double, double)? _faceAnchorLocalPoint(
    FaceRec fval,
    (double, double, double) params,
    Map<int, SlotEntry> slots,
  ) {
    final (c0, c1, c2) = params;
    if (!c0.isFinite || !c1.isFinite || !c2.isFinite) return null;
    if (fval.plane.length < 3 ||
        fval.loops.isEmpty ||
        fval.loops[0].uses.length < 3) {
      return null;
    }
    final nx = fval.plane[0], ny = fval.plane[1], nz = fval.plane[2];
    if (!nx.isFinite || !ny.isFinite || !nz.isFinite) return null;
    final nLen = math.sqrt(nx * nx + ny * ny + nz * nz);
    if (!nLen.isFinite || nLen < 1e-12) return null;
    final nhx = nx / nLen, nhy = ny / nLen, nhz = nz / nLen;
    final pts = <(double, double, double)>[];
    for (final u in fval.loops[0].uses) {
      final es = u.edge;
      if (es == null) return null;
      final eent = slots[es];
      if (eent == null || eent.kind != 'obj' || eent.value is! EdgeRec) {
        return null;
      }
      final eval = eent.value as EdgeRec;
      final vs = u.sense != 0 ? eval.v2 : eval.v1;
      if (vs == null) return null;
      final vent = slots[vs];
      if (vent == null || vent.kind != 'obj' || vent.value is! VertexRec) {
        return null;
      }
      final xyz = (vent.value as VertexRec).xyz;
      if (xyz.length < 3) return null;
      final px = xyz[0], py = xyz[1], pz = xyz[2];
      if (!px.isFinite || !py.isFinite || !pz.isFinite) return null;
      pts.add((px, py, pz));
    }
    if (pts.length < 3) return null;
    final (p0x, p0y, p0z) = pts[0];
    var uhx = 0.0, uhy = 0.0, uhz = 0.0;
    var foundU = false;
    for (var i = 1; i < pts.length; i++) {
      final dx = pts[i].$1 - p0x, dy = pts[i].$2 - p0y, dz = pts[i].$3 - p0z;
      final uLen = math.sqrt(dx * dx + dy * dy + dz * dz);
      if (uLen.isFinite && uLen >= 1e-12) {
        uhx = dx / uLen;
        uhy = dy / uLen;
        uhz = dz / uLen;
        foundU = true;
        break;
      }
    }
    if (!foundU) return null;
    final vhx = nhy * uhz - nhz * uhy;
    final vhy = nhz * uhx - nhx * uhz;
    final vhz = nhx * uhy - nhy * uhx;
    var uMin = 0.0, uMax = 0.0, vMin = 0.0, vMax = 0.0;
    for (var i = 1; i < pts.length; i++) {
      final dx = pts[i].$1 - p0x, dy = pts[i].$2 - p0y, dz = pts[i].$3 - p0z;
      final du = dx * uhx + dy * uhy + dz * uhz;
      final dv = dx * vhx + dy * vhy + dz * vhz;
      if (du < uMin) uMin = du;
      if (du > uMax) uMax = du;
      if (dv < vMin) vMin = dv;
      if (dv > vMax) vMax = dv;
    }
    final su = c0 * (uMax - uMin);
    final sv = c1 * (vMax - vMin);
    final pt = (
      p0x + su * uhx + sv * vhx + c2 * nhx,
      p0y + su * uhy + sv * vhy + c2 * nhy,
      p0z + su * uhz + sv * vhz + c2 * nhz,
    );
    if (!pt.$1.isFinite || !pt.$2.isFinite || !pt.$3.isFinite) return null;
    return pt;
  }

  static (double, double, double)? _resolveLegacyFaceAnchor(
    (int, List<int>, (double, double, double)) anchor,
    Map<int, SlotEntry> slots,
  ) {
    final (faceSlot, pathSlots, params) = anchor;
    final fent = slots[faceSlot];
    if (fent == null || fent.kind != 'obj' || fent.value is! FaceRec) {
      return null;
    }
    final maybePt = _faceAnchorLocalPoint(fent.value as FaceRec, params, slots);
    if (maybePt == null) return null;
    var pt = maybePt;
    for (var i = pathSlots.length - 1; i >= 0; i--) {
      final ient = slots[pathSlots[i]];
      if (ient == null || ient.kind != 'obj' || ient.value is! InstanceRec) {
        return null;
      }
      final xf = (ient.value as InstanceRec).xf;
      if (xf.length < 13) return null;
      pt = Transforms.transformPoint(xf, pt);
      if (!pt.$1.isFinite || !pt.$2.isFinite || !pt.$3.isFinite) return null;
    }
    return pt;
  }

  static (double, double, double)? _resolveDimensionEndpoint(
    DimConnectionRec? conn,
    Map<int, SlotEntry> slots,
    Archive? ar,
  ) {
    if (conn == null) return null;
    final targetSlot = conn.targetWalker || ar == null
        ? conn.targetSlot
        : ar._translateRef(conn.targetSlot);
    if (targetSlot == null) return null;
    final ent = slots[targetSlot];
    if (ent == null || ent.kind != 'obj') return null;

    (double, double, double)? local;
    if (conn.kind == 2) {
      if (ent.value is VertexRec) {
        final xyz = (ent.value as VertexRec).xyz;
        if (xyz.length >= 3) local = (xyz[0], xyz[1], xyz[2]);
      }
    } else if (conn.kind == 3) {
      if (ent.value is ConstructionPointRec) {
        final pos = (ent.value as ConstructionPointRec).pos;
        if (pos.length >= 3) local = (pos[0], pos[1], pos[2]);
      }
    } else if (conn.kind == 4 || conn.kind == 5) {
      if (ent.value is EdgeRec) {
        final er = ent.value as EdgeRec;
        final v1e = er.v1 != null ? slots[er.v1!] : null;
        final v2e = er.v2 != null ? slots[er.v2!] : null;
        if (v1e != null &&
            v1e.kind == 'obj' &&
            v1e.value is VertexRec &&
            v2e != null &&
            v2e.kind == 'obj' &&
            v2e.value is VertexRec) {
          final p1 = (v1e.value as VertexRec).xyz;
          final p2 = (v2e.value as VertexRec).xyz;
          final t = conn.kind == 4 ? 0.5 : conn.params.$1;
          if (p1.length >= 3 && p2.length >= 3 && t.isFinite) {
            local = (
              p1[0] + t * (p2[0] - p1[0]),
              p1[1] + t * (p2[1] - p1[1]),
              p1[2] + t * (p2[2] - p1[2]),
            );
          }
        }
      }
    } else if (conn.kind == 6) {
      if (ent.value is ConstructionLineRec) {
        final clr = ent.value as ConstructionLineRec;
        final t = conn.params.$1;
        if (t.isFinite && clr.point.length >= 3 && clr.direction.length >= 3) {
          local = (
            clr.point[0] + t * clr.direction[0],
            clr.point[1] + t * clr.direction[1],
            clr.point[2] + t * clr.direction[2],
          );
        }
      }
    } else if (conn.kind == 7) {
      if (ent.value is FaceRec) {
        local = _faceAnchorLocalPoint(ent.value as FaceRec, conn.params, slots);
      }
    }
    if (local == null) return null;
    var pt = local;
    if (!pt.$1.isFinite || !pt.$2.isFinite || !pt.$3.isFinite) return null;
    for (var i = conn.path.length - 1; i >= 0; i--) {
      final (slot, isWalker) = conn.path[i];
      final instSlot = isWalker || ar == null ? slot : ar._translateRef(slot);
      if (instSlot == null) return null;
      final ient = slots[instSlot];
      if (ient == null || ient.kind != 'obj' || ient.value is! InstanceRec) {
        return null;
      }
      final xf = (ient.value as InstanceRec).xf;
      if (xf.length < 13) return null;
      pt = Transforms.transformPoint(xf, pt);
      if (!pt.$1.isFinite || !pt.$2.isFinite || !pt.$3.isFinite) return null;
    }
    return pt;
  }

  static (double, double, double)? _attachedTextPoint(
    TextRec v,
    Map<int, SlotEntry> slots,
    Archive? ar,
  ) {
    final vtx = v.vertex;
    if (vtx == null) return null;
    final vent = slots[vtx];
    if (vent == null || vent.kind != 'obj' || vent.value is! VertexRec) {
      return null;
    }
    final xyz = (vent.value as VertexRec).xyz;
    if (xyz.length < 3) return null;
    var pt = (xyz[0], xyz[1], xyz[2]);
    for (var i = v.vertexPath.length - 1; i >= 0; i--) {
      final (slot, isWalker) = v.vertexPath[i];
      final instSlot = isWalker || ar == null ? slot : ar._translateRef(slot);
      if (instSlot == null) return null;
      final ient = slots[instSlot];
      if (ient == null || ient.kind != 'obj' || ient.value is! InstanceRec) {
        return null;
      }
      final xf = (ient.value as InstanceRec).xf;
      if (xf.length < 13) return null;
      pt = Transforms.transformPoint(xf, pt);
    }
    return pt;
  }

  static void _fillBuilder(
      GeometryBuilder builder,
      List<(int, String?, Object?)> ents,
      Map<int, SlotEntry> slots,
      Map<int, int> pids,
      [Archive? ar]) {
    for (final (s, _, v) in ents) {
      if (v == null) continue;
      if (v is EdgeRec) {
        _addEdge(builder, s, v, slots, pids);
      } else if (v is ArcCurveRec) {
        builder.arcCurves[s] = v.frame;
      } else if (v is FaceRec) {
        final loops = <List<(int, int)>>[];
        for (final lp in v.loops) {
          final loop = <(int, int)>[];
          for (final u in lp.uses) {
            final es = u.edge;
            if (es == null) continue;
            final ent = slots[es];
            if (ent == null || ent.value == null) continue;
            _addEdge(builder, es, ent.value as EdgeRec, slots, pids);
            // Normalize to the documented CoEdge contract (+1 = same
            // direction as the edge, -1 = reversed) - u.sense is the raw
            // SketchUp bit (0 = forward, 1 = reversed).
            loop.add((es, u.sense != 0 ? -1 : 1));
          }
          loops.add(loop);
        }
        final face = GeometryBuilderFace()
          ..loops = loops
          ..normal = (v.plane[0], v.plane[1], v.plane[2])
          ..materialId = v.db.mat != 0 ? v.db.mat : null
          ..backMaterialId = v.backMat != 0 ? v.backMat : null
          ..uvTransform = null
          ..uvTransformBack = null
          ..hidden = v.db.hidden != 0
          ..persistentId = pids[s] ?? 0
          ..layerId = v.db.layer != 0 ? v.db.layer : null;
        final attrs = v.attrs;
        if (attrs != null) {
          for (final (_, cv) in attrs.children) {
            if (cv is FtcRec) {
              face.uvTransform = List<double>.from(cv.front);
              face.uvTransformBack = List<double>.from(cv.back);
              face.uvProjected = cv.frontProjected;
              face.uvProjectedBack = cv.backProjected;
              // SketchUp (and our 2021+ reader) uses the first
              // CFaceTextureCoords record when a face carries more than one.
              break;
            }
          }
          face.attributeDicts =
              LegacyReaders.extractLegacyAttributeDictionaries(attrs);
          face.typedAttributeDicts =
              LegacyReaders.extractLegacyTypedAttributeDictionaries(attrs);
        }
        builder.faces[s] = face;
      } else if (v is InstanceRec) {
        builder.instances.add(GeometryBuilderInstance()
          ..offset = 0
          ..id = pids[s]
          ..name = v.name
          ..refIdx = v.def
          ..refGuid = ''
          ..matrix = List<double>.from(v.xf)
          ..materialId = v.db.mat != 0 ? v.db.mat : null
          ..hidden = v.db.hidden != 0
          ..isGroup = v.isGroup
          ..layerId = v.db.layer != 0 ? v.db.layer : null
          ..children = const []
          ..properties = LegacyReaders.extractLegacyDynamicProperties(v.attrs)
          ..attributeDicts =
              LegacyReaders.extractLegacyAttributeDictionaries(v.attrs)
          ..typedAttributeDicts =
              LegacyReaders.extractLegacyTypedAttributeDictionaries(v.attrs));
      } else if (v is ImageRec) {
        // Placed exactly like an ordinary component instance - same
        // transform/definition-reference shape - the only difference is
        // the definition it points at is flagged isImage=true (set below
        // via imageDefIds), matching how the VFF/modern reader already
        // treats an Image entity as "a component placed through the same
        // instance machinery as any other". Previously dropped here
        // entirely: this record matched none of the branches above, so an
        // Image entity parsed without error but never appeared anywhere a
        // caller could see it.
        builder.instances.add(GeometryBuilderInstance()
          ..offset = 0
          ..id = pids[s]
          ..name = ''
          ..refIdx = v.def
          ..refGuid = v.guid
          ..matrix = List<double>.from(v.xform)
          ..materialId = v.db.mat != 0 ? v.db.mat : null
          ..hidden = v.db.hidden != 0
          ..layerId = v.db.layer != 0 ? v.db.layer : null
          ..children = const []
          ..properties = const {});
      } else if (v is SectionPlaneRec) {
        builder.sectionPlanes.add(SectionPlane(
          plane: v.plane,
          name: v.name,
          label: v.label,
          hidden: v.db.hidden != 0,
          layer: v.db.layer != 0 ? v.db.layer.toString() : '',
        ));
      } else if (v is TextRec) {
        var pt = v.point;
        if (pt == null && v.vertex != null) {
          pt = _attachedTextPoint(v, slots, ar);
        }
        final fa = v.faceAnchor;
        if (pt == null && fa != null) {
          pt = _resolveLegacyFaceAnchor(fa, slots);
        }
        builder.texts.add(TextEntity(
          text: v.text,
          hidden: v.db.hidden != 0,
          layer: v.db.layer != 0 ? v.db.layer.toString() : '',
          materialId: v.db.mat != 0 ? v.db.mat : null,
          point: pt,
          labelPoint: v.labelPoint,
          leader: v.labelPoint,
          screenPosition: v.screenPosition,
          leaderType: v.leaderType,
          arrowType: v.arrowType,
          displayLeader: v.displayLeader,
        ));
      } else if (v is DimLinearRec) {
        (double, double, double)? resolveEndpoint(
          (double, double, double)? pt,
          DimConnectionRec? conn,
          int? cref,
        ) {
          if (pt != null) return pt;
          if (conn != null) return _resolveDimensionEndpoint(conn, slots, ar);
          if (cref == null) return null;
          final ent = slots[cref];
          if (ent != null && ent.kind == 'obj' && ent.value is VertexRec) {
            final xyz = (ent.value as VertexRec).xyz;
            if (xyz.length >= 3) return (xyz[0], xyz[1], xyz[2]);
          }
          return null;
        }

        builder.dimensions.add(Dimension(
          text: v.text,
          hidden: v.db.hidden != 0,
          layer: v.db.layer != 0 ? v.db.layer.toString() : '',
          materialId: v.db.mat != 0 ? v.db.mat : null,
          a: resolveEndpoint(v.a, v.connection1, v.connect1),
          b: resolveEndpoint(v.b, v.connection2, v.connect2),
          offset: v.offset,
          planeX: v.planeX,
          normal: v.normal,
          offsetVector: v.offsetVector,
        ));
      } else if (v is ConstructionLineRec) {
        builder.constructionLines.add(ConstructionLine(
          point: (v.point[0], v.point[1], v.point[2]),
          direction: (v.direction[0], v.direction[1], v.direction[2]),
          start: v.start == null ? null : (v.start![0], v.start![1], v.start![2]),
          end: v.end == null ? null : (v.end![0], v.end![1], v.end![2]),
          layer: v.db.layer != 0 ? v.db.layer.toString() : '',
          hidden: v.db.hidden != 0,
        ));
      } else if (v is ConstructionPointRec) {
        builder.constructionPoints.add(ConstructionPoint(
          position: (v.pos[0], v.pos[1], v.pos[2]),
          layer: v.db.layer != 0 ? v.db.layer.toString() : '',
          hidden: v.db.hidden != 0,
        ));
      }
    }
  }

  /// Parse a classic MFC .skp into the shared RawParsed shape, which
  /// Parser converts to the public SkpModel exactly like the VFF path.
  static RawParsed fullParseLegacy(Uint8List data, [ParseOptions? options]) {
    final sw = Stopwatch()..start();
    emitLog(options, SkpLogLevel.info,
        'Parsing legacy buffer (${data.length} bytes)');

    var version = 'unknown';
    final second = _findBytes(data, _strMarker, 4);
    if (second > 0) {
      final start = second + 4;
      final len = (start + 100 <= data.length) ? 100 : (data.length - start);
      final codeUnits = <int>[];
      for (int i = start; i + 1 < start + len; i += 2) {
        codeUnits.add(data[i] | (data[i + 1] << 8));
      }
      final text = String.fromCharCodes(codeUnits);
      final braceStart = text.indexOf('{');
      final braceEnd = text.indexOf('}');
      if (braceStart >= 0 && braceEnd >= 0) {
        version = text.substring(braceStart, braceEnd + 1);
      }
    }
    emitLog(options, SkpLogLevel.debug, 'Detected legacy version $version');

    ({
      Archive ar,
      List<(int, String?, Object?)> root,
      List<(int, Object?)> layers,
      List<(int, Object?)> materials
    }) walkResult;
    try {
      walkResult = _walk(data);
    } on SkpParseException {
      rethrow;
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } on LegacyParseError catch (e) {
      throw SkpParseException('legacy .skp parse failed: ${e.message}',
          stage: 'legacy_walk', cause: e);
    } catch (e) {
      throw SkpParseException('legacy .skp parse failed: $e',
          stage: 'legacy_walk', cause: e);
    }

    final ar = walkResult.ar;
    final slots = ar.slots;
    emitLog(
      options,
      SkpLogLevel.debug,
      'Legacy walk complete: ${walkResult.materials.length} materials, ${walkResult.layers.length} layers',
    );
    if (ar.unreadRootEntities > 0) {
      emitLog(
        options,
        SkpLogLevel.warning,
        'Classic .skp root entity list stopped early after ${walkResult.root.length} entities (${ar.unreadRootEntities} unread): this file was read only in part',
      );
    }

    final materialsMap = <String, RawMaterial>{};
    final materialIdToName = <int, String>{};
    for (final (s, vObj) in walkResult.materials) {
      final v = vObj as MaterialRec;
      final rgba = v.rgba;
      final trans = v.useOpacity != 0 ? (1.0 - v.opacity).clamp(0.0, 1.0) : 1.0;
      final colorized = v.colorized;
      RawTexture? texture;
      if (v.hasTexture) {
        Uint8List? texData;
        final dibEnt = v.texDib != null ? slots[v.texDib] : null;
        if (dibEnt != null && dibEnt.value is DibRec) {
          texData = (dibEnt.value as DibRec).data;
        } else if (v.texData != null) {
          texData = v.texData;
        }
        final isPng = texData != null &&
            texData.length >= 4 &&
            texData[0] == 0x89 &&
            texData[1] == 0x50 &&
            texData[2] == 0x4E &&
            texData[3] == 0x47;
        final isTiff = texData != null &&
            texData.length >= 4 &&
            ((texData[0] == 0x49 &&
                    texData[1] == 0x49 &&
                    texData[2] == 0x2A &&
                    texData[3] == 0x00) ||
                (texData[0] == 0x4D &&
                    texData[1] == 0x4D &&
                    texData[2] == 0x00 &&
                    texData[3] == 0x2A));
        final ext = isPng ? '.png' : (isTiff ? '.tif' : '.jpg');
        final fname = v.texFile.isNotEmpty ? v.texFile : '${v.name}$ext';
        texture = RawTexture(
            filename: fname, xScale: v.texW, yScale: v.texH, data: texData);
      }
      // SketchUp ignores CMaterial's 4th RGBA byte (#837) and reads opacity
      // solely from the f64 + use_opacity flag, so alpha stays 255 here just
      // like VFF and textured CMaterial.
      final matObj = RawMaterial(
        name: v.name,
        r: rgba[0],
        g: rgba[1],
        b: rgba[2],
        a: 255,
        transparency: trans,
        colorized: colorized,
        colorizeType: v.colorizeType,
        texture: texture,
        attributeDictionaries:
            LegacyReaders.extractLegacyAttributeDictionaries(v.attrs),
        typedAttributeDictionaries:
            LegacyReaders.extractLegacyTypedAttributeDictionaries(v.attrs),
      );
      materialsMap[v.name] = matObj;
      materialIdToName[s] = v.name;
    }

    final layerColors = <String, (int, int, int)>{};
    final layerHidden = <String, bool>{};
    final layerLineStyles = <String, String>{};
    final layerAttrDicts = <String, Map<String, Map<String, Object?>>>{};
    final layerTypedAttrDicts = <String, List<TypedAttributeDict>>{};
    final layerIdToName = <int, String>{};
    for (final (s, vObj) in walkResult.layers) {
      final v = vObj as LayerRec;
      final rgba = v.rgba;
      layerColors[v.name] = (rgba[0], rgba[1], rgba[2]);
      layerHidden[v.name] = v.hidden != 0;
      if (v.lineStyle.isNotEmpty) {
        layerLineStyles[v.name] = v.lineStyle;
      }
      final lPlain = LegacyReaders.extractLegacyAttributeDictionaries(v.attrs);
      if (lPlain.isNotEmpty) {
        layerAttrDicts[v.name] = lPlain;
      }
      final lTyped =
          LegacyReaders.extractLegacyTypedAttributeDictionaries(v.attrs);
      if (lTyped.isNotEmpty) {
        layerTypedAttrDicts[v.name] = lTyped;
      }
      layerIdToName[s] = v.name;
    }
    if (!layerColors.containsKey('Layer0')) {
      layerColors['Layer0'] = (136, 136, 136);
    }
    if (!layerHidden.containsKey('Layer0')) {
      layerHidden['Layer0'] = false;
    }

    // Scanned before the definitions loop below so isImage can be set
    // correctly the first time a definition is built, matching the VFF
    // reader's RawDefinition.isImage field.
    final imageDefIds = <int>{};
    for (final entry in slots.entries) {
      final ent = entry.value;
      if (ent.kind == 'obj' && ent.name == 'CImage' && ent.value is ImageRec) {
        final def = (ent.value as ImageRec).def;
        if (def != null) imageDefIds.add(def);
      }
    }

    final defsDict = <int, RawDefinition>{};
    var processed = 0;
    var lastSlot = -1;
    try {
      for (final entry in slots.entries) {
        lastSlot = entry.key;
        final ent = entry.value;
        if (ent.kind == 'obj' &&
            ent.name == 'CComponentDefinition' &&
            ent.value != null) {
          final d = ent.value as DefinitionRec;
          final b = GeometryBuilder()..edgePids = {};
          _fillBuilder(b, d.ents, slots, ar.pids, ar);
          defsDict[entry.key] = RawDefinition(
            guid: d.guid,
            name: d.name,
            isImage: imageDefIds.contains(entry.key),
            isGroup: d.isGroup,
            alwaysFacesCamera: d.facesCamera,
            shadowsFaceSun: d.shadowsFaceSun,
            attributeDictionaries:
                LegacyReaders.extractLegacyAttributeDictionaries(d.attrs),
            typedAttributeDictionaries:
                LegacyReaders.extractLegacyTypedAttributeDictionaries(d.attrs),
            builder: b,
          );
          processed++;
          if (processed % progressInterval == 0) {
            emitProgress(options, 'legacy_defs', processed, processed);
            emitLog(options, SkpLogLevel.debug,
                'Processed $processed component definitions');
          }
        }
      }
    } on SkpParseException {
      rethrow;
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      throw SkpParseException(
        'Failed while building component definitions: $e',
        stage: 'legacy_defs',
        definitionId: lastSlot,
        cause: e,
      );
    }

    final rootBuilder = GeometryBuilder()..edgePids = {};
    try {
      _fillBuilder(rootBuilder, walkResult.root, slots, ar.pids, ar);
    } on SkpParseException {
      rethrow;
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      throw SkpParseException(
        'Failed while building root entities: $e',
        stage: 'legacy_defs',
        cause: e,
      );
    }

    emitLog(
      options,
      SkpLogLevel.info,
      'Parse complete: ${defsDict.length} defs (${(sw.elapsedMilliseconds / 1000).toStringAsFixed(2)}s)',
    );

    ViewCamera? camera;
    try {
      camera = _readModelCamera(data, ar.walkStart);
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      emitLog(options, SkpLogLevel.debug,
          'Failed to read legacy model camera: $e');
      camera = null;
    }

    final tail = ar.r.pos;
    List<RawPage> pages;
    try {
      pages = readPageList(data, ar) ?? scanPages(data, ar);
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      emitLog(options, SkpLogLevel.debug, 'Failed to read legacy pages: $e');
      pages = const [];
    }
    final styles = readModelStyles(data, tail);

    ((int, int, int), (int, int, int))? faceColors;
    try {
      faceColors = _modelFaceColors(data, ar.ver);
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      emitLog(options, SkpLogLevel.debug,
          'Failed to read legacy model face colours: $e');
      faceColors = null;
    }

    bool colorByTag = false;
    try {
      colorByTag = _modelColorByTag(data, ar.ver);
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      emitLog(options, SkpLogLevel.debug,
          'Failed to read legacy model colorByTag: $e');
      colorByTag = false;
    }

    var modelAttributeDicts = <String, Map<String, Object?>>{};
    var modelTypedAttributeDicts = <TypedAttributeDict>[];
    try {
      (modelAttributeDicts, modelTypedAttributeDicts) =
          _premodelAttributeDictionaries(data, ar.ver);
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      emitLog(options, SkpLogLevel.debug,
          'Failed to read legacy model attribute dictionaries: $e');
      modelAttributeDicts = {};
      modelTypedAttributeDicts = [];
    }

    return RawParsed()
      ..version = version
      // Legacy (pre-2021 MFC) files carry no meta/meta.dat container -
      // that's a VFF/ZIP-only construct - so there is no known source for
      // the model's unit-system string here.
      ..units = null
      // Scenes come from the scene list in the document tail (see
      // legacy_pages.dart).
      ..pages.addAll(pages)
      ..camera = camera
      ..layerColors.addAll(layerColors)
      ..layerHidden.addAll(layerHidden)
      ..layerLineStyles.addAll(layerLineStyles)
      ..layerAttributeDictionaries.addAll(layerAttrDicts)
      ..layerTypedAttributeDictionaries.addAll(layerTypedAttrDicts)
      ..layerIdToName.addAll(layerIdToName)
      ..materialIdToName.addAll(materialIdToName)
      ..materials.addAll(materialsMap)
      ..styles.addAll(styles)
      ..faceColors = faceColors
      ..colorByTag = colorByTag
      ..modelAttributeDictionaries = modelAttributeDicts
      ..modelTypedAttributeDictionaries = modelTypedAttributeDicts
      ..defsDict.addAll(defsDict)
      ..unreadRootEntities = ar.unreadRootEntities
      ..root = RawDefinition(
        guid: 'ROOT',
        name: 'ROOT_MODEL',
        attributeDictionaries: modelAttributeDicts,
        typedAttributeDictionaries: modelTypedAttributeDicts,
        builder: rootBuilder,
      );
  }

  static int? _faceColorsDistanceAfterCamera(int ver) {
    if (ver == 4) return 50;
    if (ver == 5) return 61;
    if (ver >= 6 && ver <= 16) return 63;
    if (ver == 17 || ver == 18) return 64;
    if (ver == 19) return 65;
    if (ver == 20) return 66;
    return null;
  }

  static int? _colorByTagDistanceAfterCamera(int ver) {
    if (ver == 4 || ver == 5) return 29;
    if (ver >= 6 && ver <= 16) return 31;
    if (ver == 17 || ver == 18) return 32;
    if (ver == 19 || ver == 20) return 33;
    return null;
  }

  static ViewCamera? _readModelCamera(Uint8List data, int end) {
    const bodyLen = 105; // up to orthoHeight
    final limit = end < data.length ? end : data.length;
    for (int i = 0; i + 13 + bodyLen <= limit; i++) {
      if (data[i] != 0xFF ||
          data[i + 1] != 0xFF ||
          data[i + 3] != 0x00 ||
          data[i + 4] != 0x07 ||
          data[i + 5] != 0x00 ||
          data[i + 6] != 0x43 || // 'C'
          data[i + 7] != 0x43 || // 'C'
          data[i + 8] != 0x61 || // 'a'
          data[i + 9] != 0x6D || // 'm'
          data[i + 10] != 0x65 || // 'e'
          data[i + 11] != 0x72 || // 'r'
          data[i + 12] != 0x61) {
        continue;
      }
      final at = i + 13;
      final eye = (
        Tlv.readF64(data, at),
        Tlv.readF64(data, at + 8),
        Tlv.readF64(data, at + 16),
      );
      final target = (
        Tlv.readF64(data, at + 24),
        Tlv.readF64(data, at + 32),
        Tlv.readF64(data, at + 40),
      );
      final up = (
        Tlv.readF64(data, at + 48),
        Tlv.readF64(data, at + 56),
        Tlv.readF64(data, at + 64),
      );
      final parallel = data[at + 88] == 0;
      final fov = Tlv.readF64(data, at + 89);
      final orthoHeight = Tlv.readF64(data, at + 97);
      final finite = fov.isFinite &&
          orthoHeight.isFinite &&
          eye.$1.isFinite &&
          eye.$2.isFinite &&
          eye.$3.isFinite &&
          target.$1.isFinite &&
          target.$2.isFinite &&
          target.$3.isFinite &&
          up.$1.isFinite &&
          up.$2.isFinite &&
          up.$3.isFinite;
      final dx = target.$1 - eye.$1;
      final dy = target.$2 - eye.$2;
      final dz = target.$3 - eye.$3;
      final sight = dx * dx + dy * dy + dz * dz;
      final upSq = up.$1 * up.$1 + up.$2 * up.$2 + up.$3 * up.$3;
      if (!finite ||
          !(sight > 0.0) ||
          !(upSq > 0.0) ||
          !(fov > 0.0) ||
          !(fov < 180.0) ||
          (parallel && !(orthoHeight > 0.0))) {
        return null;
      }
      return ViewCamera(
        eye: eye,
        target: target,
        up: up,
        fov: fov,
        parallel: parallel,
        orthoHeight: orthoHeight,
      );
    }
    return null;
  }

  static int? _cameraEndOffset(Uint8List data, int ver) {
    int camEnd = -1;
    for (int i = 0; i + 13 <= data.length; i++) {
      if (data[i] == 0xFF &&
          data[i + 1] == 0xFF &&
          data[i + 4] == 0x07 &&
          data[i + 5] == 0x00 &&
          data[i + 6] == 0x43 && // 'C'
          data[i + 7] == 0x43 && // 'C'
          data[i + 8] == 0x61 && // 'a'
          data[i + 9] == 0x6D && // 'm'
          data[i + 10] == 0x65 && // 'e'
          data[i + 11] == 0x72 && // 'r'
          data[i + 12] == 0x61) {
        camEnd = i + 13;
        break;
      }
    }
    if (camEnd < 0) return null;
    int p = camEnd;
    if (p + 139 > data.length) return null;
    p += 139;
    if (p + 4 > data.length ||
        data[p] != 0xFF ||
        data[p + 1] != 0xFE ||
        data[p + 2] != 0xFF) {
      return null;
    }
    int n = data[p + 3];
    p += 4;
    if (n == 0xFF) {
      if (p + 2 > data.length) return null;
      n = Tlv.readU16(data, p);
      p += 2;
      if (n == 0xFFFF) {
        if (p + 4 > data.length) return null;
        n = Tlv.readU32(data, p);
        p += 4;
      }
    }
    if (n > (data.length - p) ~/ 2) return null;
    p += 2 * n;
    final tail = ver >= 6 ? 33 : 10;
    if (tail > data.length - p) return null;
    return p + tail;
  }

  static ((int, int, int), (int, int, int))? _modelFaceColors(
      Uint8List data, int ver) {
    final distance = _faceColorsDistanceAfterCamera(ver);
    if (distance == null) return null;
    final camEnd = _cameraEndOffset(data, ver);
    if (camEnd == null || distance > data.length - camEnd) return null;
    final at = camEnd + distance;
    if (8 > data.length - at || data[at + 3] != 0xFF || data[at + 7] != 0xFF) {
      return null;
    }
    return (
      (data[at], data[at + 1], data[at + 2]),
      (data[at + 4], data[at + 5], data[at + 6]),
    );
  }

  static int _findBytesRange(
      Uint8List hay, List<int> needle, int from, int to) {
    final limit = to < hay.length ? to : hay.length;
    if (from >= limit || needle.isEmpty || needle.length > limit - from) {
      return -1;
    }
    for (int i = from; i + needle.length <= limit; i++) {
      var match = true;
      for (int j = 0; j < needle.length; j++) {
        if (hay[i + j] != needle[j]) {
          match = false;
          break;
        }
      }
      if (match) return i;
    }
    return -1;
  }

  static (Map<String, Map<String, Object?>>, List<TypedAttributeDict>)
      premodelAttributeDictionaries(Uint8List data, int ver) =>
          _premodelAttributeDictionaries(data, ver);

  static (Map<String, Map<String, Object?>>, List<TypedAttributeDict>)
      _premodelAttributeDictionaries(Uint8List data, int ver) {
    final out = <String, Map<String, Object?>>{};
    final typedOut = <TypedAttributeDict>[];

    var end = data.length;
    for (final clsName in const [
      'CMaterial',
      'CLayer',
      'CComponentDefinition',
    ]) {
      final tail = <int>[
        clsName.length & 0xFF,
        (clsName.length >> 8) & 0xFF,
        ...clsName.codeUnits,
      ];
      var from = 0;
      while (true) {
        final at = _findBytesRange(data, tail, from + 4, end);
        if (at < 0) break;
        if (data[at - 4] == 0xFF && data[at - 3] == 0xFF) {
          if (at - 4 < end) end = at - 4;
          break;
        }
        from = at - 3;
      }
    }

    final containerTail = <int>[
      0x13,
      0x00,
      ...'CAttributeContainer'.codeUnits,
    ];
    const newClassTag = <int>[0xFF, 0xFF];
    var cls = _findBytesRange(data, newClassTag, 0, end);
    while (cls >= 0) {
      if (cls + 4 + containerTail.length <= end &&
          _bytesEqualAt(data, cls + 4, containerTail)) {
        break;
      }
      cls = _findBytesRange(data, newClassTag, cls + 1, end);
    }
    if (cls < 0) return (out, typedOut);

    final gap = ver >= 17 ? 5 : 4;
    final counts = <int, int>{};
    for (int i = cls; i + 2 + 2 + gap + 3 <= end; i++) {
      final ok = data[i] != 0 &&
          (data[i + 1] & 0x80) != 0 &&
          data[i + 2] == 0 &&
          data[i + 3] == 0 &&
          (ver < 17 || data[i + 4] == 0) &&
          data[i + 4 + gap] == 0xFF &&
          data[i + 4 + gap + 1] == 0xFE &&
          data[i + 4 + gap + 2] == 0xFF;
      if (ok) {
        final tag = Tlv.readU16(data, i) & 0x7FFF;
        counts[tag] = (counts[tag] ?? 0) + 1;
      }
    }

    int? named;
    var bestCount = 0;
    for (final entry in counts.entries) {
      if (entry.value > bestCount) {
        bestCount = entry.value;
        named = entry.key;
      }
    }

    final namedTail = <int>[
      0x0F,
      0x00,
      ...'CAttributeNamed'.codeUnits,
    ];
    var namedDecl = -1;
    {
      var from = cls;
      while (true) {
        final at = _findBytesRange(data, namedTail, from + 4, end);
        if (at < 0) break;
        if (data[at - 4] == 0xFF && data[at - 3] == 0xFF) {
          namedDecl = at - 4;
          break;
        }
        from = at - 3;
      }
    }

    final preLen = ver >= 17 ? 3 : 2;
    final hdrEnd = cls + 6 + 19;
    final int baseSlot;
    if (namedDecl >= 0 && namedDecl > hdrEnd + preLen + 2) {
      final contTagPos = namedDecl - preLen - 2;
      if (contTagPos >= cls && (Tlv.readU16(data, contTagPos) & 0x8000) != 0) {
        baseSlot = Tlv.readU16(data, contTagPos) & 0x7FFF;
      } else {
        baseSlot = 2;
      }
    } else if (named != null) {
      baseSlot = named - 2 > 1 ? named - 2 : 1;
    } else {
      baseSlot = 2;
    }

    final ar = Archive(data, ver);
    ar.readers.addAll(LegacyReaders.readers);
    ar.nextSlot = baseSlot;
    ar.walkBase = baseSlot;
    final containers = <AttrsRec>[];
    ar.r.pos = cls;
    try {
      final (_, cname, val) = ar.readObject(ar.r);
      if (cname == 'CAttributeContainer' && val is AttrsRec) {
        containers.add(val);
      }
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (_) {
      return (out, typedOut);
    }

    final cslot = ar.classSlot['CAttributeContainer'];
    if (cslot != null && (0x8000 | cslot) <= 0xFFFF) {
      final tagVal = 0x8000 | cslot;
      final tagBytes = <int>[tagVal & 0xFF, (tagVal >> 8) & 0xFF];
      var pos = ar.r.pos;
      while (true) {
        final at = _findBytesRange(data, tagBytes, pos, end);
        if (at < 0) break;
        final saved = ar.nextSlot;
        if (named != null &&
            !ar.classSlot.containsKey('CAttributeNamed') &&
            namedDecl >= at) {
          ar.nextSlot = named - 1;
        }
        ar.r.pos = at;
        try {
          final (_, cname, val) = ar.readObject(ar.r);
          if (cname == 'CAttributeContainer' && val is AttrsRec) {
            containers.add(val);
          }
          pos = ar.r.pos > at + 1 ? ar.r.pos : at + 1;
        } on OutOfMemoryError {
          rethrow;
        } on StackOverflowError {
          rethrow;
        } catch (_) {
          ar.nextSlot = saved;
          pos = at + 1;
        }
      }
    }

    final combinedAttrs = AttrsRec([]);
    for (final container in containers) {
      for (final child in container.children) {
        if (child.$2 is DictRec &&
            (child.$2 as DictRec).name == 'ModelProperties') {
          continue;
        }
        combinedAttrs.children.add(child);
      }
      final dicts = LegacyReaders.extractLegacyAttributeDictionaries(container);
      for (final entry in dicts.entries) {
        if (entry.key == 'ModelProperties') continue;
        (out[entry.key] ??= {}).addAll(entry.value);
      }
    }
    typedOut.addAll(
        LegacyReaders.extractLegacyTypedAttributeDictionaries(combinedAttrs));
    return (out, typedOut);
  }

  static bool _modelColorByTag(Uint8List data, int ver) {
    final distance = _colorByTagDistanceAfterCamera(ver);
    if (distance == null) return false;
    final camEnd = _cameraEndOffset(data, ver);
    if (camEnd == null || distance >= data.length - camEnd) return false;
    final val = data[camEnd + distance];
    return val <= 1 && val == 1;
  }
}
