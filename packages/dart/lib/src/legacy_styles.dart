import 'dart:typed_data';

import 'geometry.dart';
import 'legacy.dart';
import 'model.dart';
import 'tlv.dart';

const int _guidLen = 16;
const List<int> _classStyle = [
  0x43, 0x53, 0x6B, 0x70, 0x53, 0x74, 0x79, 0x6C, 0x65, // "CSkpStyle"
];

int _popcount8(int b) {
  var x = b & 0xFF;
  x = x - ((x >> 1) & 0x55);
  x = (x & 0x33) + ((x >> 2) & 0x33);
  return (x + (x >> 4)) & 0x0F;
}

String _spellRyuGeneral(String rawDigits, int exp10, bool neg) {
  var digits = rawDigits.replaceFirst(RegExp(r'0+$'), '');
  if (digits.isEmpty) digits = '0';
  final sciMant =
      digits.length == 1 ? digits : '${digits[0]}.${digits.substring(1)}';
  final expSign = exp10 >= 0 ? '+' : '-';
  final expDigits = exp10.abs().toString().padLeft(2, '0');
  final sci = '${sciMant}e$expSign$expDigits';
  var chosen = sci;
  if (exp10 >= -10 && exp10 <= 30) {
    final dlen = digits.length;
    String fixedStr;
    if (exp10 >= dlen - 1) {
      fixedStr = digits + ('0' * (exp10 - dlen + 1));
    } else if (exp10 >= 0) {
      final split = exp10 + 1;
      fixedStr = '${digits.substring(0, split)}.${digits.substring(split)}';
    } else {
      fixedStr = '0.${'0' * (-exp10 - 1)}$digits';
    }
    if (fixedStr.length <= sci.length) chosen = fixedStr;
  }
  return neg ? '-$chosen' : chosen;
}

String _spellF32(int bits, double val) {
  final neg = (bits >>> 31) != 0;
  if (val.isNaN) return 'nan';
  if (val.isInfinite) return neg ? '-inf' : 'inf';
  final aval = val.abs();
  if (aval == 0.0) return neg ? '-0' : '0';
  final scratch = ByteData(4)..setFloat32(0, aval, Endian.little);
  final targetBits = scratch.getUint32(0, Endian.little);
  for (var prec = 1; prec <= 9; prec++) {
    final cand = aval.toStringAsExponential(prec - 1);
    final parsed = double.tryParse(cand);
    if (parsed != null) {
      scratch.setFloat32(0, parsed, Endian.little);
      if (scratch.getUint32(0, Endian.little) == targetBits) {
        final parts = cand.split('e');
        return _spellRyuGeneral(
            parts[0].replaceAll('.', ''), int.parse(parts[1]), neg);
      }
    }
  }
  final fallback = aval.toStringAsExponential(8).split('e');
  return _spellRyuGeneral(
      fallback[0].replaceAll('.', ''), int.parse(fallback[1]), neg);
}

String _spellF64(int hiBits, double val) {
  final neg = (hiBits >>> 31) != 0;
  if (val.isNaN) return 'nan';
  if (val.isInfinite) return neg ? '-inf' : 'inf';
  final aval = val.abs();
  if (aval == 0.0) return neg ? '-0' : '0';
  final s = aval.toString();
  if (s.contains('e')) {
    final parts = s.split('e');
    return _spellRyuGeneral(
        parts[0].replaceAll('.', ''), int.parse(parts[1]), neg);
  }
  final dotIdx = s.indexOf('.');
  final intPart = dotIdx < 0 ? s : s.substring(0, dotIdx);
  final fracPart = dotIdx < 0 ? '' : s.substring(dotIdx + 1);
  if (intPart != '0') {
    return _spellRyuGeneral(intPart + fracPart, intPart.length - 1, neg);
  }
  final stripped = fracPart.replaceFirst(RegExp(r'^0+'), '');
  return _spellRyuGeneral(
      stripped, -(fracPart.length - stripped.length + 1), neg);
}

String? _readStyleValue(LR r, int type) {
  switch (type) {
    case 1:
      if (r.pos + 1 > r.data.length) return null;
      return r.u8() != 0 ? '1' : '0';
    case 3:
      if (r.pos + 2 > r.data.length) return null;
      return r.i16().toString();
    case 4:
    case 5:
      if (r.pos + 4 > r.data.length) return null;
      return r.i32().toString();
    case 6:
      if (r.pos + 4 > r.data.length) return null;
      final bits = Tlv.readU32(r.data, r.pos);
      final val = r.f32();
      return _spellF32(bits, val);
    case 7:
      if (r.pos + 8 > r.data.length) return null;
      final hiBits = Tlv.readU32(r.data, r.pos + 4);
      final val = r.f64();
      return _spellF64(hiBits, val);
    default:
      return null;
  }
}

bool _styleHeadPrecedes(Uint8List data, int at) {
  bool tagEndsAt(int q) {
    if (q < 2) return false;
    if ((data[q - 1] & 0x80) != 0) {
      return data[q - 1] != 0xFF || data[q - 2] != 0xFF;
    }
    if (q < _classStyle.length) return false;
    final start = q - _classStyle.length;
    for (var i = 0; i < _classStyle.length; i++) {
      if (data[start + i] != _classStyle[i]) return false;
    }
    return true;
  }

  bool nullAttrsEndAt(int q) =>
      q >= 2 && data[q - 1] == 0 && data[q - 2] == 0 && tagEndsAt(q - 2);

  if (at < _guidLen) return false;
  final guid = at - _guidLen;
  if (nullAttrsEndAt(guid)) return true;
  for (var k = 0; k <= 8 && guid >= k + 1; k++) {
    if (_popcount8(data[guid - k - 1]) == k && nullAttrsEndAt(guid - k - 1)) {
      return true;
    }
  }
  return false;
}

String? _readStyleString(LR r) {
  final p = r.pos;
  final d = r.data;
  if (p + 4 > d.length || d[p] != 0xFF || d[p + 1] != 0xFE || d[p + 2] != 0xFF) {
    return null;
  }
  var chars = d[p + 3];
  var hdr = 4;
  if (chars == 255) {
    if (p + 6 > d.length) return null;
    chars = Tlv.readU16(d, p + 4);
    hdr = 6;
  }
  if (chars > 4096 || p + hdr + chars * 2 > d.length) return null;
  return r.utf16();
}

(RawStyle, int)? _readModelStyle(Uint8List data, int at) {
  if (!_styleHeadPrecedes(data, at)) return null;
  try {
    final r = LR(data, at);
    if (_readStyleString(r) == null) return null;
    if (r.pos + 4 > data.length) return null;
    r.u32();
    final name = _readStyleString(r);
    if (name == null) return null;
    final description = _readStyleString(r);
    if (description == null) return null;
    if (r.pos + 4 > data.length) return null;
    final count = r.u32();
    if (count < 8 || count > 512) return null;
    final items = <int, StyleItem>{};
    (int, int, int)? frontColor;
    (int, int, int)? backColor;
    var lastId = 0;
    for (var i = 0; i < count; i++) {
      if (r.pos + 8 > data.length) return null;
      final id = r.u32();
      final values = r.u32();
      if (id < 1000 || id > 0xFFFF || id <= lastId || values > 4) return null;
      lastId = id;
      for (var j = 0; j < values; j++) {
        if (r.pos + 4 > data.length) return null;
        final type = r.u32();
        final valueAt = r.pos;
        final value = _readStyleValue(r, type);
        if (value == null) return null;
        if (j > 0) continue;
        if ((id == 2002 || id == 2003) && (type == 4 || type == 5)) {
          final n = Tlv.readU32(data, valueAt);
          final c = (n & 0xFF, (n >> 8) & 0xFF, (n >> 16) & 0xFF);
          if (id == 2002) {
            frontColor = c;
          } else {
            backColor = c;
          }
        }
        items[id] = StyleItem(type: type, value: value);
      }
    }
    return (
      RawStyle(
        name: name,
        description: description,
        frontColor: frontColor,
        backColor: backColor,
        items: items,
      ),
      r.pos,
    );
  } on OutOfMemoryError {
    rethrow;
  } on StackOverflowError {
    rethrow;
  } catch (_) {
    return null;
  }
}

bool _itemsEqual(Map<int, StyleItem> a, Map<int, StyleItem> b) {
  if (a.length != b.length) return false;
  for (final e in a.entries) {
    final bv = b[e.key];
    if (bv == null || bv.type != e.value.type || bv.value != e.value.value) {
      return false;
    }
  }
  return true;
}

bool _guidEquals(Uint8List a, Uint8List b) {
  for (var i = 0; i < _guidLen; i++) {
    if (a[i] != b[i]) return false;
  }
  return true;
}

List<RawStyle> readModelStyles(Uint8List data, int tail) {
  final styles = <RawStyle>[];
  final guids = <Uint8List>[];
  var i = tail > _guidLen ? tail : _guidLen;
  while (i + 3 <= data.length) {
    (RawStyle, int)? hit;
    if (data[i] == 0xFF && data[i + 1] == 0xFE && data[i + 2] == 0xFF) {
      hit = _readModelStyle(data, i);
    }
    if (hit == null) {
      i++;
      continue;
    }
    guids.add(Uint8List.sublistView(data, i - _guidLen, i));
    styles.add(hit.$1);
    i = hit.$2;
  }
  if (styles.length < 2) {
    if (styles.isNotEmpty) styles[0].active = true;
    return styles;
  }
  final copy = styles.length - 1;
  styles[copy].workingCopy = true;
  var current = copy;
  for (var idx = 0; idx < copy && current == copy; idx++) {
    if (_guidEquals(guids[idx], guids[copy])) current = idx;
  }
  for (var idx = 0; idx < copy && current == copy; idx++) {
    if (styles[idx].name == styles[copy].name) current = idx;
  }
  if (current == copy && copy == 1) current = 0;
  if (current == copy) return styles;
  styles[current].active = true;
  styles[current].modified = !_itemsEqual(styles[current].items, styles[copy].items);
  return styles;
}
