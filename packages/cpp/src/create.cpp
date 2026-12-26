// C++ port of packages/python/src/openskp/create.py - see the module docstring at the top of
// include/openskp/create.hpp for the overall approach and scope.
//
// `detail::build_blank_v17()` in `blank_document.hpp` constructs the entire classic SketchUp 2017
// empty document field by field in code and records every splice position, option offset, length,
// and MFC store-map slot needed by this writer - no SketchUp-written file or byte array is bundled.

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <fstream>
#include <iterator>
#include <limits>
#include <map>
#include <optional>
#include <random>
#include <set>
#include <sstream>
#include <utility>

#include <openskp/create.hpp>

#include "blank_document.hpp"
#include "glb_textures.hpp"

namespace openskp {
namespace detail {
namespace {

constexpr double kPi = 3.14159265358979323846;

const BlankDocument& blank_doc() {
  static const BlankDocument kDoc = build_blank_v17();
  return kDoc;
}

thread_local std::optional<std::pair<BlankDocument, std::optional<std::array<std::uint8_t, 16>>>>
    g_custom_blank_doc;

constexpr int kLayerSchema = 3;
constexpr int kMaterialSchema = 12;
constexpr int kDibSchema = 3;
constexpr int kDefinitionSchema = 11;
constexpr int kInstanceSchema = 6;
constexpr int kGroupSchema = 1;
// UNVERIFIED - unlike every other schema constant here, not calibrated against a real
// SketchUp-authored file: no sample containing a CImage entity (File > Import > Image) was
// available (ported from the Python writer, same caveat there - see create.py's own comment).
// legacy.cpp's image reader never branches on schema the way instance/group reading does, so
// this project's own reader round-trips correctly regardless of the exact value - this only
// affects whether real SketchUp accepts the file. Chosen to match kInstanceSchema for the same
// reason as Python's _IMAGE_SCHEMA: CImage's read path always expects the trailing GUID
// unconditionally, the same "always present" shape CComponentInstance has.
constexpr int kImageSchema = 6;
constexpr int kThumbnailSchema = 1;
constexpr int kFtcSchema = 4;
constexpr int kArcCurveSchema = 3;
constexpr int kCCurveSchema = 4;

constexpr int kSectionPlaneSchema = 3;
constexpr int kDimensionLinearSchema = 6;
constexpr int kSkFontSchema = 1;
constexpr int kTextSchema = 9;
constexpr int kConstructionLineSchema = 1;
constexpr int kConstructionPointSchema = 0;

// Sentinel a CConstructionLine's start/end distance-parameter carries when unbounded in that
// direction - real SketchUp's own value, ground-truth verified against
// Sketchup::ConstructionLine#start/#end returning nil for that side.
constexpr double kClineInfinite = 1e30;

constexpr std::uint8_t kAttrTypeNull = 0x00;
constexpr std::uint8_t kAttrTypeByte = 0x02;
constexpr std::uint8_t kAttrTypeShort = 0x03;
constexpr std::uint8_t kAttrTypeInt32 = 0x04;
constexpr std::uint8_t kAttrTypeFloat = 0x05;
constexpr std::uint8_t kAttrTypeDouble = 0x06;
constexpr std::uint8_t kAttrTypeBool = 0x07;
constexpr std::uint8_t kAttrTypeColor = 0x08;
constexpr std::uint8_t kAttrTypeTime = 0x09;
constexpr std::uint8_t kAttrTypeString = 0x0A;
constexpr std::uint8_t kAttrTypeArray = 0x0B;
constexpr std::uint8_t kAttrTypeLength = 0x0C;
constexpr std::uint8_t kAttrTypePoint3d = 0x11;
constexpr std::uint8_t kAttrTypeVector3d = 0x12;

// The definition record's 22-byte "base block" (immediately after its own preamble, before the
// embedded layer list) - all zero except offsets 3-4 (the same 1,1 padding convention drawbase
// uses).
constexpr std::uint8_t kDefinitionBaseBlock[22] = {0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0,
                                                   0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};

// A face with no explicit texture positioning stores no CFaceTextureCoords at all, so this
// identity is only ever used to fill the *other* side's slot when just one of front/back is
// explicitly positioned.
constexpr Matrix3x3 kIdentityUvMatrix = {1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0};

// ---------------------------------------------------------------------------------------------
// Low-level byte helpers.
// ---------------------------------------------------------------------------------------------

void append_u16(ByteBuffer& buf, std::uint32_t v) {
  buf.push_back(static_cast<std::uint8_t>(v & 0xFF));
  buf.push_back(static_cast<std::uint8_t>((v >> 8) & 0xFF));
}

void append_i16(ByteBuffer& buf, std::int16_t v) { append_u16(buf, static_cast<std::uint16_t>(v)); }

void append_u32(ByteBuffer& buf, std::uint32_t v) {
  for (int i = 0; i < 4; ++i) buf.push_back(static_cast<std::uint8_t>((v >> (8 * i)) & 0xFF));
}

void append_i32(ByteBuffer& buf, std::int32_t v) { append_u32(buf, static_cast<std::uint32_t>(v)); }

void append_f32(ByteBuffer& buf, float v) {
  std::uint32_t bits = 0;
  std::memcpy(&bits, &v, sizeof(bits));
  append_u32(buf, bits);
}

void append_f64(ByteBuffer& buf, double v) {
  std::uint64_t bits = 0;
  std::memcpy(&bits, &v, sizeof(bits));
  for (int i = 0; i < 8; ++i) buf.push_back(static_cast<std::uint8_t>((bits >> (8 * i)) & 0xFF));
}

void append_bytes(ByteBuffer& buf, const std::uint8_t* data, std::size_t n) {
  buf.insert(buf.end(), data, data + n);
}

void append_zeros(ByteBuffer& buf, std::size_t n) { buf.insert(buf.end(), n, 0); }

std::uint16_t read_u16_le(const ByteBuffer& buf, std::size_t pos) {
  return static_cast<std::uint16_t>(buf[pos]) | static_cast<std::uint16_t>(buf[pos + 1] << 8);
}

void write_u16_at(ByteBuffer& buf, std::size_t pos, std::uint16_t v) {
  buf[pos] = static_cast<std::uint8_t>(v & 0xFF);
  buf[pos + 1] = static_cast<std::uint8_t>((v >> 8) & 0xFF);
}

void write_u32_at(ByteBuffer& buf, std::size_t pos, std::uint32_t v) {
  for (int i = 0; i < 4; ++i) buf[pos + i] = static_cast<std::uint8_t>((v >> (8 * i)) & 0xFF);
}

// The two style item tables belong to the blank document's saved and working styles.
// Patch before archive references are widened, so all offsets still refer to the blank tail.
void patch_style_items(ByteBuffer& tail, std::size_t pos, std::size_t item_count,
                       const DocumentOptions& options) {
  for (std::size_t i = 0; i < item_count; ++i) {
    const auto read32 = [&](std::size_t p) {
      return std::uint32_t(read_u16_le(tail, p)) | (std::uint32_t(read_u16_le(tail, p + 2)) << 16);
    };
    const int id = static_cast<int>(read32(pos));
    const bool valid = read32(pos + 4) != 0;
    pos += 8;
    if (!valid) continue;  // e.g. the empty watermark list has no variant payload
    const auto type = read32(pos);
    pos += 4;
    const std::size_t size = type == 1 ? 1 : type == 7 ? 8 : 4;
    const auto it = options.style_items.find(id);
    if (it != options.style_items.end()) {
      const double v = it->second;
      if (type == 1)
        tail[pos] = v != 0.0;
      else if (type == 4)
        write_u32_at(tail, pos, static_cast<std::uint32_t>(static_cast<std::int64_t>(v)));
      else if (type == 6) {
        const float f = static_cast<float>(v);
        std::uint32_t bits;
        std::memcpy(&bits, &f, sizeof(bits));
        write_u32_at(tail, pos, bits);
      } else if (type == 7) {
        ByteBuffer bytes;
        append_f64(bytes, v);
        std::copy(bytes.begin(), bytes.end(), tail.begin() + pos);
      }
    }
    pos += size;
  }
}

// Current rendering options are also stored outside the style manager, using the offsets recorded
// while building the blank document's CRenderingOptions record.
// The CShadowInfo fields scenes and the model share, ending with "Use sun for shading".
ByteBuffer pack_shadow_fields(const ShadowInfo& s) {
  ByteBuffer out;
  append_u32(out, s.shadow_time);
  out.push_back(s.daylight_savings);
  for (const std::string& text : {s.city, s.country}) {
    const ByteBuffer encoded = encode_utf16_ascii_or_utf8(text);
    out.insert(out.end(), encoded.begin(), encoded.end());
  }
  constexpr double kRadians = 0.017453292519943295;
  for (double v : {s.longitude, s.latitude, s.tz_offset, std::sin(s.north_angle * kRadians),
                   std::cos(s.north_angle * kRadians), 0.0})
    append_f64(out, v);
  for (bool v :
       {s.display_north, s.display_on_all_faces, s.display_on_ground_plane, s.edges_cast_shadows})
    out.push_back(v);
  append_u32(out, s.light);
  append_u32(out, s.dark);
  out.push_back(s.use_sun_for_all_shading);
  return out;
}

void patch_rendering_options(ByteBuffer& prefix, const BlankDocument& doc,
                             const DocumentOptions& options) {
  for (const auto& field : doc.rendering_option_fields) {
    const auto it = options.style_items.find(field.id);
    if (it == options.style_items.end()) continue;
    if (field.is_bool)
      prefix[field.offset] = it->second != 0.0;
    else
      write_u32_at(prefix, field.offset,
                   static_cast<std::uint32_t>(static_cast<std::int64_t>(it->second)));
  }
}

// UTF-8 (as held by std::string, this project's convention) -> UTF-16LE code units, matching
// Python's `str.encode('utf-16-le')` (astral characters become surrogate pairs). Used by
// ArchiveWriter::write_str, the exact inverse of Python's own `_write_str`.
std::u16string utf8_to_utf16(const std::string& s) {
  std::u16string out;
  std::size_t i = 0, n = s.size();
  while (i < n) {
    unsigned char c0 = static_cast<unsigned char>(s[i]);
    std::uint32_t cp;
    int len;
    if (c0 < 0x80) {
      cp = c0;
      len = 1;
    } else if ((c0 & 0xE0) == 0xC0) {
      cp = c0 & 0x1F;
      len = 2;
    } else if ((c0 & 0xF0) == 0xE0) {
      cp = c0 & 0x0F;
      len = 3;
    } else if ((c0 & 0xF8) == 0xF0) {
      cp = c0 & 0x07;
      len = 4;
    } else {
      throw SkpWriteError("invalid UTF-8 string passed to openskp::create");
    }
    if (i + static_cast<std::size_t>(len) > n) {
      throw SkpWriteError("invalid (truncated) UTF-8 string passed to openskp::create");
    }
    for (int k = 1; k < len; ++k) {
      unsigned char ck = static_cast<unsigned char>(s[i + k]);
      if ((ck & 0xC0) != 0x80)
        throw SkpWriteError("invalid UTF-8 string passed to openskp::create");
      cp = (cp << 6) | (ck & 0x3F);
    }
    if ((cp >= 0xD800 && cp <= 0xDFFF) || cp > 0x10FFFF)
      throw SkpWriteError("invalid UTF-8 string passed to openskp::create");
    i += static_cast<std::size_t>(len);
    if (cp <= 0xFFFF) {
      out.push_back(static_cast<char16_t>(cp));
    } else {
      cp -= 0x10000;
      out.push_back(static_cast<char16_t>(0xD800 + (cp >> 10)));
      out.push_back(static_cast<char16_t>(0xDC00 + (cp & 0x3FF)));
    }
  }
  return out;
}

void check_shadow_info(const ShadowInfo& s) {
  if (!std::isfinite(s.latitude) || std::abs(s.latitude) > 90.0 || !std::isfinite(s.longitude) ||
      std::abs(s.longitude) > 180.0 || !std::isfinite(s.tz_offset) ||
      std::abs(s.tz_offset) > 24.0 || !std::isfinite(s.north_angle) || s.light > 100 ||
      s.dark > 100)
    throw SkpWriteError("shadow settings are out of range");
  utf8_to_utf16(s.city);  // throws when it isn't UTF-8
  utf8_to_utf16(s.country);
}

std::array<std::uint8_t, 16> random_uuid_bytes() {
  static thread_local std::mt19937_64 rng{std::random_device{}()};
  std::uniform_int_distribution<int> dist(0, 255);
  std::array<std::uint8_t, 16> b{};
  for (auto& x : b) x = static_cast<std::uint8_t>(dist(rng));
  b[6] = static_cast<std::uint8_t>((b[6] & 0x0F) | 0x40);  // RFC 4122 version 4
  b[8] = static_cast<std::uint8_t>((b[8] & 0x3F) | 0x80);  // RFC 4122 variant 10
  return b;
}

// Legacy CArchive UUID fields use Windows GUID byte order, unlike the canonical string.
std::array<std::uint8_t, 16> archive_uuid(const std::string& value) {
  auto bytes = random_uuid_bytes();
  if (!value.empty()) {
    std::string hex;
    if (value.size() == 32) {
      hex = value;
    } else if (value.size() == 36 && value[8] == '-' && value[13] == '-' && value[18] == '-' &&
               value[23] == '-') {
      for (std::size_t i = 0; i < value.size(); ++i)
        if (i != 8 && i != 13 && i != 18 && i != 23) hex += value[i];
    } else {
      throw SkpWriteError("GUID must contain 32 hex digits or use 8-4-4-4-12 notation");
    }
    const auto digit = [](char c) -> int {
      if (c >= '0' && c <= '9') return c - '0';
      if (c >= 'a' && c <= 'f') return c - 'a' + 10;
      if (c >= 'A' && c <= 'F') return c - 'A' + 10;
      return -1;
    };
    for (std::size_t i = 0; i < bytes.size(); ++i) {
      const int a = digit(hex[2 * i]), b = digit(hex[2 * i + 1]);
      if (a < 0 || b < 0) throw SkpWriteError("GUID contains a non-hex digit");
      bytes[i] = static_cast<std::uint8_t>((a << 4) | b);
    }
  }
  std::reverse(bytes.begin(), bytes.begin() + 4);
  std::reverse(bytes.begin() + 4, bytes.begin() + 6);
  std::reverse(bytes.begin() + 6, bytes.begin() + 8);
  return bytes;
}

// Renumber the u16 archive slot-reference at `pos` (within `buf`) by `shift`, preserving the
// 0x8000 class-ref tag bit if the reference carries one. Widens to the 6-byte escape form (same
// encoding ArchiveWriter::new_of_known_class/backref use, and the same `< 0x7FFF` boundary) if
// the shifted slot would land at or past 0x7FFF - see create.hpp's module docstring for why that
// boundary is exact (0x7FFF is the archive's own big-tag escape marker, and 0x8000|0x7FFF ==
// 0xFFFF is its new-class-declaration marker; neither can be reused as an ordinary slot number).
// Returns the number of bytes the field grew by (0 or 4).
std::size_t shift_ref(ByteBuffer& buf, std::size_t pos, int shift) {
  std::uint16_t u16 = read_u16_le(buf, pos);
  if (u16 == 0x7FFF) {
    std::uint32_t raw32 = blank_read_u32_le(buf, pos + 2);
    std::uint32_t tag_bit32 = raw32 & 0x80000000u;
    int new_slot32 = static_cast<int>(raw32 & 0x7FFFFFFFu) + shift;
    write_u32_at(buf, pos + 2, tag_bit32 | static_cast<std::uint32_t>(new_slot32));
    return 0;
  }
  std::uint16_t tag_bit = u16 & 0x8000;
  int slot = u16 & 0x7FFF;
  int new_slot = slot + shift;
  if (new_slot < 0x7FFF) {
    write_u16_at(buf, pos,
                 static_cast<std::uint16_t>(tag_bit | static_cast<std::uint16_t>(new_slot)));
    return 0;
  }
  std::uint32_t val = tag_bit ? (0x80000000u | static_cast<std::uint32_t>(new_slot))
                              : static_cast<std::uint32_t>(new_slot);
  ByteBuffer replacement(6);
  replacement[0] = 0xFF;
  replacement[1] = 0x7F;
  for (int i = 0; i < 4; ++i)
    replacement[2 + i] = static_cast<std::uint8_t>((val >> (8 * i)) & 0xFF);
  buf.erase(buf.begin() + static_cast<std::ptrdiff_t>(pos),
            buf.begin() + static_cast<std::ptrdiff_t>(pos + 2));
  buf.insert(buf.begin() + static_cast<std::ptrdiff_t>(pos), replacement.begin(),
             replacement.end());
  return 4;
}

int detect_image_subtype(const ByteBuffer& image_bytes) {
  static const std::uint8_t png_sig[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
  if (image_bytes.size() >= 8 && std::equal(png_sig, png_sig + 8, image_bytes.begin())) return 4;
  if (image_bytes.size() >= 3 && image_bytes[0] == 0xFF && image_bytes[1] == 0xD8 &&
      image_bytes[2] == 0xFF) {
    return 1;
  }
  if (image_bytes.size() >= 4 && ((image_bytes[0] == 0x49 && image_bytes[1] == 0x49 &&
                                   image_bytes[2] == 0x2A && image_bytes[3] == 0x00) ||
                                  (image_bytes[0] == 0x4D && image_bytes[1] == 0x4D &&
                                   image_bytes[2] == 0x00 && image_bytes[3] == 0x2A))) {
    return 3;
  }
  throw SkpWriteError(
      "unrecognized image format - only PNG, JPEG, and TIFF textures are supported "
      "(detected from the file's own magic bytes, not its extension)");
}

// ---------------------------------------------------------------------------------------------
// Small geometry/linear-algebra helpers.
// ---------------------------------------------------------------------------------------------

double det3(const std::array<std::array<double, 3>, 3>& m) {
  return m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) -
         m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) +
         m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
}

std::array<double, 3> solve3x3(const std::array<std::array<double, 3>, 3>& a,
                               const std::array<double, 3>& b) {
  double d = det3(a);
  if (std::abs(d) < 1e-9) {
    throw SkpWriteError(
        "the 3 texture-positioning points map to collinear (u, v) coordinates - "
        "cannot determine a texture mapping from them");
  }
  std::array<double, 3> cols{};
  for (int col = 0; col < 3; ++col) {
    auto ai = a;
    for (int r = 0; r < 3; ++r) ai[r][col] = b[r];
    cols[col] = det3(ai) / d;
  }
  return cols;
}

Point3 cross3(Point3 a, Point3 b) {
  return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}

Point3 normalize3(Point3 v) {
  double length = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
  if (length < 1e-9) {
    throw SkpWriteError("cannot normalize a zero-length vector");
  }
  return {v[0] / length, v[1] / length, v[2] / length};
}

// The row-major 3x3 rotation matrix for rotating by `angle` radians (right-hand rule) around
// `axis` (need not be a unit vector) - Rodrigues' rotation formula.
Matrix3x3 rotation_matrix3x3(Point3 axis, double angle) {
  double length = std::sqrt(axis[0] * axis[0] + axis[1] * axis[1] + axis[2] * axis[2]);
  if (length < 1e-9) throw SkpWriteError("rotation axis must not be the zero vector");
  double x = axis[0] / length, y = axis[1] / length, z = axis[2] / length;
  double c = std::cos(angle), s = std::sin(angle), t = 1.0 - c;
  return {
      t * x * x + c,     t * x * y - s * z, t * x * z + s * y, t * x * y + s * z, t * y * y + c,
      t * y * z - s * x, t * x * z - s * y, t * y * z + s * x, t * z * z + c,
  };
}

// Shared by every add_instance/add_group/add_group_instance overload - `matrix3x3` and
// `rotation` are alternate ways to specify the same underlying transform field, not two separate
// ones, so exactly one (or neither, for identity) may be given.
std::optional<Matrix3x3> resolve_matrix3x3(std::optional<Matrix3x3> matrix3x3,
                                           std::optional<Rotation> rotation) {
  if (matrix3x3 && rotation) {
    throw SkpWriteError(
        "pass at most one of matrix3x3/rotation - rotation is just a convenience for matrix3x3");
  }
  if (rotation) return rotation_matrix3x3(rotation->first, rotation->second);
  return matrix3x3;
}

std::optional<Matrix3x3> resolve_placement(Point3 translation, std::optional<Matrix3x3> matrix3x3,
                                           std::optional<Rotation> rotation) {
  if (rotation) {
    for (double v : rotation->first) {
      if (!std::isfinite(v)) {
        throw SkpWriteError("rotation axis and angle must contain only finite numbers");
      }
    }
    if (!std::isfinite(rotation->second)) {
      throw SkpWriteError("rotation axis and angle must contain only finite numbers");
    }
  }
  auto resolved = resolve_matrix3x3(matrix3x3, rotation);
  if (resolved) {
    for (double v : *resolved) {
      if (!std::isfinite(v)) {
        throw SkpWriteError("matrix3x3 must contain only finite numbers");
      }
    }
  }
  for (double v : translation) {
    if (!std::isfinite(v)) {
      throw SkpWriteError("translation must contain only finite numbers");
    }
  }
  return resolved;
}

void check_finite_points(const std::vector<Point3>& points, const char* label) {
  for (const auto& p : points) {
    for (double v : p) {
      if (!std::isfinite(v)) {
        throw SkpWriteError(std::string(label) + " point coordinate must be finite");
      }
    }
  }
}

void check_finite_curve(Point3 center, Point3 normal, double radius,
                        std::optional<double> start_angle = std::nullopt,
                        std::optional<double> end_angle = std::nullopt) {
  for (double v : center) {
    if (!std::isfinite(v)) {
      throw SkpWriteError("a curve centre must contain only finite numbers");
    }
  }
  for (double v : normal) {
    if (!std::isfinite(v)) {
      throw SkpWriteError("a curve normal must contain only finite numbers");
    }
  }
  if (!std::isfinite(radius)) {
    throw SkpWriteError("a curve radius must be finite");
  }
  if ((start_angle && !std::isfinite(*start_angle)) || (end_angle && !std::isfinite(*end_angle))) {
    throw SkpWriteError("arc angles must contain only finite numbers");
  }
}

// Face-plane UV basis (xr, yr) from a unit face normal - the same recipe Python's
// `_face_groups.face_uv_basis` implements, measured against the SDK (2026-09-04).
//
// U = normalize(Z × n), V = n × U. A horizontal face uses world (X, Y); a face looking
// DOWN uses (−X, +Y), the 180-degree turn of the upward basis - not the (X, −Y) mirror a
// first-edge writer produced. Z × n is discontinuous at vertical, so a tilt sine below
// 1e-3 (VERTICAL_TOLERANCE) snaps to those world axes rather than flipping with float
// noise. The face's vertex order does not enter: solving in a first-edge basis agreed
// with SketchUp only when that edge happened to run along Z × n, and turned the mapping
// 90°/180° otherwise.
constexpr double kUvVerticalTolerance = 1e-3;

std::pair<Point3, Point3> face_uv_basis(Point3 n) {
  double cx = -n[1], cy = n[0];
  double clen = std::sqrt(cx * cx + cy * cy);
  if (clen < kUvVerticalTolerance) {
    Point3 xr = n[2] >= 0 ? Point3{1.0, 0.0, 0.0} : Point3{-1.0, 0.0, 0.0};
    return {xr, Point3{0.0, 1.0, 0.0}};
  }
  Point3 xr{cx / clen, cy / clen, 0.0};
  Point3 yr{n[1] * xr[2] - n[2] * xr[1], n[2] * xr[0] - n[0] * xr[2], n[0] * xr[1] - n[1] * xr[0]};
  return {xr, yr};
}

// An arbitrary orthonormal in-plane basis (U, W) for a circle/arc's plane, given only its
// normal - pick whichever of world +Z/+X is less parallel to `normal` as a seed and
// Gram-Schmidt it against `normal` to get U, then W = normal x U.
std::pair<Point3, Point3> circle_basis(Point3 normal) {
  Point3 seed = std::abs(normal[2]) < 0.9 ? Point3{0.0, 0.0, 1.0} : Point3{1.0, 0.0, 0.0};
  double dot = seed[0] * normal[0] + seed[1] * normal[1] + seed[2] * normal[2];
  Point3 u_raw = {seed[0] - dot * normal[0], seed[1] - dot * normal[1], seed[2] - dot * normal[2]};
  Point3 u = normalize3(u_raw);
  Point3 w = normalize3(cross3(normal, u));
  return {u, w};
}

std::pair<Point3, Point3> arc_frame(Point3 normal, const std::optional<Point3>& xaxis) {
  if (xaxis) {
    for (double v : *xaxis)
      if (!std::isfinite(v)) throw SkpWriteError("arc xaxis must be finite");
    const double dot = (*xaxis)[0] * normal[0] + (*xaxis)[1] * normal[1] + (*xaxis)[2] * normal[2];
    Point3 u = normalize3({(*xaxis)[0] - dot * normal[0], (*xaxis)[1] - dot * normal[1],
                           (*xaxis)[2] - dot * normal[2]});
    return {u, normalize3(cross3(normal, u))};
  }
  return circle_basis(normal);
}

// An affine y basis may be longer, sheared or reflected relative to x. Validate
// it before creating any archive records, and do not orthogonalize it.
Point3 arc_yaxis(Point3 normal, Point3 x, Point3 fallback, const std::optional<Point3>& yaxis) {
  if (!yaxis) return fallback;
  const auto y = *yaxis;
  for (double v : y)
    if (!std::isfinite(v)) throw SkpWriteError("arc yaxis must be finite");
  const double length = std::hypot(y[0], y[1], y[2]);
  const auto cross = cross3(x, y);
  const double area = std::hypot(cross[0], cross[1], cross[2]);
  const double dot = normal[0] * y[0] + normal[1] * y[1] + normal[2] * y[2];
  if (!std::isfinite(length) || length < 1e-12 || area <= 1e-12 * length ||
      std::abs(dot) > 1e-10 * length)
    throw SkpWriteError("arc yaxis must be nonzero, in-plane and independent of xaxis");
  return y;
}

std::vector<Point3> circle_points(Point3 center, Point3 /*normal*/, double radius, int num_segments,
                                  Point3 u, Point3 w) {
  std::vector<Point3> pts;
  pts.reserve(static_cast<std::size_t>(num_segments));
  for (int i = 0; i < num_segments; ++i) {
    double angle = 2.0 * kPi * i / num_segments;
    double c = std::cos(angle), s = std::sin(angle);
    pts.push_back({center[0] + radius * (c * u[0] + s * w[0]),
                   center[1] + radius * (c * u[1] + s * w[1]),
                   center[2] + radius * (c * u[2] + s * w[2])});
  }
  return pts;
}

// The `num_segments + 1` points (both endpoints included) tracing a PARTIAL arc from
// `start_angle` to `end_angle`.
std::vector<Point3> arc_points(Point3 center, Point3 /*normal*/, double radius, int num_segments,
                               Point3 u, Point3 w, double start_angle, double end_angle) {
  std::vector<Point3> pts;
  pts.reserve(static_cast<std::size_t>(num_segments) + 1);
  for (int i = 0; i <= num_segments; ++i) {
    double angle = start_angle + (end_angle - start_angle) * i / num_segments;
    double c = std::cos(angle), s = std::sin(angle);
    pts.push_back({center[0] + radius * (c * u[0] + s * w[0]),
                   center[1] + radius * (c * u[1] + s * w[1]),
                   center[2] + radius * (c * u[2] + s * w[2])});
  }
  return pts;
}

// Fit the 3x3 UV-to-world affine matrix ground truth shows real SketchUp stores for a
// positioned texture, from exactly 3 (world point, (u, v)) correspondences.
Matrix3x3 solve_uv_matrix(const UvCorrespondence& pairs, const std::pair<Point3, Point3>& basis) {
  if (pairs.size() != 3)
    throw SkpWriteError("texture positioning needs exactly 3 (point, uv) pairs");
  const auto& u_axis = basis.first;
  const auto& w_axis = basis.second;
  std::array<std::array<double, 3>, 3> a{};
  std::array<double, 3> bx{}, by{};
  for (int i = 0; i < 3; ++i) {
    const Point3& pt = pairs[static_cast<std::size_t>(i)].first;
    const auto& uv = pairs[static_cast<std::size_t>(i)].second;
    a[static_cast<std::size_t>(i)] = {uv[0], uv[1], 1.0};
    bx[static_cast<std::size_t>(i)] = pt[0] * u_axis[0] + pt[1] * u_axis[1] + pt[2] * u_axis[2];
    by[static_cast<std::size_t>(i)] = pt[0] * w_axis[0] + pt[1] * w_axis[1] + pt[2] * w_axis[2];
  }
  auto col_x = solve3x3(a, bx);
  auto col_y = solve3x3(a, by);
  double a0 = col_x[0], c0 = col_x[1], e0 = col_x[2];
  double b0 = col_y[0], d0 = col_y[1], f0 = col_y[2];
  return {a0, b0, 0.0, c0, d0, 0.0, e0, f0, 1.0};
}

Matrix3x3 uv_matrix_for_face(const UvCorrespondence& pairs, Point3 normal) {
  return solve_uv_matrix(pairs, face_uv_basis(normal));
}

double polygon_span(const std::vector<Point3>& points) {
  double span = 0.0;
  for (int i = 0; i < 3; ++i) {
    double mn = points[0][static_cast<std::size_t>(i)];
    double mx = mn;
    for (const auto& p : points) {
      mn = std::min(mn, p[static_cast<std::size_t>(i)]);
      mx = std::max(mx, p[static_cast<std::size_t>(i)]);
    }
    span = std::max(span, mx - mn);
  }
  return span;
}

struct PlaneResult {
  double nx, ny, nz, d;
};

// Newell's method: sums a cross-product-like term over every edge rather than reading the
// normal off just the first 3 points - correct for concave polygons too, as long as the
// polygon is planar and simple.
PlaneResult newell_normal(const std::vector<Point3>& points) {
  std::size_t n = points.size();
  double nx = 0, ny = 0, nz = 0;
  for (std::size_t i = 0; i < n; ++i) {
    const auto& p0 = points[i];
    const auto& p1 = points[(i + 1) % n];
    nx += (p0[1] - p1[1]) * (p0[2] + p1[2]);
    ny += (p0[2] - p1[2]) * (p0[0] + p1[0]);
    nz += (p0[0] - p1[0]) * (p0[1] + p1[1]);
  }
  double length = std::sqrt(nx * nx + ny * ny + nz * nz);
  if (length < 1e-9)
    throw SkpWriteError("face points are collinear or degenerate; cannot compute a plane");
  nx /= length;
  ny /= length;
  nz /= length;
  double cx = 0, cy = 0, cz = 0;
  for (const auto& p : points) {
    cx += p[0];
    cy += p[1];
    cz += p[2];
  }
  cx /= static_cast<double>(n);
  cy /= static_cast<double>(n);
  cz /= static_cast<double>(n);
  double d = nx * cx + ny * cy + nz * cz;
  return {nx, ny, nz, d};
}

// Every point must actually lie on the fitted plane - tolerance scales with the face's own size.
PlaneResult plane_from_polygon(const std::vector<Point3>& points) {
  PlaneResult pr = newell_normal(points);
  double tol = std::max(polygon_span(points), 1.0) * 1e-6;
  for (const auto& p : points) {
    double dist = pr.nx * p[0] + pr.ny * p[1] + pr.nz * p[2] - pr.d;
    if (std::abs(dist) > tol) {
      throw SkpWriteError(
          "face points are not coplanar - openskp::create only supports planar faces "
          "(pass auto_triangulate=true in FaceOptions to fan-split a non-planar polygon instead)");
    }
  }
  return pr;
}

// `hole` in the order SketchUp saves it: reversed when its Newell normal points the same way as
// `normal`, the outer boundary's.
std::vector<Point3> wound_opposite(std::vector<Point3> hole, const Point3& normal) {
  const std::size_t n = hole.size();
  double hx = 0, hy = 0, hz = 0;
  for (std::size_t i = 0; i < n; ++i) {
    const Point3& p0 = hole[i];
    const Point3& p1 = hole[(i + 1) % n];
    hx += (p0[1] - p1[1]) * (p0[2] + p1[2]);
    hy += (p0[2] - p1[2]) * (p0[0] + p1[0]);
    hz += (p0[0] - p1[0]) * (p0[1] + p1[1]);
  }
  if (hx * normal[0] + hy * normal[1] + hz * normal[2] > 0) std::reverse(hole.begin(), hole.end());
  return hole;
}

// Same fit/tolerance as plane_from_polygon, but returns a bool for "not coplanar" instead of
// raising - used by add_face's auto_triangulate to decide whether fan-triangulation is needed.
// Still raises for a collinear/degenerate input.
bool is_coplanar(const std::vector<Point3>& points) {
  PlaneResult pr = newell_normal(points);
  double tol = std::max(polygon_span(points), 1.0) * 1e-6;
  for (const auto& p : points) {
    if (std::abs(pr.nx * p[0] + pr.ny * p[1] + pr.nz * p[2] - pr.d) > tol) return false;
  }
  return true;
}

}  // namespace

// ---------------------------------------------------------------------------------------------
// ArchiveWriter - write-side mirror of legacy._Archive's slot/class-ref bookkeeping.
// Kept in `openskp::detail` (not the anonymous namespace) so external-linkage `::Impl` structs
// holding `ArchiveWriter` members do not trigger GCC `-Wsubobject-linkage` in unity builds.
// ---------------------------------------------------------------------------------------------

// Curve parameters shared by every edge a circle/arc's chain declares - see
// ArchiveWriter::write_arc_curve.
struct ArcCurveParams {
  Point3 center;
  Point3 normal;
  Point3 xaxis;
  double start_angle;
  double end_angle;
  double radius;
  int num_segments;
  Point3 yaxis;
};

using EdgeRegistry = std::map<std::pair<int, int>, std::pair<int, int>>;

namespace {

void validate_attribute_value(const AttributeValue& v, int depth = 0) {
  if (depth > 64) throw SkpWriteError("attribute array nesting exceeds maximum depth");
  if (const auto* sv = std::get_if<std::string>(&v)) {
    const auto enc = utf8_to_utf16(*sv);
    if (enc.size() >= 0xFFFFFFFFu) throw SkpWriteError("string too long to encode");
  } else if (const auto* dv = std::get_if<double>(&v)) {
    if (!std::isfinite(*dv)) throw SkpWriteError("attribute double must be finite");
  } else if (const auto* fv = std::get_if<AttributeFloat>(&v)) {
    if (!std::isfinite(fv->value)) throw SkpWriteError("attribute float must be finite");
  } else if (const auto* lv = std::get_if<AttributeLength>(&v)) {
    if (!std::isfinite(lv->value)) throw SkpWriteError("attribute Length must be finite");
  } else if (const auto* pt = std::get_if<AttributePoint3d>(&v)) {
    for (double c : pt->coords)
      if (!std::isfinite(c)) throw SkpWriteError("attribute Point3d must be finite");
  } else if (const auto* vec = std::get_if<AttributeVector3d>(&v)) {
    for (double c : vec->coords)
      if (!std::isfinite(c)) throw SkpWriteError("attribute Vector3d must be finite");
  } else if (const auto* arr = std::get_if<AttributeArray>(&v)) {
    for (const auto& item : arr->items) validate_attribute_value(item, depth + 1);
  }
}

void validate_ordered_attribute_dicts(const OrderedAttributeDictList& dicts) {
  for (const auto& d : dicts) {
    const auto nenc = utf8_to_utf16(d.name);
    if (nenc.size() >= 0xFFFFFFFFu) throw SkpWriteError("string too long to encode");
    for (const auto& [k, val] : d.entries) {
      if (k.empty()) throw SkpWriteError("attribute key must not be empty");
      const auto kenc = utf8_to_utf16(k);
      if (kenc.size() >= 0xFFFFFFFFu) throw SkpWriteError("string too long to encode");
      validate_attribute_value(val);
    }
  }
}

OrderedAttributeDict to_ordered_dict(const std::string& name, const AttributeDict& entries) {
  OrderedAttributeDict out{name, {}};
  out.entries.reserve(entries.size());
  for (const auto& kv : entries) out.entries.emplace_back(kv.first, kv.second);
  return out;
}

OrderedAttributeDictList to_ordered_dicts(const AttributeDictList& attribute_dicts) {
  OrderedAttributeDictList out;
  out.reserve(attribute_dicts.size());
  for (const auto& [dname, dentries] : attribute_dicts) {
    out.push_back(to_ordered_dict(dname, dentries));
  }
  return out;
}

OrderedAttributeDictList named_dicts(const std::map<std::string, AttributeDict>& dictionaries) {
  OrderedAttributeDictList dicts;
  dicts.reserve(dictionaries.size());
  for (const auto& kv : dictionaries) dicts.push_back(to_ordered_dict(kv.first, kv.second));
  validate_ordered_attribute_dicts(dicts);
  return dicts;
}

OrderedAttributeDictList resolve_attribute_dicts(
    const AttributeDict& attributes, const std::string& name,
    const AttributeDictList& attribute_dicts,
    const OrderedAttributeDictList& ordered_attribute_dicts = {}) {
  if (!ordered_attribute_dicts.empty()) {
    if (!attributes.empty() || !attribute_dicts.empty()) {
      throw SkpWriteError(
          "pass either attributes/attribute_dict_name, attribute_dicts, or "
          "ordered_attribute_dicts");
    }
    validate_ordered_attribute_dicts(ordered_attribute_dicts);
    return ordered_attribute_dicts;
  }
  if (!attributes.empty() && !attribute_dicts.empty()) {
    throw SkpWriteError("pass either attributes/attribute_dict_name or attribute_dicts, not both");
  }
  OrderedAttributeDictList out = !attributes.empty()
                                     ? OrderedAttributeDictList{to_ordered_dict(name, attributes)}
                                     : to_ordered_dicts(attribute_dicts);
  validate_ordered_attribute_dicts(out);
  return out;
}

OrderedAttributeDictList named_dicts(const std::map<std::string, AttributeDict>& dictionaries,
                                     const AttributeDict& attributes, const std::string& name,
                                     const AttributeDictList& attribute_dicts = {},
                                     const OrderedAttributeDictList& ordered_attribute_dicts = {}) {
  if (!ordered_attribute_dicts.empty()) {
    if (!attributes.empty() || !dictionaries.empty() || !attribute_dicts.empty()) {
      throw SkpWriteError(
          "pass either attributes/attribute_dict_name, attribute_dicts, or "
          "ordered_attribute_dicts");
    }
    validate_ordered_attribute_dicts(ordered_attribute_dicts);
    return ordered_attribute_dicts;
  }
  if (!attribute_dicts.empty()) {
    if (!attributes.empty() || !dictionaries.empty()) {
      throw SkpWriteError(
          "pass either attributes/attribute_dict_name or attribute_dicts, not both");
    }
    OrderedAttributeDictList out = to_ordered_dicts(attribute_dicts);
    validate_ordered_attribute_dicts(out);
    return out;
  }
  if (!dictionaries.empty()) return named_dicts(dictionaries);
  OrderedAttributeDictList dicts;
  if (!attributes.empty()) dicts.push_back(to_ordered_dict(name, attributes));
  validate_ordered_attribute_dicts(dicts);
  return dicts;
}

OrderedAttributeDictList guide_dicts(const GuideOptions& options) {
  return named_dicts(options.dictionaries, options.attributes, options.attribute_dict_name,
                     options.attribute_dicts, options.ordered_attribute_dicts);
}

}  // namespace

struct EdgeChainResult {
  std::vector<int> edge_slots;
  std::vector<int> edge_senses;
  int new_entities = 0;
};

struct PersistentIds {
  std::map<std::string, std::uint64_t> pending;
  std::map<Point3, std::uint64_t> vertices;
  std::map<std::pair<Point3, Point3>, std::uint64_t> edges;
  std::set<std::uint64_t> used;
  std::uint64_t reserved_end{};

  void validate(std::uint64_t id) const {
    if (id && (!reserved_end || id >= reserved_end))
      throw SkpWriteError("persistent ID " + std::to_string(id) +
                          " must be below next_persistent_id (" + std::to_string(reserved_end) +
                          "), which must be set first");
  }
};

class ArchiveWriter {
 public:
  int next_slot;
  std::map<std::string, int> class_slot;
  std::uint64_t next_pid;
  int attr_container_slot;
  int attribute_named_slot;
  int ccamera_slot;
  const ByteBuffer* dim_font_payload;
  std::shared_ptr<PersistentIds> identities = std::make_shared<PersistentIds>();
  std::string current_class;
  ByteBuffer buf;

  std::optional<int> dim_font_slot;

  explicit ArchiveWriter(int next_slot_, std::map<std::string, int> class_slot_ = {},
                         std::uint64_t next_pid_ = 1, int attr_container_slot_ = 0,
                         int attribute_named_slot_ = 0, int ccamera_slot_ = 0,
                         const ByteBuffer* dim_font_payload_ = nullptr)
      : next_slot(next_slot_),
        class_slot(std::move(class_slot_)),
        next_pid(next_pid_),
        attr_container_slot(attr_container_slot_ ? attr_container_slot_
                                                 : blank_doc().attr_container_slot),
        attribute_named_slot(attribute_named_slot_ ? attribute_named_slot_
                                                   : blank_doc().attribute_named_slot),
        ccamera_slot(ccamera_slot_ ? ccamera_slot_ : blank_doc().ccamera_slot),
        dim_font_payload(dim_font_payload_) {}

  int alloc() { return next_slot++; }

  std::uint64_t alloc_pid() {
    if (next_pid >= static_cast<std::uint64_t>(std::numeric_limits<EntityId>::max()))
      throw SkpWriteError("persistent ID space exhausted");
    return next_pid++;
  }

  // Declares (on first use) or short-class-refs (on repeat use) `class_name`, and always
  // allocates a fresh object slot for the value that follows. `slot == 0x7FFF` is deliberately
  // excluded from the short form (0x8000 | 0x7FFF == 0xFFFF, the new-class-declaration marker) -
  // see create.hpp's module docstring.
  int new_of_known_class(const std::string& class_name, std::optional<int> schema = std::nullopt) {
    current_class = class_name;
    auto it = class_slot.find(class_name);
    if (it == class_slot.end()) {
      if (!schema) throw SkpWriteError(class_name + " not yet declared and no schema given");
      append_u16(buf, 0xFFFF);
      append_u16(buf, static_cast<std::uint32_t>(*schema));
      append_u16(buf, static_cast<std::uint32_t>(class_name.size()));
      buf.insert(buf.end(), class_name.begin(), class_name.end());
      class_slot[class_name] = alloc();
      return alloc();
    }
    int slot = it->second;
    if (slot < 0x7FFF) {
      append_u16(buf, 0x8000u | static_cast<std::uint32_t>(slot));
    } else {
      append_u16(buf, 0x7FFF);
      append_u32(buf, 0x80000000u | static_cast<std::uint32_t>(slot));
    }
    return alloc();
  }

  void write_null() { append_u16(buf, 0); }

  // Same 0x7FFF exclusion as new_of_known_class, for the plain (no class-ref bit) case.
  void backref(int slot) {
    if (slot < 0x7FFF) {
      append_u16(buf, static_cast<std::uint32_t>(slot));
    } else {
      append_u16(buf, 0x7FFF);
      append_u32(buf, static_cast<std::uint32_t>(slot));
    }
  }

  ByteBuffer encode_pid(std::uint64_t pid) {
    std::uint8_t mask = 0;
    ByteBuffer pid_bytes;
    for (int bit = 0; bit < 8; ++bit) {
      std::uint8_t byte_val = static_cast<std::uint8_t>((pid >> (8 * bit)) & 0xFF);
      if (byte_val) {
        mask = static_cast<std::uint8_t>(mask | (1u << bit));
        pid_bytes.push_back(byte_val);
      }
    }
    ByteBuffer out;
    out.push_back(mask);
    out.insert(out.end(), pid_bytes.begin(), pid_bytes.end());
    return out;
  }

  std::uint64_t entity_pid(const std::string& name, std::optional<std::uint64_t> explicit_id) {
    if (explicit_id) return *explicit_id;  // structural records carry zero
    auto it = identities->pending.find(name);
    const auto id = it == identities->pending.end() || it->second == 0 ? alloc_pid() : it->second;
    if (it != identities->pending.end()) identities->pending.erase(it);
    if (!identities->used.insert(id).second) throw SkpWriteError("duplicate persistent ID");
    next_pid = std::max(next_pid, id + 1);
    return id;
  }

  void preamble(std::optional<std::uint64_t> pid = std::nullopt, bool real_attrs = false) {
    const auto entity_class = current_class;
    if (real_attrs) {
      // Ground truth: CComponentDefinition and CComponentInstance both reference a real (but
      // childless) CAttributeContainer here instead of the null pointer every other entity uses.
      append_u16(buf, 0x8000u | static_cast<std::uint32_t>(attr_container_slot));
      alloc();  // a class-ref always allocates a new object slot, even a bookkeeping-only one
      append_bytes(buf, reinterpret_cast<const std::uint8_t*>("\0\0\0"), 3);
      append_u16(buf, 0);  // empty children-list terminator
    } else {
      write_null();  // no CAttributeContainer
    }
    std::uint64_t p = entity_pid(entity_class, pid);
    auto enc = encode_pid(p);
    buf.insert(buf.end(), enc.begin(), enc.end());
  }

  void write_face_texture_coords(std::optional<Matrix3x3> front_matrix,
                                 std::optional<Matrix3x3> back_matrix);
  void write_attribute_value(const AttributeValue& value);
  void write_attribute_dict(const std::string& dict_name,
                            const std::vector<OrderedAttributeEntry>& entries);

  // Like preamble(real_attrs=true), but the attribute container's children list holds real
  // content instead of closing immediately: an optional CFaceTextureCoords followed by zero or
  // more named CAttributeNamed dictionaries.
  void preamble_with_real_attrs(std::optional<Matrix3x3> front_matrix,
                                std::optional<Matrix3x3> back_matrix,
                                const OrderedAttributeDictList& attribute_dicts,
                                std::optional<std::uint64_t> pid = std::nullopt) {
    const auto entity_class = current_class;
    append_u16(buf, 0x8000u | static_cast<std::uint32_t>(attr_container_slot));
    alloc();
    append_bytes(buf, reinterpret_cast<const std::uint8_t*>("\0\0\0"), 3);
    for (const auto& dict : attribute_dicts) write_attribute_dict(dict.name, dict.entries);
    if (front_matrix || back_matrix) write_face_texture_coords(front_matrix, back_matrix);
    write_null();  // children-list terminator
    std::uint64_t p = entity_pid(entity_class, pid);
    auto enc = encode_pid(p);
    buf.insert(buf.end(), enc.begin(), enc.end());
  }

  // Guides follow the edge/face pattern: a real attribute container only when there is something
  // to put in it.
  void guide_preamble(const OrderedAttributeDictList& dicts) {
    if (dicts.empty())
      preamble();
    else
      preamble_with_real_attrs(std::nullopt, std::nullopt, dicts);
  }

  void drawbase(int mat = 0, int layer = 0, bool hidden = false, bool soft = false,
                bool smooth = false, bool locked = false, bool casts_shadows = true,
                bool receives_shadows = true) {
    ByteBuffer b(10, 0);
    write_u16_at(b, 0, static_cast<std::uint16_t>(mat));
    b[2] = hidden ? 1 : 0;
    // Bytes 3–4 are casts_shadows / receives_shadows. SketchUp defaults both on; zeroing them
    // is a valid "don't cast/receive" state (and the previous "must be 1,1" padding).
    b[3] = casts_shadows ? 1 : 0;
    b[4] = receives_shadows ? 1 : 0;
    b[5] = soft ? 1 : 0;
    b[6] = smooth ? 1 : 0;
    b[7] = locked ? 1 : 0;
    write_u16_at(b, 8, static_cast<std::uint16_t>(layer));
    buf.insert(buf.end(), b.begin(), b.end());
  }

  int write_vertex(Point3 point) {
    auto id = identities->vertices.find(point);
    if (id != identities->vertices.end()) identities->pending["CVertex"] = id->second;
    int slot = new_of_known_class("CVertex", 0);
    preamble();
    append_f64(buf, point[0]);
    append_f64(buf, point[1]);
    append_f64(buf, point[2]);
    return slot;
  }

  // Write one CArcCurve record and return its slot - the shared geometric-parameter object a
  // circle/arc's straight CEdge segments each carry a backref to. `xaxis` is the arc's own fixed
  // 0-angle reference direction (a unit vector times radius); start_angle/end_angle are offsets
  // from it. The last three doubles preserve the affine y-axis vector independently.
  int write_arc_curve(Point3 center, Point3 normal, Point3 xaxis, double start_angle,
                      double end_angle, double /*radius*/, int num_segments, Point3 yaxis) {
    if (num_segments < 0 || num_segments > 0xFF) {
      throw SkpWriteError("num_segments must be between 0 and 255, got " +
                          std::to_string(num_segments));
    }
    int slot = new_of_known_class("CArcCurve", kArcCurveSchema);
    preamble();
    buf.push_back(0);
    buf.push_back(static_cast<std::uint8_t>(num_segments));
    append_bytes(buf, reinterpret_cast<const std::uint8_t*>("\0\0\0"), 3);
    const double vals[14] = {center[0], center[1], center[2], normal[0], normal[1],
                             normal[2], xaxis[0],  xaxis[1],  xaxis[2],  start_angle,
                             end_angle, yaxis[0],  yaxis[1],  yaxis[2]};
    for (double v : vals) append_f64(buf, v);
    return slot;
  }

  // Write one CCurve record and return its slot - a freeform polyline curve grouping, as opposed
  // to CArcCurve's arc geometry. Ground truth: a constant 1-byte type tag followed by the edge
  // count as a u32.
  int write_curve(int num_edges) {
    int slot = new_of_known_class("CCurve", kCCurveSchema);
    preamble();
    buf.push_back(1);
    append_u32(buf, static_cast<std::uint32_t>(num_edges));
    return slot;
  }

  // MFC CArchive CString: <ff fe ff> Unicode marker, then the UTF-16 length the way MFC's
  // AfxWriteStringLength writes it (u8 below 0xFF; else ff + u16 below 0xFFFE; else ff ffff +
  // u32), which is what the reader's utf16() and SketchUp both decode. Attribute values such
  // as plugin JSON routinely run far past 255 units.
  void write_str(const std::string& s) {
    std::u16string encoded = utf8_to_utf16(s);
    std::size_t n = encoded.size();
    if (n >= 0xFFFFFFFFu) throw SkpWriteError("string too long to encode");
    buf.push_back(0xFF);
    buf.push_back(0xFE);
    buf.push_back(0xFF);
    if (n < 0xFF) {
      buf.push_back(static_cast<std::uint8_t>(n));
    } else if (n < 0xFFFE) {
      buf.push_back(0xFF);
      append_u16(buf, static_cast<std::uint32_t>(n));
    } else {
      buf.push_back(0xFF);
      append_u16(buf, 0xFFFFu);
      append_u32(buf, static_cast<std::uint32_t>(n));
    }
    for (char16_t c : encoded) {
      buf.push_back(static_cast<std::uint8_t>(c & 0xFF));
      buf.push_back(static_cast<std::uint8_t>((c >> 8) & 0xFF));
    }
  }

  // Write the first dimension/text's CSkFont record inline, or back-ref the one already written
  // earlier in this file - shared 1-per-file state, same as create.py's own `_dim_font_slot`.
  void write_dim_font_ref() {
    if (!dim_font_slot) {
      dim_font_slot = new_of_known_class("CSkFont", kSkFontSchema);
      if (dim_font_payload) {
        buf.insert(buf.end(), dim_font_payload->begin(), dim_font_payload->end());
      } else {
        const ByteBuffer fallback = pack_skfont_body();
        buf.insert(buf.end(), fallback.begin(), fallback.end());
      }
    } else {
      backref(*dim_font_slot);
    }
  }

  // Add a FREE linear dimension between two explicit points (inches, world space). `offset` is
  // the dimension line's offset from the measured segment, in inches (signed).
  //
  // The record layout is the byte-exact one the real SketchUp SDK writes for free dimensions
  // (generated via SketchUpAPI and harvested - see docs/dimension-record-notes.md): connection
  // type 1 with the point stored inline in each connection block and null object refs. Free
  // dimensions render in any orientation; anchored (type 2) dimensions are a future refinement.
  //
  // `measure_axis` (with an offset vector) is the direction the dimension measures along, as
  // SketchUp's X/Y/Z dimensions do: it becomes the frame X axis, which the plane-X constraint
  // makes the measured direction, so the line runs that way and shows the span's component.
  static std::tuple<Point3, Point3, double> prepare_dimension(
      Point3 p1, Point3 p2, double offset, std::optional<Point3> offset_vector = std::nullopt,
      std::optional<Point3> measure_axis = std::nullopt) {
    for (int i = 0; i < 3; ++i) {
      if (!std::isfinite(p1[i]) || !std::isfinite(p2[i]))
        throw SkpWriteError("add_dimension coordinates must be finite");
    }
    if (p1 == p2) throw SkpWriteError("add_dimension endpoints coincide");
    if (measure_axis && !offset_vector)
      throw SkpWriteError("add_dimension measure axis needs an offset vector");
    Point3 normal{0, 0, 1}, xaxis{1, 0, 0};
    if (offset_vector) {
      Point3 span{};
      for (int i = 0; i < 3; ++i) {
        if (!std::isfinite((*offset_vector)[i]))
          throw SkpWriteError("add_dimension coordinates must be finite");
        span[i] = p2[i] - p1[i];
      }
      xaxis = span;
      if (measure_axis) {
        for (double v : *measure_axis)
          if (!std::isfinite(v)) throw SkpWriteError("add_dimension measure axis must be finite");
        xaxis = *measure_axis;
      }
      const double length = std::hypot(xaxis[0], xaxis[1], xaxis[2]);
      if (!std::isfinite(length) || length == 0)
        throw SkpWriteError(measure_axis
                                ? "add_dimension measure axis must be nonzero"
                                : "add_dimension segment length must be finite and nonzero");
      for (double& v : xaxis) v /= length;
      if (measure_axis && span[0] * xaxis[0] + span[1] * xaxis[1] + span[2] * xaxis[2] == 0)
        throw SkpWriteError("add_dimension measured length along the axis is zero");
      // Only the component perpendicular to the measured segment places the line.
      normal = cross3(xaxis, *offset_vector);
      offset = std::hypot(normal[0], normal[1], normal[2]);
      if (!std::isfinite(offset)) throw SkpWriteError("add_dimension offset must be finite");
      if (offset > 0) {
        for (double& v : normal) v /= offset;
      } else {
        // A stable plane is still needed when the dimension line has zero offset.
        const Point3 seed = std::abs(xaxis[2]) < 0.9 ? Point3{0, 0, 1} : Point3{0, 1, 0};
        normal = normalize3(cross3(xaxis, seed));
      }
    } else if (!std::isfinite(offset)) {
      throw SkpWriteError("add_dimension offset must be finite");
    }
    return {normal, xaxis, offset};
  }

  void write_dimension(Point3 p1, Point3 p2, double offset,
                       std::optional<Point3> offset_vector = std::nullopt,
                       const DimensionOptions& options = {}) {
    auto [normal, xaxis, resolved_offset] =
        prepare_dimension(p1, p2, offset, offset_vector, options.measure_axis);
    offset = resolved_offset;
    new_of_known_class("CDimensionLinear", kDimensionLinearSchema);
    preamble();
    drawbase(0, options.layer.value_or(0), options.hidden);
    write_str(options.text);  // empty = auto-computed measurement text
    write_dim_font_ref();
    // connection 1: [u8 0][u32 0][u32 type=1][u32 4][point A], null ref
    append_zeros(buf, 5);
    append_u32(buf, 1);
    append_u32(buf, 4);
    append_f64(buf, p1[0]);
    append_f64(buf, p1[1]);
    append_f64(buf, p1[2]);
    append_u16(buf, 0);
    // connection 2: [u16 0][f64 0][u32 type=1][u32 4][point B], null ref
    append_zeros(buf, 10);
    append_u32(buf, 1);
    append_u32(buf, 4);
    append_f64(buf, p2[0]);
    append_f64(buf, p2[1]);
    append_f64(buf, p2[2]);
    append_u16(buf, 0);
    // placement block: SDK free-dimension defaults + our offset
    append_zeros(buf, 2);
    append_f64(buf, 0.0);
    for (double v : normal) append_f64(buf, v);
    for (double v : xaxis) append_f64(buf, v);
    // Constrain to the plane X axis: the signed side is encoded by its normal.
    append_u32(buf, offset_vector ? 1 : 0);
    append_f64(buf, offset);
    append_f64(buf, 0.0);
    append_u32(buf, 1);
  }

  // Add a leader text (SketchUp's Text tool) anchored at `point` (inches, world space), with the
  // label floating at `point + leader` and a leader line joining them.
  //
  // The record mirrors human-drawn leader texts harvested from real files (the SDK's own create
  // only produces SCREEN texts - its two 0.5 doubles are screen fractions): screen slot zeroed,
  // the free-connection block dimensions use ([u32 1][u32 4][point3d]), the label's world
  // position in the placement tail, and leader type 2 (pushpin) before the arrow delimiter.
  static Point3 prepare_text(const std::string& text, Point3 point, Point3 leader,
                             const TextOptions& options) {
    const std::u16string encoded = utf8_to_utf16(text);
    if (encoded.size() >= 0xFFFFFFFFu) throw SkpWriteError("string too long to encode");
    for (int i = 0; i < 3; ++i) {
      if (!std::isfinite(point[i]) || !std::isfinite(leader[i]))
        throw SkpWriteError("add_text coordinates must be finite");
    }
    if (options.leader_type < 0 || options.leader_type > 2 || options.arrow_type < 0 ||
        options.arrow_type > 4)
      throw SkpWriteError("add_text invalid leader or arrow type");
    if (options.screen_position)
      for (double value : *options.screen_position)
        if (!std::isfinite(value) || value < 0 || value > 1)
          throw SkpWriteError("add_text screen position must be between zero and one");
    return leader;
  }

  void write_text(const std::string& text, Point3 point, Point3 leader,
                  const TextOptions& options) {
    const Point3 label = prepare_text(text, point, leader, options);
    new_of_known_class("CText", kTextSchema);
    preamble();
    drawbase(0, options.layer.value_or(0), options.hidden);
    write_dim_font_ref();
    const auto screen = options.screen_position.value_or(std::array<double, 2>{0, 0});
    for (double value : screen) append_f64(buf, value);
    append_u32(buf, 1);
    append_u32(buf, 4);
    for (double value : point) append_f64(buf, value);
    buf.insert(buf.end(), 12, 0);
    for (double value : label) append_f64(buf, value);
    buf.insert(buf.end(), 16, 0);
    append_f64(buf, 1.0);
    // Native type 0 is screen text. A leaderless owner-local label must remain
    // type 2 with its independent display flag cleared, preserving both points.
    const int leader_type =
        options.screen_position ? 0 : (options.leader_type == 0 ? 2 : options.leader_type);
    const bool display_leader =
        options.display_leader && (options.screen_position || options.leader_type != 0);
    append_u32(buf, leader_type);
    append_u32(buf, 1);
    append_u16(buf, 1);
    append_u32(buf, options.arrow_type);
    buf.push_back(display_leader ? 1 : 0);
    write_str(text);
    buf.insert(buf.end(), 5, 0);
  }

  // Add a construction/guide line (SketchUp's Construction Line tool). Pass exactly one of
  // `point2` (a bounded segment between `point` and `point2`) or `direction` (an unbounded guide
  // line through `point`).
  //
  // Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against both a v2020-downgrade save
  // and a genuinely v17-native save): the record stores a point + normalized direction + two
  // signed distance parameters along that direction marking the visible segment's start/end. An
  // unbounded direction is written as the real +/-1e30 sentinel SketchUp itself uses.
  static std::tuple<double, double, double, double, double> resolve_construction_line_params(
      Point3 point, std::optional<Point3> point2, std::optional<Point3> direction) {
    for (double v : point)
      if (!std::isfinite(v)) throw SkpWriteError("construction line must be finite");
    if (point2.has_value() == direction.has_value()) {
      throw SkpWriteError("add_construction_line: pass exactly one of point2 or direction");
    }
    if (point2) {
      for (double v : *point2)
        if (!std::isfinite(v)) throw SkpWriteError("construction line must be finite");
      double dx = (*point2)[0] - point[0];
      double dy = (*point2)[1] - point[1];
      double dz = (*point2)[2] - point[2];
      double length = std::hypot(dx, dy, dz);
      if (!std::isfinite(length) || length == 0.0)
        throw SkpWriteError("add_construction_line: point and point2 coincide");
      return {dx / length, dy / length, dz / length, 0.0, length};
    }
    const Point3& d = *direction;
    for (double v : d)
      if (!std::isfinite(v)) throw SkpWriteError("construction line must be finite");
    double dlen = std::hypot(d[0], d[1], d[2]);
    if (!std::isfinite(dlen) || dlen == 0.0)
      throw SkpWriteError("add_construction_line: direction must be finite and nonzero");
    return {d[0] / dlen, d[1] / dlen, d[2] / dlen, -kClineInfinite, kClineInfinite};
  }

  void write_construction_line(Point3 point, std::optional<Point3> point2 = std::nullopt,
                               std::optional<Point3> direction = std::nullopt,
                               const GuideOptions& options = {}) {
    auto [dx, dy, dz, start_param, end_param] =
        resolve_construction_line_params(point, point2, direction);
    const OrderedAttributeDictList dicts = guide_dicts(options);
    new_of_known_class("CConstructionLine", kConstructionLineSchema);
    guide_preamble(dicts);
    drawbase(0, options.layer.value_or(0), options.hidden);
    for (double v : {point[0], point[1], point[2], dx, dy, dz, start_param, end_param})
      append_f64(buf, v);
    append_zeros(buf, 4);  // trailer
  }

  // Add a construction/guide point (SketchUp's Construction Point tool) at `position` (inches,
  // world space).
  //
  // Ground truth (real SketchUp 2025, SDK/Ruby cross-checked): a second, always-zero 3-double
  // block and a trailing zero byte follow the position - reserved/unused, written as zero to
  // match every real-file sample seen.
  static void validate_construction_point(Point3 position) {
    for (double v : position)
      if (!std::isfinite(v)) throw SkpWriteError("construction point must be finite");
  }

  void write_construction_point(Point3 position, const GuideOptions& options = {}) {
    validate_construction_point(position);
    const OrderedAttributeDictList dicts = guide_dicts(options);
    new_of_known_class("CConstructionPoint", kConstructionPointSchema);
    guide_preamble(dicts);
    drawbase(0, options.layer.value_or(0), options.hidden);
    for (double v : {position[0], position[1], position[2], 0.0, 0.0, 0.0}) append_f64(buf, v);
    append_zeros(buf, 1);
  }

  // Add a section plane (SketchUp's Section Plane tool) through `point` with the given `normal`
  // (need not be unit length), matching Entities#add_section_plane([point, normal]).
  //
  // Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against a genuinely v17-native
  // save): the record is preamble + drawbase + the plane as 4 doubles (a, b, c, d) satisfying
  // a*x + b*y + c*z + d = 0 for every point on the plane - the same implicit form
  // Sketchup::SectionPlane#get_plane returns (normal normalized, d = -(normal . point)). A
  // name/short-label pair can follow on v18+ saves per the reader (legacy.cpp's
  // read_section_plane) - omitted here since this writer only ever produces v17-tagged files,
  // same scope as write_dimension/write_text/write_construction_line.
  void write_section_plane(Point3 point, Point3 normal, const SectionPlaneOptions& options = {}) {
    double nlen = std::sqrt(normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]);
    if (nlen == 0.0) throw SkpWriteError("add_section_plane: normal must be nonzero");
    double a = normal[0] / nlen, b = normal[1] / nlen, c = normal[2] / nlen;
    double d = -(a * point[0] + b * point[1] + c * point[2]);
    new_of_known_class("CSectionPlane", kSectionPlaneSchema);
    preamble();
    drawbase(0, options.layer.value_or(0), options.hidden, false, false, options.locked);
    append_f64(buf, a);
    append_f64(buf, b);
    append_f64(buf, c);
    append_f64(buf, d);
  }

  int write_material(const std::string& name, Color4 rgba,
                     std::optional<double> opacity = std::nullopt,
                     const OrderedAttributeDictList& attribute_dicts = {}) {
    if (opacity.has_value() && !std::isfinite(*opacity)) {
      throw SkpWriteError("material opacity must be finite");
    }
    int slot = new_of_known_class("CMaterial", kMaterialSchema);
    if (!attribute_dicts.empty()) {
      preamble_with_real_attrs(std::nullopt, std::nullopt, attribute_dicts);
    } else {
      preamble();
    }
    write_str(name);
    append_u16(buf, 0);  // texflag: solid color, no texture
    buf.insert(buf.end(), rgba.begin(), rgba.end());
    write_str("");  // texture path (empty - no texture)
    buf.insert(buf.end(), 8, 0);
    // Stored TRANSPARENCY (0 = opaque); see write_textured_material.
    append_f64(buf, opacity.has_value() ? 1.0 - *opacity : 1.0);
    buf.push_back(opacity.has_value() ? 1 : 0);  // use_opacity gates it
    return slot;
  }

  static Color4 average_texture_rgba(const ByteBuffer& image_bytes, int subtype) {
    if (subtype != 1 && subtype != 4) return {255, 255, 255, 255};
    const auto decoded = decode_texture_rgba(image_bytes);
    if (!decoded || decoded->width <= 0 || decoded->height <= 0 || !decoded->pixels) {
      return {255, 255, 255, 255};
    }
    const std::uint64_t count =
        static_cast<std::uint64_t>(decoded->width) * static_cast<std::uint64_t>(decoded->height);
    const unsigned char* px = decoded->pixels.get();
    std::uint64_t sr = 0, sg = 0, sb = 0, sa = 0;
    const std::size_t total_bytes = static_cast<std::size_t>(count) * 4u;
    for (std::size_t i = 0; i < total_bytes; i += 4u) {
      sr += px[i];
      sg += px[i + 1u];
      sb += px[i + 2u];
      sa += px[i + 3u];
    }
    return {
        static_cast<std::uint8_t>(sr / count),
        static_cast<std::uint8_t>(sg / count),
        static_cast<std::uint8_t>(sb / count),
        static_cast<std::uint8_t>(sa / count),
    };
  }

  // `subtype` is CDib's image format tag (4 for PNG, 1 for JPEG - see detect_image_subtype).
  //
  // Tile width/height default to 1 inch. Pass the material's actual tile size for
  // default projection; positioned UV pins are scaled by the same dimensions.
  int write_textured_material(const std::string& name, const ByteBuffer& image_bytes,
                              const std::string& texture_path, int subtype,
                              const TextureMaterialOptions& options = {}) {
    if (!std::isfinite(options.transparency)) {
      throw SkpWriteError("texture opacity must be finite");
    }
    OrderedAttributeDictList dicts =
        resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                options.attribute_dicts, options.ordered_attribute_dicts);
    int slot = new_of_known_class("CMaterial", kMaterialSchema);
    if (!dicts.empty()) {
      preamble_with_real_attrs(std::nullopt, std::nullopt, dicts);
    } else {
      preamble();
    }
    write_str(name);
    append_u16(buf, 1);  // texflag: textured
    buf.insert(buf.end(), 2, 0);
    new_of_known_class("CDib", kDibSchema);
    append_u32(buf, static_cast<std::uint32_t>(subtype));
    append_u32(buf, static_cast<std::uint32_t>(image_bytes.size()));
    buf.insert(buf.end(), image_bytes.begin(), image_bytes.end());
    if (subtype == 1) {
      // JPEG only: ground-truth confirmed constant 90 regardless of the source JPEG's own actual
      // encoded quality.
      append_u32(buf, 90);
    }
    append_f64(buf, options.width > 0.0 ? options.width : 1.0);
    append_f64(buf, options.height.value_or(1.0));
    write_str(texture_path);
    // The first color is the image average RGBA; the second is the material's paint/tint RGB
    // with alpha 255 (equal to the image average RGB unless colorized).
    const Color4 img_avg = average_texture_rgba(image_bytes, subtype);
    const Color3 paint_rgb =
        options.colorized ? options.color : Color3{img_avg[0], img_avg[1], img_avg[2]};
    const std::uint8_t avg[9] = {img_avg[0],   img_avg[1],   img_avg[2],   img_avg[3], 0,
                                 paint_rgb[0], paint_rgb[1], paint_rgb[2], 255};
    append_bytes(buf, avg, sizeof(avg));
    write_str("");  // second name field - empty in ground truth
    // Native CMaterial stores material type (1=textured, 2=colorized texture), then
    // colorize mode (0=shift, 1=tint). A type of 0 makes SketchUp ignore the embedded image.
    append_u32(buf, options.colorized ? 2 : 1);
    append_u32(buf, options.colorize_type == 1 ? 1 : 0);
    const bool useOpacity = options.transparency < 1.0 - 1e-9;
    append_f64(buf, useOpacity ? std::clamp(1.0 - options.transparency, 0.0, 1.0) : 1.0);
    buf.push_back(useOpacity ? 1 : 0);
    return slot;
  }

  // Ground truth shows each top-level layer record contains a second, embedded pid after the
  // visible name, so each layer consumes 2 pids, not 1. `with_pids=false` (used only for the
  // layer a component definition embeds internally) omits both.
  int write_layer(const std::string& name, bool with_pids = true, bool hidden = false,
                  std::optional<Color4> rgba = std::nullopt, OrderedAttributeDictList dicts = {}) {
    int slot = new_of_known_class("CLayer", kLayerSchema);
    const auto pid =
        with_pids ? std::optional<std::uint64_t>(std::nullopt) : std::optional<std::uint64_t>(0);
    if (!dicts.empty()) {
      preamble_with_real_attrs(std::nullopt, std::nullopt, dicts, pid);
    } else {
      preamble(pid);
    }
    write_str(name);
    std::uint64_t pid2 = with_pids ? alloc_pid() : 0;
    buf.push_back(hidden ? 1 : 0);
    buf.push_back(0);
    buf.push_back(0);
    auto enc = encode_pid(pid2);
    buf.insert(buf.end(), enc.begin(), enc.end());
    write_str("Layer_" + name);
    append_u16(buf, 256);  // ground truth is a constant 256 here
    if (rgba) {
      buf.insert(buf.end(), rgba->begin(), rgba->end());
    } else {
      buf.insert(buf.end(), 4, 0);
    }
    write_str("");  // second name field - empty in ground truth
    buf.insert(buf.end(), 8, 0);
    append_f64(buf, 0.5);  // 21-byte tail, opacity-like f64=0.5
    buf.insert(buf.end(), 5, 0);
    return slot;
  }

  void write_thumbnail(const std::optional<ThumbnailCamera>& camera) {
    new_of_known_class("CThumbnail", kThumbnailSchema);
    preamble(0);  // structural container: ground truth carries no pid
    append_u16(buf, 0x8000u | static_cast<std::uint32_t>(ccamera_slot));
    alloc();
    CameraBodyParams params;
    params.eye = camera ? camera->eye : Point3{0.0, 0.0, 1.0};
    params.target = camera ? camera->target : Point3{0.0, 0.0, 0.0};
    params.up = camera ? camera->up : Point3{0.0, 1.0, 0.0};
    params.clip_near = 0.0;
    params.clip_far = 0.0;
    params.perspective = camera ? camera->perspective : true;
    params.fov = camera ? camera->fov_y_deg : 35.0;
    params.ortho_height = camera ? camera->ortho_height : 1.0;
    const ByteBuffer body = pack_camera_body(params);
    buf.insert(buf.end(), body.begin(), body.end());
    write_null();  // no thumbnail image
  }

  // Begin a CComponentDefinition record - everything up to (not including) its internal entity
  // list. Returns (definition_slot, count_patch_pos): the caller writes the definition's
  // geometry, then patches a u32 entity count at count_patch_pos and calls
  // write_definition_tail to close it out.
  std::pair<int, std::size_t> write_definition_header(
      const OrderedAttributeDictList& attribute_dicts, bool hidden) {
    int slot = new_of_known_class("CComponentDefinition", kDefinitionSchema);
    if (!attribute_dicts.empty()) {
      preamble_with_real_attrs(std::nullopt, std::nullopt, attribute_dicts);
    } else {
      preamble(std::nullopt, true);  // ground truth: a real pid and a real (empty) attr container
    }
    if (hidden) {
      std::uint8_t base[sizeof(kDefinitionBaseBlock)];
      std::memcpy(base, kDefinitionBaseBlock, sizeof(base));
      base[2] = 1;
      append_bytes(buf, base, sizeof(base));
    } else {
      append_bytes(buf, kDefinitionBaseBlock, sizeof(kDefinitionBaseBlock));
    }
    append_u32(buf, 1);  // nlayers: always 1, an embedded copy of Layer0
    int embedded_layer_slot = write_layer("Layer0", false);
    backref(embedded_layer_slot);  // "decl": this definition's own active layer
    // Distinct from nested instances (below, like any other entity): ground truth shows this
    // counts CComponentDefinition classes declared inline within this definition's own header -
    // this writer always declares definitions at the top level, so this stays 0.
    append_u32(buf, 0);
    std::size_t count_patch_pos = buf.size();
    append_u32(buf, 0);  // placeholder entity count, patched by the caller
    return {slot, count_patch_pos};
  }

  // Close out a CComponentDefinition record: relationship count, GUID, name, description, path,
  // timestamp, behavior flags, and thumbnail camera.
  std::size_t write_definition_tail(const std::string& name, const DefinitionOptions& options) {
    append_u32(buf, 0);  // nrel: CRelationship count - always 0, not supported
    append_u16(buf, 0);
    auto guid = archive_uuid(options.guid);
    buf.insert(buf.end(), guid.begin(), guid.end());
    write_str(name);
    write_str(options.description);
    write_str(options.path);
    const std::uint32_t ts =
        options.load_time != 0 ? options.load_time : static_cast<std::uint32_t>(std::time(nullptr));
    append_u32(buf, ts);
    // 43-byte gap; byte -9 carries the always-faces-camera/shadows-face-sun behavior flags.
    const std::size_t gap = buf.size();
    buf.insert(buf.end(), 43, 0);
    std::uint8_t flags = 0;
    if (options.always_faces_camera) {
      flags |= 1;
    }
    if (options.shadows_face_sun) {
      flags |= 2;
    }
    buf[gap + 43 - 9] = flags;
    // SDK oracle: native u32 scale mask precedes the definition-kind field.
    for (int i = 0; i < 4; ++i)
      buf[gap + 43 - 8 + i] = static_cast<std::uint8_t>(options.no_scale_mask >> (8 * i));
    // Native group definitions have a separate flag four bytes before CThumbnail.
    // A CGroup pointing at an ordinary definition opens, but editing it in SketchUp
    // can leave picking and push/pull updates inconsistent.
    const std::size_t group_type_pos = gap + 43 - 4;
    buf[group_type_pos] = options.is_group ? 1 : 0;
    write_thumbnail(options.thumbnail_camera);
    return group_type_pos;
  }

  void write_instance_like(const std::string& class_name, int schema, bool real_attrs,
                           int definition_slot, const std::string& name, Point3 translation,
                           std::optional<Matrix3x3> matrix3x3, int mat, int layer,
                           const OrderedAttributeDictList& attribute_dicts, bool hidden,
                           bool locked = false, bool casts_shadows = true,
                           bool receives_shadows = true) {
    new_of_known_class(class_name, schema);
    if (real_attrs && !attribute_dicts.empty()) {
      preamble_with_real_attrs(std::nullopt, std::nullopt, attribute_dicts);
    } else {
      preamble(std::nullopt, real_attrs);
    }
    drawbase(mat, layer, hidden, false, false, locked, casts_shadows, receives_shadows);
    backref(definition_slot);
    Matrix3x3 m = matrix3x3.value_or(Matrix3x3{1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0});
    for (double v : m) append_f64(buf, v);
    for (double v : translation) append_f64(buf, v);
    append_f64(buf, 1.0);
    write_str(name);
    auto guid = random_uuid_bytes();
    buf.insert(buf.end(), guid.begin(), guid.end());
  }

  // Places a copy of `definition_slot`; returns how many new root-entity-list slots it consumed
  // (always 1).
  int write_instance(int definition_slot, const std::string& name, Point3 translation,
                     std::optional<Matrix3x3> matrix3x3, int instance_material, int instance_layer,
                     const OrderedAttributeDictList& attribute_dicts, bool hidden,
                     bool locked = false, bool casts_shadows = true, bool receives_shadows = true) {
    // ground truth: instances also carry a real (empty) attr container, unlike CGroup
    write_instance_like("CComponentInstance", kInstanceSchema, true, definition_slot, name,
                        translation, matrix3x3, instance_material, instance_layer, attribute_dicts,
                        hidden, locked, casts_shadows, receives_shadows);
    return 1;
  }

  // A group is structurally almost identical to a component instance - the two real differences
  // are its class name/schema and its attribute pointer: unlike CComponentInstance (which always
  // carries a real, if often empty, CAttributeContainer regardless of whether attributes are
  // given), a group only gets one when attribute_dicts is actually given - matching write_face's
  // conditional pattern instead. A real production Group WITH attributes (SketchUp 2020 export,
  // ground truth) carries a genuine CAttributeContainer at this exact schema; a never-attributed
  // group still correctly gets a null pointer either way (openskp#261).
  int write_group(int definition_slot, const std::string& name, Point3 translation,
                  std::optional<Matrix3x3> matrix3x3, int group_material, int group_layer,
                  const OrderedAttributeDictList& attribute_dicts, bool hidden, bool locked = false,
                  bool casts_shadows = true, bool receives_shadows = true) {
    write_instance_like("CGroup", kGroupSchema, !attribute_dicts.empty(), definition_slot, name,
                        translation, matrix3x3, group_material, group_layer, attribute_dicts,
                        hidden, locked, casts_shadows, receives_shadows);
    return 1;
  }

  // Places definition_slot (the quad + texture material add_image built for it); return contract
  // matches write_instance/write_group (always 1).
  //
  // legacy.cpp's image reader treats CImage as "instance-shaped": preamble, drawbase, a
  // definition back-ref, a 3x4 placement, a constant 1.0, a source-path string, and a 16-byte
  // GUID - field-for-field identical in count and order to write_instance's own
  // matrix3x3(9)+translation(3)+1.0(1)=13 f64s, name string, GUID. The source-path string is
  // always empty - ground truth shows real SketchUp writes it empty too. No material argument -
  // an Image entity isn't painted a material the way a face or instance can be; its appearance
  // comes entirely from the definition's own textured face.
  int write_image(int definition_slot, Point3 translation, std::optional<Matrix3x3> matrix3x3,
                  int image_layer, bool hidden) {
    write_instance_like("CImage", kImageSchema, false, definition_slot, "", translation, matrix3x3,
                        0, image_layer, {}, hidden);
    return 1;
  }

  // Write a chain of straight CEdge records connecting `points` in order, sharing
  // vertices/edges via `vertex_slots`/`edge_registry`. `closed=true` also connects the last
  // point back to the first. At most one of curve_params/polyline_num_edges should be given -
  // both describe the same first-use-inline-declaration pattern (the shared curve object is
  // declared inline as the FIRST newly-declared edge's own "curve" field).
  EdgeChainResult write_edge_chain(const std::vector<Point3>& input_points,
                                   std::map<Point3, int>& vertex_slots, EdgeRegistry& edge_registry,
                                   bool closed, bool hidden_edges, bool soft_edges,
                                   bool smooth_edges, std::optional<ArcCurveParams> curve_params,
                                   std::optional<int> polyline_num_edges, bool locked = false,
                                   bool casts_shadows = true, bool receives_shadows = true,
                                   const OrderedAttributeDictList& attribute_dicts = {},
                                   int layer = 0) {
    auto points = input_points;
    int n = static_cast<int>(points.size());
    int pair_count = closed ? n : n - 1;

    struct SegCurveSpec {
      bool is_arc = false;
      ArcCurveParams arc{};
      int poly_edges = 0;
      int run_id = -1;
    };

    std::vector<std::optional<SegCurveSpec>> curve_for_seg(static_cast<std::size_t>(pair_count));
    if ((curve_params || polyline_num_edges) && pair_count >= 2) {
      std::map<Point3, int> temp_slots;
      int next_temp = -1;
      std::set<std::pair<int, int>> added_edges;
      std::vector<bool> seg_is_new(static_cast<std::size_t>(pair_count), false);
      for (int i = 0; i < pair_count; ++i) {
        const auto& p1 = points[static_cast<std::size_t>(i)];
        const auto& p2 = points[static_cast<std::size_t>((i + 1) % n)];
        if (p1 == p2) continue;
        auto resolve_sim = [&](const Point3& pt) {
          auto it = vertex_slots.find(pt);
          if (it != vertex_slots.end()) return it->second;
          auto tit = temp_slots.find(pt);
          if (tit != temp_slots.end()) return tit->second;
          int t = next_temp--;
          temp_slots[pt] = t;
          return t;
        };
        int s1 = resolve_sim(p1);
        int s2 = resolve_sim(p2);
        const auto ek = std::minmax(s1, s2);
        if (edge_registry.find(ek) == edge_registry.end() && added_edges.insert(ek).second) {
          seg_is_new[static_cast<std::size_t>(i)] = true;
        }
      }
      std::vector<std::vector<int>> runs;
      std::vector<int> cur_run;
      for (int i = 0; i < pair_count; ++i) {
        if (seg_is_new[static_cast<std::size_t>(i)]) {
          cur_run.push_back(i);
        } else if (!cur_run.empty()) {
          runs.push_back(std::move(cur_run));
          cur_run.clear();
        }
      }
      if (!cur_run.empty()) runs.push_back(std::move(cur_run));
      if (closed && runs.size() >= 2 && runs.front().front() == 0 &&
          runs.back().back() == pair_count - 1) {
        std::vector<int> merged = runs.back();
        merged.insert(merged.end(), runs.front().begin(), runs.front().end());
        std::vector<std::vector<int>> next_runs;
        next_runs.push_back(std::move(merged));
        for (std::size_t r = 1; r + 1 < runs.size(); ++r) next_runs.push_back(std::move(runs[r]));
        runs = std::move(next_runs);
      }
      for (std::size_t run_id = 0; run_id < runs.size(); ++run_id) {
        const auto& run = runs[run_id];
        int run_len = static_cast<int>(run.size());
        if (run_len < 2) continue;
        if (curve_params) {
          ArcCurveParams sub_cp = *curve_params;
          if (run_len != curve_params->num_segments) {
            int s0 = run.front();
            double sweep = curve_params->end_angle - curve_params->start_angle;
            double a0 = curve_params->start_angle +
                        sweep * (static_cast<double>(s0) / curve_params->num_segments);
            double a1 = curve_params->start_angle +
                        sweep * (static_cast<double>(s0 + run_len) / curve_params->num_segments);
            if (closed && s0 + run_len > curve_params->num_segments) {
              a0 -= 2.0 * kPi;
              a1 -= 2.0 * kPi;
            }
            sub_cp.start_angle = a0;
            sub_cp.end_angle = a1;
            sub_cp.num_segments = run_len;
          }
          for (int seg_idx : run) {
            curve_for_seg[static_cast<std::size_t>(seg_idx)] =
                SegCurveSpec{true, sub_cp, 0, static_cast<int>(run_id)};
          }
        } else {
          for (int seg_idx : run) {
            curve_for_seg[static_cast<std::size_t>(seg_idx)] =
                SegCurveSpec{false, {}, run_len, static_cast<int>(run_id)};
          }
        }
      }
    }

    EdgeChainResult result;
    std::map<int, int> run_curve_slots;

    for (int i = 0; i < pair_count; ++i) {
      int v1_idx = i, v2_idx = (i + 1) % n;
      const auto& p1 = points[static_cast<std::size_t>(v1_idx)];
      const auto& p2 = points[static_cast<std::size_t>(v2_idx)];
      if (p1 == p2) continue;
      auto it1 = vertex_slots.find(p1);
      auto it2 = vertex_slots.find(p2);
      if (it1 != vertex_slots.end() && it2 != vertex_slots.end()) {
        std::pair<int, int> key = std::minmax(it1->second, it2->second);
        auto it = edge_registry.find(key);
        if (it != edge_registry.end()) {
          int edge_slot = it->second.first;
          int fwd_v1 = it->second.second;
          result.edge_slots.push_back(edge_slot);
          result.edge_senses.push_back(fwd_v1 == it1->second ? 0 : 1);
          continue;
        }
      }

      auto endpoints = std::minmax(p1, p2);
      auto id = identities->edges.find({endpoints.first, endpoints.second});
      if (id != identities->edges.end()) identities->pending["CEdge"] = id->second;
      int edge_slot = new_of_known_class("CEdge", 2);
      if (!attribute_dicts.empty() && result.new_entities == 0) {
        preamble_with_real_attrs(std::nullopt, std::nullopt, attribute_dicts);
      } else {
        preamble();
      }
      drawbase(0, layer, hidden_edges, soft_edges, smooth_edges, locked, casts_shadows,
               receives_shadows);
      for (const Point3* pt : {&p1, &p2}) {
        auto vit = vertex_slots.find(*pt);
        if (vit == vertex_slots.end()) {
          vertex_slots[*pt] = write_vertex(*pt);
        } else {
          backref(vit->second);
        }
      }
      const auto& spec = curve_for_seg[static_cast<std::size_t>(i)];
      if (!spec) {
        write_null();  // curve = None
      } else {
        auto cs_it = run_curve_slots.find(spec->run_id);
        if (cs_it != run_curve_slots.end()) {
          backref(cs_it->second);
        } else if (spec->is_arc) {
          const auto& cp = spec->arc;
          run_curve_slots[spec->run_id] =
              write_arc_curve(cp.center, cp.normal, cp.xaxis, cp.start_angle, cp.end_angle,
                              cp.radius, cp.num_segments, cp.yaxis);
        } else {
          run_curve_slots[spec->run_id] = write_curve(spec->poly_edges);
        }
      }
      result.edge_slots.push_back(edge_slot);
      result.edge_senses.push_back(0);
      result.new_entities += 1;
      int s1_final = vertex_slots[p1];
      int s2_final = vertex_slots[p2];
      edge_registry[std::minmax(s1_final, s2_final)] = {edge_slot, s1_final};
    }
    return result;
  }

  // Write a partial (open) arc as a chain of straight CEdge records - no face. Returns how many
  // new root-entity-list slots were consumed.
  int write_arc(const std::vector<Point3>& points, std::map<Point3, int>& vertex_slots,
                EdgeRegistry& edge_registry, const ArcCurveParams& curve_params, bool hidden_edges,
                bool soft_edges, bool smooth_edges, bool locked = false, bool casts_shadows = true,
                bool receives_shadows = true) {
    auto res = write_edge_chain(points, vertex_slots, edge_registry, false, hidden_edges,
                                soft_edges, smooth_edges, curve_params, std::nullopt, locked,
                                casts_shadows, receives_shadows);
    return res.new_entities;
  }

  // Write a freeform polyline curve - a chain of straight CEdge records all sharing one CCurve
  // grouping, no face. Returns how many new root-entity-list slots were consumed.
  int write_polyline(const std::vector<Point3>& points, std::map<Point3, int>& vertex_slots,
                     EdgeRegistry& edge_registry, bool closed, bool hidden_edges, bool soft_edges,
                     bool smooth_edges, bool locked = false, bool casts_shadows = true,
                     bool receives_shadows = true,
                     const OrderedAttributeDictList& attribute_dicts = {}, int layer = 0) {
    int n = static_cast<int>(points.size());
    int pair_count = closed ? n : n - 1;
    // A 2-point open polyline is a lone CEdge. Passing pair_count as CCurve length
    // would tag every face-boundary edge as a 1-segment curve.
    std::optional<int> curve_edges;
    if (closed || pair_count > 1) curve_edges = pair_count;
    auto res = write_edge_chain(points, vertex_slots, edge_registry, closed, hidden_edges,
                                soft_edges, smooth_edges, std::nullopt, curve_edges, locked,
                                casts_shadows, receives_shadows, attribute_dicts, layer);
    return res.new_entities;
  }

  int write_construction_line(Point3 point, Point3 direction, double start_param, double end_param,
                              const GuideOptions& options) {
    const double dlen = std::sqrt(direction[0] * direction[0] + direction[1] * direction[1] +
                                  direction[2] * direction[2]);
    for (double v : {point[0], point[1], point[2], start_param, end_param})
      if (!std::isfinite(v)) throw SkpWriteError("construction line must be finite");
    if (!std::isfinite(dlen) || dlen == 0.0)
      throw SkpWriteError("add_construction_line: direction must be finite and nonzero");
    const Point3 dirv{direction[0] / dlen, direction[1] / dlen, direction[2] / dlen};
    const OrderedAttributeDictList dicts = guide_dicts(options);
    new_of_known_class("CConstructionLine", kConstructionLineSchema);
    guide_preamble(dicts);
    drawbase(0, options.layer.value_or(0), options.hidden);
    for (double v :
         {point[0], point[1], point[2], dirv[0], dirv[1], dirv[2], start_param, end_param})
      append_f64(buf, v);
    buf.insert(buf.end(), 4, 0);
    return 1;
  }

  // Write one planar face and return how many new root-entity-list slots it consumed (edges
  // newly declared, plus the face itself, plus every hole's own newly-declared edges).
  int write_face(const std::vector<Point3>& points, std::map<Point3, int>& vertex_slots,
                 EdgeRegistry& edge_registry, int face_material, int face_layer, int back_material,
                 bool hidden, bool soft_edges, bool smooth_edges, bool hidden_edges,
                 const std::optional<UvCorrespondence>& front_uv,
                 const std::optional<UvCorrespondence>& back_uv,
                 const OrderedAttributeDictList& attribute_dicts,
                 std::optional<ArcCurveParams> curve_params = std::nullopt,
                 const std::vector<std::vector<Point3>>& holes = {}, bool locked = false,
                 bool casts_shadows = true, bool receives_shadows = true) {
    // Validate everything that CAN fail before writing a single byte or touching
    // vertex_slots/edge_registry - write_edge_chain mutates both this writer's own buffer AND
    // those caller-owned, shared-across-calls containers as it goes, with no rollback.
    PlaneResult plane = plane_from_polygon(points);
    std::optional<Matrix3x3> front_matrix, back_matrix;
    if (front_uv) front_matrix = uv_matrix_for_face(*front_uv, {plane.nx, plane.ny, plane.nz});
    if (back_uv) back_matrix = uv_matrix_for_face(*back_uv, {plane.nx, plane.ny, plane.nz});
    double tol = std::max(polygon_span(points), 1.0) * 1e-6;
    for (const auto& hole : holes) {
      if (hole.size() < 3) throw SkpWriteError("a hole needs at least 3 points");
      for (const auto& p : hole) {
        double dist = plane.nx * p[0] + plane.ny * p[1] + plane.nz * p[2] - plane.d;
        if (std::abs(dist) > tol) {
          throw SkpWriteError(
              "a hole point is off the face's own plane - a hole must lie on the same plane as "
              "the outer boundary");
        }
      }
    }

    auto chain = write_edge_chain(points, vertex_slots, edge_registry, true, hidden_edges,
                                  soft_edges, smooth_edges, curve_params, std::nullopt, locked,
                                  casts_shadows, receives_shadows);
    int new_entities = chain.new_entities;
    std::vector<std::pair<std::vector<int>, std::vector<int>>> hole_loops;
    for (const auto& passed : holes) {
      const auto hole = wound_opposite(passed, {plane.nx, plane.ny, plane.nz});
      auto h_chain = write_edge_chain(hole, vertex_slots, edge_registry, true, hidden_edges,
                                      soft_edges, smooth_edges, std::nullopt, std::nullopt, locked,
                                      casts_shadows, receives_shadows);
      hole_loops.emplace_back(h_chain.edge_slots, h_chain.edge_senses);
      new_entities += h_chain.new_entities;
    }

    new_of_known_class("CFace", 3);
    if (front_uv || back_uv || !attribute_dicts.empty()) {
      preamble_with_real_attrs(front_matrix, back_matrix, attribute_dicts);
    } else {
      preamble();
    }
    drawbase(face_material, face_layer, hidden, false, false, locked, casts_shadows,
             receives_shadows);
    append_f64(buf, plane.nx);
    append_f64(buf, plane.ny);
    append_f64(buf, plane.nz);
    // Our fit uses n.p = d; native CFace stores ax + by + cz + d = 0.
    // Negate the distance so the serialized plane agrees with the face vertices.
    append_f64(buf, -plane.d);
    append_u32(buf, static_cast<std::uint32_t>(1 + holes.size()));  // nloops

    int loop_slot = new_of_known_class("CLoop", 1);
    preamble(0);  // structural object: ground truth uses pid 0
    buf.push_back(1);
    buf.push_back(1);

    for (std::size_t i = 0; i < chain.edge_slots.size(); ++i) {
      new_of_known_class("CEdgeUse", 1);
      preamble(0);
      backref(chain.edge_slots[i]);
      buf.push_back(static_cast<std::uint8_t>(chain.edge_senses[i]));
      backref(loop_slot);
    }
    write_null();  // loop terminator

    for (const auto& [h_edge_slots, h_edge_senses] : hole_loops) {
      int h_loop_slot = new_of_known_class("CLoop", 1);
      preamble(0);
      buf.push_back(0);  // ground truth: 0 marks a hole loop, not the boundary
      buf.push_back(1);
      for (std::size_t i = 0; i < h_edge_slots.size(); ++i) {
        new_of_known_class("CEdgeUse", 1);
        preamble(0);
        backref(h_edge_slots[i]);
        buf.push_back(static_cast<std::uint8_t>(h_edge_senses[i]));
        backref(h_loop_slot);
      }
      write_null();
    }

    append_u16(buf, static_cast<std::uint16_t>(back_material));
    new_entities += 1;  // the face itself
    return new_entities;
  }
};

void ArchiveWriter::write_face_texture_coords(std::optional<Matrix3x3> front_matrix,
                                              std::optional<Matrix3x3> back_matrix) {
  new_of_known_class("CFaceTextureCoords", kFtcSchema);
  preamble(0);
  append_u32(buf, 0);
  std::array<double, 24> ks{};
  Matrix3x3 fm = front_matrix.value_or(kIdentityUvMatrix);
  Matrix3x3 bm = back_matrix.value_or(kIdentityUvMatrix);
  for (int i = 0; i < 9; ++i) ks[static_cast<std::size_t>(i)] = fm[static_cast<std::size_t>(i)];
  for (int i = 0; i < 9; ++i)
    ks[static_cast<std::size_t>(12 + i)] = bm[static_cast<std::size_t>(i)];
  for (double v : ks) append_f64(buf, v);
  append_u32(buf, 0);  // front pin count - this writer always emits a solved matrix
  append_u32(buf, 0);  // back pin count
  append_u32(buf, front_matrix ? 1 : 0);  // fflags bit 0: front painted/positioned
  append_u32(buf, back_matrix ? 1 : 0);   // bflags bit 0: back painted/positioned
}

void ArchiveWriter::write_attribute_value(const AttributeValue& value) {
  if (std::holds_alternative<AttributeNull>(value)) {
    buf.push_back(kAttrTypeNull);
  } else if (const auto* bv = std::get_if<AttributeByte>(&value)) {
    buf.push_back(kAttrTypeByte);
    buf.push_back(bv->value);
  } else if (const auto* sv = std::get_if<AttributeShort>(&value)) {
    buf.push_back(kAttrTypeShort);
    append_i16(buf, sv->value);
  } else if (const auto* i = std::get_if<std::int32_t>(&value)) {
    buf.push_back(kAttrTypeInt32);
    append_i32(buf, *i);
  } else if (const auto* fv = std::get_if<AttributeFloat>(&value)) {
    buf.push_back(kAttrTypeFloat);
    append_f32(buf, fv->value);
  } else if (const auto* dv = std::get_if<double>(&value)) {
    buf.push_back(kAttrTypeDouble);
    append_f64(buf, *dv);
  } else if (const auto* b = std::get_if<AttributeBool>(&value)) {
    buf.push_back(kAttrTypeBool);
    buf.push_back(b->value ? 1 : 0);
  } else if (const auto* cv = std::get_if<AttributeColor>(&value)) {
    buf.push_back(kAttrTypeColor);
    buf.insert(buf.end(), cv->rgba.begin(), cv->rgba.end());
  } else if (const auto* tv = std::get_if<AttributeTimestamp>(&value)) {
    buf.push_back(kAttrTypeTime);
    append_u32(buf, tv->value);
  } else if (const auto* s = std::get_if<std::string>(&value)) {
    buf.push_back(kAttrTypeString);
    write_str(*s);
  } else if (const auto* arr = std::get_if<AttributeArray>(&value)) {
    buf.push_back(kAttrTypeArray);
    append_u32(buf, static_cast<std::uint32_t>(arr->items.size()));
    for (const auto& item : arr->items) write_attribute_value(item);
  } else if (const auto* l = std::get_if<AttributeLength>(&value)) {
    buf.push_back(kAttrTypeLength);
    append_f64(buf, l->value);
  } else if (const auto* pt = std::get_if<AttributePoint3d>(&value)) {
    buf.push_back(kAttrTypePoint3d);
    for (double c : pt->coords) append_f64(buf, c);
  } else if (const auto* vec = std::get_if<AttributeVector3d>(&value)) {
    buf.push_back(kAttrTypeVector3d);
    for (double c : vec->coords) append_f64(buf, c);
  }
}

void ArchiveWriter::write_attribute_dict(const std::string& dict_name,
                                         const std::vector<OrderedAttributeEntry>& entries) {
  // Unlike every other class this project declares, CAttributeNamed is already pre-declared in
  // the scaffold's own prefix - always a short class-ref, never a fresh 0xFFFF declaration.
  append_u16(buf, 0x8000u | static_cast<std::uint32_t>(attribute_named_slot));
  alloc();
  append_bytes(buf, reinterpret_cast<const std::uint8_t*>("\0\0\0"),
               3);     // null attrs (2) + mask=0 (1), pid=0
  append_u32(buf, 0);  // ground truth: read and discarded by the reader too
  write_str(dict_name);
  for (const auto& [key, value] : entries) {
    write_str(key);
    write_attribute_value(value);
  }
  write_str("");  // empty-key terminator
  append_u32(buf, 0);
}

namespace {

// ---------------------------------------------------------------------------------------------
// Shared face-writing helper (SkpBuilder::add_face and ComponentDefinitionBuilder::add_face).
// ---------------------------------------------------------------------------------------------

int write_face_or_triangulate(ArchiveWriter& writer, const std::vector<Point3>& points,
                              std::map<Point3, int>& vertex_slots, EdgeRegistry& edge_registry,
                              int material, int layer, int back_material, bool hidden,
                              bool soft_edges, bool smooth_edges, bool hidden_edges,
                              const std::optional<UvCorrespondence>& front_uv,
                              const std::optional<UvCorrespondence>& back_uv,
                              const OrderedAttributeDictList& attribute_dicts,
                              bool auto_triangulate, const std::vector<std::vector<Point3>>& holes,
                              bool locked = false, bool casts_shadows = true,
                              bool receives_shadows = true) {
  if (!holes.empty() || !auto_triangulate || points.size() == 3 || is_coplanar(points)) {
    return writer.write_face(points, vertex_slots, edge_registry, material, layer, back_material,
                             hidden, soft_edges, smooth_edges, hidden_edges, front_uv, back_uv,
                             attribute_dicts, std::nullopt, holes, locked, casts_shadows,
                             receives_shadows);
  }
  if (front_uv || back_uv) {
    throw SkpWriteError("auto_triangulate cannot be combined with front_uv/back_uv positioning");
  }
  // Collinear fan wedges have no surface to emit. Validate all remaining wedges
  // before mutating the archive: a later failure must not leave earlier triangles
  // serialized without their entity counts (SketchUp rejects the whole document).
  std::vector<std::vector<Point3>> triangles;
  for (const auto& p : points)
    for (double v : p)
      if (!std::isfinite(v)) throw SkpWriteError("face contains non-finite coordinates");
  for (std::size_t i = 1; i + 1 < points.size(); ++i) {
    std::vector<Point3> triangle{points[0], points[i], points[i + 1]};
    try {
      newell_normal(triangle);
    } catch (const SkpWriteError&) {
      continue;
    }
    plane_from_polygon(triangle);
    triangles.push_back(std::move(triangle));
  }
  if (triangles.empty()) throw SkpWriteError("triangulation has no non-degenerate faces");
  int total = 0;
  for (const auto& triangle : triangles) {
    total += writer.write_face(triangle, vertex_slots, edge_registry, material, layer,
                               back_material, hidden, soft_edges, smooth_edges, hidden_edges,
                               std::nullopt, std::nullopt, attribute_dicts, std::nullopt, {},
                               locked, casts_shadows, receives_shadows);
  }
  return total;
}

std::optional<UvCorrespondence> scale_pins(const std::optional<UvCorrespondence>& pins,
                                           const std::map<int, std::pair<double, double>>& sizes,
                                           int slot);

double positive_radius(double radius) {
  if (radius <= 0.0) {
    std::ostringstream msg;
    msg << "a curve radius must be positive, got " << radius;
    throw SkpWriteError(msg.str());
  }
  return radius;
}

int do_add_circle(ArchiveWriter& writer, std::map<Point3, int>& vertex_slots,
                  EdgeRegistry& edge_registry,
                  const std::map<int, std::pair<double, double>>& applied_sizes, Point3 center,
                  Point3 normal, double radius, const CircleOptions& options) {
  if (options.num_segments < 3 || options.num_segments > 255) {
    throw SkpWriteError("num_segments must be between 3 and 255, got " +
                        std::to_string(options.num_segments));
  }
  Point3 n = normalize3(normal);
  radius = positive_radius(radius);
  check_finite_curve(center, n, radius);
  auto [u, w] = arc_frame(n, options.xaxis);
  w = arc_yaxis(n, u, w, options.yaxis);
  Point3 xaxis = {radius * u[0], radius * u[1], radius * u[2]};
  ArcCurveParams curve_params{center,
                              n,
                              xaxis,
                              0.0,
                              2.0 * kPi,
                              radius,
                              options.num_segments,
                              {radius * w[0], radius * w[1], radius * w[2]}};
  auto points = circle_points(center, n, radius, options.num_segments, u, w);
  if (!options.vertices.empty()) {
    if (options.vertices.size() != static_cast<std::size_t>(options.num_segments))
      throw SkpWriteError("circle tessellation must have num_segments vertices");
    points = options.vertices;
  }
  OrderedAttributeDictList dicts =
      resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                              options.attribute_dicts, options.ordered_attribute_dicts);
  auto front_uv = scale_pins(options.front_uv, applied_sizes, options.material.value_or(0));
  auto back_uv = scale_pins(options.back_uv, applied_sizes, options.back_material.value_or(0));
  return writer.write_face(
      points, vertex_slots, edge_registry, options.material.value_or(0), options.layer.value_or(0),
      options.back_material.value_or(0), options.hidden, false, false, false, front_uv, back_uv,
      dicts, curve_params, {}, options.locked, options.casts_shadows, options.receives_shadows);
}

int do_add_arc(ArchiveWriter& writer, std::map<Point3, int>& vertex_slots,
               EdgeRegistry& edge_registry, Point3 center, Point3 normal, double radius,
               double start_angle, double end_angle, const ArcOptions& options) {
  if (options.num_segments < 3 || options.num_segments > 255) {
    throw SkpWriteError("num_segments must be between 3 and 255, got " +
                        std::to_string(options.num_segments));
  }
  if (end_angle == start_angle) {
    throw SkpWriteError("start_angle and end_angle must differ - use add_circle for a full circle");
  }
  Point3 n = normalize3(normal);
  radius = positive_radius(radius);
  check_finite_curve(center, n, radius, start_angle, end_angle);
  auto [u, w] = arc_frame(n, options.xaxis);
  w = arc_yaxis(n, u, w, options.yaxis);
  Point3 xaxis = {radius * u[0], radius * u[1], radius * u[2]};
  ArcCurveParams curve_params{center,
                              n,
                              xaxis,
                              start_angle,
                              end_angle,
                              radius,
                              options.num_segments,
                              {radius * w[0], radius * w[1], radius * w[2]}};
  auto points = arc_points(center, n, radius, options.num_segments, u, w, start_angle, end_angle);
  if (!options.vertices.empty()) {
    if (options.vertices.size() != static_cast<std::size_t>(options.num_segments + 1))
      throw SkpWriteError("arc tessellation must have num_segments + 1 vertices");
    points = options.vertices;
  }
  for (const auto& p : points)
    for (double v : p)
      if (!std::isfinite(v)) throw SkpWriteError("arc contains non-finite coordinates");
  return writer.write_arc(points, vertex_slots, edge_registry, curve_params, options.hidden_edges,
                          options.soft_edges, options.smooth_edges, options.locked,
                          options.casts_shadows, options.receives_shadows);
}

int do_add_polyline(ArchiveWriter& writer, std::map<Point3, int>& vertex_slots,
                    EdgeRegistry& edge_registry, const std::vector<Point3>& points,
                    const PolylineOptions& options) {
  check_finite_points(points, "polyline");
  if (points.size() < 2) throw SkpWriteError("a polyline needs at least 2 points");
  return writer.write_polyline(
      points, vertex_slots, edge_registry, options.closed, options.hidden_edges, options.soft_edges,
      options.smooth_edges, options.locked, options.casts_shadows, options.receives_shadows,
      named_dicts(options.dictionaries, options.attributes, options.attribute_dict_name,
                  options.attribute_dicts, options.ordered_attribute_dicts),
      options.layer.value_or(0));
}

// A caller's front_uv/back_uv pins are in TILES of the image ((1, 0) = one full repeat
// along U, however big the material's applied size makes a tile). The matrix real SketchUp
// stores is in INCHES of texture space - it divides by the material's applied width/height
// when it reads a face's UV back (compute_face_uv, calibrated against SDK-authored files,
// does the same) - so the pins are scaled up by that size before the fit. Without this a
// texture applied at 2 m per tile (78.74 in) came out 78.74× too big on every pinned face.
std::optional<UvCorrespondence> scale_pins(const std::optional<UvCorrespondence>& pins,
                                           const std::map<int, std::pair<double, double>>& sizes,
                                           int slot) {
  if (!pins) return pins;
  auto it = sizes.find(slot);
  if (it == sizes.end()) return pins;
  double w = it->second.first, h = it->second.second;
  if (w == 1.0 && h == 1.0) return pins;
  UvCorrespondence out = *pins;
  for (auto& pair : out) {
    pair.second[0] *= w;
    pair.second[1] *= h;
  }
  return out;
}

// Reject a material/back_material option that isn't a handle `skp`'s own add_material()/
// add_texture_material() actually returned. Without this, a stray value - most commonly a layer
// handle passed to the wrong option by mistake - gets written straight into the file as a
// material reference: this project's own reader tolerates the dangling reference silently, but
// real SketchUp rejects the whole file as corrupt on open, with no indication of which call
// caused it.
void check_material_handle(const SkpBuilder& skp, const std::optional<int>& value,
                           const std::string& param) {
  if (!value || *value == 0) return;
  for (const auto& [name, slot] : skp.materials_by_name) {
    if (slot == *value) return;
  }
  throw SkpWriteError(
      param + "=" + std::to_string(*value) +
      " is not a handle this builder's add_material()/add_texture_material() returned - "
      "passing an unrelated value (e.g. a layer handle by mistake) would silently write an "
      "invalid material reference that real SketchUp rejects on open");
}

// Reject a layer option that isn't a handle `skp`'s own add_layer() actually returned - see
// check_material_handle for why this matters.
void check_layer_handle(const SkpBuilder& skp, const std::optional<int>& value,
                        const std::string& param = "layer") {
  if (!value || *value == 0) return;
  for (const auto& [name, slot] : skp.layers_by_name) {
    if (slot == *value) return;
  }
  throw SkpWriteError(
      param + "=" + std::to_string(*value) +
      " is not a handle this builder's add_layer() returned - passing an unrelated value "
      "(e.g. a material handle by mistake) would silently write an invalid layer reference "
      "that real SketchUp rejects on open");
}

}  // namespace
}  // namespace detail

// ===============================================================================================
// ComponentDefinitionBuilder::Impl / SkpBuilder::Impl
//
// Both Impl structs are defined here, back to back, before any method body of either public
// class - SkpBuilder::Impl::pending_groups needs ComponentDefinitionBuilder::Impl::GroupPlacement
// to be a complete type, and ComponentDefinitionBuilder::close() (defined further down) needs
// SkpBuilder::Impl to be a complete type to reach into a sibling SkpBuilder's bookkeeping.
// ===============================================================================================

struct ComponentDefinitionBuilder::Impl {
  SkpBuilder* skp = nullptr;
  int slot = 0;
  std::string name;
  std::size_t count_patch_pos = 0;
  detail::ArchiveWriter* writer = nullptr;
  std::map<Point3, int> vertex_slots;
  detail::EdgeRegistry edge_registry;
  int new_entity_count = 0;
  bool closed = false;
  DefinitionOptions options;
  std::optional<std::size_t> group_type_pos;

  void mark_as_group() {
    options.is_group = true;
    // Group placements can be added after the definition has been serialized.
    if (group_type_pos) writer->buf.at(*group_type_pos) = 1;
  }

  struct GroupPlacement {
    Point3 translation;
    std::optional<Matrix3x3> matrix3x3;
    int material;
    int layer;
    OrderedAttributeDictList attribute_dicts;
    bool hidden;
    bool locked = false;
    bool casts_shadows = true;
    bool receives_shadows = true;
  };

  // Set only when this definition was started via SkpBuilder::add_group - a group places itself
  // immediately on close(), unlike a plain component definition (which needs an explicit later
  // SkpBuilder::add_instance call).
  std::optional<GroupPlacement> group_placement;
};

struct SkpBuilder::Impl {
  detail::BlankDocument doc;
  ByteBuffer dim_font_payload;
  std::optional<DocumentOptions> document_options;
  std::array<std::uint8_t, 16> model_guid;
  detail::ArchiveWriter material_writer;
  int material_count = 0;
  // Applied size (inches) each TEXTURED material slot was written with - add_face scales
  // its front_uv/back_uv pins by it (see scale_pins).
  std::map<int, std::pair<double, double>> applied_sizes;

  std::optional<detail::ArchiveWriter> layer_writer;
  int layer_writer_start = 0;
  int layer_count = 0;

  std::optional<detail::ArchiveWriter> definition_writer;
  int definition_writer_start = 0;
  int definition_count = 0;

  std::vector<std::unique_ptr<ComponentDefinitionBuilder>> definitions;
  ComponentDefinitionBuilder* open_definition = nullptr;
  std::vector<
      std::pair<ComponentDefinitionBuilder*, ComponentDefinitionBuilder::Impl::GroupPlacement>>
      pending_groups;

  std::optional<detail::ArchiveWriter> geometry_writer;
  std::map<Point3, int> vertex_slots;
  detail::EdgeRegistry edge_registry;
  int new_entity_count = 0;
  int face_count = 0;

  struct StoredScene {
    std::string name;
    Point3 eye;
    Point3 target;
    Point3 up;
    bool perspective = true;
    double fov = 35.0;
    double ortho_height = 200.0;
    std::vector<int> hidden_layers;
    std::optional<ShadowInfo> shadow_info;
  };

  std::optional<detail::CameraBodyParams> custom_camera;
  std::vector<StoredScene> scenes;

  Impl()
      : doc(detail::g_custom_blank_doc ? std::move(detail::g_custom_blank_doc->first)
                                       : detail::blank_doc()),
        dim_font_payload(detail::pack_skfont_body(doc.dim_font_name, doc.dim_font_point_size,
                                                  doc.dim_font_flags, doc.dim_font_use_world_size,
                                                  doc.dim_font_world_size)),
        model_guid(detail::g_custom_blank_doc && detail::g_custom_blank_doc->second
                       ? *detail::g_custom_blank_doc->second
                       : detail::archive_uuid({})),
        material_writer(doc.material_base_slot, {}, doc.next_pid, doc.attr_container_slot,
                        doc.attribute_named_slot, doc.ccamera_slot, &dim_font_payload) {
    detail::g_custom_blank_doc.reset();
  }

  int material_shift() const { return material_writer.next_slot - doc.material_base_slot; }

  std::map<std::string, int> material_shifted_class_slot() const {
    int shift = material_shift();
    std::map<std::string, int> out;
    for (const auto& [cls, slot] : doc.scaffold_class_slot) {
      out[cls] = slot + shift;
    }
    return out;
  }

  int layer_shift() const {
    return layer_writer ? layer_writer->next_slot - layer_writer_start : 0;
  }

  std::map<std::string, int> post_layer_class_slot() const {
    if (layer_writer) return layer_writer->class_slot;
    return material_shifted_class_slot();
  }

  int definition_shift() const {
    return definition_writer ? definition_writer->next_slot - definition_writer_start : 0;
  }

  std::map<std::string, int> post_definition_class_slot() const {
    if (definition_writer) return definition_writer->class_slot;
    return post_layer_class_slot();
  }

  void ensure_geometry_writer() {
    if (geometry_writer) return;
    if (open_definition) {
      // Calling this while a definition/group is still open would lock in the geometry writer's
      // starting slot before that definition finishes growing definition_writer - corrupting
      // every back-reference root-level geometry makes.
      throw SkpWriteError("component definition '" + open_definition->name() +
                          "' is still open - call close() on it before adding root-level geometry");
    }
    int mshift = material_shift();
    const auto next_pid = definition_writer ? definition_writer->next_pid
                          : layer_writer    ? layer_writer->next_pid
                                            : material_writer.next_pid;
    geometry_writer.emplace(doc.scaffold_next_slot + mshift + layer_shift() + definition_shift(),
                            post_definition_class_slot(), next_pid, doc.attr_container_slot,
                            doc.attribute_named_slot, doc.ccamera_slot, &dim_font_payload);
    geometry_writer->identities = material_writer.identities;
    if (definition_writer) geometry_writer->dim_font_slot = definition_writer->dim_font_slot;
    // Flush any groups that closed earlier, in the order they were created - deferred until now
    // so closing one group doesn't lock in root-level slot numbering before a later
    // add_group/add_component_definition call has had a chance to run.
    for (auto& [comp, gp] : pending_groups) {
      new_entity_count += geometry_writer->write_group(
          comp->slot(), comp->name(), gp.translation, gp.matrix3x3, gp.material, gp.layer,
          gp.attribute_dicts, gp.hidden, gp.locked, gp.casts_shadows, gp.receives_shadows);
      face_count += 1;
    }
    pending_groups.clear();
  }

  // Guard-checks + definition-header write shared by SkpBuilder::add_component_definition/
  // add_group. Deliberately does NOT construct the ComponentDefinitionBuilder itself: its
  // constructor is private with `friend class SkpBuilder;` specifically - that friendship does
  // not extend to this nested Impl struct (a nested class does not inherit its enclosing class's
  // friendships), only to SkpBuilder's own member function bodies. See add_component_definition/
  // add_group below, which do the actual construction.
  std::pair<int, std::size_t> begin_definition_header(
      const char* caller, const OrderedAttributeDictList& attribute_dicts, bool hidden) {
    if (geometry_writer) {
      throw SkpWriteError(std::string(caller) +
                          " must be called before any add_face/add_instance calls");
    }
    if (open_definition) {
      throw SkpWriteError("component definition '" + open_definition->name() +
                          "' is still open - call close() on it before starting another");
    }
    if (!definition_writer) {
      definition_writer_start = doc.scaffold_next_slot + material_shift() + layer_shift();
      definition_writer.emplace(definition_writer_start, post_layer_class_slot(),
                                layer_writer ? layer_writer->next_pid : material_writer.next_pid,
                                doc.attr_container_slot, doc.attribute_named_slot, doc.ccamera_slot,
                                &dim_font_payload);
    }
    definition_writer->identities = material_writer.identities;
    auto header = definition_writer->write_definition_header(attribute_dicts, hidden);
    definition_count += 1;
    return header;
  }

  ByteBuffer to_bytes() {
    if (!pending_groups.empty()) {
      // A file with only groups (no add_face/add_instance call) would otherwise never flush
      // them - ensure_geometry_writer is a no-op once already created.
      ensure_geometry_writer();
    }
    if (face_count == 0)
      throw SkpWriteError("no geometry added - call add_face at least once before saving");

    int mshift = material_shift();
    int lshift = layer_shift();
    int dshift = definition_shift();
    int geometry_initial_slot = doc.scaffold_next_slot + mshift + lshift + dshift;
    int geometry_shift = geometry_writer->next_slot - geometry_initial_slot;
    int new_root_count = doc.orig_root_count + new_entity_count;

    int total_tail_shift = mshift + lshift + dshift + geometry_shift;

    ByteBuffer out;
    const std::uint8_t* data = doc.data.data();

    ByteBuffer prefix(data, data + doc.material_count_pos);
    std::copy(model_guid.begin(), model_guid.end(),
              prefix.begin() + static_cast<std::ptrdiff_t>(doc.model_guid_offset));
    if (document_options) {
      detail::write_u32_at(prefix, doc.no_scale_mask_offset, document_options->no_scale_mask);
      const auto& u = doc.unit_option_offsets;
      detail::write_u32_at(prefix, u.at("LengthPrecision"), document_options->length_precision);
      detail::write_u32_at(prefix, u.at("LengthFormat"), 0);  // LengthFormat: decimal
      detail::write_u32_at(prefix, u.at("LengthUnit"), document_options->length_unit);
      detail::write_u32_at(prefix, u.at("AreaUnit"), document_options->length_unit);
      detail::write_u32_at(prefix, u.at("VolumeUnit"), document_options->length_unit);
      detail::patch_rendering_options(prefix, doc, *document_options);
      if (document_options->shadow_info)
        prefix[doc.display_shadows_offset] = document_options->shadow_info->display_shadows;
    }
    if (custom_camera) {
      const ByteBuffer cam_body = detail::pack_camera_body(*custom_camera);
      if (cam_body.size() != doc.camera_body_len) {
        throw SkpWriteError("packed camera body size (" + std::to_string(cam_body.size()) +
                            ") does not match blank document (" +
                            std::to_string(doc.camera_body_len) + ")");
      }
      std::copy(cam_body.begin(), cam_body.end(),
                prefix.begin() + static_cast<std::ptrdiff_t>(doc.camera_body_offset));
    }

    struct SceneBlock {
      ByteBuffer data;
      int slots_used = 0;
      int first_scene_slot = 0;
      int style_slot = 0;
      int style_class_slot = 0;
      std::uint64_t next_pid = 0;
    };

    std::optional<SceneBlock> scene_block;
    if (!scenes.empty()) {
      ByteBuffer patched_tail(data + doc.tail_pos, data + doc.data.size());
      if (document_options) {
        detail::patch_style_items(patched_tail, doc.saved_style_items_tail_rel,
                                  doc.style_item_count, *document_options);
        detail::patch_style_items(patched_tail, doc.working_style_items_tail_rel,
                                  doc.style_item_count, *document_options);
      }

      const std::uint8_t* rendering_ptr = prefix.data() + doc.rendering_options_offset;
      const std::size_t rendering_len = doc.rendering_options_len;
      const std::uint8_t* shadow_ptr = patched_tail.data() + doc.shadow_info_tail_rel;
      const std::size_t shadow_len = doc.shadow_info_len;
      const std::uint8_t* style_ptr = patched_tail.data() + doc.style_object_tail_rel;
      const std::size_t style_len = doc.style_tail_refs[0] - doc.style_object_tail_rel;

      // 64x32 plain light-grey RGB PNG matching Python's create._scene_thumbnail_png().
      // SketchUp re-renders scene thumbnails itself; it only needs a valid PNG here.
      static constexpr std::uint8_t kSceneThumbPng[120] = {
          0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44,
          0x52, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x20, 0x08, 0x02, 0x00, 0x00, 0x00, 0x2D,
          0xFF, 0xE9, 0xD3, 0x00, 0x00, 0x00, 0x3F, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0xED, 0xCF,
          0x31, 0x0D, 0x00, 0x30, 0x0C, 0xC0, 0xB0, 0xF2, 0x47, 0x36, 0x58, 0x05, 0xB1, 0xC3, 0xAA,
          0x14, 0x23, 0x48, 0xE6, 0x1D, 0x37, 0x3A, 0xE0, 0x57, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A,
          0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
          0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0xDA, 0x02, 0x59, 0x77, 0xC1, 0x0F, 0xFB,
          0x62, 0x1F, 0x32, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82};

      const int first_slot = doc.scaffold_next_slot + total_tail_shift;
      detail::ArchiveWriter sw(first_slot, {}, geometry_writer->next_pid, doc.attr_container_slot,
                               doc.attribute_named_slot, doc.ccamera_slot, &dim_font_payload);
      SceneBlock sb;
      for (std::size_t si = 0; si < scenes.size(); ++si) {
        const auto& sc = scenes[si];
        const int sc_slot = sw.new_of_known_class("CViewPage", 13);
        if (si == 0) sb.first_scene_slot = sc_slot;
        sw.preamble();
        sw.write_str(sc.name);
        sw.write_str("");
        detail::append_u32(sw.buf, 0x7Fu);  // capture all flags
        detail::append_u16(sw.buf, 0x8000u | static_cast<std::uint32_t>(doc.ccamera_slot));
        sw.alloc();
        detail::CameraBodyParams cp;
        cp.eye = sc.eye;
        cp.target = sc.target;
        cp.up = sc.up;
        cp.clip_near = 1.0;
        cp.clip_far = 1000.0;
        cp.perspective = sc.perspective;
        cp.fov = sc.fov;
        cp.ortho_height = sc.ortho_height;
        const ByteBuffer cbody = detail::pack_camera_body(cp);
        sw.buf.insert(sw.buf.end(), cbody.begin(), cbody.end());
        sw.write_null();  // no thumbnail CDib
        sw.buf.push_back(0);
        sw.buf.insert(sw.buf.end(), rendering_ptr, rendering_ptr + rendering_len);
        if (si == 0) {
          sw.buf.insert(sw.buf.end(), style_ptr, style_ptr + style_len);
          sb.style_class_slot = sw.alloc();
          sb.style_slot = sw.alloc();
        } else {
          sw.backref(sb.style_slot);
        }
        sw.buf.insert(sw.buf.end(), 3, 0);
        const auto& shadow =
            sc.shadow_info || !document_options ? sc.shadow_info : document_options->shadow_info;
        if (shadow) {
          const ByteBuffer fields = detail::pack_shadow_fields(*shadow);
          sw.buf.insert(sw.buf.end(), fields.begin(), fields.end());
          sw.buf.push_back(shadow->display_shadows);
        } else {
          sw.buf.insert(sw.buf.end(), shadow_ptr, shadow_ptr + shadow_len);
          sw.buf.push_back(0x01);  // use sun for shading
          sw.buf.push_back(0x00);  // display shadows
        }
        static constexpr std::uint8_t kAxesHeader[13] = {0,    0, 0, 0, 0, 0, 0x01,
                                                         0x01, 0, 0, 0, 0, 0};
        sw.buf.insert(sw.buf.end(), kAxesHeader, kAxesHeader + 13);
        static constexpr double kAxesDoubles[12] = {0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1};
        for (double v : kAxesDoubles) detail::append_f64(sw.buf, v);
        sw.buf.push_back(0);
        detail::append_u32(sw.buf, 0);  // no hidden entities
        detail::append_u32(sw.buf, static_cast<std::uint32_t>(sc.hidden_layers.size()));
        for (int lh : sc.hidden_layers) sw.backref(lh);
        detail::append_u32(sw.buf, 0);  // no section planes
        sw.buf.push_back(0x01);
        detail::append_f64(sw.buf, -1.0);
        detail::append_f64(sw.buf, -1.0);
        static constexpr std::uint8_t kPageFlags[5] = {0x00, 0x00, 0x01, 0x01, 0x01};
        sw.buf.insert(sw.buf.end(), kPageFlags, kPageFlags + 5);
        detail::append_u32(sw.buf, static_cast<std::uint32_t>(sizeof(kSceneThumbPng)));
        sw.buf.insert(sw.buf.end(), kSceneThumbPng, kSceneThumbPng + sizeof(kSceneThumbPng));
      }
      sb.slots_used = sw.next_slot - first_slot;
      sb.next_pid = sw.next_pid;
      sb.data = std::move(sw.buf);
      scene_block = std::move(sb);
    }

    const std::uint64_t final_next_pid =
        scene_block ? scene_block->next_pid : geometry_writer->next_pid;
    for (int i = 0; i < 8; ++i)
      prefix[doc.pid_counter_offset + static_cast<std::size_t>(i)] =
          static_cast<std::uint8_t>(final_next_pid >> (8 * i));
    out.insert(out.end(), prefix.begin(), prefix.end());
    detail::append_u32(out, static_cast<std::uint32_t>(material_count));
    out.insert(out.end(), material_writer.buf.begin(), material_writer.buf.end());

    // material_insert_pos -> layer_insert_pos: Layer0 (and any already-existing layers) plus the
    // layer_count field, unmodified except for that count.
    ByteBuffer middle1(data + doc.material_insert_pos, data + doc.layer_insert_pos);
    std::size_t layer_count_rel = doc.layer_count_pos - doc.material_insert_pos;
    detail::write_u32_at(middle1, layer_count_rel,
                         static_cast<std::uint32_t>(doc.orig_layer_count + layer_count));
    if (document_options && document_options->next_persistent_id) {
      const auto base = std::max<std::uint64_t>(doc.next_pid, document_options->next_persistent_id);
      const auto patch = [&](std::size_t offset, std::uint64_t id) {
        auto encoded = geometry_writer->encode_pid(id);
        middle1.erase(middle1.begin() + static_cast<std::ptrdiff_t>(offset),
                      middle1.begin() + static_cast<std::ptrdiff_t>(offset + 2));
        middle1.insert(middle1.begin() + static_cast<std::ptrdiff_t>(offset), encoded.begin(),
                       encoded.end());
      };
      patch(doc.layer0_material_pid_offset - doc.material_insert_pos, base + 4);
      patch(doc.layer0_pid_offset - doc.material_insert_pos, base + 3);
    }
    out.insert(out.end(), middle1.begin(), middle1.end());
    if (layer_writer) out.insert(out.end(), layer_writer->buf.begin(), layer_writer->buf.end());

    // layer_insert_pos -> def_count_pos: just the active-layer anchor, which needs
    // +material_shift (never +layer_shift - Layer0 itself never moves just because more layers
    // are appended after it).
    ByteBuffer middle2a(data + doc.layer_insert_pos, data + doc.def_count_pos);
    if (mshift) {
      detail::shift_ref(middle2a, doc.active_layer_ref_pos - doc.layer_insert_pos, mshift);
    }
    out.insert(out.end(), middle2a.begin(), middle2a.end());

    detail::append_u32(out, static_cast<std::uint32_t>(doc.orig_def_count + definition_count));
    if (definition_writer)
      out.insert(out.end(), definition_writer->buf.begin(), definition_writer->buf.end());

    // def_count_pos+4 -> root_count_pos: any already-existing definitions (none, in the blank
    // document), unmodified.
    out.insert(out.end(), data + doc.def_count_pos + 4, data + doc.root_count_pos);

    detail::append_u32(out, static_cast<std::uint32_t>(new_root_count));
    out.insert(out.end(), data + doc.root_count_pos + 4, data + doc.tail_pos);
    out.insert(out.end(), geometry_writer->buf.begin(), geometry_writer->buf.end());

    ByteBuffer tail(data + doc.tail_pos, data + doc.data.size());
    if (document_options) {
      detail::patch_style_items(tail, doc.saved_style_items_tail_rel, doc.style_item_count,
                                *document_options);
      detail::patch_style_items(tail, doc.working_style_items_tail_rel, doc.style_item_count,
                                *document_options);
    }

    // A ref-shift that widens to the 6-byte escape form or a multi-byte PID patch grows the tail
    // buffer at that point, pushing every later position forward - so every action is applied in
    // ascending original-offset order, tracking that growth.
    struct Action {
      std::size_t pos;
      bool is_ref;
      std::optional<std::uint64_t> pid;
    };

    std::map<std::size_t, int> tail_shifts;
    for (std::size_t pos : doc.tail_ref_positions) tail_shifts[pos] = total_tail_shift;
    if (scene_block) {
      for (std::size_t pos : doc.font_tail_refs) tail_shifts[pos] += scene_block->slots_used;
      const std::uint16_t raw_style0 =
          static_cast<std::uint16_t>(data[doc.tail_pos + doc.style_tail_refs[0]]) |
          (static_cast<std::uint16_t>(data[doc.tail_pos + doc.style_tail_refs[0] + 1]) << 8);
      const std::uint16_t raw_style1 =
          static_cast<std::uint16_t>(data[doc.tail_pos + doc.style_tail_refs[1]]) |
          (static_cast<std::uint16_t>(data[doc.tail_pos + doc.style_tail_refs[1] + 1]) << 8);
      tail_shifts[doc.style_tail_refs[0]] = scene_block->style_slot - static_cast<int>(raw_style0);
      tail_shifts[doc.style_tail_refs[1]] =
          scene_block->style_class_slot - static_cast<int>(raw_style1 & 0x7FFFu);
    }

    std::vector<Action> actions;
    for (std::size_t pos : doc.tail_ref_positions) actions.push_back({pos, true, std::nullopt});
    if (document_options && document_options->next_persistent_id) {
      const auto base = std::max<std::uint64_t>(doc.next_pid, document_options->next_persistent_id);
      actions.push_back({doc.arial_font_pid_tail_rel, false, base + 1});   // dim style font
      actions.push_back({doc.tahoma_font_pid_tail_rel, false, base + 2});  // text style font
      actions.push_back({doc.saved_style_pid_tail_rel, false, base});      // saved style
    }
    std::sort(actions.begin(), actions.end(),
              [](const Action& a, const Action& b) { return a.pos < b.pos; });

    std::size_t growth = 0;
    std::size_t style_start = doc.style_object_tail_rel;
    std::size_t style_end = 0;
    for (const auto& act : actions) {
      std::size_t here = act.pos + growth;
      if (act.pos == doc.style_tail_refs[0]) style_end = here;
      if (act.pid) {
        auto encoded = geometry_writer->encode_pid(*act.pid);
        tail.erase(tail.begin() + here, tail.begin() + here + 2);
        tail.insert(tail.begin() + here, encoded.begin(), encoded.end());
        growth += encoded.size() - 2;
      } else if (act.is_ref) {
        growth += detail::shift_ref(tail, here, tail_shifts[act.pos]);
      }
      if (act.pos < doc.style_object_tail_rel) style_start = doc.style_object_tail_rel + growth;
    }

    if (scene_block) {
      auto encode_backref = [](int slot) -> ByteBuffer {
        ByteBuffer b;
        if (slot < 0x7FFF) {
          detail::append_u16(b, static_cast<std::uint32_t>(slot));
        } else {
          detail::append_u16(b, 0x7FFF);
          detail::append_u32(b, static_cast<std::uint32_t>(slot));
        }
        return b;
      };
      if (!(doc.page_list_tail_rel < style_start && style_start < style_end &&
            tail[style_start] == 0xFF && tail[style_start + 1] == 0xFF)) {
        throw SkpWriteError("scaffold style object not where expected");
      }
      const ByteBuffer style_ref = encode_backref(scene_block->style_slot);
      tail.erase(tail.begin() + static_cast<std::ptrdiff_t>(style_start),
                 tail.begin() + static_cast<std::ptrdiff_t>(style_end));
      tail.insert(tail.begin() + static_cast<std::ptrdiff_t>(style_start), style_ref.begin(),
                  style_ref.end());

      const std::size_t count_pos = doc.page_list_tail_rel + 4;
      detail::write_u32_at(tail, count_pos, static_cast<std::uint32_t>(scenes.size()));
      const ByteBuffer first_ref = encode_backref(scene_block->first_scene_slot);
      ByteBuffer splice_buf;
      splice_buf.reserve(scene_block->data.size() + first_ref.size());
      splice_buf.insert(splice_buf.end(), scene_block->data.begin(), scene_block->data.end());
      splice_buf.insert(splice_buf.end(), first_ref.begin(), first_ref.end());
      tail.erase(tail.begin() + static_cast<std::ptrdiff_t>(count_pos + 4),
                 tail.begin() + static_cast<std::ptrdiff_t>(count_pos + 6));
      tail.insert(tail.begin() + static_cast<std::ptrdiff_t>(count_pos + 4), splice_buf.begin(),
                  splice_buf.end());
    }
    // Last, as the strings change its length; nothing patched above comes before it.
    if (document_options && document_options->shadow_info) {
      const auto at = tail.begin() + static_cast<std::ptrdiff_t>(doc.shadow_info_tail_rel);
      const auto next =
          tail.erase(at, at + static_cast<std::ptrdiff_t>(doc.shadow_info_len + 1));  // + use sun
      const ByteBuffer fields = detail::pack_shadow_fields(*document_options->shadow_info);
      tail.insert(next, fields.begin(), fields.end());
    }
    out.insert(out.end(), tail.begin(), tail.end());
    return out;
  }
};

// ===============================================================================================
// ComponentDefinitionBuilder (method bodies)
// ===============================================================================================

ComponentDefinitionBuilder::ComponentDefinitionBuilder(std::unique_ptr<Impl> impl)
    : impl_(std::move(impl)) {}

ComponentDefinitionBuilder::~ComponentDefinitionBuilder() = default;

const std::string& ComponentDefinitionBuilder::name() const noexcept { return impl_->name; }

bool ComponentDefinitionBuilder::closed() const noexcept { return impl_->closed; }

void ComponentDefinitionBuilder::check_writable(const std::string& action) const {
  if (impl_->closed) {
    throw SkpWriteError("component definition '" + impl_->name +
                        "' has already closed (close() was already called) - cannot add more " +
                        action + " to it");
  }
}

void ComponentDefinitionBuilder::add_face(const std::vector<Point3>& points,
                                          const FaceOptions& options) {
  check_writable("faces");
  detail::check_material_handle(*impl_->skp, options.material, "material");
  detail::check_material_handle(*impl_->skp, options.back_material, "back_material");
  detail::check_layer_handle(*impl_->skp, options.layer);
  detail::check_finite_points(points, "face");
  if (points.size() < 3) throw SkpWriteError("a face needs at least 3 points");
  for (const auto& hole : options.holes) detail::check_finite_points(hole, "face hole");
  OrderedAttributeDictList dicts =
      detail::named_dicts(options.dictionaries, options.attributes, options.attribute_dict_name,
                          options.attribute_dicts, options.ordered_attribute_dicts);
  auto front_uv = detail::scale_pins(options.front_uv, impl_->skp->impl_->applied_sizes,
                                     options.material.value_or(0));
  auto back_uv = detail::scale_pins(options.back_uv, impl_->skp->impl_->applied_sizes,
                                    options.back_material.value_or(0));
  impl_->new_entity_count += detail::write_face_or_triangulate(
      *impl_->writer, points, impl_->vertex_slots, impl_->edge_registry,
      options.material.value_or(0), options.layer.value_or(0), options.back_material.value_or(0),
      options.hidden, options.soft_edges, options.smooth_edges, options.hidden_edges, front_uv,
      back_uv, dicts, options.auto_triangulate, options.holes, options.locked,
      options.casts_shadows, options.receives_shadows);
}

void ComponentDefinitionBuilder::add_circle(Point3 center, Point3 normal, double radius,
                                            const CircleOptions& options) {
  check_writable("faces");
  detail::check_material_handle(*impl_->skp, options.material, "material");
  detail::check_material_handle(*impl_->skp, options.back_material, "back_material");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->new_entity_count +=
      detail::do_add_circle(*impl_->writer, impl_->vertex_slots, impl_->edge_registry,
                            impl_->skp->impl_->applied_sizes, center, normal, radius, options);
}

void ComponentDefinitionBuilder::add_arc(Point3 center, Point3 normal, double radius,
                                         double start_angle, double end_angle,
                                         const ArcOptions& options) {
  check_writable("arcs");
  impl_->new_entity_count +=
      detail::do_add_arc(*impl_->writer, impl_->vertex_slots, impl_->edge_registry, center, normal,
                         radius, start_angle, end_angle, options);
}

void ComponentDefinitionBuilder::add_polyline(const std::vector<Point3>& points,
                                              const PolylineOptions& options) {
  check_writable("polylines");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->new_entity_count += detail::do_add_polyline(*impl_->writer, impl_->vertex_slots,
                                                     impl_->edge_registry, points, options);
}

void ComponentDefinitionBuilder::add_construction_line(Point3 point, std::optional<Point3> point2,
                                                       std::optional<Point3> direction,
                                                       const GuideOptions& options) {
  check_writable("construction lines");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->writer->write_construction_line(point, point2, direction, options);
  impl_->new_entity_count += 1;
}

void ComponentDefinitionBuilder::add_dimension(Point3 p1, Point3 p2, double offset) {
  check_writable("dimensions");
  impl_->writer->write_dimension(p1, p2, offset);
  impl_->new_entity_count += 1;
}

void ComponentDefinitionBuilder::add_dimension(Point3 p1, Point3 p2, Point3 offset_vector) {
  add_dimension(p1, p2, offset_vector, {});
}

void ComponentDefinitionBuilder::add_dimension(Point3 p1, Point3 p2, Point3 offset_vector,
                                               const DimensionOptions& options) {
  detail::check_layer_handle(*impl_->skp, options.layer);
  check_writable("dimensions");
  impl_->writer->write_dimension(p1, p2, 0.0, offset_vector, options);
  impl_->new_entity_count += 1;
}

void ComponentDefinitionBuilder::add_text(const std::string& text, Point3 point, Point3 leader,
                                          const TextOptions& options) {
  check_writable("text");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->writer->write_text(text, point, leader, options);
  impl_->new_entity_count += 1;
}

void ComponentDefinitionBuilder::add_construction_point(Point3 position,
                                                        const GuideOptions& options) {
  check_writable("construction points");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->writer->write_construction_point(position, options);
  impl_->new_entity_count += 1;
}

void ComponentDefinitionBuilder::add_section_plane(Point3 point, Point3 normal,
                                                   const SectionPlaneOptions& options) {
  check_writable("section planes");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->writer->write_section_plane(point, normal, options);
  impl_->new_entity_count += 1;
}

void ComponentDefinitionBuilder::add_instance(const ComponentDefinitionBuilder& definition,
                                              const InstanceOptions& options) {
  check_writable("instances");
  detail::check_material_handle(*impl_->skp, options.material, "material");
  detail::check_layer_handle(*impl_->skp, options.layer);
  if (definition.impl_->skp != impl_->skp) {
    throw SkpWriteError("component definition '" + definition.name() +
                        "' belongs to a different builder (a different create() call) - "
                        "its slot number is meaningless here");
  }
  if (&definition == this) {
    throw SkpWriteError("component definition '" + impl_->name +
                        "' cannot nest an instance of itself");
  }
  auto matrix = detail::resolve_placement(options.translation, options.matrix3x3, options.rotation);
  OrderedAttributeDictList dicts =
      detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                      options.attribute_dicts, options.ordered_attribute_dicts);
  impl_->new_entity_count += impl_->writer->write_instance(
      definition.slot(), options.name.value_or(definition.name()), options.translation, matrix,
      options.material.value_or(0), options.layer.value_or(0), dicts, options.hidden,
      options.locked, options.casts_shadows, options.receives_shadows);
}

void ComponentDefinitionBuilder::add_group_instance(const ComponentDefinitionBuilder& definition,
                                                    const GroupInstanceOptions& options) {
  check_writable("groups");
  detail::check_material_handle(*impl_->skp, options.material, "material");
  detail::check_layer_handle(*impl_->skp, options.layer);
  if (definition.impl_->skp != impl_->skp) {
    throw SkpWriteError("component definition '" + definition.name() +
                        "' belongs to a different builder (a different create() call) - "
                        "its slot number is meaningless here");
  }
  if (&definition == this) {
    throw SkpWriteError("component definition '" + impl_->name +
                        "' cannot nest a group instance of itself");
  }
  auto matrix = detail::resolve_placement(options.translation, options.matrix3x3, options.rotation);
  OrderedAttributeDictList dicts =
      detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                      options.attribute_dicts, options.ordered_attribute_dicts);
  definition.impl_->mark_as_group();
  impl_->new_entity_count += impl_->writer->write_group(
      definition.slot(), options.name.value_or(definition.name()), options.translation, matrix,
      options.material.value_or(0), options.layer.value_or(0), dicts, options.hidden,
      options.locked, options.casts_shadows, options.receives_shadows);
}

int ComponentDefinitionBuilder::slot() const noexcept { return impl_->slot; }

void ComponentDefinitionBuilder::close() {
  if (impl_->closed)
    throw SkpWriteError("component definition '" + impl_->name + "' has already closed");
  if (impl_->new_entity_count == 0) {
    throw SkpWriteError("component definition '" + impl_->name +
                        "' has no geometry - add at least one face");
  }
  detail::write_u32_at(impl_->writer->buf, impl_->count_patch_pos,
                       static_cast<std::uint32_t>(impl_->new_entity_count));
  impl_->group_type_pos = impl_->writer->write_definition_tail(impl_->name, impl_->options);
  impl_->closed = true;
  // ComponentDefinitionBuilder is a friend of SkpBuilder (create.hpp), so this is allowed to
  // reach into a *different* SkpBuilder's private impl_ - access control in C++ is per-class,
  // not per-object.
  impl_->skp->impl_->open_definition = nullptr;
  if (impl_->group_placement) {
    impl_->skp->impl_->pending_groups.emplace_back(this, *impl_->group_placement);
  }
}

// ===============================================================================================
// SkpBuilder (method bodies) - struct SkpBuilder::Impl itself is defined further up, alongside
// ComponentDefinitionBuilder::Impl.
// ===============================================================================================

SkpBuilder::SkpBuilder() : impl_(std::make_unique<Impl>()) {}

SkpBuilder::~SkpBuilder() = default;

void SkpBuilder::set_guid(const std::string& guid) {
  impl_->model_guid = detail::archive_uuid(guid);
}

namespace {
Point3 default_camera_up(const Point3& eye, const Point3& target) {
  const double dx = target[0] - eye[0];
  const double dy = target[1] - eye[1];
  const double dz = target[2] - eye[2];
  const double len = std::hypot(dx, dy, dz);
  if (!(len > 0.0) || !std::isfinite(len)) {
    throw SkpWriteError("camera eye and target coincide");
  }
  const double nx = dx / len, ny = dy / len, nz = dz / len;
  const double ux = -nz * nx, uy = -nz * ny, uz = 1.0 - nz * nz;
  const double ulen = std::hypot(ux, uy, uz);
  if (ulen < 1e-9) return {0.0, 1.0, 0.0};
  return {ux / ulen, uy / ulen, uz / ulen};
}

detail::CameraBodyParams validate_camera(const Point3& eye, const Point3& target,
                                         const std::optional<Point3>& up_opt, bool perspective,
                                         double fov, double ortho_height) {
  for (double v : eye) {
    if (!std::isfinite(v)) throw SkpWriteError("camera values must be finite numbers");
  }
  for (double v : target) {
    if (!std::isfinite(v)) throw SkpWriteError("camera values must be finite numbers");
  }
  if (!std::isfinite(fov) || !std::isfinite(ortho_height)) {
    throw SkpWriteError("camera values must be finite numbers");
  }
  if (up_opt) {
    for (double v : *up_opt) {
      if (!std::isfinite(v)) throw SkpWriteError("camera values must be finite numbers");
    }
  }
  const double dx = target[0] - eye[0];
  const double dy = target[1] - eye[1];
  const double dz = target[2] - eye[2];
  const double dlen = std::hypot(dx, dy, dz);
  if (!(dlen > 0.0)) throw SkpWriteError("camera eye and target coincide");

  const Point3 up = up_opt ? *up_opt : default_camera_up(eye, target);
  const double ulen = std::hypot(up[0], up[1], up[2]);
  const double cx = dy * up[2] - dz * up[1];
  const double cy = dz * up[0] - dx * up[2];
  const double cz = dx * up[1] - dy * up[0];
  if (std::hypot(cx, cy, cz) <= 1e-9 * dlen * std::max(ulen, 1e-300)) {
    throw SkpWriteError("camera up vector is zero or parallel to the view direction");
  }
  if (!(fov > 0.0 && fov < 180.0)) {
    throw SkpWriteError("camera field of view must be between 0 and 180 degrees");
  }
  if (!(ortho_height > 0.0)) {
    throw SkpWriteError("camera ortho_height must be positive");
  }

  detail::CameraBodyParams cp;
  cp.eye = eye;
  cp.target = target;
  cp.up = up;
  cp.clip_near = 1.0;
  cp.clip_far = 1000.0;
  cp.perspective = perspective;
  cp.fov = fov;
  cp.ortho_height = ortho_height;
  return cp;
}
}  // namespace

void SkpBuilder::set_camera(const CameraOptions& options) {
  impl_->custom_camera = validate_camera(options.eye, options.target, options.up,
                                         options.perspective, options.fov, options.ortho_height);
}

void SkpBuilder::add_scene(const std::string& name, const SceneOptions& options) {
  if (name.empty()) throw SkpWriteError("a scene needs a name");
  if (detail::utf8_to_utf16(name).size() >= 0xFFu) {
    throw SkpWriteError("scene name too long to encode (255 char limit)");
  }
  for (const auto& existing : impl_->scenes) {
    if (existing.name == name) throw SkpWriteError("a scene named '" + name + "' already exists");
  }
  const detail::CameraBodyParams cp =
      validate_camera(options.eye, options.target, options.up, options.perspective, options.fov,
                      options.ortho_height);
  if (options.shadow_info) detail::check_shadow_info(*options.shadow_info);
  Impl::StoredScene sc;
  sc.shadow_info = options.shadow_info;
  sc.name = name;
  sc.eye = cp.eye;
  sc.target = cp.target;
  sc.up = cp.up;
  sc.perspective = cp.perspective;
  sc.fov = cp.fov;
  sc.ortho_height = cp.ortho_height;
  std::set<int> seen_layers;
  for (int lh : options.hidden_layers) {
    if (lh <= 0) {
      throw SkpWriteError("hidden_layers has handles add_layer never returned");
    }
    detail::check_layer_handle(*this, lh, "hidden_layers");
    if (seen_layers.insert(lh).second) {
      sc.hidden_layers.push_back(lh);
    }
  }
  impl_->scenes.push_back(std::move(sc));
}

int SkpBuilder::add_material(const std::string& name, Color4 rgba, std::optional<double> opacity) {
  MaterialOptions opts;
  opts.opacity = opacity;
  return add_material(name, rgba, opts);
}

int SkpBuilder::add_material(const std::string& name, Color4 rgba, const MaterialOptions& options) {
  if (impl_->geometry_writer)
    throw SkpWriteError("add_material must be called before any add_face calls");
  if (impl_->layer_writer)
    throw SkpWriteError("add_material must be called before any add_layer calls");
  if (impl_->definition_writer) {
    throw SkpWriteError("add_material must be called before any add_component_definition calls");
  }
  auto it = materials_by_name.find(name);
  if (it != materials_by_name.end()) return it->second;
  OrderedAttributeDictList dicts =
      detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                      options.attribute_dicts, options.ordered_attribute_dicts);
  std::optional<double> opacity = options.opacity;
  if (rgba[3] < 255) {
    if (!opacity.has_value()) opacity = static_cast<double>(rgba[3]) / 255.0;
    rgba[3] = 255;
  }
  int slot = impl_->material_writer.write_material(name, rgba, opacity, dicts);
  materials_by_name[name] = slot;
  impl_->material_count += 1;
  return slot;
}

int SkpBuilder::add_material(const std::string& name, Color3 rgb, std::optional<double> opacity) {
  return add_material(name, Color4{rgb[0], rgb[1], rgb[2], 255}, opacity);
}

int SkpBuilder::add_texture_material(const std::string& name,
                                     const std::filesystem::path& image_path,
                                     std::optional<double> applied_height,
                                     std::optional<double> applied_width,
                                     std::optional<double> opacity,
                                     std::optional<std::string> filename) {
  if (impl_->geometry_writer)
    throw SkpWriteError("add_texture_material must be called before any add_face calls");
  if (impl_->layer_writer)
    throw SkpWriteError("add_texture_material must be called before any add_layer calls");
  if (impl_->definition_writer) {
    throw SkpWriteError(
        "add_texture_material must be called before any add_component_definition calls");
  }
  auto it = materials_by_name.find(name);
  if (it != materials_by_name.end()) return it->second;
  std::ifstream f(image_path, std::ios::binary);
  if (!f) throw SkpWriteError("cannot open texture image file: " + image_path.string());
  ByteBuffer image_bytes((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
  int subtype = detail::detect_image_subtype(image_bytes);
  TextureMaterialOptions options;
  options.width = applied_width.value_or(1.0);
  options.height = applied_height.value_or(1.0);
  if (opacity) options.transparency = *opacity;
  const std::string stored = filename.has_value() ? *filename : image_path.filename().string();
  int slot =
      impl_->material_writer.write_textured_material(name, image_bytes, stored, subtype, options);
  materials_by_name[name] = slot;
  const double applied_w = options.width > 0.0 ? options.width : 1.0;
  const double applied_h = options.height.value_or(1.0);
  impl_->applied_sizes[slot] = {applied_w, applied_h};
  impl_->material_count += 1;
  return slot;
}

int SkpBuilder::add_texture_material(const std::string& name,
                                     const std::filesystem::path& image_path,
                                     const TextureMaterialOptions& options) {
  if (impl_->geometry_writer)
    throw SkpWriteError("add_texture_material must be called before any add_face calls");
  if (impl_->layer_writer)
    throw SkpWriteError("add_texture_material must be called before any add_layer calls");
  if (impl_->definition_writer) {
    throw SkpWriteError(
        "add_texture_material must be called before any add_component_definition calls");
  }
  auto it = materials_by_name.find(name);
  if (it != materials_by_name.end()) return it->second;
  std::ifstream f(image_path, std::ios::binary);
  if (!f) throw SkpWriteError("cannot open texture image file: " + image_path.string());
  ByteBuffer image_bytes((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
  int subtype = detail::detect_image_subtype(image_bytes);
  const std::string stored =
      options.filename.empty() ? image_path.filename().string() : options.filename;
  int slot =
      impl_->material_writer.write_textured_material(name, image_bytes, stored, subtype, options);
  materials_by_name[name] = slot;
  const double applied_w = options.width > 0.0 ? options.width : 1.0;
  const double applied_h = options.height.value_or(1.0);
  impl_->applied_sizes[slot] = {applied_w, applied_h};
  impl_->material_count += 1;
  return slot;
}

int SkpBuilder::add_texture_material_bytes(const std::string& name, const ByteBuffer& image_bytes,
                                           const TextureMaterialOptions& options) {
  if (impl_->geometry_writer)
    throw SkpWriteError("add_texture_material_bytes must be called before any add_face calls");
  if (impl_->layer_writer)
    throw SkpWriteError("add_texture_material_bytes must be called before any add_layer calls");
  if (impl_->definition_writer) {
    throw SkpWriteError(
        "add_texture_material_bytes must be called before any add_component_definition calls");
  }
  auto it = materials_by_name.find(name);
  if (it != materials_by_name.end()) return it->second;
  if (image_bytes.empty()) throw SkpWriteError("empty texture image bytes for material: " + name);
  int subtype = detail::detect_image_subtype(image_bytes);
  const std::string stored =
      options.stored_filename.has_value()
          ? *options.stored_filename
          : (options.filename.empty()
                 ? name + (subtype == 1 ? ".jpg" : (subtype == 3 ? ".tif" : ".png"))
                 : options.filename);
  int slot =
      impl_->material_writer.write_textured_material(name, image_bytes, stored, subtype, options);
  materials_by_name[name] = slot;
  const double applied_w = options.width > 0.0 ? options.width : 1.0;
  const double applied_h = options.height.value_or(1.0);
  impl_->applied_sizes[slot] = {applied_w, applied_h};
  impl_->material_count += 1;
  return slot;
}

int SkpBuilder::register_builtin_layer0() {
  if (impl_->geometry_writer)
    throw SkpWriteError("register_builtin_layer0 must be called before any add_face calls");
  if (impl_->layer_writer)
    throw SkpWriteError("register_builtin_layer0 must be called before any add_layer calls");
  if (impl_->definition_writer) {
    throw SkpWriteError(
        "register_builtin_layer0 must be called before any add_component_definition calls");
  }
  auto it = layers_by_name.find("Layer0");
  if (it != layers_by_name.end()) return it->second;
  const std::uint16_t raw_tag =
      detail::read_u16_le(impl_->doc.data, impl_->doc.active_layer_ref_pos);
  int base_slot = 0;
  if (raw_tag == 0x7FFFu) {
    base_slot = static_cast<int>(
        detail::blank_read_u32_le(impl_->doc.data, impl_->doc.active_layer_ref_pos + 2u));
  } else {
    base_slot = static_cast<int>(raw_tag & 0x7FFFu);
  }
  int slot = base_slot + impl_->material_shift();
  layers_by_name["Layer0"] = slot;
  return slot;
}

int SkpBuilder::add_layer(const std::string& name, const LayerOptions& options) {
  if (impl_->geometry_writer)
    throw SkpWriteError("add_layer must be called before any add_face calls");
  if (impl_->definition_writer) {
    throw SkpWriteError("add_layer must be called before any add_component_definition calls");
  }
  auto it = layers_by_name.find(name);
  if (it != layers_by_name.end()) return it->second;
  OrderedAttributeDictList dicts = detail::named_dicts(
      options.extra_dictionaries, options.attributes, options.attribute_dict_name,
      options.attribute_dicts, options.ordered_attribute_dicts);
  if (!impl_->layer_writer) {
    impl_->layer_writer_start = impl_->doc.layer_writer_base_slot + impl_->material_shift();
    impl_->layer_writer.emplace(impl_->layer_writer_start, impl_->material_shifted_class_slot(),
                                impl_->material_writer.next_pid, impl_->doc.attr_container_slot,
                                impl_->doc.attribute_named_slot, impl_->doc.ccamera_slot,
                                &impl_->dim_font_payload);
  }
  impl_->layer_writer->identities = impl_->material_writer.identities;
  int slot = impl_->layer_writer->write_layer(name, true, options.hidden, options.color, dicts);
  layers_by_name[name] = slot;
  impl_->layer_count += 1;
  return slot;
}

// add_component_definition/add_group below both construct a ComponentDefinitionBuilder directly
// (rather than through a shared free-function helper) because its constructor is private with
// `friend class SkpBuilder;` *specifically* - that friendship covers any genuine SkpBuilder::
// member function (both of these are), but not a nested struct (SkpBuilder::Impl, which is why
// the guard-checks/header-write live in SkpBuilder::Impl::begin_definition_header but the
// construction itself doesn't) and not an ordinary free function either (so it can't be
// factored out further without adding an explicit `friend` for it).

ComponentDefinitionBuilder& SkpBuilder::add_component_definition(const std::string& name,
                                                                 const DefinitionOptions& options) {
  detail::archive_uuid(options.guid);
  OrderedAttributeDictList dicts =
      detail::named_dicts(options.dictionaries, options.attributes, options.attribute_dict_name,
                          options.attribute_dicts, options.ordered_attribute_dicts);
  auto [slot, count_patch_pos] =
      impl_->begin_definition_header("add_component_definition", dicts, options.hidden);
  auto cdb_impl = std::make_unique<ComponentDefinitionBuilder::Impl>();
  cdb_impl->skp = this;
  cdb_impl->slot = slot;
  cdb_impl->name = name;
  cdb_impl->count_patch_pos = count_patch_pos;
  cdb_impl->writer = &*impl_->definition_writer;
  cdb_impl->options = options;
  cdb_impl->options.attributes.clear();
  cdb_impl->options.attribute_dicts.clear();
  cdb_impl->options.ordered_attribute_dicts.clear();
  cdb_impl->options.dictionaries.clear();
  impl_->definitions.push_back(std::unique_ptr<ComponentDefinitionBuilder>(
      new ComponentDefinitionBuilder(std::move(cdb_impl))));
  ComponentDefinitionBuilder* raw = impl_->definitions.back().get();
  impl_->open_definition = raw;
  return *raw;
}

ComponentDefinitionBuilder& SkpBuilder::add_group(const GroupOptions& options) {
  detail::check_material_handle(*this, options.material, "material");
  detail::check_layer_handle(*this, options.layer);
  auto matrix = detail::resolve_placement(options.translation, options.matrix3x3, options.rotation);
  OrderedAttributeDictList group_dicts =
      detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                      options.attribute_dicts, options.ordered_attribute_dicts);
  auto [slot, count_patch_pos] = impl_->begin_definition_header("add_group", {}, false);
  auto cdb_impl = std::make_unique<ComponentDefinitionBuilder::Impl>();
  cdb_impl->skp = this;
  cdb_impl->slot = slot;
  cdb_impl->name = options.name.value_or("Group");
  cdb_impl->count_patch_pos = count_patch_pos;
  cdb_impl->writer = &*impl_->definition_writer;
  cdb_impl->mark_as_group();
  cdb_impl->group_placement =
      ComponentDefinitionBuilder::Impl::GroupPlacement{options.translation,
                                                       matrix,
                                                       options.material.value_or(0),
                                                       options.layer.value_or(0),
                                                       group_dicts,
                                                       options.hidden,
                                                       options.locked,
                                                       options.casts_shadows,
                                                       options.receives_shadows};
  impl_->definitions.push_back(std::unique_ptr<ComponentDefinitionBuilder>(
      new ComponentDefinitionBuilder(std::move(cdb_impl))));
  ComponentDefinitionBuilder* raw = impl_->definitions.back().get();
  impl_->open_definition = raw;
  return *raw;
}

void SkpBuilder::add_instance(const ComponentDefinitionBuilder& definition,
                              const InstanceOptions& options) {
  detail::check_material_handle(*this, options.material, "material");
  detail::check_layer_handle(*this, options.layer);
  if (definition.impl_->skp != this) {
    throw SkpWriteError("component definition '" + definition.name() +
                        "' belongs to a different builder (a different create() call) - "
                        "its slot number is meaningless here");
  }
  if (!definition.closed()) {
    throw SkpWriteError("component definition '" + definition.name() +
                        "' is still open - call close() on it before calling add_instance");
  }
  auto matrix = detail::resolve_placement(options.translation, options.matrix3x3, options.rotation);
  OrderedAttributeDictList dicts =
      detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                      options.attribute_dicts, options.ordered_attribute_dicts);
  impl_->ensure_geometry_writer();
  impl_->new_entity_count += impl_->geometry_writer->write_instance(
      definition.slot(), options.name.value_or(definition.name()), options.translation, matrix,
      options.material.value_or(0), options.layer.value_or(0), dicts, options.hidden,
      options.locked, options.casts_shadows, options.receives_shadows);
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_group_instance(const ComponentDefinitionBuilder& definition,
                                    const GroupInstanceOptions& options) {
  detail::check_material_handle(*this, options.material, "material");
  detail::check_layer_handle(*this, options.layer);
  if (definition.impl_->skp != this) {
    throw SkpWriteError("component definition '" + definition.name() +
                        "' belongs to a different builder (a different create() call) - "
                        "its slot number is meaningless here");
  }
  if (!definition.closed()) {
    throw SkpWriteError("component definition '" + definition.name() +
                        "' is still open - call close() on it before calling add_group_instance");
  }
  auto matrix = detail::resolve_placement(options.translation, options.matrix3x3, options.rotation);
  OrderedAttributeDictList dicts =
      detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                      options.attribute_dicts, options.ordered_attribute_dicts);
  impl_->ensure_geometry_writer();
  definition.impl_->mark_as_group();
  impl_->new_entity_count += impl_->geometry_writer->write_group(
      definition.slot(), options.name.value_or(definition.name()), options.translation, matrix,
      options.material.value_or(0), options.layer.value_or(0), dicts, options.hidden,
      options.locked, options.casts_shadows, options.receives_shadows);
  impl_->face_count += 1;
}

void SkpBuilder::add_image(const std::filesystem::path& image_path, double width, double height,
                           const ImageOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  auto matrix = detail::resolve_placement(options.translation, options.matrix3x3, options.rotation);
  int mat =
      add_texture_material("__openskp_image_" + std::to_string(impl_->material_count), image_path,
                           std::nullopt, std::nullopt, std::nullopt, options.filename);
  auto& image_def = add_component_definition("Image" + std::to_string(impl_->definition_count));
  // Standard (0,0)-at-bottom-left, V increasing upward - no vertical flip. Every other UV-related
  // fact in this file is calibrated against real SketchUp output; this one specific sense is NOT
  // (no ground truth available - see add_image's own warning in create.hpp) and could come out
  // upside down in real SketchUp if its texture sampling flips V the other way.
  FaceOptions face_opts;
  face_opts.material = mat;
  face_opts.front_uv = UvCorrespondence{
      UvPoint{Point3{0.0, 0.0, 0.0}, {0.0, 0.0}},
      UvPoint{Point3{width, 0.0, 0.0}, {1.0, 0.0}},
      UvPoint{Point3{0.0, height, 0.0}, {0.0, 1.0}},
  };
  image_def.add_face({{0.0, 0.0, 0.0}, {width, 0.0, 0.0}, {width, height, 0.0}, {0.0, height, 0.0}},
                     face_opts);
  image_def.close();
  impl_->ensure_geometry_writer();
  impl_->new_entity_count += impl_->geometry_writer->write_image(
      image_def.slot(), options.translation, matrix, options.layer.value_or(0), options.hidden);
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_face(const std::vector<Point3>& points, const FaceOptions& options) {
  detail::check_material_handle(*this, options.material, "material");
  detail::check_material_handle(*this, options.back_material, "back_material");
  detail::check_layer_handle(*this, options.layer);
  detail::check_finite_points(points, "face");
  if (points.size() < 3) throw SkpWriteError("a face needs at least 3 points");
  for (const auto& hole : options.holes) detail::check_finite_points(hole, "face hole");
  OrderedAttributeDictList dicts =
      detail::named_dicts(options.dictionaries, options.attributes, options.attribute_dict_name,
                          options.attribute_dicts, options.ordered_attribute_dicts);
  impl_->ensure_geometry_writer();
  auto front_uv =
      detail::scale_pins(options.front_uv, impl_->applied_sizes, options.material.value_or(0));
  auto back_uv =
      detail::scale_pins(options.back_uv, impl_->applied_sizes, options.back_material.value_or(0));
  impl_->new_entity_count += detail::write_face_or_triangulate(
      *impl_->geometry_writer, points, impl_->vertex_slots, impl_->edge_registry,
      options.material.value_or(0), options.layer.value_or(0), options.back_material.value_or(0),
      options.hidden, options.soft_edges, options.smooth_edges, options.hidden_edges, front_uv,
      back_uv, dicts, options.auto_triangulate, options.holes, options.locked,
      options.casts_shadows, options.receives_shadows);
  impl_->face_count += 1;
}

void SkpBuilder::add_circle(Point3 center, Point3 normal, double radius,
                            const CircleOptions& options) {
  detail::check_material_handle(*this, options.material, "material");
  detail::check_material_handle(*this, options.back_material, "back_material");
  detail::check_layer_handle(*this, options.layer);
  detail::resolve_attribute_dicts(options.attributes, options.attribute_dict_name,
                                  options.attribute_dicts, options.ordered_attribute_dicts);
  Point3 n = detail::normalize3(normal);
  detail::positive_radius(radius);
  detail::check_finite_curve(center, n, radius);
  impl_->ensure_geometry_writer();
  impl_->new_entity_count +=
      detail::do_add_circle(*impl_->geometry_writer, impl_->vertex_slots, impl_->edge_registry,
                            impl_->applied_sizes, center, normal, radius, options);
  impl_->face_count += 1;
}

void SkpBuilder::add_arc(Point3 center, Point3 normal, double radius, double start_angle,
                         double end_angle, const ArcOptions& options) {
  Point3 n = detail::normalize3(normal);
  detail::positive_radius(radius);
  detail::check_finite_curve(center, n, radius, start_angle, end_angle);
  impl_->ensure_geometry_writer();
  impl_->new_entity_count +=
      detail::do_add_arc(*impl_->geometry_writer, impl_->vertex_slots, impl_->edge_registry, center,
                         normal, radius, start_angle, end_angle, options);
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_polyline(const std::vector<Point3>& points, const PolylineOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  detail::check_finite_points(points, "polyline");
  if (points.size() < 2) throw SkpWriteError("a polyline needs at least 2 points");
  impl_->ensure_geometry_writer();
  impl_->new_entity_count += detail::do_add_polyline(*impl_->geometry_writer, impl_->vertex_slots,
                                                     impl_->edge_registry, points, options);
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_dimension(Point3 p1, Point3 p2, double offset) {
  detail::ArchiveWriter::prepare_dimension(p1, p2, offset);
  impl_->ensure_geometry_writer();
  impl_->geometry_writer->write_dimension(p1, p2, offset);
  impl_->new_entity_count += 1;
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_dimension(Point3 p1, Point3 p2, Point3 offset_vector) {
  add_dimension(p1, p2, offset_vector, {});
}

void SkpBuilder::add_dimension(Point3 p1, Point3 p2, Point3 offset_vector,
                               const DimensionOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  detail::ArchiveWriter::prepare_dimension(p1, p2, 0.0, offset_vector, options.measure_axis);
  impl_->ensure_geometry_writer();
  impl_->geometry_writer->write_dimension(p1, p2, 0.0, offset_vector, options);
  impl_->new_entity_count += 1;
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_text(const std::string& text, Point3 point, Point3 leader) {
  add_text(text, point, leader, {});
}

void SkpBuilder::add_text(const std::string& text, Point3 point, Point3 leader,
                          const TextOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  detail::ArchiveWriter::prepare_text(text, point, leader, options);
  impl_->ensure_geometry_writer();
  impl_->geometry_writer->write_text(text, point, leader, options);
  impl_->new_entity_count += 1;
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_construction_line(Point3 point, std::optional<Point3> point2,
                                       std::optional<Point3> direction,
                                       const GuideOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  detail::ArchiveWriter::resolve_construction_line_params(point, point2, direction);
  detail::guide_dicts(options);
  impl_->ensure_geometry_writer();
  impl_->geometry_writer->write_construction_line(point, point2, direction, options);
  impl_->new_entity_count += 1;
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_construction_point(Point3 position, const GuideOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  detail::ArchiveWriter::validate_construction_point(position);
  detail::guide_dicts(options);
  impl_->ensure_geometry_writer();
  impl_->geometry_writer->write_construction_point(position, options);
  impl_->new_entity_count += 1;
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

void SkpBuilder::add_section_plane(Point3 point, Point3 normal,
                                   const SectionPlaneOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  impl_->ensure_geometry_writer();
  impl_->geometry_writer->write_section_plane(point, normal, options);
  impl_->new_entity_count += 1;
  impl_->face_count += 1;  // reuses the "at least one root entity" check in to_bytes
}

ByteBuffer SkpBuilder::to_bytes() { return impl_->to_bytes(); }

void SkpBuilder::set_next_persistent_id(const std::string& entity_class, std::uint64_t id) {
  static const std::set<std::string> classes = {"CMaterial",
                                                "CLayer",
                                                "CComponentDefinition",
                                                "CComponentInstance",
                                                "CGroup",
                                                "CImage",
                                                "CVertex",
                                                "CEdge",
                                                "CFace",
                                                "CArcCurve",
                                                "CConstructionPoint",
                                                "CConstructionLine",
                                                "CText",
                                                "CDimensionLinear",
                                                "CSectionPlane"};
  if (!classes.count(entity_class)) throw SkpWriteError("unsupported persistent ID entity class");
  impl_->material_writer.identities->validate(id);
  impl_->material_writer.identities->pending[entity_class] = id;
}

void SkpBuilder::set_geometry_persistent_ids(
    const std::map<Point3, std::uint64_t>& vertices,
    const std::map<std::pair<Point3, Point3>, std::uint64_t>& edges) {
  for (const auto& [point, id] : vertices) {
    impl_->material_writer.identities->validate(id);
    for (double v : point)
      if (!std::isfinite(v)) throw SkpWriteError("non-finite identity vertex");
  }
  for (const auto& [edge, id] : edges) {
    impl_->material_writer.identities->validate(id);
    for (const auto& p : {edge.first, edge.second})
      for (double v : p)
        if (!std::isfinite(v)) throw SkpWriteError("non-finite identity edge");
    if (edge.second < edge.first) throw SkpWriteError("identity edge endpoints must be sorted");
  }
  impl_->material_writer.identities->vertices = vertices;
  impl_->material_writer.identities->edges = edges;
}

void SkpBuilder::set_document_options(const DocumentOptions& options) {
  if (options.length_unit < 0 || options.length_unit > 5 || options.length_precision < 0 ||
      options.length_precision > 6)
    throw SkpWriteError("invalid decimal display units or precision");
  for (const auto& item : options.style_items)
    if (!std::isfinite(item.second) || item.second < -2147483648.0 || item.second > 4294967295.0)
      throw SkpWriteError("style scalar is out of range");
  if (options.shadow_info) detail::check_shadow_info(*options.shadow_info);
  if (options.next_persistent_id && (impl_->material_count || impl_->layer_writer ||
                                     impl_->definition_writer || impl_->geometry_writer))
    throw SkpWriteError("configure persistent IDs before adding entities");
  if (options.next_persistent_id >
      static_cast<std::uint64_t>(std::numeric_limits<EntityId>::max()) - 5)
    throw SkpWriteError("next_persistent_id is out of range");
  impl_->document_options = options;
  impl_->material_writer.identities->reserved_end = options.next_persistent_id;
  if (options.next_persistent_id)
    impl_->material_writer.next_pid =
        std::max<std::uint64_t>(impl_->doc.next_pid, options.next_persistent_id) + 5;
}

void SkpBuilder::save(const std::filesystem::path& path) {
  ByteBuffer bytes = to_bytes();
  std::ofstream f(path, std::ios::binary);
  if (!f) throw SkpWriteError("cannot open output file for writing: " + path.string());
  f.write(reinterpret_cast<const char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
  if (!f) throw SkpWriteError("failed writing output file: " + path.string());
}

std::unique_ptr<SkpBuilder> create() { return std::make_unique<SkpBuilder>(); }

std::unique_ptr<SkpBuilder> create(const OrderedAttributeDictList& model_attribute_dicts) {
  if (model_attribute_dicts.empty()) return create();
  detail::validate_ordered_attribute_dicts(model_attribute_dicts);
  detail::ClassicDefaults defaults;
  defaults.model_attribute_dicts = model_attribute_dicts;
  return detail::create_with_blank_document(detail::build_blank_v17(defaults), std::nullopt);
}

namespace detail {
std::unique_ptr<SkpBuilder> create_with_blank_document(
    BlankDocument doc, std::optional<std::array<std::uint8_t, 16>> model_guid) {
  struct Reset {
    ~Reset() { g_custom_blank_doc.reset(); }
  } reset;

  g_custom_blank_doc.emplace(std::move(doc), model_guid);
  return std::make_unique<SkpBuilder>();
}
}  // namespace detail

void ComponentDefinitionBuilder::add_construction_line(Point3 point, Point3 direction,
                                                       double start_param, double end_param,
                                                       const GuideOptions& options) {
  check_writable("construction lines");
  detail::check_layer_handle(*impl_->skp, options.layer);
  impl_->new_entity_count +=
      impl_->writer->write_construction_line(point, direction, start_param, end_param, options);
}

void SkpBuilder::add_construction_line(Point3 point, Point3 direction, double start_param,
                                       double end_param, const GuideOptions& options) {
  detail::check_layer_handle(*this, options.layer);
  const double dlen = std::hypot(direction[0], direction[1], direction[2]);
  for (double v : {point[0], point[1], point[2], start_param, end_param})
    if (!std::isfinite(v)) throw SkpWriteError("construction line must be finite");
  if (!std::isfinite(dlen) || dlen == 0.0)
    throw SkpWriteError("add_construction_line: direction must be finite and nonzero");
  detail::guide_dicts(options);
  impl_->ensure_geometry_writer();
  impl_->new_entity_count += impl_->geometry_writer->write_construction_line(
      point, direction, start_param, end_param, options);
  impl_->face_count += 1;
}

}  // namespace openskp
