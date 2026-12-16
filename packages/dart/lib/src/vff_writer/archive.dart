/// The VFF container: the embedded ZIP archive and its header integrity word.
///
/// Mirrors `openskp._vff_writer.archive`: local headers carry a 20-byte ZIP64
/// extra field (two zero u64s), DEFLATE level 1 (`flag = 0x0006`) for `.dat`
/// and `.xml` entries, stored DEFLATE level 0 (`flag = 0x0000`, `method = 8`)
/// for images, DOS date `0x0020`, and internal attributes `1` for `.xml`
/// entries carried with non-zero flags.
///
/// Template inputs are treated as untrusted: per-entry and cumulative
/// uncompressed-size caps, a compression-ratio ceiling, and bounded streaming
/// raw inflate protect against decompression bombs before full allocation.
library;

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'tlv.dart' show concatBytes, findSublist;

/// ZIP local file header signature (`PK\x03\x04`).
final Uint8List zipLocal = Uint8List.fromList([0x50, 0x4B, 0x03, 0x04]);

const int _zipLocalSig = 0x04034B50;
const int _zipCentralSig = 0x02014B50;
const int _zipEndSig = 0x06054B50;

const int _localHeaderSize = 30;
const int _centralHeaderSize = 46;
const int _endHeaderSize = 22;

const int _versionNeeded = 45;
const int _centralVersionNeeded = 20;
const int _dosDate = 0x0020;

final Uint8List _zip64Extra = Uint8List(20)
  ..[0] = 0x01
  ..[1] = 0x00
  ..[2] = 0x10
  ..[3] = 0x00;

final Uint8List _vffTrailerPrefix =
    Uint8List.fromList([0x56, 0x46, 0x46, 0x08, 0x00, 0x01, 0x00]);

// Untrusted-template safety limits (matching Rust #880).
const int _maxTemplateEntryBytes = 2 * 1024 * 1024 * 1024; // 2 GiB
const int _maxTemplateTotalBytes = 4 * 1024 * 1024 * 1024; // 4 GiB
const int _maxTemplateCompressionRatio = 1000;
const int _ratioCheckThresholdBytes = 1024 * 1024; // 1 MiB

/// One archive member: name, uncompressed bytes, and its ZIP flags.
class ZipEntry {
  final String name;
  final Uint8List data;
  final int flag;

  /// `1` for an `.xml` entry carried with non-zero flags, else `0`.
  final int internalAttr;

  ZipEntry(
    this.name,
    Uint8List data, {
    this.flag = 0x0006,
    int? internalAttr,
  })  : data = Uint8List.fromList(data),
        internalAttr =
            internalAttr ?? ((flag != 0 && name.endsWith('.xml')) ? 1 : 0);

  /// zlib compression level matching the flag word SketchUp uses.
  int get level {
    if (flag == 0x0002) return 9;
    if (flag == 0x0000) return 0;
    return 1;
  }
}

class _BoundedByteSink implements Sink<List<int>> {
  final int maxBytes;
  final BytesBuilder _builder = BytesBuilder(copy: false);
  int _total = 0;

  _BoundedByteSink(this.maxBytes);

  @override
  void add(List<int> data) {
    _total += data.length;
    if (_total > maxBytes) {
      throw FormatException(
        'ZIP entry decompressed past declared/allowed ceiling ($maxBytes bytes)',
      );
    }
    _builder.add(data);
  }

  @override
  void close() {}

  Uint8List takeBytes() => _builder.takeBytes();
}

Uint8List _inflateRawBounded(Uint8List raw, int maxBytes) {
  final outSink = _BoundedByteSink(maxBytes);
  final decoderSink = ZLibDecoder(raw: true).startChunkedConversion(outSink);
  decoderSink.add(raw);
  decoderSink.close();
  return outSink.takeBytes();
}

Uint8List _deflateRaw(Uint8List data, int level) {
  return Uint8List.fromList(ZLibEncoder(level: level, raw: true).convert(data));
}

/// Decompress one ZIP entry payload with a hard upper bound [limit].
Uint8List decompressEntry(Uint8List raw, int method, int limit) {
  if (method == 0) {
    if (raw.length > limit) {
      throw FormatException(
        'stored ZIP entry length (${raw.length}) exceeds ceiling ($limit bytes)',
      );
    }
    return Uint8List.fromList(raw);
  }
  if (method == 8) {
    return _inflateRawBounded(raw, limit);
  }
  throw FormatException('unsupported ZIP compression method $method');
}

// ── CRC-32 & Integrity word ──────────────────────────────────────────────

const int _polynomial = 0xEDB88320;

final Uint32List _crcTable = () {
  final table = Uint32List(256);
  for (var i = 0; i < 256; i++) {
    var value = i;
    for (var b = 0; b < 8; b++) {
      value = (value & 1) != 0 ? ((value >>> 1) ^ _polynomial) : (value >>> 1);
    }
    table[i] = value & 0xFFFFFFFF;
  }
  return table;
}();

/// Standard IEEE 802.3 CRC-32 of [data].
int crc32Bytes(Uint8List data) {
  var crc = 0xFFFFFFFF;
  for (var i = 0; i < data.length; i++) {
    crc = ((crc >>> 8) ^ _crcTable[(crc ^ data[i]) & 0xFF]) & 0xFFFFFFFF;
  }
  return (crc ^ 0xFFFFFFFF) & 0xFFFFFFFF;
}

/// Reflected CRC-32 register after [data]: no pre- or post-inversion.
int _crcRegister(Uint8List data, [int start = 0]) {
  var register = start & 0xFFFFFFFF;
  for (var i = 0; i < data.length; i++) {
    register =
        ((register >>> 8) ^ _crcTable[(register ^ data[i]) & 0xFF]) & 0xFFFFFFFF;
  }
  return register;
}

int _rewindRegisterBit(int register, int bit) {
  final flag = (register >>> 31) & 1;
  final xored = flag != 0 ? (register ^ _polynomial) : register;
  final shifted = (xored << 1) & 0xFFFFFFFF;
  return (shifted | (flag ^ (bit & 1))) & 0xFFFFFFFF;
}

int _rewindRegisterByte(int register, int byte) {
  var reg = register & 0xFFFFFFFF;
  for (var shift = 7; shift >= 0; shift--) {
    reg = _rewindRegisterBit(reg, (byte >>> shift) & 1);
  }
  return reg;
}

int _historyConstant(int k) {
  if (k < 1) {
    throw ArgumentError.value(k, 'k', 'k must be positive');
  }
  if (k == 1) return 0xFFFFFFFF;
  var value = 0;
  var remaining = k - 2;
  while (remaining > 0) {
    value = _rewindRegisterByte(
      _rewindRegisterByte(
        _rewindRegisterByte(
          _rewindRegisterByte((value ^ 0xFFFFFFFF) & 0xFFFFFFFF, 0),
          0,
        ),
        0,
      ),
      0,
    );
    remaining -= 1;
  }
  return value & 0xFFFFFFFF;
}

int _metaSlotValue(Uint8List meta, int k) {
  if (meta.length < 4) {
    throw const FormatException('meta/meta.dat is shorter than 4 bytes');
  }
  final tail = Uint8List.sublistView(meta, meta.length - 4);
  return (_historyConstant(k) ^ _crcRegister(tail)) & 0xFFFFFFFF;
}

/// The u32 integrity word for [entries], in archive order.
int integrityWord(List<ZipEntry> entries) {
  Uint8List? meta;
  var metaIndex = -1;
  for (var i = 0; i < entries.length; i++) {
    if (entries[i].name == 'meta/meta.dat') {
      meta = entries[i].data;
      metaIndex = i;
      break;
    }
  }
  if (meta == null || metaIndex < 0) {
    throw const FormatException('archive has no meta/meta.dat');
  }
  if (meta.length < 4) {
    throw const FormatException('meta/meta.dat is shorter than 4 bytes');
  }
  final n = entries.length;
  final words = List<int>.filled(n, 0);
  for (var i = 0; i < n; i++) {
    final crc = crc32Bytes(entries[i].data);
    words[i] = i.isEven ? crc : ((crc - 42) & 0xFFFFFFFF);
  }
  words[metaIndex] = _metaSlotValue(meta, (n + 1) ~/ 2);

  final table = Uint8List(n * 4);
  final tableView = ByteData.sublistView(table);
  var outIdx = 0;
  for (var i = 0; i < n; i += 2) {
    tableView.setUint32(outIdx * 4, words[i], Endian.little);
    outIdx++;
  }
  for (var i = 1; i < n; i += 2) {
    tableView.setUint32(outIdx * 4, words[i], Endian.little);
    outIdx++;
  }
  final prefix = Uint8List.sublistView(meta, 0, meta.length - 4);
  return crc32Bytes(concatBytes([prefix, table]));
}

// ── ZIP read / write ─────────────────────────────────────────────────────

/// Read the local-header chain of the archive starting at [offset].
List<ZipEntry> readZip(Uint8List data, int offset) {
  if (offset < 0 || offset > data.length) {
    throw const FormatException('ZIP offset out of bounds');
  }
  final entries = <ZipEntry>[];
  final view = ByteData.sublistView(data);
  var pos = offset;
  var totalUncompressed = 0;

  while (pos + 4 <= data.length &&
      data[pos] == 0x50 &&
      data[pos + 1] == 0x4B &&
      data[pos + 2] == 0x03 &&
      data[pos + 3] == 0x04) {
    if (pos + _localHeaderSize > data.length) {
      throw const FormatException('truncated ZIP local header');
    }
    final flag = view.getUint16(pos + 6, Endian.little);
    final method = view.getUint16(pos + 8, Endian.little);
    final crc = view.getUint32(pos + 14, Endian.little);
    final compressedSize = view.getUint32(pos + 18, Endian.little);
    final uncompressedSize = view.getUint32(pos + 22, Endian.little);
    final nameLength = view.getUint16(pos + 26, Endian.little);
    final extraLength = view.getUint16(pos + 28, Endian.little);

    final nameStart = pos + _localHeaderSize;
    final nameEnd = nameStart + nameLength;
    if (nameEnd > data.length) {
      throw const FormatException('truncated ZIP entry name');
    }
    final bodyStart = nameEnd + extraLength;
    final bodyEnd = bodyStart + compressedSize;
    if (bodyStart > data.length || bodyEnd > data.length) {
      throw const FormatException('truncated ZIP entry');
    }

    String name;
    try {
      name = utf8.decode(Uint8List.sublistView(data, nameStart, nameEnd));
    } on FormatException {
      throw const FormatException('ZIP entry name is not valid UTF-8');
    }

    if (uncompressedSize > _maxTemplateEntryBytes) {
      throw FormatException(
        "ZIP entry '$name' declares $uncompressedSize bytes uncompressed, "
        'exceeding the $_maxTemplateEntryBytes-byte template safety ceiling',
      );
    }
    totalUncompressed += uncompressedSize;
    if (totalUncompressed > _maxTemplateTotalBytes) {
      throw FormatException(
        'ZIP archive declares more than $_maxTemplateTotalBytes bytes uncompressed',
      );
    }
    if (uncompressedSize >= _ratioCheckThresholdBytes) {
      if (compressedSize == 0 ||
          uncompressedSize ~/ compressedSize > _maxTemplateCompressionRatio) {
        throw FormatException(
          "ZIP entry '$name' declares an implausible compression ratio "
          '($uncompressedSize bytes from $compressedSize bytes compressed) - '
          'likely a decompression bomb',
        );
      }
    }

    final rawSlice = Uint8List.sublistView(data, bodyStart, bodyEnd);
    final body = decompressEntry(
      rawSlice,
      method,
      uncompressedSize > 0 ? uncompressedSize : 1,
    );
    if (crc32Bytes(body) != crc) {
      throw FormatException("CRC mismatch in ZIP entry '$name'");
    }
    entries.add(
      ZipEntry(
        name,
        body,
        flag: flag,
        internalAttr: (flag != 0 && name.endsWith('.xml')) ? 1 : 0,
      ),
    );
    pos = bodyEnd;
  }

  if (entries.isEmpty) {
    throw const FormatException('no ZIP archive found');
  }
  return entries;
}

/// Encode [entries] in the layout SketchUp 2025 writes.
Uint8List buildZip(List<ZipEntry> entries) {
  if (entries.length > 0xFFFF) {
    throw const FormatException('too many ZIP entries for standard EOCD');
  }
  final localOut = BytesBuilder(copy: false);
  final centralOut = BytesBuilder(copy: false);
  var offset = 0;

  for (final entry in entries) {
    final nameBytes = Uint8List.fromList(utf8.encode(entry.name));
    if (nameBytes.length > 0xFFFF) {
      throw FormatException("ZIP entry name too long: '${entry.name}'");
    }
    final compressed = _deflateRaw(entry.data, entry.level);
    if (compressed.length > 0xFFFFFFFF ||
        entry.data.length > 0xFFFFFFFF ||
        offset > 0xFFFFFFFF) {
      throw FormatException("ZIP entry '${entry.name}' exceeds 4 GiB limit");
    }
    final crc = crc32Bytes(entry.data);

    final localHeader = Uint8List(_localHeaderSize);
    final lv = ByteData.sublistView(localHeader);
    lv.setUint32(0, _zipLocalSig, Endian.little);
    lv.setUint16(4, _versionNeeded, Endian.little);
    lv.setUint16(6, entry.flag, Endian.little);
    lv.setUint16(8, 8, Endian.little);
    lv.setUint16(10, 0, Endian.little);
    lv.setUint16(12, _dosDate, Endian.little);
    lv.setUint32(14, crc, Endian.little);
    lv.setUint32(18, compressed.length, Endian.little);
    lv.setUint32(22, entry.data.length, Endian.little);
    lv.setUint16(26, nameBytes.length, Endian.little);
    lv.setUint16(28, _zip64Extra.length, Endian.little);

    localOut.add(localHeader);
    localOut.add(nameBytes);
    localOut.add(_zip64Extra);
    localOut.add(compressed);

    final centralHeader = Uint8List(_centralHeaderSize);
    final cv = ByteData.sublistView(centralHeader);
    cv.setUint32(0, _zipCentralSig, Endian.little);
    cv.setUint16(4, 0, Endian.little);
    cv.setUint16(6, _centralVersionNeeded, Endian.little);
    cv.setUint16(8, entry.flag, Endian.little);
    cv.setUint16(10, 8, Endian.little);
    cv.setUint16(12, 0, Endian.little);
    cv.setUint16(14, _dosDate, Endian.little);
    cv.setUint32(16, crc, Endian.little);
    cv.setUint32(20, compressed.length, Endian.little);
    cv.setUint32(24, entry.data.length, Endian.little);
    cv.setUint16(28, nameBytes.length, Endian.little);
    cv.setUint16(30, 0, Endian.little);
    cv.setUint16(32, 0, Endian.little);
    cv.setUint16(34, 0, Endian.little);
    cv.setUint16(36, entry.internalAttr, Endian.little);
    cv.setUint32(38, 0, Endian.little);
    cv.setUint32(42, offset, Endian.little);

    centralOut.add(centralHeader);
    centralOut.add(nameBytes);

    offset += _localHeaderSize +
        nameBytes.length +
        _zip64Extra.length +
        compressed.length;
  }

  final centralBytes = centralOut.takeBytes();
  if (offset > 0xFFFFFFFF || centralBytes.length > 0xFFFFFFFF) {
    throw const FormatException('ZIP archive exceeds 4 GiB limit');
  }
  final endHeader = Uint8List(_endHeaderSize);
  final ev = ByteData.sublistView(endHeader);
  ev.setUint32(0, _zipEndSig, Endian.little);
  ev.setUint16(4, 0, Endian.little);
  ev.setUint16(6, 0, Endian.little);
  ev.setUint16(8, entries.length, Endian.little);
  ev.setUint16(10, entries.length, Endian.little);
  ev.setUint32(12, centralBytes.length, Endian.little);
  ev.setUint32(16, offset, Endian.little);
  ev.setUint16(20, 0, Endian.little);

  localOut.add(centralBytes);
  localOut.add(endHeader);
  return localOut.takeBytes();
}

int _headerWordOffset(Uint8List data) {
  final start = findSublist(data, _vffTrailerPrefix);
  if (start < 0 || start + 13 > data.length) {
    throw const FormatException('not a VFF container (no 13-byte header)');
  }
  return start + 9;
}

/// The integrity word currently stored in the file header.
int storedIntegrityWord(Uint8List data) {
  final offset = _headerWordOffset(data);
  return ByteData.sublistView(data).getUint32(offset, Endian.little);
}

/// Offset of the `56 46 46 ...` header (just before the ZIP archive).
int headerOffset(Uint8List data) => _headerWordOffset(data) - 9;

/// Whether [data]'s stored header word matches the archive it describes.
bool verifyIntegrity(Uint8List data) {
  final offset = findSublist(data, zipLocal);
  if (offset < 0) {
    throw const FormatException('no embedded ZIP archive');
  }
  final entries = readZip(data, offset);
  return storedIntegrityWord(data) == integrityWord(entries);
}

/// Assemble a complete VFF file: [header] (through the revision) + ZIP.
Uint8List buildSkp(Uint8List header, List<ZipEntry> entries) {
  if (entries.isEmpty || entries.last.name != 'model.dat') {
    throw const FormatException('model.dat must be the last archive entry');
  }
  final word = integrityWord(entries);
  final offset = _headerWordOffset(header);
  final patched = Uint8List.fromList(header);
  ByteData.sublistView(patched).setUint32(offset, word, Endian.little);
  return concatBytes([patched, buildZip(entries)]);
}

/// Extract all ZIP entries from a VFF `.skp` buffer.
List<ZipEntry> entriesOf(Uint8List data) {
  final offset = findSublist(data, zipLocal);
  if (offset < 0) {
    throw const FormatException('no embedded ZIP archive');
  }
  return readZip(data, offset);
}
