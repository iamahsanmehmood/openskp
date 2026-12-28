#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstring>
#include <exception>
#include <functional>
#include <optional>
#include <regex>
#include <unordered_map>
#include <unordered_set>

#include "internal.hpp"

namespace openskp {
// The trailing GUID looked plausible as a class-schema gate at first
// (CComponentInstance schema >= 5, CGroup schema >= 1), but it doesn't
// generalize: a v7 file's CComponentInstance reports schema 6, well above
// that threshold, yet has no GUID; CGroup reports schema 1 on every
// version tested (v3 through 2025), so a schema gate is always true for it
// and would force the read even on pre-2014 files. Forcing the 16-byte
// read anyway silently eats bytes belonging to the next sibling's own
// tag - the exact bug openskp#284/#310 root-caused in the Python reader.
// The file's own version number is the only signal that actually holds
// (matches Python's legacy.py `_read_instance`; openskp#391).
bool legacy_instance_has_guid(int ver) { return ver >= 14; }

// SketchUp 3 (header "{3.0.x}") predates several fields every later file
// carries. The differences are gated on `ver < kFirstV4` and were calibrated
// byte-by-byte on one real SketchUp-written V3 file (a synthetic model saved
// down through SketchUp's own version export) - not on a corpus - so they are
// exactly what that file proves and no more (openskp#284, #407; matches
// Python's legacy.py `_FIRST_V4`). SketchUp 4 and 5 have layout differences of
// their own (openskp#284): see kFirstDibObject, kFirstNamedInstance and the
// version checks in draw(), the CCamera/CThumbnail/CDimensionLinear/
// CComponentDefinition readers.
constexpr int kFirstV4 = 4;

// The texture image became a first-class CDib object (store-map slot, entity
// preamble) in SketchUp 6. SketchUp 3, 4 and 5 write it as a bare inline
// subtype/length/bytes record straight after the material's flag word.
constexpr int kFirstDibObject = 6;

// First version whose instances and groups carry a name string (SketchUp 3
// and 4 files have none; where the name is optional the reader checks for
// one).
constexpr int kFirstNamedInstance = 5;

// CCustomLineStyle was added with tag line styles in SketchUp 2019, which
// writes its entity preamble twice; SketchUp 2020 and later write it once.
constexpr int kFirstSinglePreambleLineStyle = 20;

namespace {

// One entity-reference tag at `q`, advancing it: null, a plain 2-byte
// back-reference, or the 0x7fff big-tag escape. A "new object" form is an
// error here.
std::optional<std::uint64_t> read_plain_entity_ref(const ByteBuffer& d, size_t& q) {
  if (q + 2 > d.size()) throw std::runtime_error("legacy archive truncated");
  auto tag = read_u16(d, q);
  q += 2;
  if (!tag) return std::nullopt;
  if (tag == 0x7fff) {
    if (q + 4 > d.size()) throw std::runtime_error("legacy archive truncated");
    auto big = read_u32(d, q);
    q += 4;
    if (big & 0x80000000) throw std::runtime_error("entity ref is a new object");
    return big;
  }
  if (tag == 0xffff || (tag & 0x8000)) throw std::runtime_error("entity ref is a new object");
  return tag;
}

// Whether the text whose font ends at `pos` is anchored to an entity: after
// the two screen-fraction f64s comes the connection block, [u32 type][u32 4]
// [point3d], and a type other than 0 or 1 (2, 4, 5 and 7 seen; see
// docs/dimension-record-notes.md) anchors the label. Matches Python's
// `_anchored_connection`.
bool anchored_text_connection(const ByteBuffer& d, size_t pos) {
  if (pos + 24 > d.size() || read_u32(d, pos + 20) != 4) return false;
  auto type = read_u32(d, pos + 16);
  return type >= 2 && type <= 15;
}

}  // namespace

// What follows a legacy linear dimension's connection ref: a second entity
// ref and two ref lists, [ref][u32 n1][n1 refs][u32 n2][n2 refs] - the
// INSTANCE PATHS of the anchored entity, i.e. the groups/components it lives
// in. A dimension on loose geometry has a null ref and two empty lists (ten
// zero bytes, which the old fixed 42/82-byte blocks skipped); one anchored to
// a vertex inside nested components carries a ref per component, and a
// fixed-size read slid off the record by exactly those refs - silently
// truncating the ROOT entity list after it, because the root reader stops at
// the first unreadable item. Matches Python's `_connection_paths`
// (openskp#384; found again on a real SketchUp 2017 cabinet, #412).
LegacyPathResult legacy_connection_paths(
    const ByteBuffer& data, std::size_t pos,
    const std::function<std::pair<std::uint64_t, std::size_t>(std::size_t)>& read_new_object) {
  LegacyPathResult out;
  size_t q = pos;
  out.extra = read_plain_entity_ref(data, q);
  for (int list = 0; list < 2; ++list) {
    if (q + 4 > data.size()) throw std::runtime_error("legacy archive truncated");
    auto count = read_u32(data, q);
    q += 4;
    if (count > 1000) throw std::runtime_error("implausible dimension path length");
    auto& refs = list == 0 ? out.first : out.second;
    auto& written = list == 0 ? out.first_new : out.second_new;
    for (uint32_t i = 0; i < count; ++i) {
      if (q + 2 > data.size()) throw std::runtime_error("legacy archive truncated");
      // MFC writes an object IN FULL the first time anything points at it, so
      // a path entry can be a whole NEW object (a dimension serialized before
      // the group it is anchored in). Read it like any object so it is
      // registered and the stream stays aligned.
      auto tag = read_u16(data, q);
      bool is_new = tag == 0xffff || (tag != 0x7fff && (tag & 0x8000));
      if (tag == 0x7fff) {
        if (q + 6 > data.size()) throw std::runtime_error("legacy archive truncated");
        is_new = (read_u32(data, q + 2) & 0x80000000) != 0;
      }
      if (is_new) {
        auto [slot, next] = read_new_object(q);
        refs.push_back(slot);
        q = next;
      } else {
        refs.push_back(read_plain_entity_ref(data, q));
      }
      written.push_back(is_new);
    }
  }
  out.next = q;
  return out;
}

// Widest zero padding seen between the v20 filler's empty string and the
// count that follows it (9 and 13 bytes occur in real files; the ceiling
// leaves room without letting the probe wander into unrelated records).
constexpr size_t kMaxV20FillerPad = 29;

// Locates the count that follows a v20 filler record, given the offset the
// bad count was read from. Pure byte logic, exposed for tests; see
// retry_count_after_v20_filler (legacy.cpp) for how it is used.
//
// SketchUp 2020 (v20) writes an extra, undocumented record ahead of some
// counts that v17 does not have, which leaves the reader a few bytes early
// and makes it read garbage as the count. The filler is an empty UTF-16
// string record followed by zero padding:
//
//   <ff fe ff> <u8 0>        empty string
//   <zero padding>           runs up to the real count
//
// Rather than hard-code an offset (the number of bytes before the marker
// differs per call site), locate the marker in the short window ahead,
// then take the first plausible u32 that follows the padding. Only the
// EMPTY-string form counts as filler: a real string here would mean
// genuine data, and moving the cursor past it would corrupt the parse.
//
// Returns the count and the offset just past it, or nullopt when the bytes
// do not match the filler layout.
std::optional<V20FillerHit> find_count_after_v20_filler(const ByteBuffer& d, size_t count_pos,
                                                        uint32_t limit) {
  size_t marker_at = std::string::npos;
  for (size_t i = count_pos; i + 4 <= d.size() && i < count_pos + 12; ++i) {
    if (d[i] == 255 && d[i + 1] == 254 && d[i + 2] == 255) {
      marker_at = i;
      break;
    }
  }
  if (marker_at == std::string::npos) return std::nullopt;
  if (d[marker_at + 3] != 0) return std::nullopt;  // non-empty string: real data

  // The count sits past a run of zero padding whose length varies per call
  // site (9 and 13 bytes both occur in real files), but always lands at
  // marker_at + 4 + pad with pad % 4 == 1. Step through those candidate
  // offsets and take the first plausible u32.
  //
  // Deliberately NOT "scan forward to the first non-zero byte": a count
  // that is an exact multiple of 256 has a 0x00 low byte, which such a
  // scan cannot tell apart from padding, so it would skip into the count
  // and misalign every later read. Probing whole u32s at 4-byte strides
  // never inspects an individual byte, so those counts round-trip
  // correctly.
  for (size_t pad = 1; pad <= kMaxV20FillerPad; pad += 4) {
    size_t at = marker_at + 4 + pad;
    if (at + 4 > d.size()) break;
    uint32_t count = read_u32(d, at);
    if (count > 0 && count <= limit) return V20FillerHit{count, at + 4};
  }
  return std::nullopt;
}

// The SketchUp 2020 layout of a model with NO component definitions AND no root entities.
// find_count_after_v20_filler cannot see it: behind the filler (an empty string record, then 13
// bytes of padding) the only count is the ROOT entity count, and it is 0, which that search skips
// as "no count".
//
// Returns the offset of that root count (so the caller can put the cursor there and read the zero),
// or nullopt when the bytes are not that layout: the empty string record has to sit within 12 bytes
// of count_pos, and the 13 padding bytes and the count behind it have to be all zero.
std::optional<size_t> find_empty_root_after_v20_filler(const ByteBuffer& d, size_t count_pos) {
  size_t marker_at = std::string::npos;
  for (size_t i = count_pos; i + 4 <= d.size() && i < count_pos + 12; ++i) {
    if (d[i] == 255 && d[i + 1] == 254 && d[i + 2] == 255) {
      marker_at = i;
      break;
    }
  }
  if (marker_at == std::string::npos) return std::nullopt;
  if (d[marker_at + 3] != 0) return std::nullopt;  // non-empty string: real data
  const size_t root_count_at = marker_at + 4 + 13;
  if (root_count_at + 4 > d.size()) return std::nullopt;
  for (size_t i = marker_at + 3; i < root_count_at + 4; ++i)
    if (d[i] != 0) return std::nullopt;
  return root_count_at;
}

namespace {
// Decode a bounded UTF-16 range for both archive strings and page names.
std::string decode_utf16le_range(const ByteBuffer& d, size_t pos, size_t char_count) {
  if (pos > d.size() || char_count > (d.size() - pos) / 2)
    throw std::out_of_range("legacy UTF-16 string truncated");
  std::string s;
  for (size_t i = 0; i < char_count; ++i) {
    uint32_t c = read_u16(d, pos);
    pos += 2;
    if (c >= 0xD800 && c <= 0xDFFF) {
      const auto low = c <= 0xDBFF && i + 1 < char_count ? read_u16(d, pos) : 0;
      if (low >= 0xDC00 && low <= 0xDFFF) {
        c = 0x10000 + ((c - 0xD800) << 10) + (low - 0xDC00);
        ++i;
        pos += 2;
      } else {
        c = 0xFFFD;
      }
    }
    if (c < 0x80)
      s += char(c);
    else if (c < 0x800) {
      s += char(0xC0 | (c >> 6));
      s += char(0x80 | (c & 63));
    } else if (c < 0x10000) {
      s += char(0xE0 | (c >> 12));
      s += char(0x80 | ((c >> 6) & 63));
      s += char(0x80 | (c & 63));
    } else {
      s += char(0xF0 | (c >> 18));
      s += char(0x80 | ((c >> 12) & 63));
      s += char(0x80 | ((c >> 6) & 63));
      s += char(0x80 | (c & 63));
    }
  }
  return s;
}

struct R {
  const ByteBuffer& d;
  size_t p{};

  void need(size_t n) {
    if (p > d.size() || n > d.size() - p) throw std::out_of_range("legacy archive truncated");
  }

  uint8_t u8() {
    need(1);
    return d[p++];
  }

  uint16_t u16() {
    auto v = read_u16(d, p);
    p += 2;
    return v;
  }

  uint32_t u32() {
    auto v = read_u32(d, p);
    p += 4;
    return v;
  }

  double f64() {
    auto v = read_f64(d, p);
    p += 8;
    return v;
  }

  std::vector<double> f64s(size_t n) {
    std::vector<double> v;
    v.reserve(n);
    while (n--) v.push_back(f64());
    return v;
  }

  ByteBuffer raw(size_t n) {
    need(n);
    ByteBuffer v(d.begin() + p, d.begin() + p + n);
    p += n;
    return v;
  }

  bool marker() const {
    return p + 3 <= d.size() && d[p] == 255 && d[p + 1] == 254 && d[p + 2] == 255;
  }

  uint16_t peek_u16() {
    need(2);
    return read_u16(d, p);
  }

  std::string utf16() {
    if (!marker()) throw std::runtime_error("expected legacy string record");
    p += 3;
    auto n = u8();
    uint32_t z = n;
    if (n == 255) {
      z = u16();
      if (z == 65535) z = u32();
    }
    auto s = decode_utf16le_range(d, p, z);
    p += size_t(z) * 2;
    return s;
  }
};

// V is now defined in internal.hpp (moved out of this anonymous
// namespace so LegacySlotEntry there can hold a real shared_ptr<V> - see
// that struct's own comment).

// Same shape as internal.hpp's LegacySlotEntry (which is exposed there
// purely for scan_pages_for_layers's testability - see its own comment)
// - aliased here so every existing use of Entry throughout this file
// stays unchanged.
using Entry = LegacySlotEntry;

// True when the bytes at p are an MFC class-ref to class `slot`. Mirrors both
// encodings Archive::object() decodes: the short 16-bit form (0x8000|slot)
// and, for slots past 0x7fff, the big-tag escape (0x7fff followed by a u32
// of 0x80000000|slot).
bool is_class_ref(const ByteBuffer& d, size_t p, uint64_t slot) {
  if (slot < 0x7fff) {
    return p + 2 <= d.size() && read_u16(d, p) == (0x8000 | slot);
  }
  return p + 6 <= d.size() && read_u16(d, p) == 0x7fff &&
         read_u32(d, p + 2) == (0x80000000u | uint32_t(slot));
}

// SketchUp 2020 (v20) writes an extra, undocumented record ahead of some
// counts that v17 does not have, which leaves the reader a few bytes early
// and makes it read garbage as the count. The filler is an empty UTF-16
// string record followed by zero padding:
//
//   <ff fe ff> <u8 0>        empty string
//   <zero padding>           runs up to the real count
//
// Rather than hard-code an offset (the number of bytes before the marker
// differs per call site), locate the marker in the short window ahead, then
// take the first non-zero u32 that follows the padding. Only the EMPTY-
// string form counts as filler: a real string here would mean genuine
// data, and moving the cursor past it would corrupt the parse.
//
// This only ever runs after a count came back implausible (or zero), so
// files that were already parsing (v17, and the VFF path) never reach it.
//
// count_pos is the offset the count was read FROM (i.e. r.p - 4). Returns
// the corrected count, or nullopt when this is not the v20 layout.
//
// Declared here (before struct Archive) so callers throughout struct
// Archive can see it; the Archive-aware overload actually implementing
// the extra validation is defined after struct Archive (it needs the
// complete type to inspect slots/next), and this is left a mere
// declaration until then.
std::optional<uint32_t> retry_count_after_v20_filler(R& r, size_t count_pos, uint32_t limit,
                                                     struct Archive* ar = nullptr);

struct Archive {
  R r;
  int ver;
  bool pid;
  uint64_t next{};
  uint64_t base{};
  uint64_t current_loop{};
  bool in_entity_list{};
  bool seen_line_style{};
  std::unordered_set<uint64_t> layer_slots;
  std::unordered_map<uint64_t, Entry> slots;
  std::unordered_map<std::string, uint64_t> class_slot;
  std::unordered_map<std::string, uint64_t> first_class_slot;

  // Burned store-map indices (see the CEdgeUse branch of read()): the
  // writer maps an annotation's connection points into the store map
  // WITHOUT writing bytes, so file back-references beyond each burn run
  // ahead of the walker's numbering. Registrations always stay at WALKER
  // indices - no captured slot ever goes stale - and back() translates
  // file references through the burn bands instead. `burns` holds
  // (file_band_start, width) per event; `cum_delta` their total;
  // `annot_watermark` the walker slot right after the last annotation
  // record - the only place a band can start.
  std::vector<std::pair<uint64_t, uint64_t>> burns;
  uint64_t cum_delta{};
  std::optional<uint64_t> annot_watermark;
  std::vector<int> burn_stack;  // per-entity-list burned-item credits
  // Set when the root list stopped at a record it couldn't read, and how many
  // of its declared entities that left out (see SkpModel::unread_root_entities).
  bool root_stopped_early{};
  std::size_t unread_root_entities{};
  // per-entity-list instances an annotation's path wrote in full (see
  // connection_paths) that the list has not listed yet, in order
  std::vector<std::vector<uint64_t>> inline_stack;
  std::optional<size_t> cline_tail;
  static constexpr std::size_t kMaxLegacyDepth = 64;
  std::size_t depth{};

  Archive(const ByteBuffer& d, int v) : r{d}, ver(v), pid(v >= 17) {}

  uint64_t alloc(Entry e) {
    auto s = next++;
    slots[s] = std::move(e);
    return s;
  }

  std::tuple<uint64_t, std::string, std::shared_ptr<V>> object(
      std::optional<std::string> expect = {}) {
    auto tag = r.u16();
    if (!tag) return {};
    if (tag == 0x7fff) {
      auto big = r.u32();
      if (big & 0x80000000) return new_class_ref(big & 0x7fffffff, expect);
      return back(big);
    }
    if (tag == 0xffff) {
      auto schema = r.u16();
      auto n = r.u16();
      if (n > 40) throw std::runtime_error("implausible legacy class name");
      auto b = r.raw(n);
      std::string name(b.begin(), b.end());
      auto cs = alloc({true, name, int(schema), {}});
      class_slot[name] = cs;
      first_class_slot.emplace(name, cs);
      return new_obj(name);
    }
    if (tag & 0x8000) return new_class_ref(tag & 0x7fff, expect);
    return back(tag);
  }

  std::tuple<uint64_t, std::string, std::shared_ptr<V>> new_class_ref(
      uint64_t s, std::optional<std::string> expect) {
    auto i = slots.find(s);
    if (i == slots.end()) {
      if (!expect) throw std::runtime_error("unknown legacy class slot");
      slots[s] = {true, *expect, 0, {}};
      class_slot[*expect] = s;
      i = slots.find(s);
    }
    if (!i->second.cls) throw std::runtime_error("class ref points to object");
    return new_obj(i->second.name);
  }

  // Maps a FILE store-map index to the walker's numbering through the
  // burn bands. Returns the walker slot, or nullopt when the reference
  // points INTO a band (a phantom, never-serialized connection point).
  std::optional<uint64_t> translate_ref(uint64_t slot) const {
    uint64_t offset = 0;
    for (auto& band : burns) {
      if (slot < band.first) break;
      if (slot < band.first + band.second) return std::nullopt;
      offset += band.second;
    }
    return slot - offset;
  }

  std::tuple<uint64_t, std::string, std::shared_ptr<V>> back(uint64_t s) {
    if (!burns.empty() && s >= burns[0].first) {
      auto walker = translate_ref(s);
      if (!walker) {
        // a phantom (burned) connection-point index - annotation metadata
        // only; nothing was ever serialized for it
        return {s, "reserved", {}};
      }
      s = *walker;
    }
    auto i = slots.find(s);
    if (i == slots.end()) {
      if (s < base) return {s, "premodel", {}};
      throw std::runtime_error("legacy backref to unknown slot");
    }
    if (i->second.cls) throw std::runtime_error("legacy backref to class");
    return {s, i->second.name, i->second.v};
  }

  // Records that the writer burned `delta` store-map indices without
  // serializing any bytes for them. See the field comments above for the
  // mechanism this supports.
  void register_burn(uint64_t delta) {
    burns.push_back({*annot_watermark + cum_delta, delta});
    cum_delta += delta;
    annot_watermark.reset();
    // each burn event corresponds to ONE phantom top-level entity that the
    // entity list's declared count includes but the stream never carries -
    // credit it so the list doesn't run past its real end
    if (!burn_stack.empty()) burn_stack.back() += 1;
  }

  // A reference-to-entity tag: dimension connection points and text
  // leader attachments. Unlike object()'s back-ref path, this tolerates a
  // slot the walk has not reached yet - SketchUp serializes a
  // label/dimension BEFORE the entity it anchors to when both live in the
  // same entity list, so the reference can legitimately point forward.
  std::optional<LegacyPathEntry> entity_ref_full(bool allow_inline = false) {
    const auto start = r.p;
    auto tag = r.u16();
    if (!tag) return std::nullopt;
    if (tag == 0x7fff) {
      auto big = r.u32();
      if (!(big & 0x80000000)) return LegacyPathEntry{big, false};
    } else if (tag != 0xffff && !(tag & 0x8000)) {
      return LegacyPathEntry{tag, false};
    }
    if (!allow_inline) throw std::runtime_error("entity ref is a new object");
    r.p = start;
    return LegacyPathEntry{std::get<0>(object()), true};
  }

  std::optional<uint64_t> entity_ref(bool allow_inline = false) {
    auto entry = entity_ref_full(allow_inline);
    if (!entry) return std::nullopt;
    return entry->slot;
  }

  // The instance paths that follow each connection ref (see
  // legacy_connection_paths): consumes them, reading a path entry that MFC
  // wrote in full as a real object. A path runs from the outermost instance
  // in, so its first one is an entity of the list the annotation is in; one
  // written here in full is noted for that list (see entity_list). Returns
  // false when the connection carries any instance path.
  LegacyPathResult connection_paths_full() {
    auto res = legacy_connection_paths(r.d, r.p, [this](std::size_t at) {
      r.p = at;
      auto q = object();
      return std::make_pair(std::get<0>(q), r.p);
    });
    r.p = res.next;
    if (!inline_stack.empty()) {
      if (!res.first.empty() && res.first_new[0]) inline_stack.back().push_back(*res.first[0]);
      if (!res.second.empty() && res.second_new[0]) inline_stack.back().push_back(*res.second[0]);
    }
    return res;
  }

  // The walker slot of the back-reference at the cursor, without moving it;
  // nullopt when the next tag is anything else.
  std::optional<uint64_t> peek_backref() {
    if (r.p + 2 > r.d.size()) return std::nullopt;
    uint64_t slot = read_u16(r.d, r.p);
    if (slot == 0x7fff) {
      if (r.p + 6 > r.d.size()) return std::nullopt;
      slot = read_u32(r.d, r.p + 2);
      if (slot & 0x80000000) return std::nullopt;
    } else if (!slot || (slot & 0x8000)) {
      return std::nullopt;
    }
    if (!burns.empty() && slot >= burns[0].first) return translate_ref(slot);
    return slot;
  }

  // True when the u16 at `at` starts an object read in one of the
  // UNAMBIGUOUS forms: null, escape, class definition, or a class-ref to
  // a class already known. Plain object back-refs are excluded on
  // purpose - any 2-byte junk below 0x8000 would qualify, which is
  // exactly the ambiguity this check exists to avoid.
  bool strict_next_tag(size_t at, bool allow_null = true) {
    if (at + 2 > r.d.size()) return false;
    auto t = read_u16(r.d, at);
    if (t == 0x0000) return allow_null;
    if (t == 0x7fff || t == 0xffff) return true;
    if (t & 0x8000) {
      auto i = slots.find(t & 0x7fff);
      return i != slots.end() && i->second.cls;
    }
    return false;
  }

  // The textured-material payload: an embedded CDib plus applied size,
  // source file name, average colour, and opacity. Shared verbatim
  // between a CMaterial with a texture and a colour-by-layer CLayer that
  // carries a textured material.
  //
  // The texture is an entity in its own right, so right after the u8
  // "has texture" flag it opens with the standard entity preamble: an
  // attribute-container ref (null unless an extension stored a dictionary
  // on the Texture itself, as render plugins do) and, from v17 on, the
  // persistent-id mask. Callers read the flag as a u16, so step back over
  // its high byte - the first byte of that preamble.
  //
  // SketchUp 3 has neither: the image follows the flag directly as a bare
  // subtype/length/bytes record - no preamble, no object tag, and so no
  // store-map slot (the bytes ride along in `v.blob`, flagged by
  // `v.inline_tex`).
  void texture_block(V& v) {
    if (ver < kFirstDibObject) {
      r.u32();
      auto z = r.u32();
      if (z > r.d.size()) throw std::runtime_error("implausible dib length");
      v.blob = r.raw(z);
      v.inline_tex = true;
    } else {
      r.p -= 1;
      preamble();
      auto q = object("CDib");
      v.tex_dib = std::get<0>(q);
    }
    auto begin = r.p, limit = std::min(r.d.size(), r.p + 28);
    size_t marker = begin;
    for (; marker + 3 <= limit; ++marker)
      if (r.d[marker] == 255 && r.d[marker + 1] == 254 && r.d[marker + 2] == 255) break;
    if (marker - begin == 20)
      r.u32();
    else if (marker - begin != 16)
      throw std::runtime_error("texture size block misaligned");
    v.tw = r.f64();
    v.th = r.f64();
    v.tex_file = r.utf16();
    auto c = r.raw(9);  // image average RGBA + 00 + material paint RGBA
    v.r = c[5];
    v.g = c[6];
    v.b = c[7];
    // c[3] is the image average alpha, not the material opacity. Textured
    // materials/layers use the separate opacity field; v.a stays 255.
    r.utf16();
    auto blob = r.raw(8);  // u32 material type + u32 colorize mode
    v.opacity = r.f64();
    if (!r.u8()) v.opacity = 0;
    v.colorized = blob[0] == 2;
    v.colorize_type = blob[4] == 1 ? 1 : 0;
  }

  // Returns the CAttributeContainer's slot, or nullopt when this entity
  // has none (a null object reference: tag 0, Archive::object() returns a
  // default-constructed tuple with an empty class name).
  std::optional<std::uint64_t> preamble(V* value = nullptr, std::string* cls = nullptr) {
    auto attrs = object("CAttributeContainer");
    if (pid) {
      auto mask = r.u8();
      std::uint64_t id = 0;
      for (int i = 0; i < 8; ++i)
        if (mask & (1 << i)) id |= std::uint64_t(r.u8()) << (8 * i);
      if (value) value->native_pid = id;
    }
    if (cls) *cls = std::get<1>(attrs);
    if (std::get<1>(attrs).empty()) return std::nullopt;
    return std::get<0>(attrs);
  }

  // `preamble` for the entity types that carry NO attribute-container
  // pointer in a SketchUp 3 file: vertex, loop, edge-use, curve, arc-curve,
  // font, material, layer. (Edge, face, definition, instance and thumbnail
  // still open with one.)
  std::optional<std::uint64_t> early_preamble(V* value = nullptr) {
    if (ver < kFirstV4) return std::nullopt;
    return preamble(value);
  }

  // SketchUp 3's CCurve and CArcCurve open with two CEdge pointers (first and
  // last edge of the curve). When the curve is reached from its first edge,
  // the last edge is serialized inline here before its loop or entity list
  // back-references it.
  void read_curve_v3_edges() {
    for (int i = 0; i < 2; ++i) {
      auto q = object("CEdge");
      const auto& en = std::get<1>(q);
      if (!en.empty() && en != "CEdge")
        throw std::runtime_error("curve edge pointer resolved to " + en);
    }
  }

  void draw(V& v) {
    // SketchUp 3's draw block is 5 bytes, and they were identical for every
    // entity in the calibration file - painted and unpainted faces, edges,
    // groups - so nothing in them is decodable from what we have. Material
    // comes from the face's own pointer instead (see the CFace reader);
    // report the rest as unset rather than the meaningless 0x0100 / "hidden"
    // the 8-byte layout would read out of them.
    const bool v3 = ver < kFirstV4;
    // 5 bytes in V3, 7 in V4, 8 from V5.
    auto b = r.raw(v3 ? 5 : (ver < 5 ? 7 : 8));
    if (!v3) {
      v.mat = int(b[0] | b[1] << 8);
      v.hidden = b[2];
      v.casts_shadows = b[3] != 0;
      v.receives_shadows = b[4] != 0;
      v.locked = b.size() > 7 && b[7] != 0;
      v.soft = b[5];
      v.smooth = b[6];
    }
    // The layer field is normally a u16 id, but an entity can carry the
    // layer BY OBJECT instead (seen on real 2018 instances): a full
    // inline CLayer record on first use, an escaped back-ref to it on
    // later siblings. Layer ids never have the 0x8000 bit and never equal
    // 0x7fff, so both object forms are unambiguous.
    auto lay_cs = class_slot.find("CLayer");
    auto tag = read_u16(r.d, r.p);
    if (lay_cs != class_slot.end() && is_class_ref(r.d, r.p, lay_cs->second)) {
      object("CLayer");
      v.layer = 0;  // by-object layer: keep the default id
    } else if (tag == 0x7fff) {
      r.u16();
      auto big = r.u32();
      if (big & 0x80000000) throw std::runtime_error("drawbase layer: unexpected class");
      std::optional<uint64_t> slot = (!burns.empty() && big >= burns[0].first)
                                         ? translate_ref(big)
                                         : std::optional<uint64_t>(big);
      v.layer = (slot && layer_slots.count(*slot)) ? int(*slot) : 0;
    } else {
      v.layer = r.u16();
    }
  }

  // 0xffff CLayer, a class-ref to a CLayer already in class_slot, or — when
  // `unmatched_class_ref` — any short 0x8000 class-ref. The last form is
  // only for the throwaway slot-base probe, which numbers from 1<<20 so
  // the file's 0x8000|real_slot will not match class_slot.
  bool clayer_record_at(size_t at, bool unmatched_class_ref = false) const {
    if (at + 2 > r.d.size()) return false;
    auto tag = read_u16(r.d, at);
    if (tag == 0xffff && at + 12 <= r.d.size() && read_u16(r.d, at + 4) == 6 &&
        std::equal(r.d.begin() + at + 6, r.d.begin() + at + 12, "CLayer"))
      return true;
    auto lay_cs = class_slot.find("CLayer");
    if (lay_cs != class_slot.end() && is_class_ref(r.d, at, lay_cs->second)) return true;
    if (unmatched_class_ref) {
      if ((tag & 0x8000) && tag != 0xffff) return true;
      if (tag == 0x7fff && at + 6 <= r.d.size()) {
        return (read_u32(r.d, at + 2) & 0x80000000u) != 0;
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
  std::string read_clayer_line_style() {
    if (r.p + 2 > r.d.size()) return {};
    auto tag = read_u16(r.d, r.p);
    constexpr std::string_view kCls = "CCustomLineStyle";
    bool probing = base >= (uint64_t(1) << 20);
    auto matches_cls_slot = [&](int64_t ref_slot) -> bool {
      auto cs_it = class_slot.find(std::string(kCls));
      if (cs_it == class_slot.end()) return false;
      int64_t cs = int64_t(cs_it->second);
      if (probing) {
        auto cs0_it = first_class_slot.find(std::string(kCls));
        auto lay_it = class_slot.find("CLayer");
        auto lay0_it = first_class_slot.find("CLayer");
        if (cs0_it != first_class_slot.end() && cs_it->second == cs0_it->second &&
            lay_it != class_slot.end() && lay0_it != first_class_slot.end()) {
          cs += int64_t(lay_it->second) - int64_t(lay0_it->second);
        }
      }
      return cs == ref_slot;
    };
    auto matches_obj_slot = [&](uint64_t obj_slot) -> bool {
      if (probing) return seen_line_style;
      std::optional<uint64_t> slot = (!burns.empty() && obj_slot >= burns[0].first)
                                         ? translate_ref(obj_slot)
                                         : std::optional<uint64_t>(obj_slot);
      if (!slot) return false;
      auto it = slots.find(*slot);
      return it != slots.end() && !it->second.cls && it->second.name == kCls;
    };
    if (tag == 0xffff) {
      size_t at = r.p + 4;
      if (at + 2 + kCls.size() > r.d.size() || read_u16(r.d, at) != kCls.size() ||
          !std::equal(kCls.begin(), kCls.end(), r.d.begin() + at + 2)) {
        return {};
      }
    } else if (tag == 0) {
      return {};
    } else if (tag == 0x7fff) {
      if (r.p + 6 > r.d.size()) return {};
      uint32_t big = read_u32(r.d, r.p + 2);
      if (big & 0x80000000u) {
        if (!matches_cls_slot(int64_t(big & 0x7fffffffu))) return {};
      } else if (!matches_obj_slot(uint64_t(big))) {
        return {};
      }
    } else if (tag & 0x8000) {
      if (!matches_cls_slot(int64_t(tag & 0x7fff))) return {};
    } else if (!matches_obj_slot(uint64_t(tag))) {
      return {};
    }
    auto q = object(std::string(kCls));
    return std::get<2>(q) ? std::get<2>(q)->name : std::string{};
  }

  // Colour CLayer ends in a 21-byte tail. Some v18 zero-material files
  // (custom tag listed first, then Layer0) write 12 zero bytes + u32 after
  // that, then another CLayer. Skip those 16 bytes only when they precede
  // a CLayer; leave a definition-list back-ref alone.
  void skip_clayer_colour_ext() {
    constexpr size_t kPad = 12;
    constexpr size_t kExt = 16;
    if (r.p + kExt + 2 > r.d.size()) return;
    for (size_t i = 0; i < kPad; ++i) {
      if (r.d[r.p + i] != 0) return;
    }
    if (clayer_record_at(r.p + kExt, true)) r.p += kExt;
  }

  // True when the bytes at `at` begin a CComponentDefinition entry: its
  // first-use class declaration, a class-ref to its known slot, or an object
  // back-reference to a CComponentDefinition already in the store map.
  bool definition_starts_at(size_t at) const {
    if (at + 26 <= r.d.size() && r.d[at] == 0xff && r.d[at + 1] == 0xff &&
        std::equal(r.d.begin() + at + 6, r.d.begin() + at + 26, "CComponentDefinition")) {
      return true;
    }
    auto cs = class_slot.find("CComponentDefinition");
    if (cs != class_slot.end() && is_class_ref(r.d, at, cs->second)) {
      return true;
    }
    if (at + 2 > r.d.size()) return false;
    uint64_t slot = read_u16(r.d, at);
    if (slot == 0x7fff) {
      if (at + 6 > r.d.size()) return false;
      uint32_t big = read_u32(r.d, at + 2);
      if (big & 0x80000000u) return false;
      slot = big;
    } else if (!slot || (slot & 0x8000)) {
      return false;
    }
    std::optional<uint64_t> walker = (!burns.empty() && slot >= burns[0].first)
                                         ? translate_ref(slot)
                                         : std::optional<uint64_t>(slot);
    if (!walker) return false;
    auto it = slots.find(*walker);
    return it != slots.end() && !it->second.cls && it->second.name == "CComponentDefinition";
  }

  // v18 template Layer0 after a custom tag: <parent u16><active u16><dc u32>.
  // Consume parent only when both u16s are already CLayer objects. A lone
  // back-ref then a definition count (usual layout) stays put.
  void skip_clayer_parent_ref(uint64_t self) {
    if (r.p + 4 > r.d.size()) return;
    auto a = read_u16(r.d, r.p);
    auto b = read_u16(r.d, r.p + 2);
    if (!a || (a & 0x8000) || a == 0x7fff || a == self) return;
    if (!b || (b & 0x8000) || b == 0x7fff) return;
    auto ia = slots.find(a);
    auto ib = slots.find(b);
    if (ia == slots.end() || ib == slots.end()) return;
    if (ia->second.cls || ib->second.cls) return;
    if (ia->second.name != "CLayer" || ib->second.name != "CLayer") return;
    // <anchor u16><def_count u32><definition> is already the usual layout: a
    // def_count whose low u16 matches a CLayer slot is not a parent back-ref.
    if (r.p + 6 < r.d.size() && definition_starts_at(r.p + 6)) return;
    r.p += 2;
  }

  // Extra CLayer records past declared layer_count (v18: count=1 custom
  // tag, then Layer0). Skip null separators; stop at the definition-list
  // anchor. `unmatched_class_ref` only on the throwaway probe.
  void collect_trailing_layers(std::vector<uint64_t>* slots_out,
                               std::vector<std::pair<uint64_t, std::shared_ptr<V>>>* layers_out,
                               bool unmatched_class_ref = false) {
    while (r.p + 2 <= r.d.size()) {
      auto tag = read_u16(r.d, r.p);
      if (tag == 0) {
        r.p += 2;
        continue;
      }
      if (!clayer_record_at(r.p, unmatched_class_ref)) break;
      auto q = object("CLayer");
      if (std::get<2>(q)) {
        if (slots_out) slots_out->push_back(std::get<0>(q));
        if (layers_out) layers_out->push_back({std::get<0>(q), std::get<2>(q)});
      }
    }
  }

  std::tuple<uint64_t, std::string, std::shared_ptr<V>> new_obj(const std::string& n) {
    if (depth >= kMaxLegacyDepth) {
      throw SkpParseError("legacy archive object nesting exceeds maximum depth (" +
                              std::to_string(kMaxLegacyDepth) + ")",
                          ParseStage::legacy_walk, {}, {}, {}, r.p);
    }
    auto slot = alloc({false, n, 0, {}});

    struct DepthGuard {
      std::size_t& d;

      ~DepthGuard() { --d; }
    } depth_guard{++depth};

    auto v = read(n, slot);
    slots[slot].v = v;
    if (n == "CDimensionLinear" || n == "CText") {
      annot_watermark = next;
    }
    return {slot, n, v};
  }

  std::shared_ptr<V> read(const std::string& n, uint64_t self) {
    auto v = std::make_shared<V>();
    if (n == "CVertex") {
      early_preamble(v.get());
      v->k = "vertex";
      auto a = r.f64s(3);
      v->xyz = {a[0], a[1], a[2]};
    } else if (n == "CEdge") {
      v->attrs = preamble(v.get());
      v->k = "edge";
      draw(*v);
      auto q1 = object("CVertex");
      if (std::get<1>(q1) != "CVertex")
        throw std::runtime_error("edge vertex pointer resolved to " + std::get<1>(q1));
      auto q2 = object("CVertex");
      if (std::get<1>(q2) != "CVertex")
        throw std::runtime_error("edge vertex pointer resolved to " + std::get<1>(q2));
      v->v1 = std::get<0>(q1);
      v->v2 = std::get<0>(q2);
      auto curve = object();
      if (!std::get<1>(curve).empty()) {
        if (std::get<1>(curve) != "CCurve" && std::get<1>(curve) != "CArcCurve")
          throw std::runtime_error("edge curve pointer resolved to " + std::get<1>(curve));
        v->curve = std::get<0>(curve);
        v->curve_value = std::get<2>(curve);
      }
    } else if (n == "CCurve") {
      early_preamble(v.get());
      v->k = "curve";
      if (ver < kFirstV4) read_curve_v3_edges();
      r.u8();
      r.u32();
    } else if (n == "CArcCurve") {
      early_preamble(v.get());
      v->k = "arccurve";
      if (ver < kFirstV4) read_curve_v3_edges();
      r.raw(5);
      // center[3], normal[3], x_axis[3], start_angle, end_angle, y_axis[3]
      auto a = r.f64s(14);
      v->arc.center = {a[0], a[1], a[2]};
      v->arc.normal = {a[3], a[4], a[5]};
      v->arc.x_axis = {a[6], a[7], a[8]};
      v->arc.start_angle = a[9];
      v->arc.end_angle = a[10];
      v->arc.y_axis = {a[11], a[12], a[13]};
    } else if (n == "CEdgeUse") {
      early_preamble(v.get());
      v->k = "edgeuse";
      v->edge = std::get<0>(object("CEdge"));
      v->sense = r.u8() != 0;
      // parent-loop back-ref: the alignment oracle. Read as a RAW file
      // index - after annotations the claimed index can sit AHEAD of the
      // walker's numbering (burned MapObject indices, see
      // register_burn()), which is a correction signal, not a mis-parse.
      size_t p0 = r.p;
      auto tag = r.u16();
      std::optional<uint64_t> parent;
      if (tag == 0x7fff) {
        auto big = r.u32();
        if (big & 0x80000000) throw std::runtime_error("edge-use parent is a new object");
        parent = big;
      } else if (tag == 0xffff || (tag & 0x8000)) {
        throw std::runtime_error("edge-use parent is a new object");
      } else if (tag != 0) {
        parent = tag;
      }
      uint64_t expected = current_loop + cum_delta;
      if (!parent || *parent != expected) {
        int64_t delta = parent ? int64_t(*parent) - int64_t(expected) : 0;
        if (delta > 0 && delta <= 4096 && annot_watermark) {
          register_burn(uint64_t(delta));
        } else {
          r.p = p0;
          throw std::runtime_error("edge-use parent mismatch");
        }
      }
    } else if (n == "CLoop") {
      auto old = current_loop;
      current_loop = self;
      early_preamble(v.get());
      r.raw(2);
      v->k = "loop";
      while (r.p + 2 <= r.d.size() && read_u16(r.d, r.p)) {
        auto q = std::get<2>(object("CEdgeUse"));
        if (q) v->uses.push_back(q);
      }
      r.u16();
      current_loop = old;
    } else if (n == "CFace") {
      std::string lead_cls;
      v->attrs = preamble(v.get(), &lead_cls);
      v->k = "face";
      draw(*v);
      if (ver < kFirstV4 && v->attrs && lead_cls == "CMaterial") {
        // SketchUp 3: the pointer that opens a face is its FRONT MATERIAL
        // (null for an unpainted face), not an attribute container.
        v->mat = int(*v->attrs);
        v->attrs.reset();
      }
      v->plane = r.f64s(4);
      auto count = r.u32();
      if (count > 10000) throw std::runtime_error("implausible loop count");
      while (count--) {
        auto q = std::get<2>(object("CLoop"));
        if (q) v->loops.push_back(q);
      }
      v->back_mat = r.u16();
    } else if (n == "CAttributeContainer") {
      preamble(v.get());
      v->k = "attrs";
      while (r.p + 2 <= r.d.size() && read_u16(r.d, r.p))
        v->ents.push_back(object("CAttributeNamed"));
      r.u16();
    } else if (n == "CAttributeNamed") {
      preamble(v.get());
      v->k = "dict";
      r.raw(4);
      v->name = r.utf16();
      std::map<std::string, std::size_t> key_index;
      while (true) {
        auto key = r.utf16();
        if (key.empty()) break;
        auto [pval, tval] = typed_pair(r.u8());
        v->entries[key] = std::move(pval);
        auto it = key_index.find(key);
        if (it != key_index.end()) {
          v->typed_entries[it->second].second = std::move(tval);
        } else {
          key_index[key] = v->typed_entries.size();
          v->typed_entries.emplace_back(key, std::move(tval));
        }
      }
      // Trailing u32 is a v7+ addition - a real SketchUp 6 file ends the
      // record at the empty-key terminator with nothing after it. Reading
      // it unconditionally eats 4 bytes belonging to the next sibling's
      // own tag, surfacing many reads later as an unrelated error deep in
      // the object graph (openskp#284's V6 signature; see Python's
      // legacy.py `_read_attr_named` for the full trace - openskp#385).
      // CAttributeNamed's class is always learned from the unwalked
      // pre-model region, so its schema is never observed and can't gate
      // this - the file's own version is the only signal available.
      if (ver >= 7) r.u32();
    } else if (n == "CLayer") {
      v->attrs = early_preamble(v.get());
      v->k = "layer";
      v->name = r.utf16();
      ByteBuffer mid;
      while (mid.size() < 8 && !r.marker()) mid.push_back(r.u8());
      v->hidden = mid.empty() ? 0 : mid[0];
      r.utf16();
      auto flags = r.u16();
      if (flags & 0x00ff) {
        // Colour-by-layer with a TEXTURED material: instead of the flat
        // RGBA, the layer embeds the same texture block a CMaterial
        // carries (SketchUp Pro assigns full materials to layers). Low
        // byte of the flag word set = textured; a plain colour layer has
        // 0 there (its high byte carries an unrelated flag, so the word
        // as a whole is non-zero either way).
        texture_block(*v);
        r.raw(4);  // trailing u32
        v->line_style = read_clayer_line_style();
        skip_clayer_parent_ref(self);
      } else {
        auto c = r.raw(4);
        v->r = c[0];
        v->g = c[1];
        v->b = c[2];
        r.utf16();
        r.raw(ver < kFirstV4 ? 17 : 21);  // SketchUp 3's tail is 4 bytes shorter
        v->line_style = read_clayer_line_style();
        skip_clayer_colour_ext();
        skip_clayer_parent_ref(self);
      }
    } else if (n == "CMaterial") {
      v->attrs = early_preamble(v.get());
      v->k = "material";
      v->name = r.utf16();
      auto flag = r.u16();
      if (!flag) {
        auto c = r.raw(4);
        v->r = c[0];
        v->g = c[1];
        v->b = c[2];
        // c[3] is ignored by SketchUp (#837); opacity comes solely from the
        // f64 + use_opacity flag below, so v->a stays 255 like texture_block().
        r.utf16();
        r.raw(8);
        v->opacity = r.f64();
        if (!r.u8()) v->opacity = 0;
      } else {
        texture_block(*v);
      }
    } else if (n == "CDib") {
      v->k = "dib";
      const auto subtype = r.u32();
      auto z = r.u32();
      if (z > r.d.size()) throw std::runtime_error("implausible dib length");
      v->blob = r.raw(z);
      // SketchUp 6+ (CDib schema 3, kFirstDibObject) appends a trailing u32
      // JPEG quality value (e.g. 90 = 0x5a, 70 = 0x46) to JPEG CDib payloads
      // (subtype 1) wherever CDib appears -- both textured materials and
      // CThumbnail / CViewPage thumbnails. SketchUp 3-5 omit it, as do PNG (4),
      // TIFF (3) and TGA (7) payloads in every version.
      if (subtype == 1 && ver >= kFirstDibObject) r.u32();
    } else if (n == "CFaceTextureCoords") {
      preamble(v.get());
      v->k = "ftc";
      r.u32();
      auto a = r.f64s(24);
      v->uvf.assign(a.begin(), a.begin() + 9);
      v->uvb.assign(a.begin() + 12, a.begin() + 21);
      auto z = r.u32();
      while (z--) r.f64s(4);
      z = r.u32();
      while (z--) r.f64s(4);
      auto fflags = r.u32();
      auto bflags = r.u32();
      v->front_projected = (fflags & 2) != 0;
      v->back_projected = (bflags & 2) != 0;
    } else if (n == "CCamera") {
      auto camera = r.raw(137);
      ThumbnailCamera view;
      view.eye = {read_f64(camera, 0), read_f64(camera, 8), read_f64(camera, 16)};
      view.target = {read_f64(camera, 24), read_f64(camera, 32), read_f64(camera, 40)};
      view.up = {read_f64(camera, 48), read_f64(camera, 56), read_f64(camera, 64)};
      // CCamera uses the same body layout as scene cameras: two doubles
      // after up, followed by projection, FOV and orthographic height.
      view.perspective = camera[88] != 0;
      view.fov_y_deg = read_f64(camera, 89);
      view.ortho_height = read_f64(camera, 97);
      v->camera = view;
      r.u16();
      r.utf16();
      r.raw(ver >= 6 ? 33 : 8);
    } else if (n == "CThumbnail") {
      if (ver < kFirstV4) {
        // SketchUp 3: no entity preamble; a fixed 129-byte inline camera block
        // followed by the CDib thumbnail pointer (null or a CDib).
        r.raw(129);
      } else {
        preamble(v.get());
        auto camera = object("CCamera");
        if (std::get<2>(camera)) v->camera = std::get<2>(camera)->camera;
      }
      object("CDib");
    } else if (n == "CImage") {
      // CImage: an Image entity - instance-shaped: a back-ref to the
      // (already walked) CComponentDefinition holding the image's face
      // and texture, a 3x4 placement, a constant 1.0, an optional source
      // path string (SketchUp 5+), and a 16-byte GUID (SketchUp 2014+ /
      // ver >= 14, matching CComponentInstance and CGroup; #853).
      preamble(v.get());
      v->k = "image";
      draw(*v);
      auto q = object();
      v->def = std::get<0>(q);
      v->xf = r.f64s(12);
      r.f64();                                                  // constant 1.0
      if (ver >= kFirstNamedInstance || r.marker()) r.utf16();  // source path (SketchUp 5+)
      if (legacy_instance_has_guid(ver)) v->guid = guid_from_windows_bytes(r.raw(16));
    } else if (n == "CRelationship") {
      // two object pointers (small maps: two u16 back-refs - which read
      // like the "u32" of the public notes; big maps escalate them to
      // big-tags). They bind an annotation to the entity it labels, and
      // the annotation side is routinely serialized BEFORE the geometry
      // side - so these can point forward, past the walk cursor;
      // entity_ref() tolerates that where object()'s back-ref path
      // (rightly) does not.
      preamble(v.get());
      v->k = "relationship";
      entity_ref();
      entity_ref();
    } else if (n == "CConstructionLine") {
      v->attrs = preamble(v.get());
      v->k = "constructionline";
      draw(*v);
      if (ver < kFirstV4) {
        auto lp = r.f64s(6);
        v->xyz = {lp[0], lp[1], lp[2]};
        v->direction = {lp[3], lp[4], lp[5]};
      } else {
        // point(3) + direction(3) + two signed distance params along
        // direction marking where the visible segment starts/ends - the
        // same shape Sketchup::ConstructionLine's own start/end/direction
        // properties expose. A parameter magnitude past kHugeParam means
        // unbounded in that direction (matches the real API returning nil).
        auto line_params = r.f64s(8);
        v->xyz = {line_params[0], line_params[1], line_params[2]};
        v->direction = {line_params[3], line_params[4], line_params[5]};
        constexpr double kHugeParam = 1e20;
        double start_param = line_params[6], end_param = line_params[7];
        if (std::abs(start_param) < kHugeParam) {
          v->start = Vec3{v->xyz[0] + v->direction[0] * start_param,
                          v->xyz[1] + v->direction[1] * start_param,
                          v->xyz[2] + v->direction[2] * start_param};
        }
        if (std::abs(end_param) < kHugeParam) {
          v->end =
              Vec3{v->xyz[0] + v->direction[0] * end_param, v->xyz[1] + v->direction[1] * end_param,
                   v->xyz[2] + v->direction[2] * end_param};
        }
        // The trailing block varies by the WRITING BUILD, not cleanly by
        // version: 7 bytes on the v17 calibration corpus, 4 on v16 and on a
        // real v18, 0 on another real v17. Self-calibrate on the first
        // guide line of the file - the length that lands on a legitimate
        // next tag (strict forms only) - and cache it for the rest of the
        // file.
        if (!cline_tail) {
          size_t dflt = ver == 17 ? 7 : 4;
          std::vector<size_t> order{dflt};
          for (size_t c : {size_t(0), size_t(4), size_t(7)})
            if (c != dflt) order.push_back(c);
          // Strong tags first (escape / known class / class definition). A
          // following entity at +4 or +7 is unambiguous. The weak (null)
          // pass is the last-in-list case: a construction line that is the
          // last entity in a CComponentDefinition is followed by nrel=0,
          // which looks like a null tag at every candidate including v17's
          // preferred 7. Preferring 7 there swallows three bytes of the
          // definition tail and then caches that 7 for every later guide
          // in the file - this project's own writer (and real SketchUp
          // 2025) uses a 4-byte trailer, so the weak pass prefers 4.
          std::optional<size_t> k;
          for (size_t cand : order) {
            if (strict_next_tag(r.p + cand, false)) {
              k = cand;
              break;
            }
          }
          if (!k) {
            for (size_t cand : {size_t(4), size_t(0), size_t(7)}) {
              if (strict_next_tag(r.p + cand, true)) {
                k = cand;
                break;
              }
            }
          }
          cline_tail = k ? *k : size_t(4);
        }
        r.raw(*cline_tail);
      }
    } else if (n == "CConstructionPoint") {
      v->attrs = preamble(v.get());
      v->k = "constructionpoint";
      draw(*v);
      auto pos = r.f64s(3);
      v->xyz = {pos[0], pos[1], pos[2]};
      r.f64s(3);  // reserved/unused (observed all-zero) - no corresponding
                  // Sketchup::ConstructionPoint property to name it after
      r.u8();     // reserved/unused (observed 0)
    } else if (n == "CSectionPlane") {
      preamble(v.get());
      v->k = "sectionplane";
      draw(*v);
      auto first = read_f64(r.d, r.p);
      if (std::abs(first) > 1.0001) object();
      v->plane = r.f64s(4);
      if (r.marker()) {
        v->name = r.utf16();
        v->label = r.utf16();
      }
    } else if (n == "CSkFont") {
      if (ver >= kFirstV4) {
        object("CAttributeContainer");
        if (pid) {
          // the mask byte says how many pid bytes follow (SketchUp 2017+ writes two or more here)
          const int mask = r.u8();
          int pid_bytes = 0;
          for (int bit = 0; bit < 8; ++bit)
            if (mask & (1 << bit)) ++pid_bytes;
          r.raw(pid_bytes);
        }
      }
      r.utf16();
      r.raw(ver < kFirstV4 ? 6 : 15);
    } else if (n == "CDimensionLinear") {
      preamble(v.get());
      v->k = "dimension";
      draw(*v);
      v->text = r.utf16();
      if (ver >= 6) object("CSkFont");
      // The tail is NOT a fixed 165-byte blob: it embeds two object
      // references (the dimension's connection points into the
      // geometry). Each is a normal MFC tag - 2 bytes in small files, but
      // 6 bytes once the archive holds more than 0x7ffe objects and the
      // 0x7fff big-tag escape kicks in - so a fixed-size skip walks off
      // the rails exactly on large models.
      // SketchUp 4 and 5 write neither the font object above nor the 5 bytes
      // in front of the first connection block, nor the trailing u32 of the
      // last one.
      v->dimension = std::make_shared<LegacyDimension>();
      auto& decoded = *v->dimension;
      auto connection = [&](std::optional<Vec3>& point, std::optional<uint64_t>& ref,
                            std::optional<LegacyDimConnection>& conn) {
        const auto block = r.raw(32);
        const auto conn_kind = read_u32(block, 0);
        const Vec3 params{read_f64(block, 8), read_f64(block, 16), read_f64(block, 24)};
        // The first reference to an anchored vertex can serialize it in full.
        // Keep forward references unresolved until the complete archive is read.
        const auto target = entity_ref_full(true);
        const auto paths = connection_paths_full();
        if (paths.extra || !paths.second.empty()) {
          point.reset();
          ref.reset();
          conn.reset();
          return;
        }
        if (conn_kind == 1) {
          if (paths.first.empty()) {
            point = params;
          } else {
            point.reset();
          }
          ref.reset();
          conn.reset();
          return;
        }
        if (!target) {
          point.reset();
          ref.reset();
          conn.reset();
          return;
        }
        LegacyDimConnection dc;
        dc.kind = conn_kind;
        dc.target = *target;
        dc.params = params;
        dc.path.reserve(paths.first.size());
        for (std::size_t i = 0; i < paths.first.size(); ++i) {
          if (!paths.first[i]) {
            point.reset();
            ref.reset();
            conn.reset();
            return;
          }
          dc.path.push_back({*paths.first[i], paths.first_new[i]});
        }
        if (dc.path.empty()) ref = target->slot;
        conn = std::move(dc);
      };
      if (ver >= 6) r.raw(5);
      connection(decoded.geometry.a, decoded.connect1, decoded.connection1);
      connection(decoded.geometry.b, decoded.connect2, decoded.connection2);
      const auto placement = r.raw(ver >= 6 ? 72 : 68);
      const Vec3 normal{read_f64(placement, 0), read_f64(placement, 8), read_f64(placement, 16)};
      const Vec3 x{read_f64(placement, 24), read_f64(placement, 32), read_f64(placement, 40)};
      const auto axis = read_u32(placement, 48);
      auto& geometry = decoded.geometry;
      geometry.normal = normal;
      geometry.plane_x = x;
      geometry.offset = read_f64(placement, 52);
      geometry.axis = static_cast<int>(axis);
      geometry.axis_direction = dimension_axis_direction(axis, normal, x);
      // X/Y-constrained dimensions use their plane frame, independent of the
      // order of the measured endpoints. Preserve other modes without guessing.
      if (axis == 1) {
        geometry.offset_vector = Vec3{(normal[1] * x[2] - normal[2] * x[1]) * geometry.offset,
                                      (normal[2] * x[0] - normal[0] * x[2]) * geometry.offset,
                                      (normal[0] * x[1] - normal[1] * x[0]) * geometry.offset};
      } else if (axis == 2) {
        geometry.offset_vector =
            Vec3{-x[0] * geometry.offset, -x[1] * geometry.offset, -x[2] * geometry.offset};
      }
    } else if (n == "CText") {
      preamble(v.get());
      v->k = "text";
      draw(*v);
      object("CSkFont");
      const std::size_t font_end = r.p;
      const bool anchored = anchored_text_connection(r.d, font_end);
      std::optional<std::array<double, 2>> anchored_screen;
      std::optional<std::uint64_t> anchored_vertex;
      std::vector<LegacyPathEntry> anchored_vertex_path;
      std::optional<LegacyFaceAnchor> anchored_face;
      if (anchored) {
        // An anchored connection block is followed, as a dimension's is, by
        // the anchored entity's ref and its instance paths - and MFC writes a
        // path instance IN FULL there when nothing has pointed at it before
        // (a label anchored to a component instance serialized after it, its
        // class declaration included when it is the file's first instance).
        // Skipped as bytes, that instance never gets its store-map slots and
        // every later reference is off by them; read it instead.
        r.raw(16 + 32);
        anchored_screen =
            std::array<double, 2>{read_f64(r.d, font_end), read_f64(r.d, font_end + 8)};
        const auto conn_kind = read_u32(r.d, font_end + 16);
        const Vec3 conn_params{read_f64(r.d, font_end + 24), read_f64(r.d, font_end + 32),
                               read_f64(r.d, font_end + 40)};
        const auto connect = entity_ref();
        const auto paths = connection_paths_full();
        const bool empty_paths = !paths.extra && paths.first.empty() && paths.second.empty();
        if (conn_kind == 2 && empty_paths) {
          anchored_vertex = connect;
        } else if (conn_kind == 2 && connect && !paths.extra && paths.second.empty()) {
          // A vertex inside components: it is reached through the instances of
          // the first path, and a path with a null entry can't be followed.
          bool followable = true;
          for (const auto& entry : paths.first)
            if (!entry) followable = false;
          if (followable) {
            anchored_vertex = connect;
            for (std::size_t i = 0; i < paths.first.size(); ++i)
              anchored_vertex_path.push_back({*paths.first[i], paths.first_new[i]});
          }
        } else if (conn_kind == 7 && connect && !paths.extra && paths.second.empty()) {
          LegacyFaceAnchor fa;
          fa.face = *connect;
          fa.params = conn_params;
          fa.path.reserve(paths.first.size());
          bool all_valid = true;
          for (const auto& p : paths.first) {
            if (!p) {
              all_valid = false;
              break;
            }
            fa.path.push_back(*p);
          }
          if (all_valid) anchored_face = std::move(fa);
        }
      }
      size_t found = std::string::npos;
      for (size_t q = r.p; q + 14 <= std::min(r.d.size(), r.p + 512); ++q)
        if (r.d[q] == 1 && r.d[q + 1] == 0 && r.d[q + 2] == 0 && r.d[q + 3] == 0 &&
            r.d[q + 6] <= 8 && r.d[q + 7] == 0 && r.d[q + 8] == 0 && r.d[q + 9] == 0 &&
            r.d[q + 10] <= 1 && r.d[q + 11] == 255 && r.d[q + 12] == 254 && r.d[q + 13] == 255) {
          found = q + 11;
          break;
        }
      if (found == std::string::npos) throw std::runtime_error("text delimiter not found");
      v->annotation_text = std::make_shared<LegacyText>();
      v->annotation_text->vertex = anchored_vertex;
      v->annotation_text->vertex_path = std::move(anchored_vertex_path);
      v->annotation_text->face_anchor = std::move(anchored_face);
      TextEntity annotation;
      annotation.display_leader = r.d[found - 1] != 0;
      annotation.screen_position = anchored_screen;
      if (found >= r.p + 63) {
        annotation.leader_type = static_cast<int>(read_u32(r.d, found - 15));
        annotation.arrow_type = static_cast<int>(read_u32(r.d, found - 5));
        // The leader, a vector whose frame depends on the leader type (see
        // TextEntity::leader); label_point keeps exposing it as a position.
        annotation.label_point =
            Vec3{read_f64(r.d, found - 63), read_f64(r.d, found - 55), read_f64(r.d, found - 47)};
        annotation.leader = annotation.label_point;
        // Same free/vertex connection header used by linear dimensions. Font
        // schema tails vary, so locate the validated connection before the label.
        if (!anchored) {
          for (std::size_t q = r.p; q + 32 <= found - 63; ++q) {
            const auto type = read_u32(r.d, q);
            if ((type > 2) || read_u32(r.d, q + 4) != 4) continue;
            if (q >= r.p + 16)
              annotation.screen_position =
                  std::array<double, 2>{read_f64(r.d, q - 16), read_f64(r.d, q - 8)};
            if (type == 0 || type == 1) {
              annotation.point =
                  Vec3{read_f64(r.d, q + 8), read_f64(r.d, q + 16), read_f64(r.d, q + 24)};
            } else if (q + 34 <= found - 63) {
              const auto ref = read_u16(r.d, q + 32);
              if (ref > 0 && ref < 0x7fff)
                v->annotation_text->vertex = ref;
              else if (ref == 0x7fff && q + 38 <= found - 63) {
                const auto large = read_u32(r.d, q + 34);
                if (!(large & 0x80000000)) v->annotation_text->vertex = large;
              }
            }
            break;
          }
        }
      }
      v->annotation_text->geometry = std::move(annotation);
      r.raw(found - r.p);
      v->text = r.utf16();
      r.raw(5);
      // Optional leader-attachment refs follow the fixed tail (a text
      // label anchored to geometry stores the anchored entities here;
      // they can point FORWARD - see entity_ref()). Only the escaped
      // 6-byte form is recognisable without risk: a 2-byte back-ref here
      // would be indistinguishable from the next list item's tag, and
      // every known sample either has no attachments or lives in a
      // >0x7ffe-object file where the escape is mandatory anyway.
      while (r.p + 2 <= r.d.size() && r.d[r.p] == 255 && r.d[r.p + 1] == 127) {
        if (r.p + 6 > r.d.size()) break;
        uint32_t val = read_u32(r.d, r.p + 2);
        if (val & 0x80000000) break;  // new-object tag - the next entity
        r.raw(6);
      }
    } else if (n == "CComponentDefinition") {
      v->attrs = preamble(v.get());
      v->k = "definition";
      // undecoded base block: 13 bytes in SketchUp 3, 19 in 4, 20 from 5, 22
      // from 2017
      auto definition_base = r.raw(ver >= 17 ? 22 : ver >= 5 ? 20 : ver >= kFirstV4 ? 19 : 13);
      if (ver >= kFirstV4) v->hidden = definition_base[2] != 0;
      auto nl = r.u32();
      if (nl > 10000) throw std::runtime_error("implausible def layers");
      // like the model-level layer list, the count is REAL layers (new
      // records or back-refs); SketchUp 2020 interleaves null separators
      // between them
      {
        uint32_t got = 0;
        while (got < nl) {
          if (r.p + 2 <= r.d.size() && read_u16(r.d, r.p) == 0) {
            r.p += 2;
            continue;
          }
          object("CLayer");
          got++;
        }
      }
      if (ver == 19 && nl > 0 && r.p + 2 <= r.d.size() && read_u16(r.d, r.p) == 0) {
        // SketchUp 2019 follows the LAST layer with a separator null too
        // (2020 does as well, but its count recovery already absorbs it).
        r.p += 2;
      }
      auto decl = r.u16();
      if (decl == 0x7fff) r.u32();
      // v20 can drop its undocumented filler right here, swallowing the
      // u32 field (and, behind a layer-separator null, even the decl
      // itself): if the empty-string marker sits in the next few bytes,
      // the real count is the first non-zero u32 after its padding.
      uint32_t count = 0;
      bool filled = false;
      if (ver >= 20) {
        auto c = retry_count_after_v20_filler(r, r.p, 5000000, this);
        if (c) {
          count = *c;
          filled = true;
        }
      }
      if (!filled) {
        r.u32();
        count = r.u32();
      }
      // A zero count is as much a symptom of the v20 filler as an
      // implausibly large one: the reader lands on the leading zero bytes
      // of the filler instead of the count. A genuinely empty definition
      // reads zero with no filler ahead, and retry_count_after_v20_filler
      // leaves those alone.
      if (count > 5000000 || count == 0) {
        auto retry = retry_count_after_v20_filler(r, r.p - 4, 5000000, this);
        if (retry) count = *retry;
      }
      if (count > 5000000) throw std::runtime_error("implausible def entities");
      v->ents = entity_list(count, false);
      auto nr = r.u32();
      if (nr > 100000) {
        auto retry = retry_count_after_v20_filler(r, r.p - 4, 100000, this);
        if (retry) nr = *retry;
      }
      if (nr > 100000) throw std::runtime_error("definition list misaligned");
      while (nr--) object("CRelationship");
      r.u16();
      // The GUID is followed immediately by the name string. Some files
      // (SketchUp 2020) carry two extra bytes ahead of the GUID, which
      // would shift this read and leave the cursor mid-record. Anchor on
      // the string marker that must follow the 16 GUID bytes instead of
      // trusting the fixed prefix width.
      if (!(r.p + 19 <= r.d.size() && r.d[r.p + 16] == 255 && r.d[r.p + 17] == 254 &&
            r.d[r.p + 18] == 255)) {
        for (int skip : {-1, 1, -2, 2, -3, 3, -4, 4}) {
          if (skip < 0 && r.p < static_cast<size_t>(-skip)) continue;
          size_t at = static_cast<size_t>(static_cast<std::ptrdiff_t>(r.p) + skip);
          if (at + 19 <= r.d.size() && r.d[at + 16] == 255 && r.d[at + 17] == 254 &&
              r.d[at + 18] == 255) {
            r.p = at;
            break;
          }
        }
      }
      v->guid = guid_from_windows_bytes(r.raw(16));
      v->name = r.utf16();
      v->description = r.utf16();
      v->path = r.utf16();
      v->load_time = r.u32();
      size_t tpos = std::string::npos;
      auto thumb_cs = class_slot.find("CThumbnail");
      for (size_t off = 0; off < 96 && r.p + off + 26 <= r.d.size(); ++off) {
        auto p = r.p + off;
        if (r.d[p] == 255 && r.d[p + 1] == 255 && r.d[p + 4] == 10 && r.d[p + 5] == 0 &&
            std::equal(r.d.begin() + p + 6, r.d.begin() + p + 16, "CThumbnail")) {
          tpos = p;
          break;
        }
        if (thumb_cs != class_slot.end() && is_class_ref(r.d, p, thumb_cs->second)) {
          tpos = p;
          break;
        }
      }
      if (tpos == std::string::npos) throw std::runtime_error("definition thumbnail not found");
      auto gap = r.raw(tpos - r.p);
      v->faces_camera = gap.size() >= 9 && (gap[gap.size() - 9] & 1);
      v->shadows_face_sun = gap.size() >= 9 && (gap[gap.size() - 9] & 2);
      // SDK-generated legacy definitions store a little-endian u32 immediately
      // before the final definition-kind u32 (eight bytes before CThumbnail).
      v->no_scale_mask = ver >= 7 && gap.size() >= 8 ? read_u32(gap, gap.size() - 8) : 0;
      // the last u32 before the thumbnail is 1 for the definition of a group and 0
      // for a component's (what SketchUp's SUComponentDefinitionGetType reports),
      // measured against SketchUp 2025's own counts
      v->type_known = gap.size() >= 4;
      v->is_group = gap.size() >= 4 && gap[gap.size() - 4] == 1 && gap[gap.size() - 3] == 0 &&
                    gap[gap.size() - 2] == 0 && gap[gap.size() - 1] == 0;
      auto thumbnail = object("CThumbnail");
      if (std::get<2>(thumbnail)) v->camera = std::get<2>(thumbnail)->camera;
    } else if (n == "CComponentInstance" || n == "CGroup") {
      std::string lead_cls;
      v->attrs = preamble(v.get(), &lead_cls);
      v->k = "instance";
      v->is_group = (n == "CGroup");
      draw(*v);
      if (ver < kFirstV4 && v->attrs && lead_cls == "CMaterial") {
        v->mat = int(*v->attrs);
        v->attrs.reset();
      }
      auto q = object("CComponentDefinition");
      v->def = std::get<0>(q);
      v->xf = r.f64s(13);
      // SketchUp 3 and 4 instances carry no name string (5 is the first to
      // write one); where it is optional, take it only if a string is there.
      if (ver >= kFirstNamedInstance || r.marker()) v->name = r.utf16();
      if (legacy_instance_has_guid(ver)) r.raw(16);
    } else if (n == "CCustomLineStyle") {
      // A tag's line style (SketchUp 2019 and 2020, "Dash", "Solid Basic", ...).
      // Written inline where a tag first uses it, taking a store-map slot.
      // SketchUp 2020 opens it with one entity preamble; SketchUp 2019 writes
      // the preamble twice, followed by name, dash pattern and three doubles.
      early_preamble(v.get());
      if (ver < kFirstSinglePreambleLineStyle) early_preamble(v.get());
      v->k = "linestyle";
      v->name = r.utf16();
      v->label = r.utf16();
      r.f64s(3);
      seen_line_style = true;
    } else
      throw std::runtime_error("no legacy reader for " + n);
    return v;
  }

  // Reads one typed CAttributeNamed value off the stream across all 13 classic
  // tags (0x00 Empty/Null, 0x02 Byte, 0x03 Short, 0x04 Int32, 0x05 Float,
  // 0x06 Double, 0x07 Bool, 0x08 Color, 0x09 Time, 0x0A String, 0x0B Array,
  // 0x0C Length, 0x11 Point3d, 0x12 Vector3d), returning both the existing
  // ParsedAttribute view and the lossless AttributeValue representation.
  std::pair<ParsedAttribute, AttributeValue> typed_pair(uint8_t t, std::size_t attr_depth = 0) {
    switch (t) {
      case 0:
        return {ParsedAttribute::null(), AttributeNull{}};
      case 2: {
        const std::uint8_t b = r.u8();
        return {ParsedAttribute::from_integer(b), AttributeByte{b}};
      }
      case 3: {
        const std::int16_t s = static_cast<std::int16_t>(r.u16());
        return {ParsedAttribute::from_integer(s), AttributeShort{s}};
      }
      case 4: {
        const std::int32_t i = read_i32(r.raw(4), 0);
        return {ParsedAttribute::from_integer(i), i};
      }
      case 5: {
        const std::uint32_t bits = r.u32();
        float f = 0.0f;
        std::memcpy(&f, &bits, sizeof(f));
        return {ParsedAttribute::from_float(static_cast<double>(f)), AttributeFloat{f}};
      }
      case 6: {
        const double dv = r.f64();
        return {ParsedAttribute::from_float(dv), dv};
      }
      case 7: {
        const bool bv = r.u8() != 0;
        return {ParsedAttribute::from_boolean(bv), AttributeBool{bv}};
      }
      case 8: {
        const auto c = r.raw(4);
        return {ParsedAttribute::from_array(
                    {ParsedAttribute::from_integer(c[0]), ParsedAttribute::from_integer(c[1]),
                     ParsedAttribute::from_integer(c[2]), ParsedAttribute::from_integer(c[3])}),
                AttributeColor{{c[0], c[1], c[2], c[3]}}};
      }
      case 9: {
        const std::uint32_t tv = r.u32();
        return {ParsedAttribute::from_integer(static_cast<std::int64_t>(tv)),
                AttributeTimestamp{tv}};
      }
      case 10: {
        std::string sv = r.utf16();
        return {ParsedAttribute::from_string(sv), sv};
      }
      case 12: {
        const double lv = r.f64();
        return {ParsedAttribute::from_length(lv), AttributeLength{lv}};
      }
      case 11: {
        if (attr_depth >= kMaxLegacyDepth) {
          throw SkpParseError("legacy attribute array nesting exceeds maximum depth (" +
                                  std::to_string(kMaxLegacyDepth) + ")",
                              ParseStage::legacy_walk, {}, {}, {}, r.p);
        }
        auto n = r.u32();
        if (n > 100000) throw std::runtime_error("attr array too large");
        std::vector<ParsedAttribute> pitems;
        std::vector<AttributeValue> titems;
        pitems.reserve(n);
        titems.reserve(n);
        while (n--) {
          auto [pi, ti] = typed_pair(r.u8(), attr_depth + 1);
          pitems.push_back(std::move(pi));
          titems.push_back(std::move(ti));
        }
        return {ParsedAttribute::from_array(std::move(pitems)), AttributeArray{std::move(titems)}};
      }
      case 17: {  // 3D point (Geom::Point3d)
        auto v = r.f64s(3);
        return {ParsedAttribute::from_vec({v[0], v[1], v[2]}),
                AttributePoint3d{{v[0], v[1], v[2]}}};
      }
      case 18: {  // 3D vector (Geom::Vector3d)
        auto v = r.f64s(3);
        return {ParsedAttribute::from_vec({v[0], v[1], v[2]}),
                AttributeVector3d{{v[0], v[1], v[2]}}};
      }
      default:
        throw std::runtime_error("unknown legacy attribute type");
    }
  }

  std::vector<std::tuple<uint64_t, std::string, std::shared_ptr<V>>> entity_list(uint32_t n,
                                                                                 bool root) {
    burn_stack.push_back(0);
    inline_stack.emplace_back();
    // indexed, not held by reference: nested lists grow the stack
    const auto stack_depth = inline_stack.size() - 1;

    struct PopGuard {
      Archive* a;

      ~PopGuard() {
        a->burn_stack.pop_back();
        a->inline_stack.pop_back();
      }
    } pop_guard{this};

    std::vector<std::tuple<uint64_t, std::string, std::shared_ptr<V>>> v;
    while (v.size() < n) {
      auto save = r.p;
      const auto& pending = inline_stack[stack_depth];
      if (!pending.empty() && v.size() + pending.size() >= n) {
        // every item left is an instance an annotation already wrote in
        // full and the list does not list again (see below)
        auto next_ref = peek_backref();
        if (!next_ref || std::find(pending.begin(), pending.end(), *next_ref) == pending.end())
          break;
      }
      bool has_burn_credit = !root && !burn_stack.empty() && burn_stack.back() > 0;
      if (has_burn_credit && save + 25 <= r.d.size() && read_u32(r.d, save) == 0 &&
          r.d[save + 22] == 255 && r.d[save + 23] == 254 && r.d[save + 24] == 255) {
        // burned MapObject indices (see register_burn()) mean the
        // declared count includes phantom entities the stream never
        // carries; the definition tail signature (nrel=0 + pad + 16-byte
        // GUID + name marker at +22) marks the list's REAL end
        break;
      }
      try {
        auto item = object();
        auto& listed = inline_stack[stack_depth];
        listed.erase(std::remove(listed.begin(), listed.end(), std::get<0>(item)), listed.end());
        v.push_back(std::move(item));
      } catch (const SkpParseError&) {
        throw;
      } catch (const std::exception& ex) {
        if (root) {
          if (v.empty()) {
            throw std::runtime_error("root entity list unreadable (declared " + std::to_string(n) +
                                     ", read 0): " + ex.what());
          }
          // over-declared root counts run into the document tail - stop
          r.p = save;
          root_stopped_early = true;
          break;
        }
        if (has_burn_credit) {
          r.p = save;
          break;
        }
        throw;
      } catch (...) {
        if (root) {
          if (v.empty()) {
            throw std::runtime_error("root entity list unreadable (declared " + std::to_string(n) +
                                     ", read 0)");
          }
          // over-declared root counts run into the document tail - stop
          r.p = save;
          root_stopped_early = true;
          break;
        }
        if (has_burn_credit) {
          // this list had burned MapObject indices (see register_burn()):
          // the phantom connection points were also counted as items, so
          // the declared count overshoots the real records. Stop at the
          // failed item - the definition tail that follows (nrel, GUID
          // anchor, thumbnail scan) validates the cut.
          r.p = save;
          break;
        }
        throw;
      }
    }
    // An instance an annotation wrote in full is one of this list's items,
    // and the declared count holds it - but SketchUp does not always list it
    // again with a back-reference (labels anchored to the loudspeakers of an
    // auditorium: of five instances written in a definition's labels, three
    // were listed again, two not). Keep the ones never listed, as the list's
    // own entities.
    for (auto slot : inline_stack[stack_depth]) {
      if (v.size() >= n) break;
      const auto& e = slots.at(slot);
      v.emplace_back(slot, e.name, e.v);
    }
    if (root && root_stopped_early) {
      // Burned indices count phantom entries the stream never carries (see
      // register_burn()); the rest of the shortfall is entities the reader
      // couldn't read and dropped.
      const uint64_t phantoms = uint64_t(std::max(0, burn_stack.back()));
      const uint64_t missing = n > v.size() ? n - v.size() : 0;
      unread_root_entities = missing > phantoms ? missing - phantoms : 0;
    }
    return v;
  }
};

// True when the u16 at `at` can legally start an object read: a null, an
// escape, a class definition, a class-ref to a KNOWN class, or an object
// back-ref within the allocated range.
bool plausible_list_tag(Archive& ar, const ByteBuffer& d, size_t at) {
  if (at + 2 > d.size()) return false;
  auto t = read_u16(d, at);
  if (t == 0x0000 || t == 0x7fff || t == 0xffff) return true;
  if (t & 0x8000) {
    auto i = ar.slots.find(t & 0x7fff);
    return i != ar.slots.end() && i->second.cls;
  }
  return t < ar.next;
}

// SketchUp 2020's filler can appear at MORE call sites than the count-only
// read this originally guarded (a v20 layer-separator null before a
// definition's decl field, for one) - the same byte-stride search as
// find_count_after_v20_filler, but each candidate must ALSO look like a
// legal object-read start (plausible_list_tag) to reduce false positives.
// Deliberately a separate search from find_count_after_v20_filler's own
// (which stays a pure, Archive-free function so its own tests keep
// working unchanged): needs Archive for the validation, and Archive is an
// anonymous-namespace type find_count_after_v20_filler's header-declared
// signature cannot reference.
std::optional<uint32_t> retry_count_after_v20_filler(R& r, size_t count_pos, uint32_t limit,
                                                     Archive* ar) {
  const ByteBuffer& d = r.d;
  size_t marker_at = std::string::npos;
  for (size_t i = count_pos; i + 4 <= d.size() && i < count_pos + 12; ++i) {
    if (d[i] == 255 && d[i + 1] == 254 && d[i + 2] == 255) {
      marker_at = i;
      break;
    }
  }
  if (marker_at == std::string::npos) return std::nullopt;
  if (d[marker_at + 3] != 0) return std::nullopt;  // non-empty string: real data
  for (size_t pad = 1; pad <= kMaxV20FillerPad; pad += 4) {
    size_t at = marker_at + 4 + pad;
    if (at + 4 > d.size()) break;
    uint32_t count = read_u32(d, at);
    if (count > 0 && count <= limit && (!ar || plausible_list_tag(*ar, d, at + 4))) {
      r.p = at + 4;
      return count;
    }
  }
  return std::nullopt;
}

struct WalkResult {
  Archive ar;
  std::vector<std::tuple<uint64_t, std::string, std::shared_ptr<V>>> root;
  std::vector<std::pair<uint64_t, std::shared_ptr<V>>> layers;
  std::vector<std::pair<uint64_t, std::shared_ptr<V>>> materials;
};

// Bootstrap the absolute slot base: parse material 1 with a throwaway
// archive; material 2's class-ref tag names CMaterial's true slot.
uint64_t bootstrap_two_materials(const ByteBuffer& data, int ver, size_t mat_hdr) {
  Archive boot(data, ver);
  boot.next = boot.base = 1 << 20;
  boot.r.p = mat_hdr;
  boot.object("CMaterial");
  auto tag = read_u16(data, boot.r.p);
  if (tag == 0x7fff) {
    boot.r.u16();
    auto big = boot.r.u32();
    if (!(big & 0x80000000u)) throw std::runtime_error("cannot bootstrap the slot base");
    return big & 0x7fffffffu;
  }
  if (tag == 0xffff || !(tag & 0x8000)) throw std::runtime_error("cannot bootstrap the slot base");
  return tag & 0x7fff;
}

// Slot-base candidates for files where the two-material trick is
// unavailable (0 or 1 materials).
//
// Parse the model prefix (materials, layer list) with a throwaway base; the
// object right after the layer list is the definition-list anchor - an
// ABSOLUTE back-ref to the active layer, an object we just allocated
// relatively. Each walked layer yields one candidate base; with a single
// layer (the common case) the answer is exact.
std::vector<uint64_t> probe_layer_anchor_bases(const ByteBuffer& data, int ver, size_t start,
                                               uint32_t mat_count) {
  Archive boot(data, ver);
  constexpr uint64_t b0 = 1 << 20;
  boot.next = boot.base = b0;
  boot.r.p = start;
  for (uint32_t i = 0; i < mat_count; ++i) boot.object("CMaterial");
  boot.r.u32();
  if (ver >= 17) boot.r.u8();
  // SketchUp 3 writes no layer count: the layer records simply run until the
  // definition-list anchor, which collect_trailing_layers (below) already stops
  // at. Reading a count here would consume the first layer record and reject
  // every single-material V3 file.
  uint32_t layer_count = 0;
  if (ver >= kFirstV4) {
    layer_count = boot.r.u32();
    if (layer_count < 1 || layer_count > 100000)
      throw std::runtime_error("implausible layer count in base probe");
  }
  std::vector<uint64_t> layer_slots;
  for (uint32_t i = 0; i < layer_count; ++i) {
    auto q = boot.object("CLayer");
    if (!std::get<1>(q).empty()) layer_slots.push_back(std::get<0>(q));
  }
  boot.collect_trailing_layers(&layer_slots, nullptr, true);
  auto anchor = boot.object();
  if (std::get<1>(anchor) != "premodel")
    // under the throwaway base every absolute back-ref classifies as
    // premodel; anything else means the prefix did not parse
    throw std::runtime_error("base probe: anchor resolved to " + std::get<1>(anchor));
  uint64_t s = std::get<0>(anchor);
  std::vector<uint64_t> result;
  for (auto rel : layer_slots) {
    int64_t candidate = int64_t(s) - (int64_t(rel) - int64_t(b0));
    if (candidate > 0 && uint64_t(candidate) < b0) result.push_back(uint64_t(candidate));
  }
  return result;
}

// `failed_at`, when given, receives the reader position the walk had reached
// if it throws - how far into the file this slot-base candidate got.
WalkResult walk_model(const ByteBuffer& data, int ver, size_t start, uint32_t mat_count,
                      uint64_t base, size_t* failed_at = nullptr);

// Tries each candidate base in turn, returning the first one that walks
// cleanly. WalkResult holds an Archive whose R holds a reference member, so
// it's move-constructible but not assignable - built via a direct `return`
// from inside the loop (RVO/move-construction) rather than storing into an
// outer-scope optional/variable, which would need assignment instead.
//
// Every candidate but the right one dies almost immediately (the slot numbers
// it hands out disagree with the file's own class-refs), while the right one
// only fails where the file really differs from what we know. So when none
// parses, rethrow the failure that got FURTHEST into the file - not the last
// candidate's, which is the earliest to fail and says nothing useful.
WalkResult walk_with_bases(const ByteBuffer& data, int ver, size_t start, uint32_t mat_count,
                           const std::vector<uint64_t>& bases) {
  std::exception_ptr best_exc;
  size_t best_at = 0;
  for (auto base : bases) {
    size_t at = 0;
    try {
      return walk_model(data, ver, start, mat_count, base, &at);
    } catch (const SkpParseError&) {
      throw;
    } catch (const std::exception&) {
      if (!best_exc || at > best_at) {
        best_exc = std::current_exception();
        best_at = at;
      }
    }
  }
  if (best_exc) std::rethrow_exception(best_exc);
  throw std::runtime_error("no viable slot base candidate");
}

// True when the bytes at `at` begin a CComponentDefinition entry: its
// first-use class declaration, a class-ref to its known slot, or an object
// back-reference to a CComponentDefinition already in the store map.
bool definition_starts_at(Archive& ar, size_t at) { return ar.definition_starts_at(at); }

// The walk proper, on a caller-owned archive so walk_model can report how far
// it got when it throws.
WalkResult walk_model_on(Archive& ar, const ByteBuffer& data, int ver, size_t start,
                         uint32_t mat_count, uint64_t base) {
  ar.next = ar.base = base;
  ar.r.p = start;
  std::vector<std::pair<uint64_t, std::shared_ptr<V>>> mats, layers;
  for (uint32_t i = 0; i < mat_count; ++i) {
    auto q = ar.object("CMaterial");
    mats.push_back({std::get<0>(q), std::get<2>(q)});
  }
  ar.r.u32();
  if (ver >= 17) ar.r.u8();
  // SketchUp 3 writes no layer count: the layer records simply run until the
  // definition-list anchor, which the loop below already stops at (a
  // back-ref, not a layer record).
  uint32_t lc = ver < kFirstV4 ? (1u << 30) : ar.r.u32();
  if (lc > 100000 && ver >= kFirstV4) throw std::runtime_error("invalid layer count");
  // lc counts REAL layers. SketchUp 2020 interleaves a null object-ref
  // after each layer record (a separator, not a layer), so counting reads
  // walks off mid-list on files with several layers; count parsed layers
  // instead, skip the separators, and stop early if the next tag is a
  // back-ref (the definition-list anchor) - a v20 variant where the count
  // over-includes separators.
  while (layers.size() < lc) {
    if (ar.r.p + 2 > data.size()) break;
    auto tag = read_u16(data, ar.r.p);
    if (tag == 0) {
      ar.r.p += 2;
      continue;
    }
    if (tag != 0xffff && !(tag & 0x8000)) {
      if (!(tag == 0x7fff && ar.r.p + 6 <= data.size() &&
            (read_u32(data, ar.r.p + 2) & 0x80000000u) != 0)) {
        break;
      }
    }
    auto q = ar.object("CLayer");
    if (!std::get<2>(q)) continue;
    layers.push_back({std::get<0>(q), std::get<2>(q)});
  }
  // trailing separators (and any layer records past the declared count)
  ar.collect_trailing_layers(nullptr, &layers);
  ar.layer_slots.clear();
  for (const auto& l : layers) ar.layer_slots.insert(l.first);
  auto anchor = ar.object();
  if (std::get<1>(anchor) != "CLayer") throw std::runtime_error("definition anchor is not a layer");
  auto dc = ar.r.u32();
  if (dc > 1000000) {
    auto retry = retry_count_after_v20_filler(ar.r, ar.r.p - 4, 1000000, &ar);
    if (retry) {
      dc = *retry;
      if (!definition_starts_at(ar, ar.r.p)) {
        // A model with NO component definitions has no definition count to
        // find: SketchUp 2020 writes its filler where the count would be, and
        // the first count behind it is the ROOT entity count. The retry
        // cannot tell the two apart, so it handed the root count over as a
        // definition count - and the root entities were then read (and
        // silently dropped) as "definitions". A real definition count is
        // always followed by a definition record; anything else means this is
        // the root count, so put it back.
        dc = 0;
        ar.r.p -= 4;
      }
    } else if (auto root_count_at = find_empty_root_after_v20_filler(data, ar.r.p - 4)) {
      // No count behind the filler at all: an entirely empty model, whose root count is 0 (the
      // retry only accepts counts > 0).
      dc = 0;
      ar.r.p = *root_count_at;
    }
  }
  if (dc > 1000000) throw std::runtime_error("invalid definition count");
  // Older SketchUp files (e.g. v7) can write a definition count that is
  // higher than the definitions that actually follow, jumping straight to
  // the root entity count (#853). Stop once the cursor no longer points at
  // a CComponentDefinition record so the root count is not misread.
  while (dc--) {
    if (!definition_starts_at(ar, ar.r.p)) break;
    ar.object("CComponentDefinition");
  }
  auto cs = ar.class_slot.find("CComponentDefinition");
  while (ar.r.p + 2 <= data.size()) {
    auto t = read_u16(data, ar.r.p);
    bool yes = cs != ar.class_slot.end() && t == (0x8000 | cs->second);
    if (!yes && t == 0xffff && ar.r.p + 26 <= data.size())
      yes =
          std::equal(data.begin() + ar.r.p + 6, data.begin() + ar.r.p + 26, "CComponentDefinition");
    if (!yes) break;
    ar.object();
  }
  auto root_count = ar.r.u32();
  if (root_count > 5000000) {
    auto retry = retry_count_after_v20_filler(ar.r, ar.r.p - 4, 5000000, &ar);
    if (retry) root_count = *retry;
  }
  if (root_count > 5000000) throw std::runtime_error("implausible root entity count");
  auto root = ar.entity_list(root_count, true);
  return {std::move(ar), std::move(root), std::move(layers), std::move(mats)};
}

WalkResult walk_model(const ByteBuffer& data, int ver, size_t start, uint32_t mat_count,
                      uint64_t base, size_t* failed_at) {
  Archive ar(data, ver);
  try {
    return walk_model_on(ar, data, ver, start, mat_count, base);
  } catch (...) {
    if (failed_at) *failed_at = ar.r.p;
    throw;
  }
}

void merge_ordered_attribute_dict(OrderedAttributeDictList& dst, const std::string& dict_name,
                                  const std::vector<OrderedAttributeEntry>& entries) {
  for (auto& existing : dst) {
    if (existing.name == dict_name) {
      for (const auto& entry : entries) {
        auto it = std::find_if(existing.entries.begin(), existing.entries.end(),
                               [&](const auto& e) { return e.first == entry.first; });
        if (it != existing.entries.end()) {
          it->second = entry.second;
        } else {
          existing.entries.emplace_back(entry.first, entry.second);
        }
      }
      return;
    }
  }
  dst.push_back(OrderedAttributeDict{dict_name, entries});
}

OrderedAttributeDictList extract_legacy_typed_attribute_dictionaries(
    std::optional<uint64_t> attrs_slot, const std::unordered_map<uint64_t, Entry>& slots) {
  OrderedAttributeDictList out;
  if (!attrs_slot) return out;
  auto ai = slots.find(*attrs_slot);
  if (ai == slots.end() || !ai->second.v) return out;
  for (auto& ent : ai->second.v->ents) {
    auto& ev = std::get<2>(ent);
    if (!ev || ev->k != "dict") continue;
    merge_ordered_attribute_dict(out, ev->name, ev->typed_entries);
  }
  return out;
}

ParsedAttrDictionaries extract_legacy_attribute_dictionaries(
    std::optional<uint64_t> attrs_slot, const std::unordered_map<uint64_t, Entry>& slots) {
  ParsedAttrDictionaries out;
  if (!attrs_slot) return out;
  auto ai = slots.find(*attrs_slot);
  if (ai == slots.end() || !ai->second.v) return out;
  for (auto& ent : ai->second.v->ents) {
    auto& ev = std::get<2>(ent);
    if (!ev || ev->k != "dict") continue;
    out[ev->name] = ev->entries;
  }
  return out;
}

void add_edge(GeometryBuilder& b, uint64_t s, const V& e,
              const std::unordered_map<uint64_t, Entry>& slots) {
  if (b.edges.count(s)) return;
  for (auto id : {e.v1, e.v2}) {
    auto i = slots.find(id);
    if (i == slots.end() || !i->second.v || i->second.v->k != "vertex")
      throw std::runtime_error("edge vertex pointer is not a CVertex");
    b.vertices[id] = i->second.v->xyz;
    b.persistent_ids[id] = i->second.v->native_pid;
  }
  b.edges[s] = {EntityId(e.v1), EntityId(e.v2)};
  b.persistent_ids[s] = e.native_pid;
  b.edge_flags[s] =
      pack_draw(e.hidden, e.soft, e.smooth, e.locked, e.casts_shadows, e.receives_shadows);
  b.edge_dictionaries[s] = extract_legacy_attribute_dictionaries(e.attrs, slots);
  if (e.layer) b.edge_layers[s] = std::to_string(e.layer);
  // The edge's parent Curve (the CCurve/CArcCurve slot) and, if that curve is an analytic arc, its
  // frame: it arrives on the edge that first references the CArcCurve; every later edge on the arc
  // back-refs it.
  if (e.curve) {
    b.edge_curves[s] = EntityId(*e.curve);
    auto curve = slots.find(*e.curve);
    if (curve != slots.end() && curve->second.v)
      b.persistent_ids[*e.curve] = curve->second.v->native_pid;
    if (e.curve_value && e.curve_value->k == "arccurve")
      b.arc_curves[EntityId(*e.curve)] = e.curve_value->arc;
  }
}

// SketchUp's Dynamic Components extension stores its data in an attribute
// dictionary literally named "dynamic_attributes" - a stable, publicly
// documented part of the SketchUp Ruby API
// (Entity#attribute_dictionary("dynamic_attributes")). CAttributeContainer/
// CAttributeNamed reading above already fully decodes an entity's
// attribute dictionaries for other purposes (CFaceTextureCoords lookup on
// faces) - this just looks up that one dictionary by name, mirroring what
// the VFF path's dynamic-properties extraction does for D007/DC05 TLV
// data.

std::optional<Vec3> face_anchor_local_point(const V& fval, const Vec3& params,
                                            const std::unordered_map<uint64_t, Entry>& slots) {
  const double c0 = params[0];
  const double c1 = params[1];
  const double c2 = params[2];
  if (!std::isfinite(c0) || !std::isfinite(c1) || !std::isfinite(c2)) return std::nullopt;
  if (fval.plane.size() < 3 || fval.loops.empty() || !fval.loops[0] ||
      fval.loops[0]->uses.size() < 3) {
    return std::nullopt;
  }
  const double nx = fval.plane[0];
  const double ny = fval.plane[1];
  const double nz = fval.plane[2];
  if (!std::isfinite(nx) || !std::isfinite(ny) || !std::isfinite(nz)) return std::nullopt;
  const double n_len = std::sqrt(nx * nx + ny * ny + nz * nz);
  if (!std::isfinite(n_len) || n_len < 1e-12) return std::nullopt;
  const double nhx = nx / n_len;
  const double nhy = ny / n_len;
  const double nhz = nz / n_len;

  std::vector<Vec3> pts;
  pts.reserve(fval.loops[0]->uses.size());
  for (const auto& u : fval.loops[0]->uses) {
    if (!u) return std::nullopt;
    const auto eit = slots.find(u->edge);
    if (eit == slots.end() || !eit->second.v || eit->second.v->k != "edge") return std::nullopt;
    const uint64_t vs = u->sense ? eit->second.v->v2 : eit->second.v->v1;
    const auto vit = slots.find(vs);
    if (vit == slots.end() || !vit->second.v || vit->second.v->k != "vertex") return std::nullopt;
    const Vec3& xyz = vit->second.v->xyz;
    if (!std::isfinite(xyz[0]) || !std::isfinite(xyz[1]) || !std::isfinite(xyz[2])) {
      return std::nullopt;
    }
    pts.push_back(xyz);
  }
  if (pts.size() < 3) return std::nullopt;
  const double p0x = pts[0][0];
  const double p0y = pts[0][1];
  const double p0z = pts[0][2];
  double uhx = 0.0;
  double uhy = 0.0;
  double uhz = 0.0;
  bool found_u = false;
  for (std::size_t i = 1; i < pts.size(); ++i) {
    const double dx = pts[i][0] - p0x;
    const double dy = pts[i][1] - p0y;
    const double dz = pts[i][2] - p0z;
    const double u_len = std::sqrt(dx * dx + dy * dy + dz * dz);
    if (std::isfinite(u_len) && u_len >= 1e-12) {
      uhx = dx / u_len;
      uhy = dy / u_len;
      uhz = dz / u_len;
      found_u = true;
      break;
    }
  }
  if (!found_u) return std::nullopt;
  const double vhx = nhy * uhz - nhz * uhy;
  const double vhy = nhz * uhx - nhx * uhz;
  const double vhz = nhx * uhy - nhy * uhx;
  double u_min = 0.0;
  double u_max = 0.0;
  double v_min = 0.0;
  double v_max = 0.0;
  for (std::size_t i = 1; i < pts.size(); ++i) {
    const double dx = pts[i][0] - p0x;
    const double dy = pts[i][1] - p0y;
    const double dz = pts[i][2] - p0z;
    const double du = dx * uhx + dy * uhy + dz * uhz;
    const double dv = dx * vhx + dy * vhy + dz * vhz;
    if (du < u_min) u_min = du;
    if (du > u_max) u_max = du;
    if (dv < v_min) v_min = dv;
    if (dv > v_max) v_max = dv;
  }
  const double su = c0 * (u_max - u_min);
  const double sv = c1 * (v_max - v_min);
  Vec3 pt{p0x + su * uhx + sv * vhx + c2 * nhx, p0y + su * uhy + sv * vhy + c2 * nhy,
          p0z + su * uhz + sv * vhz + c2 * nhz};
  if (!std::isfinite(pt[0]) || !std::isfinite(pt[1]) || !std::isfinite(pt[2])) return std::nullopt;
  return pt;
}

std::optional<Vec3> resolve_legacy_face_anchor(const LegacyFaceAnchor& anchor,
                                               const std::unordered_map<uint64_t, Entry>& slots) {
  const auto fit = slots.find(anchor.face);
  if (fit == slots.end() || !fit->second.v || fit->second.v->k != "face") return std::nullopt;
  auto maybe_pt = face_anchor_local_point(*fit->second.v, anchor.params, slots);
  if (!maybe_pt) return std::nullopt;
  Vec3 pt = *maybe_pt;
  for (auto it = anchor.path.rbegin(); it != anchor.path.rend(); ++it) {
    const auto iit = slots.find(*it);
    if (iit == slots.end() || !iit->second.v || iit->second.v->k != "instance" ||
        iit->second.v->xf.size() < 13) {
      return std::nullopt;
    }
    pt = transform_point(iit->second.v->xf, pt);
    if (!std::isfinite(pt[0]) || !std::isfinite(pt[1]) || !std::isfinite(pt[2])) {
      return std::nullopt;
    }
  }
  return pt;
}

std::optional<Vec3> resolve_dimension_endpoint(const LegacyDimConnection& conn, const Archive& ar) {
  const auto find = [&](std::optional<uint64_t> slot, const char* kind) -> const V* {
    if (!slot) return nullptr;
    const auto it = ar.slots.find(*slot);
    if (it == ar.slots.end() || it->second.cls || !it->second.v || it->second.v->k != kind)
      return nullptr;
    return it->second.v.get();
  };
  const auto target_slot = conn.target.walker ? std::optional<uint64_t>(conn.target.slot)
                                              : ar.translate_ref(conn.target.slot);
  if (!target_slot) return std::nullopt;
  const auto tit = ar.slots.find(*target_slot);
  if (tit == ar.slots.end() || tit->second.cls || !tit->second.v) return std::nullopt;
  const V& target = *tit->second.v;

  std::optional<Vec3> local;
  if (conn.kind == 2) {
    if (target.k == "vertex") local = target.xyz;
  } else if (conn.kind == 3) {
    if (target.k == "constructionpoint") local = target.xyz;
  } else if (conn.kind == 4 || conn.kind == 5) {
    if (target.k == "edge") {
      const V* v1 = find(target.v1, "vertex");
      const V* v2 = find(target.v2, "vertex");
      const double t = conn.kind == 4 ? 0.5 : conn.params[0];
      if (v1 && v2 && std::isfinite(t)) {
        local = Vec3{
            v1->xyz[0] + t * (v2->xyz[0] - v1->xyz[0]),
            v1->xyz[1] + t * (v2->xyz[1] - v1->xyz[1]),
            v1->xyz[2] + t * (v2->xyz[2] - v1->xyz[2]),
        };
      }
    }
  } else if (conn.kind == 6) {
    if (target.k == "constructionline" && std::isfinite(conn.params[0])) {
      const double t = conn.params[0];
      local = Vec3{
          target.xyz[0] + t * target.direction[0],
          target.xyz[1] + t * target.direction[1],
          target.xyz[2] + t * target.direction[2],
      };
    }
  } else if (conn.kind == 7) {
    if (target.k == "face") local = face_anchor_local_point(target, conn.params, ar.slots);
  }
  if (!local) return std::nullopt;
  Vec3 point = *local;
  if (!std::isfinite(point[0]) || !std::isfinite(point[1]) || !std::isfinite(point[2])) {
    return std::nullopt;
  }
  for (auto entry = conn.path.rbegin(); entry != conn.path.rend(); ++entry) {
    const V* instance =
        find(entry->walker ? std::optional<uint64_t>(entry->slot) : ar.translate_ref(entry->slot),
             "instance");
    if (!instance || instance->xf.size() < 12) return std::nullopt;
    point = transform_point(instance->xf, point);
    if (!std::isfinite(point[0]) || !std::isfinite(point[1]) || !std::isfinite(point[2])) {
      return std::nullopt;
    }
  }
  return point;
}

// The point of the vertex a classic text label is attached to, in the space of
// the entity list the label is in: the vertex's own point, taken out through
// the instances of the label's path. nullopt when the label is attached to no
// vertex, or the path can't be followed.
std::optional<Vec3> attached_text_point(const LegacyText& text, const Archive& ar) {
  if (!text.vertex) return std::nullopt;
  const auto find = [&](std::optional<uint64_t> slot, const char* kind) -> const V* {
    if (!slot) return nullptr;
    const auto it = ar.slots.find(*slot);
    if (it == ar.slots.end() || it->second.cls || !it->second.v || it->second.v->k != kind)
      return nullptr;
    return it->second.v.get();
  };
  const V* vertex = find(text.vertex, "vertex");
  if (!vertex) return std::nullopt;
  Vec3 point = vertex->xyz;
  for (auto entry = text.vertex_path.rbegin(); entry != text.vertex_path.rend(); ++entry) {
    const V* instance =
        find(entry->walker ? std::optional<uint64_t>(entry->slot) : ar.translate_ref(entry->slot),
             "instance");
    if (!instance || instance->xf.size() < 12) return std::nullopt;
    point = transform_point(instance->xf, point);
  }
  return point;
}

void fill(GeometryBuilder& b,
          const std::vector<std::tuple<uint64_t, std::string, std::shared_ptr<V>>>& ents,
          const Archive& ar) {
  const auto& slots = ar.slots;
  for (auto& x : ents) {
    auto s = std::get<0>(x);
    auto v = std::get<2>(x);
    if (!v) continue;
    b.persistent_ids[s] = v->native_pid;
    if (v->k == "edge")
      add_edge(b, s, *v, slots);
    else if (v->k == "arccurve")
      b.arc_curves[EntityId(s)] = v->arc;
    else if (v->k == "face") {
      RawFace f;
      f.normal = {v->plane[0], v->plane[1], v->plane[2]};
      if (v->mat) f.material_id = v->mat;
      if (v->back_mat) f.back_material_id = v->back_mat;
      f.hidden = v->hidden != 0;
      f.locked = v->locked;
      f.casts_shadows = v->casts_shadows;
      f.receives_shadows = v->receives_shadows;
      f.attribute_dictionaries = extract_legacy_attribute_dictionaries(v->attrs, slots);
      f.typed_attribute_dictionaries = extract_legacy_typed_attribute_dictionaries(v->attrs, slots);
      if (v->layer) f.layer = std::to_string(v->layer);
      for (auto& lp : v->loops) {
        std::vector<CoEdge> co;
        for (auto& u : lp->uses) {
          auto i = slots.find(u->edge);
          if (i != slots.end() && i->second.v) {
            add_edge(b, u->edge, *i->second.v, slots);
            co.push_back({EntityId(u->edge), u->sense ? -1 : 1});
          }
        }
        f.loops.push_back(std::move(co));
      }
      // A positioned/photo-fitted texture mapping (CFaceTextureCoords)
      // lives as a child of this face's attribute container, alongside
      // any CAttributeNamed dictionaries - so it has to be found by
      // scanning the resolved attrs' children for one tagged "ftc"
      // rather than read directly off the face record.
      if (v->attrs) {
        auto ai = slots.find(*v->attrs);
        if (ai != slots.end() && ai->second.v) {
          for (auto& ent : ai->second.v->ents) {
            auto& ev = std::get<2>(ent);
            if (!ev || ev->k != "ftc") continue;
            if (ev->uvf.size() == 9) {
              std::array<double, 9> m{};
              std::copy(ev->uvf.begin(), ev->uvf.end(), m.begin());
              f.uv_transform = m;
            }
            if (ev->uvb.size() == 9) {
              std::array<double, 9> m{};
              std::copy(ev->uvb.begin(), ev->uvb.end(), m.begin());
              f.uv_transform_back = m;
            }
            f.uv_projected = ev->front_projected;
            f.uv_projected_back = ev->back_projected;
            // SketchUp (and our 2021+ reader) uses the first
            // CFaceTextureCoords record when a face carries more than one.
            break;
          }
        }
      }
      b.add_face(s, std::move(f));
    } else if (v->k == "instance") {
      RawInstance i;
      if (v->native_pid) i.id = v->native_pid;
      i.locked = v->locked;
      i.casts_shadows = v->casts_shadows;
      i.receives_shadows = v->receives_shadows;
      i.name = v->name;
      i.ref_idx = v->def;
      i.matrix = v->xf;
      if (v->mat) i.material_id = v->mat;
      if (v->layer) i.layer = std::to_string(v->layer);
      i.hidden = v->hidden != 0;
      i.is_group = v->is_group;
      auto dicts = extract_legacy_attribute_dictionaries(v->attrs, slots);
      auto dc = dicts.find("dynamic_attributes");
      if (dc != dicts.end()) i.properties = stringify_attr_dict(dc->second);
      i.attribute_dicts = std::move(dicts);
      i.typed_attribute_dictionaries = extract_legacy_typed_attribute_dictionaries(v->attrs, slots);
      b.instances.push_back(std::move(i));
    } else if (v->k == "image") {
      // Placed exactly like an ordinary component instance - same
      // transform/definition-reference shape - the only difference is the
      // definition it points at is flagged is_image=true (set below via
      // image_def_ids), matching how the VFF/modern reader already treats
      // an Image entity as "a component placed through the same instance
      // machinery as any other". Previously dropped here entirely: this
      // record's parsed value was documented as "never consumed
      // downstream, exists purely so the byte stream stays aligned" - an
      // Image entity parsed without error but never appeared anywhere a
      // caller could see it.
      RawInstance i;
      if (v->native_pid) i.id = v->native_pid;
      i.locked = v->locked;
      i.casts_shadows = v->casts_shadows;
      i.receives_shadows = v->receives_shadows;
      i.ref_idx = v->def;
      i.ref_guid = v->guid;
      i.matrix = v->xf;
      if (v->mat) i.material_id = v->mat;
      if (v->layer) i.layer = std::to_string(v->layer);
      i.hidden = v->hidden != 0;
      b.instances.push_back(std::move(i));
    } else if (v->k == "sectionplane") {
      SectionPlane sp;
      if (v->plane.size() == 4) {
        sp.plane = {v->plane[0], v->plane[1], v->plane[2], v->plane[3]};
      }
      if (v->layer) sp.layer = std::to_string(v->layer);
      sp.name = v->name;
      sp.label = v->label;
      sp.persistent_id = v->native_pid;
      sp.hidden = v->hidden != 0;
      b.section_planes.push_back(std::move(sp));
    } else if (v->k == "text") {
      TextEntity te = v->annotation_text ? v->annotation_text->geometry : TextEntity{};
      if (!te.point && v->annotation_text) te.point = attached_text_point(*v->annotation_text, ar);
      if (!te.point && v->annotation_text && v->annotation_text->face_anchor) {
        te.point = resolve_legacy_face_anchor(*v->annotation_text->face_anchor, slots);
      }
      if (v->layer) te.layer = std::to_string(v->layer);
      if (v->mat) te.material_id = v->mat;
      te.text = v->text;
      te.persistent_id = v->native_pid;
      te.hidden = v->hidden != 0;
      b.texts.push_back(std::move(te));
    } else if (v->k == "dimension") {
      Dimension dim = v->dimension->geometry;
      const auto resolve = [&](std::optional<Vec3>& point,
                               const std::optional<LegacyDimConnection>& conn,
                               const std::optional<uint64_t>& ref) {
        if (point) return;
        if (conn) {
          point = resolve_dimension_endpoint(*conn, ar);
          return;
        }
        if (!ref) return;
        const auto it = slots.find(*ref);
        if (it != slots.end() && it->second.v && it->second.v->k == "vertex")
          point = it->second.v->xyz;
      };
      resolve(dim.a, v->dimension->connection1, v->dimension->connect1);
      resolve(dim.b, v->dimension->connection2, v->dimension->connect2);
      if (v->layer) dim.layer = std::to_string(v->layer);
      if (v->mat) dim.material_id = v->mat;
      dim.text = v->text;
      dim.persistent_id = v->native_pid;
      dim.hidden = v->hidden != 0;
      b.dimensions.push_back(std::move(dim));
    } else if (v->k == "constructionline") {
      ConstructionLine cl;
      cl.point = v->xyz;
      cl.direction = v->direction;
      cl.start = v->start;
      cl.end = v->end;
      if (v->layer) cl.layer = std::to_string(v->layer);
      cl.persistent_id = v->native_pid;
      cl.hidden = v->hidden != 0;
      cl.attribute_dictionaries = extract_legacy_attribute_dictionaries(v->attrs, slots);
      cl.typed_attribute_dictionaries =
          extract_legacy_typed_attribute_dictionaries(v->attrs, slots);
      b.construction_lines.push_back(std::move(cl));
    } else if (v->k == "constructionpoint") {
      ConstructionPoint cp;
      cp.position = v->xyz;
      if (v->layer) cp.layer = std::to_string(v->layer);
      cp.persistent_id = v->native_pid;
      cp.hidden = v->hidden != 0;
      cp.attribute_dictionaries = extract_legacy_attribute_dictionaries(v->attrs, slots);
      cp.typed_attribute_dictionaries =
          extract_legacy_typed_attribute_dictionaries(v->attrs, slots);
      b.construction_points.push_back(std::move(cp));
    }
  }
}

// ── pages (scenes) ────────────────────────────────────────────────────
//
// CViewPage's full record embeds a camera, an optional thumbnail image, a
// font, and - whenever any of its several independent "use_*" capture
// flags beyond hidden-layers is set - an entire Style sub-object with no
// documented fixed size. Reverse engineering that is out of scope, so
// only the narrow case is supported: a page whose captured flags are
// exactly the baseline (nothing captured) or baseline + hidden-layers.
// Ground truth for both (the flags bitmask, the hidden-layers list shape)
// was captured from real v17-native SketchUp saves - mirrors Python's
// legacy._scan_pages exactly.
constexpr uint32_t kPageAllowedFlags[] = {0xc00, 0xc20};
constexpr uint32_t kPageHiddenLayersBit = 0x20;
constexpr uint32_t kPageKnownFlags = 0x3FF;

bool is_allowed_page_flags(uint32_t flags) {
  for (auto f : kPageAllowedFlags)
    if (f == flags) return true;
  return false;
}

// Consume one reference to an object of `cls_name` - a null tag, a
// back-ref (value unneeded here, so left unresolved), a class-ref to an
// already-declared class, or (rarely, if this is the class's first use
// in the file) a fresh declaration - without relying on the referenced
// object's slot already being known to `slots` the way Archive::object()
// requires. The page scan below runs over a region of the file the main
// walk never visits, so back-refs into that region can't be resolved.
// Mirrors Python's legacy._skip_typed_ref exactly.
void skip_typed_ref(LegacySlotTable& slots, R& r, const std::string& cls_name,
                    const std::function<void(R&)>& read_body) {
  auto tag = r.peek_u16();
  if (tag == 0) {
    r.u16();
    return;
  }
  if (tag == 0xffff) {
    r.u16();
    auto schema = r.u16();
    auto namelen = r.u16();
    if (namelen > 40) throw std::runtime_error("implausible class name length");
    auto raw_name = r.raw(namelen);
    std::string name(raw_name.begin(), raw_name.end());
    if (name != cls_name) throw std::runtime_error("expected " + cls_name + " decl, got " + name);
    if (!slots.class_slot.count(cls_name))
      slots.class_slot[cls_name] = slots.alloc({true, cls_name, int(schema), {}});
    read_body(r);
    return;
  }
  if (tag & 0x8000) {
    uint64_t cslot = tag & 0x7fff;
    auto it = slots.slots.find(cslot);
    if (it == slots.slots.end()) {
      slots.slots[cslot] = {true, cls_name, 0, {}};
      it = slots.slots.find(cslot);
    }
    if (!it->second.cls || it->second.name != cls_name)
      throw std::runtime_error("unexpected " + cls_name + " class-ref");
    r.u16();
    read_body(r);
    return;
  }
  r.u16();  // plain back-ref - the referenced value isn't needed here
}

// Same byte layout as the CCamera/CDib branches of Archive::object()'s
// dispatch above (r.raw(137); r.u16(); r.utf16(); r.raw(33) / r.u32();
// z=r.u32(); r.raw(z)) - duplicated here as standalone bodies since
// skip_typed_ref can't safely route through the full object() dispatch
// (see its own comment) but still needs to consume the exact same bytes
// when a page candidate's camera/thumbnail happens to be a fresh
// declaration or class-ref rather than the usual null tag.
void read_camera_body(R& r, int ver) {
  r.raw(137);
  r.u16();
  r.utf16();
  r.raw(ver >= 6 ? 33 : 8);
}

void read_dib_body(R& r, int ver) {
  const auto subtype = r.u32();
  auto z = r.u32();
  if (z > r.d.size()) throw std::runtime_error("implausible dib length");
  r.raw(z);
  if (subtype == 1 && ver >= kFirstDibObject) r.u32();
}

}  // namespace

// Declared in internal.hpp so the entity list's bookkeeping is unit-testable
// without the full Archive type (see LegacySlotTable).
LegacyEntityListResult read_legacy_entity_list(const ByteBuffer& data, std::size_t pos, int ver,
                                               std::uint32_t count, LegacySlotTable table) {
  Archive ar(data, ver);
  ar.r.p = pos;
  ar.slots = table.slots;
  ar.class_slot = table.class_slot;
  ar.next = table.next;
  LegacyEntityListResult out;
  for (auto& [slot, name, value] : ar.entity_list(count, false)) out.items.emplace_back(slot, name);
  out.next = ar.r.p;
  table.slots = std::move(ar.slots);
  table.class_slot = std::move(ar.class_slot);
  table.next = ar.next;
  return out;
}

// Best-effort scan for CViewPage (scene) records: name + hidden-layer
// slot ids only, for the narrow flag combinations this reader
// understands (see kPageAllowedFlags above).
//
// Runs as an independent scan over the file tail (from where the main
// entity walk stops) rather than as a sequential archive read: each
// candidate is validated by its own local structure (a name string
// immediately followed by an empty second string and a recognized flags
// word), and any candidate that doesn't fully validate - an unsupported
// flag combination, or a reference into a part of the file this scan
// never visited - is silently skipped rather than guessed at, so a page
// this reader can't fully understand is just absent from the result
// instead of producing wrong data. Mirrors Python's legacy._scan_pages
// exactly. Declared in internal.hpp (see LegacySlotTable's own comment
// for why) - not just a parse_legacy() implementation detail.
std::vector<RawPage> scan_pages_for_layers(const ByteBuffer& data, std::size_t start_pos,
                                           LegacySlotTable slots) {
  std::vector<RawPage> pages;
  size_t pos = start_pos;
  const size_t n = data.size();
  // The header version decides the camera layout below; a buffer with no
  // header (unit tests feed bare record runs) is read as the current layout.
  int scan_ver = 99;
  {
    std::string ascii;
    for (size_t i = 0; i < std::min<size_t>(96, n); ++i)
      if (data[i]) ascii += char(data[i]);
    std::smatch vm;
    if (std::regex_search(ascii, vm, std::regex("\\{(\\d+)\\."))) scan_ver = std::stoi(vm[1]);
  }
  while (true) {
    size_t idx = std::string::npos;
    for (size_t i = pos; i + 3 <= n; ++i) {
      if (data[i] == 255 && data[i + 1] == 254 && data[i + 2] == 255) {
        idx = i;
        break;
      }
    }
    if (idx == std::string::npos) break;
    pos = idx + 1;
    size_t nlen_pos = idx + 3;
    if (nlen_pos >= n) break;
    uint8_t nlen = data[nlen_pos];
    if (nlen == 0 || nlen > 40) continue;
    size_t name_start = nlen_pos + 1;
    size_t name_end = name_start + 2 * size_t(nlen);
    if (name_end + 7 > n) continue;
    if (!(data[name_end] == 255 && data[name_end + 1] == 254 && data[name_end + 2] == 255 &&
          data[name_end + 3] == 0)) {
      continue;  // second name must be empty
    }
    size_t flags_pos = name_end + 4;
    uint32_t flags = read_u32(data, flags_pos);
    if (!is_allowed_page_flags(flags)) continue;
    std::string name = decode_utf16le_range(data, name_start, nlen);
    try {
      R r{data, flags_pos + 4};
      skip_typed_ref(slots, r, "CCamera", [scan_ver](R& rr) { read_camera_body(rr, scan_ver); });
      skip_typed_ref(slots, r, "CDib", [scan_ver](R& rr) { read_dib_body(rr, scan_ver); });
      std::vector<EntityId> hidden_ids;
      if (flags & kPageHiddenLayersBit) {
        while (true) {
          size_t save = r.p;
          auto v = r.u16();
          auto it = slots.slots.find(v);
          if (it != slots.slots.end() && !it->second.cls && it->second.name == "CLayer") {
            hidden_ids.push_back(static_cast<EntityId>(v));
          } else {
            r.p = save;
            break;
          }
        }
        if (r.u32() != 1) throw std::runtime_error("unexpected hidden-layers marker");
      }
      RawPage page;
      page.name = std::move(name);
      page.hidden_layer_ids = std::move(hidden_ids);
      if (!(flags & ~kPageKnownFlags)) page.capture_flags = flags;
      pages.push_back(std::move(page));
    } catch (const std::exception&) {
      continue;
    }
  }
  return pages;
}

// ── full scene records ───────────────────────────────────────────────────
//
// Ground truth, all read byte-exactly: the gondola_v20.skp fixture (SketchUp 2020, one scene,
// flags 0x1FF); SketchUp's own 3D Warehouse model "Skill Builder: Creating Section Animations
// with Scenes" in its SketchUp 2017 format (eight scenes, 0x7F) and SketchUp 2015 saves (nine
// scenes, 0x7F) - not redistributable, so not committed; files written by openskp.create, which
// SketchUp Free opens with working scenes; and files built and saved through SketchUp's C API as
// 2017 to 2020 (schema 15), whose names, cameras and hidden layers SketchUp's own library reads
// back identically.
//
// The scene list sits in the document tail as a u32 count right before the first record (which
// declares the CViewPage class), then one record per scene, then a ref to the selected scene. A
// record is: the class tag | a null attribute ref | (schema 13+, SketchUp 2017+) a pid | name |
// description | u32 capture flags | the camera (CCamera, or null) | the thumbnail (CDib, or null) |
// (schema 13) a byte | then one section per capture flag that is set:
//
//   0x02 style       the rendering options (length by file version, see rendering_options_len)
//                    + a CSkpStyle ref or object
//   0x04 shadows     2 bytes (2017+: 3) + the shadow info
//   0x08 axes        (2017+: a pid byte +) 108 bytes + a closing byte. That byte was read as the
//                    start of the hidden section; a scene that saves hidden objects but not the
//                    axes (openskp#472) shows it belongs here
//   0x10 hidden      u32 n, n refs to the entities the scene hides (groups, component
//                    instances, and edges or faces hidden as geometry); 2017 to 2019 files list
//                    only those at model level
//   0x20 layers      u32 n, n refs to the layers (tags) the scene hides
//   0x40 sections    u32 n, n section-plane refs
//
// | 22 bytes (transition and delay time, flags) | u32 n + an n-byte PNG.
//
// Schema 15 (a file saved through the C API as 2015 to 2020; persistent ids start at 2017) differs:
// flag 0x01 is the camera, which is only there when the flag is set, with no CDib tag, no byte
// after it and no thumbnail; the rendering options are 2 bytes longer (3 in 2017+); the style
// options have two more value types (3: 2 bytes, 5: 4 bytes); and the trailer is 21 bytes with no
// PNG after it.
//
// The schema doesn't always tell the layout: a file SketchUp 2018 saved has schema 12 records with
// the pid and the schema 15 layout. So read_page_list tries the layout the schema and the version
// stand for first and then the other combinations of "has a pid" and "compact", and takes the
// first that reads every record and ends on the selected-scene ref.
//
// The archive numbers every class declaration and every object in one sequence, and a record's
// class-ref carries the number of the CViewPage declaration, so the numbers of the scene objects
// follow from counting the declarations and objects in the list. That is how the selected-scene
// ref is matched to its scene.
//
// Bit 0x200 (SUSceneSetUseEnvironment, added in SketchUp 2025) adds no section in classic
// CViewPage records (#836). A record this reader can't fully read, or flags outside 0x3FF, make
// read_page_list give up (it returns nullopt) and parse_legacy falls back to scan_pages_for_layers,
// which finds scene names and hidden layers only - the same order as Python.
namespace {

constexpr size_t kPageAxesLen = 108;
constexpr size_t kPageTrailerLen = 22;

// The rendering options' length by SketchUp major version, measured on the model-level copy of the
// same block in every fixture from 2014 to 2020 (and in the 2020 scene); other versions aren't
// known, so give up there.
int rendering_options_len(int ver) {
  switch (ver) {
    case 14:
    case 15:
    case 16:
    case 17:
      return 206;
    case 18:
      return 211;
    case 19:
      return 212;
    case 20:
      return 213;
    default:
      return -1;
  }
}

// CSkpStyle option values: type tag -> byte size (-1 when unknown)
int style_value_size(uint32_t type) {
  switch (type) {
    case 1:
      return 1;
    case 3:
      return 2;
    case 4:
    case 5:
    case 6:
      return 4;
    case 7:
      return 8;
    default:
      return -1;
  }
}

struct PageError : std::runtime_error {
  using std::runtime_error::runtime_error;
};

// The CShadowInfo fields scenes and the model share: the time to "Use sun for shading". A scene
// has its "Display shadows" byte after them; the model's is in its rendering options (see
// read_model_shadow_info). nullopt when the values make no sense: the record is read to its end
// all the same, so a scene keeps the rest of its data.
std::optional<ShadowInfo> read_shadow_fields(R& r) {
  bool valid = true;
  const auto flag = [&] {
    const auto v = r.u8();
    valid = valid && v <= 1;
    return v != 0;
  };
  ShadowInfo info;
  info.shadow_time = r.u32();
  info.daylight_savings = flag();
  info.city = r.utf16();
  info.country = r.utf16();
  info.longitude = r.f64();
  info.latitude = r.f64();
  info.tz_offset = r.f64();
  const double x = r.f64(), y = r.f64(), z = r.f64();
  const auto north = north_angle_from_vector(x, y, z);
  info.north_angle = north.value_or(0.0);
  info.display_north = flag();
  info.display_on_all_faces = flag();
  info.display_on_ground_plane = flag();
  info.edges_cast_shadows = flag();
  info.light = r.u32();
  info.dark = r.u32();
  info.use_sun_for_all_shading = flag();
  if (!valid || !north || !(std::abs(info.longitude) <= 180.5) ||
      !(std::abs(info.latitude) <= 90.5) || !(std::abs(info.tz_offset) <= 25.0) ||
      info.light > 100 || info.dark > 100)
    return std::nullopt;
  return info;
}

enum class PageTag { null_tag, decl, class_ref, obj };

// One archive tag, with the 0x7FFF escape to 32 bits resolved.
std::pair<PageTag, uint64_t> read_page_tag(R& r) {
  uint32_t v = r.u16();
  if (v == 0) return {PageTag::null_tag, 0};
  if (v == 0xFFFF) return {PageTag::decl, 0};
  if (v == 0x7FFF) {
    uint32_t w = r.u32();
    return (w & 0x80000000u) ? std::pair<PageTag, uint64_t>{PageTag::class_ref, w & 0x7FFFFFFFu}
                             : std::pair<PageTag, uint64_t>{PageTag::obj, w};
  }
  return (v & 0x8000) ? std::pair<PageTag, uint64_t>{PageTag::class_ref, v & 0x7FFFu}
                      : std::pair<PageTag, uint64_t>{PageTag::obj, v};
}

int popcount8(unsigned mask) {
  int n = 0;
  for (int bit = 0; bit < 8; ++bit)
    if (mask & (1u << bit)) ++n;
  return n;
}

void skip_page_pid(R& r) { r.raw(size_t(popcount8(r.u8()))); }

// The classes the scene records declare or refer to: the schema each was declared with and, once
// seen, the slot its class-refs use - every class-ref to one class must carry the same slot, which
// catches a record read from the wrong offset early.
struct PageClasses {
  // How many archive numbers the list has used so far: one per class declaration and one per
  // object.
  uint64_t used{};

  // CCamera and CDib are declared in the document prefix; the scene records only refer to them, at
  // the schemas every v6+ file uses.
  std::map<std::string, int> schema{{"CCamera", 5}, {"CDib", 3}};
  std::map<std::string, uint64_t> slot;

  // After a decl or class tag: the declaration's header (if any); returns the schema the object
  // was written with.
  int object(R& r, PageTag kind, uint64_t s, const std::string& name) {
    used += kind == PageTag::decl ? 2 : 1;
    if (kind == PageTag::decl) {
      int sch = r.u16();
      size_t n = r.u16();
      auto bytes = r.raw(n);
      std::string got(bytes.begin(), bytes.end());
      if (n != name.size() || got != name) throw PageError("expected a " + name + " declaration");
      schema[name] = sch;
    } else {
      auto have = slot.find(name);
      if (have == slot.end())
        slot[name] = s;
      else if (have->second != s)
        throw PageError(name + " class-ref to another slot");
    }
    auto it = schema.find(name);
    if (it == schema.end()) throw PageError(name + " object of an unknown schema");
    return it->second;
  }
};

void read_page_camera(R& r, RawPage& page) {
  auto eye = r.f64s(3);
  auto target = r.f64s(3);
  auto up = r.f64s(3);
  r.f64s(2);  // constants 1.0, 1000.0
  uint8_t perspective = r.u8();
  double fov = r.f64();
  double ortho_height = r.f64();
  r.raw(137 - 105);
  r.u16();
  r.utf16();
  r.raw(33);
  page.eye = Vec3{eye[0], eye[1], eye[2]};
  page.target = Vec3{target[0], target[1], target[2]};
  page.up = Vec3{up[0], up[1], up[2]};
  page.fov = fov;
  page.parallel = perspective == 0;
  page.ortho_height = ortho_height;
}

// A CSkpStyle object's body: no attributes, a pid (schema 2+ in 2017+), GUID, a string, u32, name,
// description, then its options - each a u32 key and a u32 count of (u32 type, value) pairs.
void skip_page_style(R& r, int schema, bool has_pid) {
  if (r.u16() != 0) throw PageError("style with attributes");
  if (schema >= 2 && has_pid) skip_page_pid(r);
  r.raw(16);
  r.utf16();
  r.u32();
  r.utf16();
  r.utf16();
  uint32_t n = r.u32();
  for (uint32_t i = 0; i < n; ++i) {
    r.u32();
    uint32_t m = r.u32();
    for (uint32_t j = 0; j < m; ++j) {
      int size = style_value_size(r.u32());
      if (size < 0) throw PageError("unknown style value type");
      r.raw(size_t(size));
    }
  }
}

std::vector<EntityId> read_page_refs(R& r, uint32_t n) {
  if (n > (r.d.size() - r.p) / 2) throw PageError("implausible ref count");
  std::vector<EntityId> refs;
  for (uint32_t i = 0; i < n; ++i) {
    auto [kind, v] = read_page_tag(r);
    if (kind != PageTag::obj) throw PageError("expected a back-ref");
    refs.push_back(EntityId(v));
  }
  return refs;
}

// How a scene record is laid out: whether it has a pid, and whether it is the compact kind
// (documented above as schema 15).
struct PageLayout {
  bool pid{};
  bool compact{};
};

RawPage read_page_record(Archive& ar, R& r, PageClasses& classes,
                         const std::optional<PageLayout>& forced) {
  auto [kind, slot] = read_page_tag(r);
  if (kind != PageTag::decl && kind != PageTag::class_ref)
    throw PageError("expected a CViewPage record");
  int schema = classes.object(r, kind, slot, "CViewPage");
  if (r.u16() != 0) throw PageError("scene with attributes");
  const PageLayout layout =
      forced ? *forced : PageLayout{schema >= 13 && ar.ver >= 17, schema >= 15};
  const bool has_pid = layout.pid;
  if (has_pid) skip_page_pid(r);
  RawPage page;
  page.name = r.utf16();
  r.utf16();  // description
  uint32_t flags = r.u32();
  page.capture_flags = flags;
  if (flags & ~kPageKnownFlags) throw PageError("scene capture flags");
  if (layout.compact) {
    // saved through SketchUp's C API: the camera is there when its flag is, and there is no
    // thumbnail
    if (flags & 0x01) {
      std::tie(kind, slot) = read_page_tag(r);
      if (kind != PageTag::decl && kind != PageTag::class_ref) throw PageError("expected a camera");
      classes.object(r, kind, slot, "CCamera");
      read_page_camera(r, page);
    }
  } else {
    std::tie(kind, slot) = read_page_tag(r);
    if (kind == PageTag::decl || kind == PageTag::class_ref) {
      classes.object(r, kind, slot, "CCamera");
      read_page_camera(r, page);
    }
    std::tie(kind, slot) = read_page_tag(r);
    if (kind == PageTag::decl || kind == PageTag::class_ref) {
      classes.object(r, kind, slot, "CDib");
      read_dib_body(r, ar.ver);
    }
    if (schema >= 13) r.u8();
  }
  if (flags & 0x02) {
    int base = rendering_options_len(ar.ver);
    if (base < 0) throw PageError("rendering options of an unknown version");
    r.raw(size_t(base + (layout.compact ? (has_pid ? 3 : 2) : 0)));
    std::tie(kind, slot) = read_page_tag(r);
    if (kind == PageTag::decl || kind == PageTag::class_ref)
      skip_page_style(r, classes.object(r, kind, slot, "CSkpStyle"), has_pid);
  }
  if (flags & 0x04) {
    r.raw(has_pid ? 3 : 2);
    page.shadow_info = read_shadow_fields(r);
    const bool display_shadows = r.u8() != 0;
    if (page.shadow_info) page.shadow_info->display_shadows = display_shadows;
  }
  if (flags & 0x08) r.raw(kPageAxesLen + 1 + (has_pid ? 1 : 0));
  if (flags & 0x10) page.hidden_entity_ids = read_page_refs(r, r.u32());
  if (flags & 0x20) page.hidden_layer_ids = read_page_refs(r, r.u32());
  if (flags & 0x40) read_page_refs(r, r.u32());
  if (layout.compact) {
    r.raw(kPageTrailerLen - 1);
    return page;
  }
  r.raw(kPageTrailerLen);
  uint32_t png = r.u32();
  if (png > r.d.size() - r.p) throw PageError("implausible thumbnail length");
  r.raw(png);
  return page;
}

// Every scene, with its camera and hidden layers, read as a sequence from the scene list in the
// file tail. nullopt when there is a scene list this reader can't fully read; an empty list when
// there is none.
std::optional<std::vector<RawPage>> read_page_list(const ByteBuffer& data, Archive& ar) {
  static const std::string kClass = "CViewPage";
  size_t start = std::string::npos;
  for (size_t i = ar.r.p; i + 6 + kClass.size() <= data.size(); ++i) {
    if (data[i] != 0xFF || data[i + 1] != 0xFF) continue;
    uint8_t schema = data[i + 2];
    if (schema != 0x0C && schema != 0x0D && schema != 0x0F) continue;
    if (data[i + 3] != 0x00 || data[i + 4] != 0x09 || data[i + 5] != 0x00) continue;
    if (std::equal(kClass.begin(), kClass.end(), data.begin() + i + 6)) {
      start = i;
      break;
    }
  }
  if (start == std::string::npos) {
    // a scene list in a schema this reader doesn't know
    auto it = std::search(data.begin() + std::min(ar.r.p, data.size()), data.end(), kClass.begin(),
                          kClass.end());
    if (it != data.end()) return std::nullopt;
    return std::vector<RawPage>{};
  }
  if (start < 4) return std::nullopt;
  // the layout the schema and the version stand for, then the others (see the comment above)
  const std::optional<PageLayout> layouts[] = {std::nullopt, PageLayout{true, true},
                                               PageLayout{true, false}, PageLayout{false, true},
                                               PageLayout{false, false}};
  for (const auto& layout : layouts) {
    try {
      uint32_t count = read_u32(data, start - 4);
      if (count < 1 || count > 10000) throw PageError("implausible scene count");
      R r{data, start};
      PageClasses classes;
      std::vector<RawPage> pages;
      // each scene object's number, counted from the CViewPage declaration's
      std::vector<uint64_t> numbers;
      for (uint32_t i = 0; i < count; ++i) {
        // a record's own tag comes first: a declaration takes one number before the object's
        numbers.push_back(classes.used + (i == 0 ? 1 : 0));
        pages.push_back(read_page_record(ar, r, classes, layout));
      }
      // the list ends with a ref to the selected scene (or a null ref)
      auto [kind, v] = read_page_tag(r);
      if (kind != PageTag::obj && kind != PageTag::null_tag)
        throw PageError("no selected-scene ref");
      for (auto& page : pages) {
        std::vector<EntityId> kept;
        for (auto id : page.hidden_layer_ids) {
          auto it = ar.slots.find(id);
          if (it != ar.slots.end() && !it->second.cls && it->second.name == "CLayer")
            kept.push_back(id);
        }
        // a layout that was guessed has to make sense throughout
        if (layout && kept.size() != page.hidden_layer_ids.size())
          throw PageError("hidden layer that is no layer");
        page.hidden_layer_ids = std::move(kept);
        // hidden entities: archive slots to the persistent ids the entities carry (2017+ files);
        // a ref to a slot with no entity or no persistent id is dropped
        std::vector<EntityId> pids;
        for (auto id : page.hidden_entity_ids) {
          std::optional<uint64_t> walker = id;
          if (!ar.burns.empty() && id >= 0 && static_cast<uint64_t>(id) >= ar.burns[0].first)
            walker = ar.translate_ref(static_cast<uint64_t>(id));
          if (!walker) continue;
          auto it = ar.slots.find(*walker);
          if (it == ar.slots.end() || it->second.cls || !it->second.v) continue;
          if (it->second.v->native_pid) pids.push_back(EntityId(it->second.v->native_pid));
        }
        page.hidden_entity_ids = std::move(pids);
      }
      if (kind == PageTag::obj) {
        if (count == 1) {
          pages[0].selected = true;
        } else if (auto declared = classes.slot.find("CViewPage"); declared != classes.slot.end()) {
          for (uint32_t i = 0; i < count; ++i)
            pages[i].selected = declared->second + numbers[i] == v;
        }
      }
      return pages;
    } catch (const std::exception&) {
    }
  }
  return std::nullopt;
}

int face_colors_distance_after_camera(int ver) {
  if (ver == 4) return 50;
  if (ver == 5) return 61;
  if (ver >= 6 && ver <= 16) return 63;
  if (ver == 17 || ver == 18) return 64;
  if (ver == 19) return 65;
  if (ver == 20) return 66;
  return -1;
}

int color_by_tag_distance_after_camera(int ver) {
  if (ver == 4 || ver == 5) return 29;
  if (ver >= 6 && ver <= 16) return 31;
  if (ver == 17 || ver == 18) return 32;
  if (ver == 19 || ver == 20) return 33;
  return -1;
}

std::optional<std::size_t> camera_end_offset(const ByteBuffer& data, int ver) {
  std::size_t cam_end = std::string::npos;
  for (std::size_t i = 0; i + 13 <= data.size(); ++i) {
    if (data[i] == 0xFF && data[i + 1] == 0xFF && data[i + 4] == 0x07 && data[i + 5] == 0x00 &&
        data[i + 6] == 'C' && data[i + 7] == 'C' && data[i + 8] == 'a' && data[i + 9] == 'm' &&
        data[i + 10] == 'e' && data[i + 11] == 'r' && data[i + 12] == 'a') {
      cam_end = i + 13;
      break;
    }
  }
  if (cam_end == std::string::npos) return std::nullopt;
  std::size_t p = cam_end;
  if (p + 139 > data.size()) return std::nullopt;
  p += 139;
  if (p + 4 > data.size() || data[p] != 0xFF || data[p + 1] != 0xFE || data[p + 2] != 0xFF) {
    return std::nullopt;
  }
  std::uint64_t n = data[p + 3];
  p += 4;
  if (n == 0xFF) {
    if (p + 2 > data.size()) return std::nullopt;
    n = read_u16(data, p);
    p += 2;
    if (n == 0xFFFF) {
      if (p + 4 > data.size()) return std::nullopt;
      n = read_u32(data, p);
      p += 4;
    }
  }
  if (n > (data.size() - p) / 2) return std::nullopt;
  p += static_cast<std::size_t>(2 * n);
  const auto tail = static_cast<std::size_t>(ver >= 6 ? 33 : 10);
  if (tail > data.size() - p) return std::nullopt;
  return p + tail;
}

// The model's shadow settings: the first CShadowInfo after the root entities. "Display shadows" is
// not in it but in the rendering options, two bytes ahead of "Color by Tag" (SketchUp 4 and later).
std::optional<ShadowInfo> read_model_shadow_info(const ByteBuffer& data, size_t start, int ver) {
  for (size_t i = start + 5; i + 3 <= data.size(); ++i) {  // the city, after the time and a flag
    if (data[i] != 0xFF || data[i + 1] != 0xFE || data[i + 2] != 0xFF || data[i - 1] > 1) continue;
    try {
      R r{data, i - 5};
      auto info = read_shadow_fields(r);
      if (!info) continue;
      const int distance = color_by_tag_distance_after_camera(ver);
      const auto cam_end = camera_end_offset(data, ver);
      if (distance >= 0 && cam_end && *cam_end + size_t(distance) < data.size())
        info->display_shadows = data[*cam_end + size_t(distance) - 2] == 1;
      return info;
    } catch (const std::exception&) {
    }
  }
  return std::nullopt;
}

std::optional<std::pair<Color3, Color3>> model_face_colors(const ByteBuffer& data, int ver) {
  int distance = face_colors_distance_after_camera(ver);
  if (distance < 0) return std::nullopt;
  auto cam_end = camera_end_offset(data, ver);
  if (!cam_end || static_cast<std::size_t>(distance) > data.size() - *cam_end) return std::nullopt;
  const std::size_t at = *cam_end + static_cast<std::size_t>(distance);
  if (8 > data.size() - at || data[at + 3] != 0xFF || data[at + 7] != 0xFF) {
    return std::nullopt;
  }
  return std::make_pair(Color3{data[at], data[at + 1], data[at + 2]},
                        Color3{data[at + 4], data[at + 5], data[at + 6]});
}

bool model_color_by_tag(const ByteBuffer& data, int ver) {
  int distance = color_by_tag_distance_after_camera(ver);
  if (distance < 0) return false;
  auto cam_end = camera_end_offset(data, ver);
  if (!cam_end || static_cast<std::size_t>(distance) >= data.size() - *cam_end) return false;
  const auto val = data[*cam_end + static_cast<std::size_t>(distance)];
  return val <= 1 && val == 1;
}

std::optional<std::size_t> find_bytes_range(const ByteBuffer& hay, const std::uint8_t* needle,
                                            std::size_t needle_len, std::size_t from,
                                            std::size_t to) {
  to = std::min(to, hay.size());
  if (from >= to || needle_len == 0 || needle_len > to - from) return std::nullopt;
  for (std::size_t i = from; i + needle_len <= to; ++i) {
    if (std::memcmp(&hay[i], needle, needle_len) == 0) return i;
  }
  return std::nullopt;
}

// The view the model was saved on. The document prefix, ahead of the materials at `end`, holds the
// model's own camera, and it is the file's first CCamera, so it declares the class: the tag, the
// schema and the name, then the body scenes use (see read_page_camera). Ground truth: a SketchUp
// 2018 model whose first camera is the eye, target and parallel projection SketchUp 2027 opens it
// on. nullopt when there is none or it is no usable view.
std::optional<ViewCamera> read_model_camera(const ByteBuffer& data, size_t end) {
  static const std::string kClass = "CCamera";
  constexpr size_t kBody = 105;  // up to the orthographic height
  end = std::min(end, data.size());
  for (size_t i = 0; i + 6 + kClass.size() + kBody <= end; ++i) {
    if (data[i] != 0xFF || data[i + 1] != 0xFF || data[i + 3] != 0 || data[i + 4] != 7 ||
        data[i + 5] != 0 || !std::equal(kClass.begin(), kClass.end(), data.begin() + i + 6))
      continue;
    const size_t at = i + 6 + kClass.size();
    const auto vec = [&](size_t offset) {
      return Vec3{read_f64(data, at + offset), read_f64(data, at + offset + 8),
                  read_f64(data, at + offset + 16)};
    };
    ViewCamera camera;
    camera.eye = vec(0);
    camera.target = vec(24);
    camera.up = vec(48);
    camera.parallel = data[at + 88] == 0;
    camera.fov = read_f64(data, at + 89);
    camera.ortho_height = read_f64(data, at + 97);
    double sight = 0.0;
    double up = 0.0;
    bool finite = std::isfinite(camera.fov) && std::isfinite(camera.ortho_height);
    for (int axis = 0; axis < 3; ++axis) {
      finite = finite && std::isfinite(camera.eye[axis]) && std::isfinite(camera.target[axis]) &&
               std::isfinite(camera.up[axis]);
      sight += (camera.target[axis] - camera.eye[axis]) * (camera.target[axis] - camera.eye[axis]);
      up += camera.up[axis] * camera.up[axis];
    }
    if (!finite || !(sight > 0.0) || !(up > 0.0) || !(camera.fov > 0.0) || !(camera.fov < 180.0) ||
        (camera.parallel && !(camera.ortho_height > 0.0)))
      return std::nullopt;
    return camera;
  }
  return std::nullopt;
}

// The MODEL's own attribute dictionaries of a classic file (Python's
// `_premodel_attribute_dictionaries`, #532). They sit in the model header
// region before the material manager, layer list, and definitions.
std::pair<ParsedAttrDictionaries, OrderedAttributeDictList> premodel_attribute_dictionaries_pair(
    const ByteBuffer& data, int ver) {
  ParsedAttrDictionaries out;
  OrderedAttributeDictList typed_out;

  std::size_t end = data.size();
  for (const char* name : {"CMaterial", "CLayer", "CComponentDefinition"}) {
    const std::size_t nlen = std::strlen(name);
    std::vector<std::uint8_t> tail(2 + nlen);
    tail[0] = static_cast<std::uint8_t>(nlen & 0xFFu);
    tail[1] = static_cast<std::uint8_t>((nlen >> 8) & 0xFFu);
    std::memcpy(&tail[2], name, nlen);
    std::size_t from = 0;
    while (auto at = find_bytes_range(data, tail.data(), tail.size(), from + 4, end)) {
      if (data[*at - 4] == 0xFF && data[*at - 3] == 0xFF) {
        end = std::min(end, *at - 4);
        break;
      }
      from = *at - 3;
    }
  }

  static constexpr std::uint8_t kContainer[] = {
      0x13, 0x00, 'C', 'A', 't', 't', 'r', 'i', 'b', 'u', 't',
      'e',  'C',  'o', 'n', 't', 'a', 'i', 'n', 'e', 'r',
  };
  static constexpr std::uint8_t kNewClassTag[] = {0xFF, 0xFF};
  auto cls = find_bytes_range(data, kNewClassTag, 2, 0, end);
  while (cls) {
    if (*cls + 4 + sizeof(kContainer) <= end &&
        std::memcmp(&data[*cls + 4], kContainer, sizeof(kContainer)) == 0) {
      break;
    }
    cls = find_bytes_range(data, kNewClassTag, 2, *cls + 1, end);
  }
  if (!cls) return {std::move(out), std::move(typed_out)};

  const std::size_t gap = ver >= 17 ? 5 : 4;
  std::vector<std::pair<std::uint16_t, std::size_t>> counts;
  for (std::size_t i = *cls; i + 2 + 2 + gap + 3 <= end; ++i) {
    const bool ok =
        data[i] != 0 && (data[i + 1] & 0x80) != 0 && !(data[i] == 0xFF && data[i + 1] == 0xFF) &&
        data[i + 2] == 0 && data[i + 3] == 0 && (ver < 17 || data[i + 4] == 0) &&
        data[i + 4 + gap] == 0xFF && data[i + 4 + gap + 1] == 0xFE && data[i + 4 + gap + 2] == 0xFF;
    if (ok) {
      const std::uint16_t tag = static_cast<std::uint16_t>(read_u16(data, i) & 0x7FFFu);
      auto found = std::find_if(counts.begin(), counts.end(),
                                [tag](const auto& p) { return p.first == tag; });
      if (found != counts.end()) {
        ++found->second;
      } else {
        counts.emplace_back(tag, 1);
      }
    }
  }

  std::uint64_t named = 3;
  std::size_t best_count = 0;
  for (const auto& [tag, count] : counts) {
    if (count > best_count) {
      best_count = count;
      named = tag;
    }
  }
  const std::uint64_t base = std::max<std::uint64_t>(named >= 2 ? named - 2 : 0, 1);

  Archive ar(data, ver);
  ar.next = base;
  ar.base = base;
  std::vector<std::uint64_t> containers;
  bool first_empty = false;
  ar.r.p = *cls;
  try {
    auto [slot, cname, val] = ar.object();
    if (cname == "CAttributeContainer" && val) {
      containers.push_back(slot);
      first_empty = val->ents.empty();
    }
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    return {std::move(out), std::move(typed_out)};
  }

  if (first_empty) {
    static constexpr std::uint8_t kNamedDecl[] = {
        0x0F, 0x00, 'C', 'A', 't', 't', 'r', 'i', 'b', 'u', 't', 'e', 'N', 'a', 'm', 'e', 'd',
    };
    std::size_t nd_from = ar.r.p;
    while (auto nd = find_bytes_range(data, kNamedDecl, sizeof(kNamedDecl), nd_from + 4, end)) {
      if (data[*nd - 4] == 0xFF && data[*nd - 3] == 0xFF) {
        const std::size_t nd_abs = *nd - 4;
        const std::size_t back = ver >= 17 ? 5 : 4;
        if (nd_abs >= back) {
          const std::uint16_t cand_ref = read_u16(data, nd_abs - back);
          if ((cand_ref & 0x8000u) != 0 && cand_ref != 0xFFFFu) {
            const std::uint64_t real_cslot = cand_ref & 0x7FFFu;
            ar.class_slot["CAttributeContainer"] = real_cslot;
            ar.slots[real_cslot] = {true, "CAttributeContainer", 0, {}};
            if (!counts.empty()) {
              ar.next = std::max<std::uint64_t>(named >= 1 ? named - 1 : 1, real_cslot + 1);
            }
          }
        }
        break;
      }
      nd_from = *nd - 3;
    }
  }

  auto cit = ar.class_slot.find("CAttributeContainer");
  if (cit != ar.class_slot.end() && (0x8000u | cit->second) < 0xFFFFu) {
    const std::uint16_t tag_val = static_cast<std::uint16_t>(0x8000u | cit->second);
    const std::uint8_t tag_bytes[2] = {
        static_cast<std::uint8_t>(tag_val & 0xFFu),
        static_cast<std::uint8_t>((tag_val >> 8) & 0xFFu),
    };
    std::size_t pos = ar.r.p;
    while (auto at = find_bytes_range(data, tag_bytes, 2, pos, end)) {
      const auto saved = ar.next;
      ar.r.p = *at;
      try {
        auto [slot, cname, val] = ar.object();
        if (cname == "CAttributeContainer" && val) containers.push_back(slot);
        pos = std::max(ar.r.p, *at + 1);
      } catch (const std::bad_alloc&) {
        throw;
      } catch (...) {
        ar.next = saved;
        pos = *at + 1;
      }
    }
  }

  for (auto slot : containers) {
    for (auto& [dict_name, entries] : extract_legacy_attribute_dictionaries(slot, ar.slots)) {
      auto& dst = out[dict_name];
      for (auto& [k, v] : entries) dst[k] = std::move(v);
    }
    for (const auto& dict : extract_legacy_typed_attribute_dictionaries(slot, ar.slots)) {
      if (dict.name == "ModelProperties") continue;
      merge_ordered_attribute_dict(typed_out, dict.name, dict.entries);
    }
  }
  // `ModelProperties` (Name, Description, IsDynamic, ...) is SketchUp's own
  // model-info record, not listed by `Sketchup::Model#attribute_dictionaries`.
  out.erase("ModelProperties");
  return {std::move(out), std::move(typed_out)};
}

// ── model styles ─────────────────────────────────────────────────────────
//
// Ground truth: SketchUp 2027's saves of one model as SketchUp 2017, 2020 and 2021 with Material
// Transparency on and off (the two saves of a format differ in option 2005 alone, and the 2021
// save's style.xml holds the same ids, types and values as the classic options), plus the fixtures
// from SketchUp 6 to 2020.
//
// The file tail holds every style as a CSkpStyle object - the model's styles (one of them may sit
// in the first scene that captures it) and, last, the working copy of the current style: the
// settings the model displays. A style's body is:
// a null attribute ref | a pid (SketchUp 2017+ saves) | a 16-byte GUID | a string | u32 | name |
// description | the options: a u32 count, then per option a u32 id, a u32 value count and the
// (u32 type, value) pairs. The ids and the type tags are the ones of a style.xml's items, so the
// values are given as that file would spell them.
//
// The styles are found by scanning the tail for that body, since what lies between them (scene
// records this reader may not fully read) can't be walked.

// One option value as a style.xml variant spells it; nullopt for a type this reader doesn't know.
std::optional<std::string> read_style_value(R& r, uint32_t type) {
  char text[40];
  const auto spell = [&](auto value) {
    auto end = std::to_chars(text, text + sizeof(text), value).ptr;
    return std::string(text, end);
  };
  switch (type) {
    case 1:
      return std::string(r.u8() ? "1" : "0");
    case 3:
      return spell(static_cast<int16_t>(r.u16()));
    case 4:
    case 5:
      return spell(static_cast<int32_t>(r.u32()));
    case 6: {
      auto bits = r.u32();
      float value = 0;
      std::memcpy(&value, &bits, sizeof(value));
      return spell(value);
    }
    case 7:
      return spell(r.f64());
    default:
      return std::nullopt;
  }
}

// Whether a CSkpStyle object's head can end right before the GUID that ends at `at`: the class
// tag (the class's declaration, or a class-ref, whose last byte has its high bit set), a null
// attribute ref, and a pid or none.
bool style_head_precedes(const ByteBuffer& data, size_t at) {
  static const std::string kClass = "CSkpStyle";
  constexpr size_t kGuidLen = 16;
  const auto tag_ends_at = [&](size_t q) {
    if (q < 2) return false;
    if (data[q - 1] & 0x80) return data[q - 1] != 0xFF || data[q - 2] != 0xFF;
    return q >= kClass.size() &&
           std::equal(kClass.begin(), kClass.end(), data.begin() + (q - kClass.size()));
  };
  const auto null_attrs_end_at = [&](size_t q) {
    return q >= 2 && data[q - 1] == 0 && data[q - 2] == 0 && tag_ends_at(q - 2);
  };
  if (at < kGuidLen) return false;
  size_t guid = at - kGuidLen;
  if (null_attrs_end_at(guid)) return true;
  // a pid: a mask byte, then one byte per bit set in it
  for (size_t k = 0; k <= 8 && guid >= k + 1; ++k)
    if (size_t(popcount8(data[guid - k - 1])) == k && null_attrs_end_at(guid - k - 1)) return true;
  return false;
}

// A string of a style, or nullopt when the bytes aren't a string record of a plausible length -
// checked before decoding, so a scan over hostile bytes stays cheap.
std::optional<std::string> read_style_string(R& r) {
  constexpr size_t kMaxChars = 4096;
  if (!r.marker()) return std::nullopt;
  size_t chars = r.d[r.p + 3];
  if (chars == 255) {
    if (r.p + 6 > r.d.size()) return std::nullopt;
    chars = read_u16(r.d, r.p + 4);
  }
  if (chars > kMaxChars) return std::nullopt;
  return r.utf16();
}

// The style whose GUID ends at `at`, or nullopt when the bytes there aren't one. `end` is set to
// the first byte after it.
std::optional<RawStyle> read_model_style(const ByteBuffer& data, size_t at, size_t& end) {
  // SketchUp 6 to 2020 write 47 to 56 options with ids from 1000 to 8107, in ascending order, each
  // with one value or none.
  constexpr uint32_t kMinOptions = 8;
  constexpr uint32_t kMaxOptions = 512;
  constexpr uint32_t kMinId = 1000;
  constexpr uint32_t kMaxId = 0xFFFF;
  constexpr uint32_t kMaxValues = 4;
  if (!style_head_precedes(data, at)) return std::nullopt;
  try {
    R r{data, at};
    if (!read_style_string(r)) return std::nullopt;
    r.u32();
    RawStyle style;
    auto name = read_style_string(r);
    if (!name) return std::nullopt;
    auto description = read_style_string(r);
    if (!description) return std::nullopt;
    style.name = std::move(*name);
    style.description = std::move(*description);
    uint32_t count = r.u32();
    if (count < kMinOptions || count > kMaxOptions) return std::nullopt;
    uint32_t last_id = 0;
    for (uint32_t i = 0; i < count; ++i) {
      uint32_t id = r.u32();
      uint32_t values = r.u32();
      if (id < kMinId || id > kMaxId || id <= last_id || values > kMaxValues) return std::nullopt;
      last_id = id;
      for (uint32_t j = 0; j < values; ++j) {
        uint32_t type = r.u32();
        size_t value_at = r.p;
        auto value = read_style_value(r, type);
        if (!value) return std::nullopt;
        if (j > 0) continue;  // an option holds one value in every file seen; keep the first
        if ((id == 2002 || id == 2003) && (type == 4 || type == 5)) {
          // ABGR, as in style.xml
          auto n = read_u32(data, value_at);
          (id == 2002 ? style.front_color : style.back_color) =
              Color3{uint8_t(n), uint8_t(n >> 8), uint8_t(n >> 16)};
        }
        style.items[int(id)] = StyleItem{int(type), std::move(*value)};
      }
    }
    end = r.p;
    return style;
  } catch (const std::exception&) {
    return std::nullopt;
  }
}

// Model Info > Units. A classic file stores it as the options provider "UnitsOptions": the name,
// then each option as its key and a value, a variant type byte (4 for an int32) and the data.
// Names and keys are MFC wide strings: FF FE FF, a length byte and UTF-16LE text. The provider
// sits among the model's other option providers, which no reader walks, so it is found by name.
std::optional<UnitsOptions> read_units_options(const ByteBuffer& data) {
  auto wide = [](const char* text) {
    ByteBuffer out{0xFF, 0xFE, 0xFF, static_cast<std::uint8_t>(std::strlen(text))};
    for (const char* c = text; *c; ++c) {
      out.push_back(static_cast<std::uint8_t>(*c));
      out.push_back(0);
    }
    return out;
  };
  // The fifteen options SketchUp 2020 writes take about 500 bytes.
  constexpr size_t kProviderSpan = 2048;
  const auto name = wide("UnitsOptions");
  auto provider = std::search(data.begin(), data.end(), name.begin(), name.end());
  if (provider == data.end()) return std::nullopt;
  provider += static_cast<std::ptrdiff_t>(name.size());
  const auto end = provider + static_cast<std::ptrdiff_t>(std::min<size_t>(
                                  kProviderSpan, static_cast<size_t>(data.end() - provider)));
  auto option = [&](const char* key_text) -> std::optional<int> {
    const auto key = wide(key_text);
    auto at = std::search(provider, end, key.begin(), key.end());
    if (at == end) return std::nullopt;
    at += static_cast<std::ptrdiff_t>(key.size());
    if (end - at < 5 || *at != 4) return std::nullopt;
    return read_i32(data, static_cast<size_t>(at - data.begin()) + 1);
  };
  const auto unit = option("LengthUnit");
  const auto format = option("LengthFormat");
  const auto precision = option("LengthPrecision");
  if (!unit || !format || !precision) return std::nullopt;
  return UnitsOptions{*unit, *format, *precision};
}

// Every style of the file tail, in file order, with the working copy and the style it belongs to
// marked.
std::vector<RawStyle> read_model_styles(const ByteBuffer& data, size_t tail) {
  constexpr size_t kGuidLen = 16;
  std::vector<RawStyle> styles;
  std::vector<ByteBuffer> guids;
  for (size_t i = std::max(tail, kGuidLen); i + 3 <= data.size();) {
    size_t end = 0;
    std::optional<RawStyle> style;
    if (data[i] == 0xFF && data[i + 1] == 0xFE && data[i + 2] == 0xFF)
      style = read_model_style(data, i, end);
    if (!style) {
      ++i;
      continue;
    }
    guids.emplace_back(data.begin() + (i - kGuidLen), data.begin() + i);
    styles.push_back(std::move(*style));
    i = end;
  }
  if (styles.size() < 2) {
    if (!styles.empty()) styles.front().active = true;
    return styles;
  }
  // The working copy comes last. SketchUp gives it the GUID of the style it was copied from; a
  // file saved through SketchUp's C API gives it a GUID of its own, so fall back to the name, and
  // to the only style there is.
  size_t copy = styles.size() - 1;
  styles[copy].working_copy = true;
  size_t current = copy;
  for (size_t i = 0; i < copy && current == copy; ++i)
    if (guids[i] == guids[copy]) current = i;
  for (size_t i = 0; i < copy && current == copy; ++i)
    if (styles[i].name == styles[copy].name) current = i;
  if (current == copy && copy == 1) current = 0;
  if (current == copy) return styles;
  styles[current].active = true;
  styles[current].modified = !std::equal(
      styles[current].items.begin(), styles[current].items.end(), styles[copy].items.begin(),
      styles[copy].items.end(), [](const auto& a, const auto& b) {
        return a.first == b.first && a.second.type == b.second.type &&
               a.second.value == b.second.value;
      });
  return styles;
}

}  // namespace

RawParsed parse_legacy(const ByteBuffer& data, const ParseOptions& o) {
  emit_log(o, LogLevel::information,
           "Parsing legacy MFC container (" + std::to_string(data.size()) + " bytes)");
  RawParsed out;
  out.version = extract_version(data);
  // Legacy (pre-2021 MFC) files carry no meta/meta.dat container - that's
  // a VFF/ZIP-only construct - so there is no known source for the
  // model's unit-system string here (out.units stays unset).
  try {
    std::string ascii;
    for (size_t i = 0; i < std::min<size_t>(96, data.size()); ++i)
      if (data[i]) ascii += char(data[i]);
    std::smatch vm;
    std::regex_search(ascii, vm, std::regex("\\{(\\d+)\\."));
    int ver = std::stoi(vm[1]);

    // Root behavior (the scale-grip mask) is the u32 right before the first
    // UTF-16 CString header (ff fe ff) after the version-map terminator. A file
    // saved by SketchUp itself puts a CDib thumbnail (PNG) in between, so the
    // distance from the terminator is not fixed: skip the thumbnail first, then
    // anchor on the string header. SU3..6 predate scale-handle masks.
    if (ver >= 7) {
      ByteBuffer marker;
      for (const char ch : std::string("End-Of-Version-Map")) {
        marker.push_back(static_cast<std::uint8_t>(ch));
        marker.push_back(0);
      }
      auto found = std::search(data.begin(), data.end(), marker.begin(), marker.end());
      if (found != data.end()) {
        const auto start = static_cast<std::size_t>(found - data.begin()) + marker.size();
        auto scan = data.begin() + static_cast<std::ptrdiff_t>(start);
        const auto window = [&](std::size_t from, std::size_t n) {
          return data.begin() + static_cast<std::ptrdiff_t>(std::min(data.size(), from + n));
        };
        const std::string cdib = "CDib", iend = "IEND";
        if (std::search(scan, window(start, 64), cdib.begin(), cdib.end()) != window(start, 64)) {
          // Skip the PNG: IEND plus its four-byte CRC.
          auto end_chunk = std::search(scan, data.end(), iend.begin(), iend.end());
          if (end_chunk != data.end())
            scan = end_chunk + std::min<std::ptrdiff_t>(8, data.end() - end_chunk);
        }
        const std::uint8_t header[] = {0xff, 0xfe, 0xff};
        const auto from = static_cast<std::size_t>(scan - data.begin());
        auto str = std::search(scan, window(from, 96), header, header + 3);
        if (str != window(from, 96)) {
          const auto at = static_cast<std::size_t>(str - data.begin());
          if (at >= start + 4) out.root.no_scale_mask = read_u32(data, at - 4);
        }
      }
    }

    // anchor: the material manager (u32 count right before the first
    // CMaterial new-class record); zero-material files have no CMaterial
    // record anywhere, so fall back to the first CLayer class record and
    // start at the layer-list marker just before it
    size_t mh = std::string::npos;
    for (size_t i = 0; i + 15 < data.size(); ++i)
      if (data[i] == 255 && data[i + 1] == 255 && read_u16(data, i + 4) == 9 &&
          std::equal(data.begin() + i + 6, data.begin() + i + 15, "CMaterial")) {
        mh = i;
        break;
      }
    size_t start;
    uint32_t mc;
    if (mh != std::string::npos && mh >= 4) {
      start = mh;
      mc = read_u32(data, mh - 4);
      if (mc > 100000) throw std::runtime_error("implausible material count");
    } else {
      size_t lh = std::string::npos;
      for (size_t i = 0; i + 12 < data.size(); ++i)
        if (data[i] == 255 && data[i + 1] == 255 && read_u16(data, i + 4) == 6 &&
            std::equal(data.begin() + i + 6, data.begin() + i + 12, "CLayer")) {
          lh = i;
          break;
        }
      if (lh == std::string::npos)
        throw std::runtime_error("no CMaterial or CLayer class record found");
      size_t hdr_len = ver >= 17 ? 9 : (ver < kFirstV4 ? 4 : 8);
      if (lh < hdr_len) throw std::out_of_range("legacy archive truncated");
      mc = 0;
      start = lh - hdr_len;
    }

    out.camera = read_model_camera(data, start);

    std::vector<uint64_t> bases;
    if (mc >= 2) {
      bases.push_back(bootstrap_two_materials(data, ver, start));
    } else {
      bases = probe_layer_anchor_bases(data, ver, start, mc);
    }

    WalkResult walked = walk_with_bases(data, ver, start, mc, bases);
    Archive& ar = walked.ar;
    auto& root = walked.root;
    out.unread_root_entities = ar.unread_root_entities;
    if (out.unread_root_entities != 0) {
      emit_log(o, LogLevel::warning,
               "Classic .skp root entity list stopped early after " + std::to_string(root.size()) +
                   " entities (" + std::to_string(out.unread_root_entities) +
                   " unread): this file was read only in part");
    }
    auto& layers = walked.layers;
    auto& mats = walked.materials;
    for (auto& m : mats) {
      auto v = m.second;
      auto x = std::make_shared<RawMaterial>();
      x->native_pid = v->native_pid;
      x->name = v->name;
      x->r = v->r;
      x->g = v->g;
      x->b = v->b;
      x->a = v->a;
      x->transparency = std::clamp(1.0 - v->opacity, 0.0, 1.0);
      x->colorized = v->colorized;
      x->colorize_type = v->colorize_type;
      x->attribute_dictionaries = extract_legacy_attribute_dictionaries(v->attrs, ar.slots);
      x->typed_attribute_dictionaries =
          extract_legacy_typed_attribute_dictionaries(v->attrs, ar.slots);
      if (v->tex_dib || v->inline_tex) {
        RawTexture t;
        t.filename = v->tex_file;
        t.x_scale = v->tw;
        t.y_scale = v->th;
        if (v->inline_tex) {
          t.data = v->blob;
        } else {
          auto di = ar.slots.find(v->tex_dib);
          if (di != ar.slots.end() && di->second.v) t.data = di->second.v->blob;
        }
        if (t.filename.empty()) {
          const bool is_png = t.data && t.data->size() >= 4 && (*t.data)[0] == 0x89;
          const bool is_tiff = t.data && t.data->size() >= 4 &&
                               (((*t.data)[0] == 0x49 && (*t.data)[1] == 0x49 &&
                                 (*t.data)[2] == 0x2A && (*t.data)[3] == 0x00) ||
                                ((*t.data)[0] == 0x4D && (*t.data)[1] == 0x4D &&
                                 (*t.data)[2] == 0x00 && (*t.data)[3] == 0x2A));
          t.filename = v->name + (is_png ? ".png" : (is_tiff ? ".tif" : ".jpg"));
        }
        x->texture = std::move(t);
      }
      out.materials[x->name] = x;
      out.material_id_to_name[m.first] = x->name;
    }
    for (auto& l : layers) {
      out.layer_persistent_ids[l.second->name] = l.second->native_pid;
      if (l.second->native_pid)
        out.layer_persistent_id_aliases[l.second->name].insert(l.second->native_pid);
      out.layer_id_to_name[l.first] = l.second->name;
      if (!out.layer_colors.count(l.second->name)) out.layer_order.push_back(l.second->name);
      out.layer_colors[l.second->name] = {uint8_t(l.second->r), uint8_t(l.second->g),
                                          uint8_t(l.second->b)};
      out.layer_hidden[l.second->name] = l.second->hidden != 0;
      if (!l.second->line_style.empty())
        out.layer_line_styles[l.second->name] = l.second->line_style;
      auto dicts = extract_legacy_attribute_dictionaries(l.second->attrs, ar.slots);
      for (auto& [dname, dentries] : dicts) {
        auto& dst = out.layer_parsed_dictionaries[l.second->name][dname];
        for (auto& [k, kv] : dentries) dst[k] = kv;
      }
      for (const auto& tdict :
           extract_legacy_typed_attribute_dictionaries(l.second->attrs, ar.slots)) {
        merge_ordered_attribute_dict(out.layer_typed_dictionaries[l.second->name], tdict.name,
                                     tdict.entries);
      }
      // Layer::attribute_dictionaries stays string-typed by design (matches
      // Instance's own pre-#368 contract for the model-level scene/JSON/IFC
      // consumers PR #369 wired it into) - the shared extraction above
      // returns typed ParsedAttrDictionaries now, so stringify here rather
      // than keeping a second, near-duplicate string-typed extractor.
      if (!dicts.empty()) {
        for (auto& [dname, dentries] : stringify_attr_dictionaries(dicts)) {
          auto& dst = out.layer_attribute_dictionaries[l.second->name][dname];
          for (auto& [k, kv] : dentries) dst[k] = std::move(kv);
        }
      }
    }
    if (!out.layer_colors.count("Layer0")) {
      out.layer_order.push_back("Layer0");
      out.layer_colors["Layer0"] = {136, 136, 136};
    }
    if (!out.layer_hidden.count("Layer0")) out.layer_hidden["Layer0"] = false;
    // Scanned before the definitions loop below so is_image can be set
    // correctly the first time a definition is built, matching the VFF
    // reader's RawDefinition::is_image field.
    std::unordered_set<std::uint64_t> image_def_ids;
    for (auto& s : ar.slots)
      if (!s.second.cls && s.second.name == "CImage" && s.second.v) {
        image_def_ids.insert(s.second.v->def);
      }
    for (auto& s : ar.slots)
      if (!s.second.cls && s.second.name == "CComponentDefinition" && s.second.v) {
        RawDefinition d;
        d.native_pid = s.second.v->native_pid;
        d.description = s.second.v->description;
        d.path = s.second.v->path;
        d.load_time = s.second.v->load_time;
        d.hidden = s.second.v->hidden != 0;
        d.thumbnail_camera = s.second.v->camera;
        d.parsed_dictionaries = extract_legacy_attribute_dictionaries(s.second.v->attrs, ar.slots);
        d.typed_attribute_dictionaries =
            extract_legacy_typed_attribute_dictionaries(s.second.v->attrs, ar.slots);
        d.name = s.second.v->name;
        d.guid = s.second.v->guid;
        d.always_faces_camera = s.second.v->faces_camera;
        d.shadows_face_sun = s.second.v->shadows_face_sun;
        d.no_scale_mask = s.second.v->no_scale_mask;
        d.is_image = image_def_ids.count(s.first) != 0;
        d.is_group = s.second.v->is_group;
        d.type_known = s.second.v->type_known;
        fill(d.builder, s.second.v->ents, ar);
        out.definitions[s.first] = std::move(d);
      }
    fill(out.root.builder, root, ar);
    try {
      out.face_colors = model_face_colors(data, ar.ver);
    } catch (const std::bad_alloc&) {
      throw;
    } catch (...) {
      out.face_colors = std::nullopt;
    }
    try {
      out.color_by_tag = model_color_by_tag(data, ar.ver);
    } catch (const std::bad_alloc&) {
      throw;
    } catch (...) {
      out.color_by_tag = false;
    }
    try {
      auto [mdicts, mtyped] = premodel_attribute_dictionaries_pair(data, ar.ver);
      out.model_attribute_dicts = std::move(mdicts);
      out.model_typed_attribute_dicts = std::move(mtyped);
      out.root.parsed_dictionaries = out.model_attribute_dicts;
      out.root.typed_attribute_dictionaries = out.model_typed_attribute_dicts;
    } catch (const std::bad_alloc&) {
      throw;
    } catch (...) {
      out.model_attribute_dicts.clear();
      out.model_typed_attribute_dicts.clear();
      out.root.parsed_dictionaries.clear();
      out.root.typed_attribute_dictionaries.clear();
    }
    try {
      // whole scene records first; the narrow scan only when the full reader gives up on one
      auto pages = read_page_list(data, ar);
      out.pages = pages ? std::move(*pages)
                        : scan_pages_for_layers(data, ar.r.p,
                                                LegacySlotTable{ar.slots, ar.class_slot, ar.next});
    } catch (const std::bad_alloc&) {
      throw;
    } catch (...) {
      out.pages.clear();
    }
    out.shadow_info = read_model_shadow_info(data, ar.r.p, ar.ver);
    out.styles = read_model_styles(data, ar.r.p);
    out.units_options = read_units_options(data);
    emit_progress(o, ParseStage::legacy_defs, out.definitions.size(), out.definitions.size());
    emit_log(o, LogLevel::information,
             "Parse complete: " + std::to_string(out.definitions.size()) + " defs");
    return out;
  } catch (const SkpParseError&) {
    throw;
  } catch (const std::bad_alloc&) {
    throw;
  } catch (const std::exception& e) {
    throw SkpParseError(std::string("legacy .skp parse failed: ") + e.what(),
                        ParseStage::legacy_walk, {}, {}, {}, {}, {}, std::current_exception());
  } catch (...) {
    throw SkpParseError("legacy .skp parse failed", ParseStage::legacy_walk, {}, {}, {}, {}, {},
                        std::current_exception());
  }
}
}  // namespace openskp
