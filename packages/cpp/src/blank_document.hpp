#pragma once

// Construct an empty classic-format (SketchUp 2017, v17) `.skp` document in code.
//
// Every record of the empty MFC `CArchive` document is written field by field through named
// builder methods and named constants — no bundled binary file, hex blob, or compressed template
// is read or embedded. As each section is emitted, the builder tracks the 1-based MFC store-map
// slots and byte offsets that `create.cpp` splices into or patches when writing geometry,
// materials, layers, component definitions, scenes, and document options.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include <openskp/create.hpp>

namespace openskp {
namespace detail {

inline constexpr const char* kScaffoldSha256 =
    "2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5";

// MFC CArchive UTF-16LE string prefix marker.
inline constexpr std::array<std::uint8_t, 3> kUtf16StringMarker = {0xFF, 0xFE, 0xFF};

// CAttributeNamed value-type tags used in OptionsManager providers, ModelProperties, and
// model/Layer0 attribute dictionaries.
inline constexpr std::uint8_t kBlankAttrNull = 0x00;
inline constexpr std::uint8_t kBlankAttrByte = 0x02;
inline constexpr std::uint8_t kBlankAttrShort = 0x03;
inline constexpr std::uint8_t kBlankAttrInt32 = 0x04;
inline constexpr std::uint8_t kBlankAttrFloat = 0x05;
inline constexpr std::uint8_t kBlankAttrDouble = 0x06;
inline constexpr std::uint8_t kBlankAttrBool = 0x07;
inline constexpr std::uint8_t kBlankAttrColor = 0x08;
inline constexpr std::uint8_t kBlankAttrTime = 0x09;
inline constexpr std::uint8_t kBlankAttrString = 0x0A;
inline constexpr std::uint8_t kBlankAttrArray = 0x0B;
inline constexpr std::uint8_t kBlankAttrLength = 0x0C;
inline constexpr std::uint8_t kBlankAttrPoint3d = 0x11;
inline constexpr std::uint8_t kBlankAttrVector3d = 0x12;

// CSkpStyle typed-property value tags.
inline constexpr std::uint32_t kStyleBool = 1;
inline constexpr std::uint32_t kStyleInt32 = 3;
inline constexpr std::uint32_t kStyleUint32 = 4;
inline constexpr std::uint32_t kStyleColor = 5;
inline constexpr std::uint32_t kStyleFloat32 = 6;
inline constexpr std::uint32_t kStyleFloat64 = 7;

// File-header defaults (deterministic OpenSKP UUIDv5 under RFC 4122 OID namespace).
inline constexpr const char* kFileMagicText = "SketchUp Model";
inline constexpr const char* kVersionStringV17 = "{17.0.1}";
inline constexpr const char* kDefaultModelGuid = "76774bbc-1cde-5fba-b9ba-6914fe7e4bda";
inline constexpr std::uint32_t kDefaultSaveTimestampUnix = 946684800u;  // 2000-01-01T00:00:00Z
inline constexpr std::uint32_t kUtf16LeCodepage = 1200u;  // Windows UTF-16LE code page (0x04B0)
inline constexpr std::uint64_t kInitialNextPersistentId = 6u;

// Persistent entity IDs assigned in the empty document (1..5 -> next free PID = 6).
inline constexpr std::uint64_t kSavedStylePid = 1u;
inline constexpr std::uint64_t kDimStyleFontPid = 2u;
inline constexpr std::uint64_t kTextStyleFontPid = 3u;
inline constexpr std::uint64_t kLayer0Pid = 4u;
inline constexpr std::uint64_t kLayer0MaterialPid = 5u;

// Saved and working CSkpStyle GUIDs and plain OpenSKP style metadata.
inline constexpr const char* kDefaultSavedStyleGuid = "d2957f00-13db-5621-8993-cee60bbb9f03";
inline constexpr const char* kDefaultWorkingStyleGuid = "9cc8082f-1730-5af9-a42a-02571a0803bb";
inline constexpr const char* kDefaultStyleName = "OpenSKP Default";
inline constexpr const char* kDefaultStyleDescription =
    "Plain white background with neutral front and back face shading.";

// OpenSKP start camera rule:
//   - target at world origin (0, 0, 0);
//   - eye at (90, -120, 80) inches in the front-right-top (+X, -Y, +Z) octant:
//     horizontal distance hypot(90, -120) = 150 in (3-4-5 right triangle * 30),
//     eye-to-origin distance hypot(150, 80) = 170 in (8-15-17 right triangle * 10);
//   - up = world +Z orthogonalized against view direction (-9/17, 12/17, -8/17),
//     giving exact rational unit vector (-24/85, 32/85, 15/17);
//   - 35 deg vertical field of view in 3D perspective, 150 in parallel height,
//     near/far clip planes at 1 in and 2000 in.
inline constexpr Point3 kDefaultCameraEye = {90.0, -120.0, 80.0};
inline constexpr Point3 kDefaultCameraTarget = {0.0, 0.0, 0.0};
inline constexpr Point3 kDefaultCameraUp = {-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0};
inline constexpr double kDefaultCameraClipNear = 1.0;
inline constexpr double kDefaultCameraClipFar = 2000.0;
inline constexpr bool kDefaultCameraPerspective = true;
inline constexpr double kDefaultCameraFov = 35.0;
inline constexpr double kDefaultCameraOrthoHeight = 150.0;

// Default unlocated shadow settings (no city/country, 0 lat/lon/TZ, 2025 vernal equinox 14:00 UTC).
inline constexpr std::uint32_t kDefaultShadowTimeUnix = 1742479200u;  // 2025-03-20T14:00:00Z
inline constexpr const char* kDefaultCity = "";
inline constexpr const char* kDefaultCountry = "";
inline constexpr double kDefaultLongitude = 0.0;
inline constexpr double kDefaultLatitude = 0.0;
inline constexpr double kDefaultTzOffset = 0.0;
inline constexpr std::uint32_t kDefaultShadowLight = 75u;
inline constexpr std::uint32_t kDefaultShadowDark = 35u;

// Cross-platform annotation font available on both Windows and macOS.
inline constexpr const char* kDefaultFontName = "Verdana";
inline constexpr std::uint32_t kDefaultFontPointSize = 10u;

// Plain OpenSKP style and default layer colours (RGBA).
inline constexpr Color4 kDefaultBackgroundColor = {255, 255, 255, 255};
inline constexpr Color4 kDefaultForegroundColor = {0, 0, 0, 255};
inline constexpr Color4 kDefaultFaceFrontColor = {242, 242, 242, 255};
inline constexpr Color4 kDefaultFaceBackColor = {148, 166, 184, 255};
inline constexpr Color4 kDefaultSkyColor = {220, 232, 244, 255};
inline constexpr Color4 kDefaultGroundColor = {210, 208, 202, 255};
inline constexpr Color4 kDefaultHorizonColor = {255, 255, 255, 0};
inline constexpr Color4 kDefaultHighlightColor = {0, 120, 215, 255};
inline constexpr Color4 kDefaultLockedColor = {200, 40, 40, 255};
inline constexpr Color4 kDefaultConstructionColor = {112, 112, 112, 255};
inline constexpr Color4 kDefaultSectionActiveColor = {80, 120, 160, 255};
inline constexpr Color4 kDefaultSectionInactiveColor = {176, 176, 176, 255};
inline constexpr Color4 kDefaultSectionCutColor = {32, 32, 32, 255};
inline constexpr Color4 kDefaultSectionFillColor = {48, 48, 48, 255};
inline constexpr Color4 kDefaultLayer0Color = {120, 120, 120, 255};
inline constexpr double kDefaultCreaseAngleRad = 0.2617993877991494;  // 15 deg = pi / 12 rad

// SketchUp 2017 CVersionMap schema table (alphabetical class name -> schema version).
inline constexpr std::array<std::pair<const char*, std::uint32_t>, 58> kVersionMapV17 = {{
    {"CArcCurve", 3},
    {"CAttribute", 0},
    {"CAttributeContainer", 0},
    {"CAttributeNamed", 1},
    {"CBackgroundImage", 10},
    {"CCamera", 5},
    {"CComponent", 11},
    {"CComponentBehavior", 5},
    {"CComponentDefinition", 10},
    {"CComponentInstance", 5},
    {"CConstructionGeometry", 0},
    {"CConstructionLine", 1},
    {"CConstructionPoint", 0},
    {"CCurve", 4},
    {"CDefinitionList", 0},
    {"CDib", 3},
    {"CDimension", 1},
    {"CDimensionLinear", 6},
    {"CDimensionRadial", 2},
    {"CDimensionStyle", 4},
    {"CDrawingElement", 9},
    {"CEdge", 2},
    {"CEdgeUse", 1},
    {"CEntity", 5},
    {"CFace", 3},
    {"CFaceTextureCoords", 4},
    {"CFontManager", 0},
    {"CGroup", 1},
    {"CImage", 1},
    {"CLayer", 2},
    {"CLayerManager", 4},
    {"CLoop", 1},
    {"CMaterial", 12},
    {"CMaterialManager", 4},
    {"CPageList", 1},
    {"CPolyline3d", 0},
    {"CRelationship", 0},
    {"CRelationshipMap", 0},
    {"CRenderingOptions", 36},
    {"CSchemaFile", 1},
    {"CSchemaFilterFile", 0},
    {"CSchemaZipFile", 1},
    {"CSectionPlane", 2},
    {"CShadowInfo", 7},
    {"CSkFont", 1},
    {"CSketchCS", 0},
    {"CSketchUpModel", 26},
    {"CSketchUpPage", 1},
    {"CSkpStyle", 1},
    {"CSkpStyleManager", 2},
    {"CText", 9},
    {"CTextStyle", 5},
    {"CTexture", 6},
    {"CThumbnail", 1},
    {"CVertex", 0},
    {"CViewPage", 12},
    {"CWatermark", 1},
    {"CWatermarkManager", 2},
}};

inline constexpr const char* kVersionMapSentinel = "End-Of-Version-Map";

inline constexpr std::uint32_t pack_abgr(std::uint8_t r, std::uint8_t g, std::uint8_t b,
                                         std::uint8_t a = 255) {
  return static_cast<std::uint32_t>(r) | (static_cast<std::uint32_t>(g) << 8) |
         (static_cast<std::uint32_t>(b) << 16) | (static_cast<std::uint32_t>(a) << 24);
}

inline constexpr std::uint32_t pack_abgr(Color4 c) { return pack_abgr(c[0], c[1], c[2], c[3]); }

inline constexpr Color4 unpack_abgr(double v) {
  const auto u = static_cast<std::uint32_t>(static_cast<std::int64_t>(v));
  return {
      static_cast<std::uint8_t>(u & 0xFFu),
      static_cast<std::uint8_t>((u >> 8u) & 0xFFu),
      static_cast<std::uint8_t>((u >> 16u) & 0xFFu),
      static_cast<std::uint8_t>((u >> 24u) & 0xFFu),
  };
}

inline std::uint8_t hex_nibble_val(char c) {
  if (c >= '0' && c <= '9') return static_cast<std::uint8_t>(c - '0');
  if (c >= 'a' && c <= 'f') return static_cast<std::uint8_t>(c - 'a' + 10);
  if (c >= 'A' && c <= 'F') return static_cast<std::uint8_t>(c - 'A' + 10);
  throw std::invalid_argument("invalid hex digit in canonical UUID");
}

inline std::array<std::uint8_t, 16> uuid_to_bytes_le(const std::string& canonical_guid) {
  std::array<std::uint8_t, 16> raw{};
  std::size_t idx = 0;
  for (std::size_t i = 0; i < canonical_guid.size();) {
    if (canonical_guid[i] == '-') {
      ++i;
      continue;
    }
    raw[idx++] = static_cast<std::uint8_t>((hex_nibble_val(canonical_guid[i]) << 4) |
                                           hex_nibble_val(canonical_guid[i + 1]));
    i += 2;
  }
  constexpr std::array<std::size_t, 16> kOrder = {3, 2, 1,  0,  5,  4,  7,  6,
                                                  8, 9, 10, 11, 12, 13, 14, 15};
  std::array<std::uint8_t, 16> out{};
  for (std::size_t i = 0; i < 16; ++i) {
    out[i] = raw[kOrder[i]];
  }
  return out;
}

inline std::string bytes_le_to_uuid(const ByteBuffer& data, std::size_t pos) {
  constexpr std::array<std::size_t, 16> kOrder = {3, 2, 1,  0,  5,  4,  7,  6,
                                                  8, 9, 10, 11, 12, 13, 14, 15};
  std::array<std::uint8_t, 16> raw{};
  for (std::size_t i = 0; i < 16; ++i) {
    raw[i] = data[pos + kOrder[i]];
  }
  char buf[37];
  std::snprintf(buf, sizeof(buf),
                "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x", raw[0],
                raw[1], raw[2], raw[3], raw[4], raw[5], raw[6], raw[7], raw[8], raw[9], raw[10],
                raw[11], raw[12], raw[13], raw[14], raw[15]);
  return std::string(buf);
}

inline ByteBuffer encode_utf16_ascii_or_utf8(const std::string& text) {
  std::vector<std::uint16_t> units;
  units.reserve(text.size());
  for (std::size_t i = 0; i < text.size();) {
    const auto c0 = static_cast<unsigned char>(text[i]);
    std::uint32_t cp = 0;
    int len = 1;
    if (c0 < 0x80) {
      cp = c0;
    } else if ((c0 & 0xE0) == 0xC0) {
      cp = c0 & 0x1F;
      len = 2;
    } else if ((c0 & 0xF0) == 0xE0) {
      cp = c0 & 0x0F;
      len = 3;
    } else {
      cp = c0 & 0x07;
      len = 4;
    }
    for (int k = 1; k < len; ++k) {
      cp = (cp << 6) | (static_cast<unsigned char>(text[i + static_cast<std::size_t>(k)]) & 0x3F);
    }
    i += static_cast<std::size_t>(len);
    if (cp < 0x10000) {
      units.push_back(static_cast<std::uint16_t>(cp));
    } else {
      cp -= 0x10000;
      units.push_back(static_cast<std::uint16_t>(0xD800 | (cp >> 10)));
      units.push_back(static_cast<std::uint16_t>(0xDC00 | (cp & 0x3FF)));
    }
  }
  const std::size_t n = units.size();
  ByteBuffer out;
  out.reserve(10 + n * 2);
  out.insert(out.end(), kUtf16StringMarker.begin(), kUtf16StringMarker.end());
  if (n < 0xFF) {
    out.push_back(static_cast<std::uint8_t>(n));
  } else if (n < 0xFFFF) {
    out.push_back(0xFF);
    out.push_back(static_cast<std::uint8_t>(n & 0xFF));
    out.push_back(static_cast<std::uint8_t>((n >> 8) & 0xFF));
  } else {
    out.push_back(0xFF);
    out.push_back(0xFF);
    out.push_back(0xFF);
    for (int b = 0; b < 4; ++b) {
      out.push_back(static_cast<std::uint8_t>((n >> (8 * b)) & 0xFF));
    }
  }
  for (std::uint16_t cu : units) {
    out.push_back(static_cast<std::uint8_t>(cu & 0xFF));
    out.push_back(static_cast<std::uint8_t>((cu >> 8) & 0xFF));
  }
  return out;
}

inline ByteBuffer pack_skfont_body(const std::string& face_name = kDefaultFontName,
                                   std::uint32_t point_size = kDefaultFontPointSize,
                                   std::uint16_t flags = 0, bool use_world_size = false,
                                   double world_size = 1.0) {
  ByteBuffer out;
  out.reserve(32 + face_name.size() * 2);
  out.push_back(0);
  out.push_back(0);
  out.push_back(0);  // CEntity preamble: null attrs (2B) + pid=0 mask (1B)
  const ByteBuffer enc = encode_utf16_ascii_or_utf8(face_name);
  out.insert(out.end(), enc.begin(), enc.end());
  out.push_back(static_cast<std::uint8_t>(flags & 0xFFu));
  out.push_back(static_cast<std::uint8_t>((flags >> 8u) & 0xFFu));
  for (int i = 0; i < 4; ++i) {
    out.push_back(static_cast<std::uint8_t>((point_size >> (8 * i)) & 0xFFu));
  }
  out.push_back(use_world_size ? 1 : 0);
  std::uint64_t bits = 0;
  std::memcpy(&bits, &world_size, sizeof(bits));
  for (int i = 0; i < 8; ++i) {
    out.push_back(static_cast<std::uint8_t>((bits >> (8 * i)) & 0xFFu));
  }
  return out;
}

struct CameraBodyParams {
  Point3 eye = kDefaultCameraEye;
  Point3 target = kDefaultCameraTarget;
  Point3 up = kDefaultCameraUp;
  double clip_near = kDefaultCameraClipNear;
  double clip_far = kDefaultCameraClipFar;
  bool perspective = kDefaultCameraPerspective;
  double fov = kDefaultCameraFov;
  double ortho_height = kDefaultCameraOrthoHeight;
  Point3 window_params = {0.0, 0.0, 0.0};
  double aspect_ratio = 0.0;
  bool fov_is_height = true;
  std::uint8_t camera_flag = 0;
  std::string description;
  double image_width = 0.0;
  bool is_2d = false;
  double scale_2d = 1.0;
  std::array<double, 2> center_2d = {0.0, 0.0};
};

// Serialize the body of a `CCamera` (schema 5) object after its MFC tag.
// With an empty `description` string this body is 176 bytes.
inline ByteBuffer pack_camera_body(const CameraBodyParams& p) {
  ByteBuffer out;
  out.reserve(176 + p.description.size() * 2);
  auto put_f64 = [&](double v) {
    std::uint64_t bits = 0;
    std::memcpy(&bits, &v, sizeof(bits));
    for (int i = 0; i < 8; ++i) {
      out.push_back(static_cast<std::uint8_t>((bits >> (8 * i)) & 0xFF));
    }
  };
  for (double c : p.eye) put_f64(c);
  for (double c : p.target) put_f64(c);
  for (double c : p.up) put_f64(c);
  put_f64(p.clip_near);
  put_f64(p.clip_far);
  out.push_back(p.perspective ? 1 : 0);
  put_f64(p.fov);
  put_f64(p.ortho_height);
  for (double c : p.window_params) put_f64(c);
  put_f64(p.aspect_ratio);
  out.push_back(p.fov_is_height ? 1 : 0);
  out.push_back(p.camera_flag);
  const ByteBuffer desc = encode_utf16_ascii_or_utf8(p.description);
  out.insert(out.end(), desc.begin(), desc.end());
  put_f64(p.image_width);
  out.push_back(p.is_2d ? 1 : 0);
  put_f64(p.scale_2d);
  for (double c : p.center_2d) put_f64(c);
  return out;
}

struct StylePropertyDef {
  std::uint32_t key_id;
  std::optional<std::uint32_t> kind;
  double value;
};

inline constexpr std::array<StylePropertyDef, 56> kDefaultStyleProperties = {{
    {1000, kStyleUint32, 1.0},
    {1001, kStyleUint32, 0.0},
    {1002, kStyleUint32, 1.0},
    {1004, kStyleBool, 0.0},
    {1005, kStyleUint32, 4.0},
    {1006, kStyleBool, 1.0},
    {1007, kStyleUint32, 2.0},
    {1008, kStyleBool, 0.0},
    {1009, kStyleUint32, 3.0},
    {1010, kStyleBool, 0.0},
    {1011, kStyleUint32, 4.0},
    {1012, kStyleBool, 0.0},
    {1014, kStyleUint32, static_cast<double>(pack_abgr(kDefaultForegroundColor))},
    {1015, kStyleBool, 0.0},
    {1016, kStyleBool, 1.0},
    {2001, kStyleUint32, 2.0},
    {2002, kStyleUint32, static_cast<double>(pack_abgr(kDefaultFaceFrontColor))},
    {2003, kStyleUint32, static_cast<double>(pack_abgr(kDefaultFaceBackColor))},
    {2004, kStyleBool, 0.0},
    {2005, kStyleBool, 1.0},
    {2006, kStyleUint32, 0.0},
    {2007, kStyleBool, 1.0},
    {2008, kStyleFloat64, 0.5},
    {4000, kStyleUint32, static_cast<double>(pack_abgr(kDefaultBackgroundColor))},
    {4001, kStyleUint32, static_cast<double>(pack_abgr(kDefaultSkyColor))},
    {4002, kStyleBool, 0.0},
    {4003, kStyleUint32, static_cast<double>(pack_abgr(kDefaultGroundColor))},
    {4004, kStyleBool, 0.0},
    {4005, kStyleUint32, 50.0},
    {4006, kStyleBool, 1.0},
    {4007, kStyleUint32, static_cast<double>(pack_abgr(kDefaultHorizonColor))},
    {5000, kStyleBool, 0.0},
    {5001, std::nullopt, 0.0},
    {7000, kStyleUint32, static_cast<double>(pack_abgr(kDefaultHighlightColor))},
    {7001, kStyleUint32, static_cast<double>(pack_abgr(kDefaultLockedColor))},
    {7002, kStyleUint32, static_cast<double>(pack_abgr(kDefaultConstructionColor))},
    {7003, kStyleUint32, static_cast<double>(pack_abgr(kDefaultSectionActiveColor))},
    {7004, kStyleUint32, static_cast<double>(pack_abgr(kDefaultSectionInactiveColor))},
    {7005, kStyleUint32, static_cast<double>(pack_abgr(kDefaultSectionCutColor))},
    {7008, kStyleBool, 1.0},
    {7010, kStyleBool, 0.0},
    {7011, kStyleBool, 0.0},
    {7012, kStyleBool, 0.0},
    {7013, kStyleUint32, 3.0},
    {7014, kStyleUint32, 3.0},
    {7015, kStyleBool, 0.0},
    {7016, kStyleUint32, static_cast<double>(pack_abgr(kDefaultSectionFillColor))},
    {7017, kStyleBool, 0.0},
    {7018, kStyleBool, 0.0},
    {8000, kStyleBool, 1.0},
    {8001, kStyleFloat64, 1.0},
    {8002, kStyleBool, 0.0},
    {8003, kStyleFloat64, 0.5},
    {8100, kStyleBool, 0.0},
    {8102, kStyleFloat32, 10.0},
    {8103, kStyleFloat32, 0.0},
}};

struct BlankAttrEntry {
  std::string key;
  std::uint8_t tag = 0;
  bool bool_val = false;
  std::int32_t i32_val = 0;
  std::uint32_t u32_val = 0;
  double f64_val = 0.0;
  std::string str_val;
};

struct ClassicDefaults {
  std::string model_guid = kDefaultModelGuid;
  bool has_model_guid = false;
  std::uint32_t save_timestamp = kDefaultSaveTimestampUnix;
  std::uint32_t no_scale_mask = 0;
  std::string model_description;

  // PageOptions & SlideshowOptions
  bool show_transition = true;
  double transition_time = 1.0;
  bool loop_slideshow = true;
  double slide_time = 2.0;

  // UnitsOptions
  std::int32_t length_precision = 3;
  std::int32_t length_format = 0;
  std::int32_t length_unit = 0;
  bool length_snap_enabled = false;
  double length_snap_length = 0.1;
  std::int32_t angle_precision = 1;
  bool angle_snap_enabled = true;
  double snap_angle = 15.0;
  bool suppress_units_display = false;
  bool force_inch_display = false;
  std::int32_t area_unit = 0;
  std::int32_t volume_unit = 0;
  std::int32_t area_precision = 3;
  std::int32_t volume_precision = 3;

  // Start CCamera
  Point3 camera_eye = kDefaultCameraEye;
  Point3 camera_target = kDefaultCameraTarget;
  Point3 camera_up = kDefaultCameraUp;
  double camera_clip_near = kDefaultCameraClipNear;
  double camera_clip_far = kDefaultCameraClipFar;
  bool camera_perspective = kDefaultCameraPerspective;
  double camera_fov = kDefaultCameraFov;
  double camera_ortho_height = kDefaultCameraOrthoHeight;
  Point3 camera_window_params = {0.0, 0.0, 0.0};
  double camera_aspect_ratio = 0.0;
  bool camera_fov_is_height = true;
  std::uint8_t camera_flag = 0;
  std::string camera_description;
  double camera_image_width = 0.0;
  bool camera_is_2d = false;
  double camera_scale_2d = 1.0;
  std::array<double, 2> camera_center_2d = {0.0, 0.0};

  // Layer0
  Color4 layer0_color = kDefaultLayer0Color;
  bool layer0_hidden = false;

  // CShadowInfo
  std::uint32_t shadow_time = kDefaultShadowTimeUnix;
  bool daylight_savings = false;
  std::string city = kDefaultCity;
  std::string country = kDefaultCountry;
  double longitude = kDefaultLongitude;
  double latitude = kDefaultLatitude;
  double tz_offset = kDefaultTzOffset;
  // North as the unit vector (sin a, cos a, 0) of its angle a, clockwise from +Y.
  double north_x = 0.0;
  double north_y = 1.0;
  double north_z = 0.0;
  bool display_north = false;
  bool display_on_all_faces = true;
  bool display_on_ground_plane = true;
  bool edges_cast_shadows = false;
  std::uint32_t shadow_light = kDefaultShadowLight;
  std::uint32_t shadow_dark = kDefaultShadowDark;
  bool use_sun_for_all_shading = false;

  // CDimensionStyle & CTextStyle fonts
  std::string dim_font_name = kDefaultFontName;
  std::uint16_t dim_font_flags = 0;
  std::uint32_t dim_font_point_size = kDefaultFontPointSize;
  bool dim_font_use_world_size = false;
  double dim_font_world_size = 1.0;
  std::string text_font_name = kDefaultFontName;
  std::uint16_t text_font_flags = 0;
  std::uint32_t text_font_point_size = kDefaultFontPointSize;
  bool text_font_use_world_size = false;
  double text_font_world_size = 1.0;

  // CSkpStyleManager (saved + working styles)
  std::string saved_style_guid = kDefaultSavedStyleGuid;
  std::string saved_style_name = kDefaultStyleName;
  std::string saved_style_description = kDefaultStyleDescription;
  std::map<int, double> saved_style_items;
  std::string working_style_guid = kDefaultWorkingStyleGuid;
  std::string working_style_name = kDefaultStyleName;
  std::string working_style_description = kDefaultStyleDescription;
  std::map<int, double> working_style_items;
  bool active_style_changed = false;
  bool parsed_rendering_options = false;

  // Non-style CRenderingOptions fields
  bool display_shadows = false;
  bool display_instance_axes = false;
  bool draw_profiles_only = false;
  double inactive_fade = 0.70;
  double instance_fade = 0.50;
  bool inactive_hidden = false;
  bool instance_hidden = false;
  bool display_fog = false;
  Color4 fog_color = kDefaultBackgroundColor;
  bool fog_use_bk_color = true;
  double fog_start_dist = -1.0;
  double fog_end_dist = -1.0;
  bool display_text = true;
  bool display_dims = true;
  double crease_angle_rad = kDefaultCreaseAngleRad;
  bool show_view_name = true;

  // Model GeoReference CAttributeNamed dictionary entries
  std::vector<BlankAttrEntry> geo_reference_entries;
  // All model and Layer0 CAttributeNamed dictionaries
  OrderedAttributeDictList model_attribute_dicts;
  OrderedAttributeDictList layer0_attribute_dicts;
};

struct RenderingOptionField {
  int id;
  std::size_t offset;
  bool is_bool;
};

struct BlankDocument {
  ByteBuffer data;
  std::size_t model_guid_offset = 0;
  std::size_t pid_counter_offset = 0;
  std::uint64_t next_pid = 0;
  std::size_t no_scale_mask_offset = 0;
  std::map<std::string, std::size_t> unit_option_offsets;
  int attr_container_slot = 0;
  int attribute_named_slot = 0;
  int ccamera_slot = 0;
  std::size_t camera_body_offset = 0;
  std::size_t camera_body_len = 0;
  std::size_t rendering_options_offset = 0;
  std::size_t rendering_options_len = 0;
  std::size_t display_shadows_offset = 0;
  std::vector<RenderingOptionField> rendering_option_fields;
  std::size_t material_count_pos = 0;
  std::size_t material_insert_pos = 0;
  int material_base_slot = 0;
  std::size_t layer_count_pos = 0;
  int orig_layer_count = 0;
  std::size_t layer0_pid_offset = 0;
  std::size_t layer0_material_pid_offset = 0;
  std::size_t layer_insert_pos = 0;
  int layer_writer_base_slot = 0;
  std::size_t active_layer_ref_pos = 0;
  std::size_t def_count_pos = 0;
  int orig_def_count = 0;
  std::size_t root_count_pos = 0;
  int orig_root_count = 0;
  std::size_t tail_pos = 0;
  int scaffold_next_slot = 0;
  std::map<std::string, int> scaffold_class_slot;
  std::size_t shadow_info_tail_rel = 0;
  std::size_t shadow_info_len = 0;
  std::size_t page_list_tail_rel = 0;
  std::size_t arial_font_pid_tail_rel = 0;
  std::size_t tahoma_font_pid_tail_rel = 0;
  std::vector<std::size_t> font_tail_refs;
  std::size_t style_object_tail_rel = 0;
  std::size_t saved_style_pid_tail_rel = 0;
  std::array<std::size_t, 2> style_tail_refs = {0, 0};
  std::vector<std::size_t> tail_ref_positions;
  std::size_t saved_style_guid_tail_rel = 0;
  std::size_t working_style_guid_tail_rel = 0;
  std::size_t saved_style_items_tail_rel = 0;
  std::size_t working_style_items_tail_rel = 0;
  std::size_t style_item_count = 0;
  std::string dim_font_name = kDefaultFontName;
  std::uint16_t dim_font_flags = 0;
  std::uint32_t dim_font_point_size = kDefaultFontPointSize;
  bool dim_font_use_world_size = false;
  double dim_font_world_size = 1.0;
};

class BlankArchiveBuilder {
 public:
  const ClassicDefaults& d;
  ByteBuffer buf;
  int next_slot = 1;
  std::map<std::string, int> class_slot;

  explicit BlankArchiveBuilder(const ClassicDefaults& defaults) : d(defaults) { buf.reserve(6144); }

  void write_file_header(BlankDocument& doc) {
    str(kFileMagicText);
    str(kVersionStringV17);
    doc.model_guid_offset = buf.size();
    uuid(d.model_guid);
    str("");  // saved file path string (empty in a fresh document)
    u32(d.save_timestamp);
  }

  void write_version_map() {
    new_object("CVersionMap", 0);
    for (const auto& [cls_name, schema_ver] : kVersionMapV17) {
      str(cls_name);
      u32(schema_ver);
    }
    str(kVersionMapSentinel);
  }

  void write_model_preamble(BlankDocument& doc) {
    u32(0);  // model header word 0
    u32(1);  // model header format flag (1 in v17+)
    u32(kUtf16LeCodepage);
    u32(0);  // preview thumbnail status (0 = none)
    doc.pid_counter_offset = buf.size();
    doc.next_pid = kInitialNextPersistentId;
    u64(kInitialNextPersistentId);
    null_ref();  // null model preview CDib pointer
    u32(1);      // post-thumbnail model flag
    zeros(7);    // reserved pre-behavior model header bytes (all 0)
    doc.no_scale_mask_offset = buf.size();
    u32(d.no_scale_mask);
    str(d.model_description);
    u32(3);  // options-manager format version
  }

  void write_options_providers(BlankDocument& doc) {
    u32(4);  // four named SUOptionsProvider tables follow

    // 1. NamedOptions (empty)
    str("NamedOptions");
    str("");

    // 2. PageOptions
    str("PageOptions");
    write_attr_bool("ShowTransition", d.show_transition);
    write_attr_double("TransitionTime", d.transition_time);
    str("");

    // 3. SlideshowOptions
    str("SlideshowOptions");
    write_attr_bool("LoopSlideshow", d.loop_slideshow);
    write_attr_double("SlideTime", d.slide_time);
    str("");

    // 4. UnitsOptions
    str("UnitsOptions");
    doc.unit_option_offsets["LengthPrecision"] =
        write_attr_int32("LengthPrecision", d.length_precision);
    doc.unit_option_offsets["LengthFormat"] = write_attr_int32("LengthFormat", d.length_format);
    doc.unit_option_offsets["LengthUnit"] = write_attr_int32("LengthUnit", d.length_unit);
    write_attr_bool("LengthSnapEnabled", d.length_snap_enabled);
    write_attr_double("LengthSnapLength", d.length_snap_length);
    write_attr_int32("AnglePrecision", d.angle_precision);
    write_attr_bool("AngleSnapEnabled", d.angle_snap_enabled);
    write_attr_double("SnapAngle", d.snap_angle);
    write_attr_bool("SuppressUnitsDisplay", d.suppress_units_display);
    write_attr_bool("ForceInchDisplay", d.force_inch_display);
    doc.unit_option_offsets["AreaUnit"] = write_attr_int32("AreaUnit", d.area_unit);
    doc.unit_option_offsets["VolumeUnit"] = write_attr_int32("VolumeUnit", d.volume_unit);
    write_attr_int32("AreaPrecision", d.area_precision);
    write_attr_int32("VolumePrecision", d.volume_precision);
    str("");
  }

  void write_model_properties(BlankDocument& doc) {
    new_object("CAttributeContainer", 0);
    doc.attr_container_slot = class_slot.at("CAttributeContainer");
    entity_preamble(0);

    new_object("CAttributeNamed", 1);
    doc.attribute_named_slot = class_slot.at("CAttributeNamed");
    entity_preamble(0);
    u32(0);  // CAttribute flags
    str("ModelProperties");
    write_attr_bool("IsClassified", false);
    write_attr_bool("IsDynamic", false);
    write_attr_bool("IsLive", false);
    str("");  // end of CAttributeNamed entries

    null_ref();  // end of CAttributeContainer children
    zeros(6);    // three null u16 fields before model CCamera
  }

  void write_model_camera(BlankDocument& doc) {
    new_object("CCamera", 5);
    doc.ccamera_slot = class_slot.at("CCamera");
    doc.camera_body_offset = buf.size();
    CameraBodyParams cam;
    cam.eye = d.camera_eye;
    cam.target = d.camera_target;
    cam.up = d.camera_up;
    cam.clip_near = d.camera_clip_near;
    cam.clip_far = d.camera_clip_far;
    cam.perspective = d.camera_perspective;
    cam.fov = d.camera_fov;
    cam.ortho_height = d.camera_ortho_height;
    cam.window_params = d.camera_window_params;
    cam.aspect_ratio = d.camera_aspect_ratio;
    cam.fov_is_height = d.camera_fov_is_height;
    cam.camera_flag = d.camera_flag;
    cam.description = d.camera_description;
    cam.image_width = d.camera_image_width;
    cam.is_2d = d.camera_is_2d;
    cam.scale_2d = d.camera_scale_2d;
    cam.center_2d = d.camera_center_2d;
    const ByteBuffer body = pack_camera_body(cam);
    doc.camera_body_len = body.size();
    buf.insert(buf.end(), body.begin(), body.end());
  }

  void write_rendering_options(BlankDocument& doc) {
    entity_preamble(0);  // CRenderingOptions CEntity preamble
    const std::size_t ro_start = buf.size();
    std::vector<RenderingOptionField> fields;
    fields.reserve(41);
    const auto& overrides = d.working_style_items;

    auto style_u8 = [&](std::uint8_t default_val,
                        std::optional<int> style_item = std::nullopt) -> std::uint8_t {
      if (style_item) {
        auto it = overrides.find(*style_item);
        if (it != overrides.end()) return it->second != 0.0 ? 1u : 0u;
      }
      return default_val;
    };

    auto style_u32 = [&](std::uint32_t default_val,
                         std::optional<int> style_item = std::nullopt) -> std::uint32_t {
      if (style_item) {
        auto it = overrides.find(*style_item);
        if (it != overrides.end()) {
          return static_cast<std::uint32_t>(static_cast<std::int64_t>(it->second));
        }
      }
      return default_val;
    };

    auto style_f64 = [&](double default_val, int style_item) -> double {
      auto it = overrides.find(style_item);
      return it != overrides.end() ? it->second : default_val;
    };

    auto ro_u8 = [&](std::uint8_t val, std::optional<int> style_item = std::nullopt) {
      if (style_item) fields.push_back({*style_item, buf.size(), true});
      u8(style_u8(val, style_item));
    };
    auto ro_u32 = [&](std::uint32_t val, std::optional<int> style_item = std::nullopt) {
      if (style_item) fields.push_back({*style_item, buf.size(), false});
      u32(style_u32(val, style_item));
    };
    auto ro_rgba = [&](Color4 color, std::optional<int> style_item = std::nullopt) {
      if (style_item) {
        fields.push_back({*style_item, buf.size(), false});
        auto it = overrides.find(*style_item);
        if (it != overrides.end()) {
          rgba(unpack_abgr(it->second));
          return;
        }
      }
      rgba(color);
    };

    ro_u32(2, 2001);                              // RenderMode: ShadedWithTextures
    ro_u8(0, 2004);                               // ModelTransparency (X-ray)
    ro_u8(1, 2005);                               // MaterialTransparency
    ro_u8(0, 1012);                               // JitterEdges
    ro_u32(1, 1000);                              // EdgeDisplayMode: show edges
    ro_rgba(kDefaultBackgroundColor, 4000);       // BackgroundColor
    ro_rgba(kDefaultForegroundColor, 1014);       // ForegroundColor
    ro_rgba(kDefaultHighlightColor, 7000);        // HighlightColor
    ro_rgba(kDefaultConstructionColor, 7002);     // ConstructionColor
    doc.display_shadows_offset = buf.size();
    ro_u8(d.display_shadows ? 1 : 0);             // DisplayShadows
    ro_u8(d.display_instance_axes ? 1 : 0);       // DisplayInstanceAxes
    ro_u8(0, 7011);                               // DisplayColorByLayer (Color by Tag)
    ro_u8(1, 2007);                               // Texture
    ro_u32(1, 1002);                              // EdgeColorMode: all same
    ro_u8(0, 1004);                               // ExtendLines
    ro_u32(4, 1005);                              // LineExtension: 4 px
    ro_u8(1, 1006);                               // DrawSilhouettes (Profiles)
    ro_u32(2, 1007);                              // SilhouetteWidth: 2 px
    ro_u8(0, 1008);                               // DrawDepthQue
    ro_u32(3, 1009);                              // DepthQueWidth: 3 px
    ro_u8(0, 1010);                               // DrawLineEnds (Endpoints)
    ro_u32(4, 1011);                              // LineEndWidth: 4 px
    ro_u8(d.draw_profiles_only ? 1 : 0);          // DrawProfilesOnly
    ro_u8(0, 7010);                               // DrawHidden
    u32(0);                                       // reserved rendering-options word (0)
    ro_rgba(kDefaultFaceFrontColor, 2002);        // FaceFrontColor
    ro_rgba(kDefaultFaceBackColor, 2003);         // FaceBackColor
    f64(d.inactive_fade);                         // InactiveFade
    f64(d.instance_fade);                         // InstanceFade
    ro_u8(d.inactive_hidden ? 1 : 0);             // InactiveHidden
    ro_u8(d.instance_hidden ? 1 : 0);             // InstanceHidden
    ro_u8(d.display_fog ? 1 : 0);                 // DisplayFog
    ro_rgba(d.fog_color);                         // FogColor
    ro_u8(d.fog_use_bk_color ? 1 : 0);            // FogUseBkColor
    f64(d.fog_start_dist);                        // FogStartDist (-1 = automatic)
    f64(d.fog_end_dist);                          // FogEndDist (-1 = automatic)
    u32(1);                                       // fog / stroke mode constant (1)
    ro_u32(0, 1001);                              // EdgeType: standard strokes
    ro_u8(1, 7008);                               // DisplaySketchAxes
    ro_u8(d.display_text ? 1 : 0);                // DisplayText
    ro_u8(d.display_dims ? 1 : 0);                // DisplayDims
    ro_u8(0, 7012);                               // HideConstructionGeometry
    ro_rgba(kDefaultSkyColor, 4001);              // SkyColor
    ro_rgba(kDefaultHorizonColor, 4007);          // HorizonColor
    ro_rgba(kDefaultGroundColor, 4003);           // GroundColor
    ro_u8(0, 4002);                               // DrawHorizon
    ro_u8(0, 4004);                               // DrawGround
    ro_u8(1, 4006);                               // DrawUnderground
    ro_u32(50, 4005);                             // GroundTransparency: 50
    ro_rgba(kDefaultSectionActiveColor, 7003);    // SectionActiveColor
    ro_rgba(kDefaultSectionInactiveColor, 7004);  // SectionInactiveColor
    ro_rgba(kDefaultSectionCutColor, 7005);       // SectionDefaultCutColor
    ro_u32(3, 7014);                              // SectionCutWidth: 3 px
    u32(style_u32(3, 7013));                      // SectionDisplayMode: planes (1) | cuts (2)
    ro_u32(0, 2006);                              // TransparencySort: faster (0)
    u8(style_u8(1, 1016));                        // edge halo flag (style item 1016)
    f64(d.crease_angle_rad);                      // 15 deg in radians (crease / halo angle)
    ro_u8(d.show_view_name ? 1 : 0);              // ShowViewName: true
    ro_rgba(kDefaultLockedColor, 7001);           // LockedColor
    ro_u8(0, 5000);                               // DisplayWatermarks: false
    f64(style_f64(0.5, 2008));                    // transparency factor (style item 2008)
    ro_u8(0, 1015);                               // DrawBackEdges
    u8(style_u8(1, 8000));                        // Match Photo background image (item 8000)
    f64(style_f64(1.0, 8001));                    // Match Photo background opacity (item 8001)
    u8(style_u8(0, 8002));                        // Match Photo foreground photo (item 8002)
    f64(style_f64(0.5, 8003));                    // Match Photo foreground opacity (item 8003)

    doc.rendering_options_offset = ro_start;
    doc.rendering_options_len = buf.size() - ro_start;
    std::sort(
        fields.begin(), fields.end(),
        [](const RenderingOptionField& a, const RenderingOptionField& b) { return a.id < b.id; });
    doc.rendering_option_fields = std::move(fields);
  }

  void write_component_and_material_manager(BlankDocument& doc) {
    u32(0);  // post-rendering-options word 0
    u32(1);  // post-rendering-options word 1
    if (!d.model_attribute_dicts.empty()) {
      new_object("CAttributeContainer", 0);
      entity_preamble(0);
      for (const auto& dict : d.model_attribute_dicts) {
        write_typed_attr_dict(dict.name, dict.entries);
      }
      null_ref();
      encode_pid(0);
    } else if (!d.geo_reference_entries.empty()) {
      new_object("CAttributeContainer", 0);
      entity_preamble(0);
      new_object("CAttributeNamed", 1);
      entity_preamble(0);
      u32(0);
      str("GeoReference");
      for (const auto& entry : d.geo_reference_entries) {
        write_attr_entry(entry);
      }
      str("");
      u32(0);
      null_ref();
      encode_pid(0);
    } else {
      entity_preamble(0);  // CSketchUpModel CEntity preamble (null model attributes)
    }
    zeros(3);            // CComponent base header pad (offsets 0..2)
    u8(1);               // CComponent base flag 0
    u8(1);               // CComponent base flag 1
    entity_preamble(0);  // CMaterialManager CEntity preamble
    zeros(5);            // CMaterialManager header pad
    doc.material_count_pos = buf.size();
    u32(0);  // material_count = 0
    doc.material_insert_pos = buf.size();
    doc.material_base_slot = next_slot;
  }

  void write_layer_manager(BlankDocument& doc) {
    null_ref();          // active material ref (null = default unpainted)
    entity_preamble(0);  // CLayerManager CEntity preamble
    doc.layer_count_pos = buf.size();
    doc.orig_layer_count = 1;
    u32(static_cast<std::uint32_t>(doc.orig_layer_count));

    // Default untagged layer "Layer0" (schema 3, layer pid=4, material pid=5)
    const int layer0_slot = new_object("CLayer", 3);
    doc.scaffold_class_slot["CLayer"] = class_slot.at("CLayer");
    if (!d.layer0_attribute_dicts.empty()) {
      new_object("CAttributeContainer", 0);
      entity_preamble(0);
      for (const auto& dict : d.layer0_attribute_dicts) {
        write_typed_attr_dict(dict.name, dict.entries);
      }
      null_ref();
      doc.layer0_pid_offset = buf.size();
      encode_pid(kLayer0Pid);
    } else {
      doc.layer0_pid_offset = entity_preamble(kLayer0Pid);
    }
    str("Layer0");
    u8(d.layer0_hidden ? 1 : 0);
    u16(0);  // layer flags = 0
    doc.layer0_material_pid_offset = buf.size();
    encode_pid(kLayer0MaterialPid);
    str("Layer_Layer0");
    u16(0x0100);           // embedded layer-colour material flag (256)
    rgba(d.layer0_color);  // default Layer0 tag colour
    str("");               // empty texture path
    u32(0);                // colorize mode = 0
    u32(0);                // colorize flags = 0
    f64(0.5);              // default layer material alpha/transparency
    u8(0);                 // use_opacity = False
    u32(0);                // layer trailer word = 0

    doc.layer_insert_pos = buf.size();
    doc.layer_writer_base_slot = next_slot;
    doc.active_layer_ref_pos = buf.size();
    backref(layer0_slot);  // active layer back-ref -> Layer0
  }

  void write_definition_and_root_lists(BlankDocument& doc) {
    doc.def_count_pos = buf.size();
    doc.orig_def_count = 0;
    u32(static_cast<std::uint32_t>(doc.orig_def_count));

    doc.root_count_pos = buf.size();
    doc.orig_root_count = 0;
    u32(static_cast<std::uint32_t>(doc.orig_root_count));

    doc.tail_pos = buf.size();
    doc.scaffold_next_slot = next_slot;
  }

  void write_shadow_info(BlankDocument& doc) {
    u32(0);              // root CRelationship list count = 0
    u16(0);              // root component closing word = 0
    entity_preamble(0);  // CShadowInfo CEntity preamble

    const std::size_t shadow_start = buf.size();
    u32(d.shadow_time);
    u8(d.daylight_savings ? 1 : 0);
    str(d.city);
    str(d.country);
    f64(d.longitude);
    f64(d.latitude);
    f64(d.tz_offset);
    f64(d.north_x);
    f64(d.north_y);
    f64(d.north_z);
    u8(d.display_north ? 1 : 0);
    u8(d.display_on_all_faces ? 1 : 0);
    u8(d.display_on_ground_plane ? 1 : 0);
    u8(d.edges_cast_shadows ? 1 : 0);
    u32(d.shadow_light);
    u32(d.shadow_dark);
    doc.shadow_info_tail_rel = shadow_start - doc.tail_pos;
    doc.shadow_info_len = buf.size() - shadow_start;

    doc.page_list_tail_rel = buf.size() - doc.tail_pos;
    u8(d.use_sun_for_all_shading ? 1 : 0);
  }

  void write_page_list() {
    entity_preamble(0);  // CPageList CEntity preamble
    u32(0);              // page_count = 0
    null_ref();          // selected_page_ref = null
  }

  void write_model_axes() {
    zeros(3);            // page-list closing bytes (0)
    entity_preamble(0);  // CSketchCS CEntity preamble
    u8(1);               // axis flag 0
    u8(1);               // axis flag 1
    zeros(5);            // axis header pad
    f64(0.0);            // origin.x
    f64(0.0);            // origin.y
    f64(0.0);            // origin.z
    f64(1.0);            // x_axis.x
    f64(0.0);            // x_axis.y
    f64(0.0);            // x_axis.z
    f64(0.0);            // y_axis.x
    f64(1.0);            // y_axis.y
    f64(0.0);            // y_axis.z
    f64(0.0);            // z_axis.x
    f64(0.0);            // z_axis.y
    f64(1.0);            // z_axis.z
    zeros(68);           // empty post-axes model tables before CDimensionStyle
  }

  int write_dimension_style(BlankDocument& doc) {
    entity_preamble(0);  // CDimensionStyle CEntity preamble
    const auto [dim_font_slot, dim_font_pid_off] =
        write_skfont(d.dim_font_name, d.dim_font_point_size, kDimStyleFontPid, d.dim_font_flags,
                     d.dim_font_use_world_size, d.dim_font_world_size);
    doc.arial_font_pid_tail_rel = dim_font_pid_off - doc.tail_pos;
    u8(0);                          // has_3d = False
    u8(1);                          // dimension text visibility / placement flag
    u32(4);                         // extension_line_offset = 4
    u32(8);                         // extension_line_overshoot = 8
    u32(1);                         // line_weight = 1
    u32(3);                         // arrow_type = 3 (closed arrow)
    u32(8);                         // arrow_size = 8
    u8(0);                          // highlight_non_associative = False
    rgba(kDefaultLockedColor);      // highlight_non_associative_color
    u8(1);                          // show_radial_prefix = True
    u8(0);                          // hide_out_of_plane = False
    f64(0.5);                       // hide_out_of_plane_value = 0.5
    u8(0);                          // hide_small = False
    f64(8.0);                       // hide_small_value = 8.0
    rgba(Color4{48, 48, 48, 255});  // dimension colour = dark charcoal
    u8(0);                          // use_text_color = False
    zeros(3);                       // text alignment / flags = 0
    u8(1);                          // show_units = True
    zeros(3);                       // dimension-style trailer pad
    return dim_font_slot;
  }

  void write_text_style_and_font_manager(BlankDocument& doc, int dim_font_slot) {
    entity_preamble(0);  // CTextStyle CEntity preamble

    // Inline CSkFont for leader/screen text: its short class-ref (0x8000|11) shifts when slots
    // grow.
    doc.font_tail_refs.push_back(buf.size() - doc.tail_pos);
    const auto [text_font_slot, text_font_pid_off] =
        write_skfont(d.text_font_name, d.text_font_point_size, kTextStyleFontPid, d.text_font_flags,
                     d.text_font_use_world_size, d.text_font_world_size);
    doc.tahoma_font_pid_tail_rel = text_font_pid_off - doc.tail_pos;
    u32(2);                         // leader_type = 2 (pushpin)
    u32(1);                         // display_leader = 1
    u8(0);                          // text-style flag = 0
    u32(3);                         // arrow_type = 3 (closed arrow)
    u8(1);                          // leader visibility flag = 1
    rgba(Color4{32, 32, 32, 255});  // text colour = dark charcoal
    rgba(Color4{32, 32, 32, 255});  // leader colour = dark charcoal
    doc.font_tail_refs.push_back(buf.size() - doc.tail_pos);
    backref(text_font_slot);

    // CFontManager: [preamble][count = 2][dim_font ref][text_font ref][closing u16 = 0]
    entity_preamble(0);
    u32(2);
    doc.font_tail_refs.push_back(buf.size() - doc.tail_pos);
    backref(dim_font_slot);
    doc.font_tail_refs.push_back(buf.size() - doc.tail_pos);
    backref(text_font_slot);
    u16(0);
  }

  void write_style_manager(BlankDocument& doc) {
    entity_preamble(0);  // CSkpStyleManager CEntity preamble
    u32(1);              // saved style count = 1

    doc.style_object_tail_rel = buf.size() - doc.tail_pos;
    const auto [saved_slot, saved_pid_off, saved_guid_off, saved_items_off] =
        write_skp_style(d.saved_style_name, d.saved_style_description, d.saved_style_guid,
                        kSavedStylePid, d.saved_style_items);
    doc.saved_style_pid_tail_rel = saved_pid_off - doc.tail_pos;

    const std::size_t selected_ref_tail_rel = buf.size() - doc.tail_pos;
    backref(saved_slot);  // selected saved style back-ref

    const std::size_t working_ref_tail_rel = buf.size() - doc.tail_pos;
    const auto [working_slot, working_pid_off, working_guid_off, working_items_off] =
        write_skp_style(d.working_style_name, d.working_style_description, d.working_style_guid, 0,
                        d.working_style_items);
    (void)working_slot;
    (void)working_pid_off;

    u8(d.active_style_changed ? 1 : 0);
    doc.style_tail_refs = {selected_ref_tail_rel, working_ref_tail_rel};
    doc.saved_style_guid_tail_rel = saved_guid_off - doc.tail_pos;
    doc.working_style_guid_tail_rel = working_guid_off - doc.tail_pos;
    doc.saved_style_items_tail_rel = saved_items_off - doc.tail_pos;
    doc.working_style_items_tail_rel = working_items_off - doc.tail_pos;
    doc.style_item_count = kDefaultStyleProperties.size();
  }

  void write_watermark_manager_and_trailer() {
    const auto it = d.working_style_items.find(5000);
    const bool display_wm = it != d.working_style_items.end() && it->second != 0.0;
    entity_preamble(0);  // CWatermarkManager CEntity preamble
    u32(0);              // watermark_count = 0
    u32(0);              // watermark flags / selection = 0
    u8(display_wm ? 1 : 0);
    u32(0);  // closing model trailer = 0
  }

 private:
  void u8(std::uint8_t value) { buf.push_back(value); }

  void u16(std::uint16_t value) {
    buf.push_back(static_cast<std::uint8_t>(value & 0xFF));
    buf.push_back(static_cast<std::uint8_t>((value >> 8) & 0xFF));
  }

  void i16(std::int16_t value) { u16(static_cast<std::uint16_t>(value)); }

  void u32(std::uint32_t value) {
    for (int i = 0; i < 4; ++i) {
      buf.push_back(static_cast<std::uint8_t>((value >> (8 * i)) & 0xFF));
    }
  }

  void i32(std::int32_t value) { u32(static_cast<std::uint32_t>(value)); }

  void u64(std::uint64_t value) {
    for (int i = 0; i < 8; ++i) {
      buf.push_back(static_cast<std::uint8_t>((value >> (8 * i)) & 0xFF));
    }
  }

  void f32(float value) {
    std::uint32_t bits = 0;
    std::memcpy(&bits, &value, sizeof(bits));
    u32(bits);
  }

  void f64(double value) {
    std::uint64_t bits = 0;
    std::memcpy(&bits, &value, sizeof(bits));
    u64(bits);
  }

  void rgba(Color4 c) { buf.insert(buf.end(), c.begin(), c.end()); }

  void uuid(const std::string& canonical_guid) {
    const auto bytes = uuid_to_bytes_le(canonical_guid);
    buf.insert(buf.end(), bytes.begin(), bytes.end());
  }

  void str(const std::string& text) {
    const ByteBuffer enc = encode_utf16_ascii_or_utf8(text);
    buf.insert(buf.end(), enc.begin(), enc.end());
  }

  void zeros(std::size_t count) { buf.insert(buf.end(), count, 0); }

  int alloc_slot() { return next_slot++; }

  void null_ref() { u16(0); }

  void backref(int slot) {
    if (slot < 0x7FFF) {
      u16(static_cast<std::uint16_t>(slot));
    } else {
      u16(0x7FFF);
      u32(static_cast<std::uint32_t>(slot));
    }
  }

  int new_object(const std::string& class_name, std::uint16_t schema) {
    auto it = class_slot.find(class_name);
    if (it == class_slot.end()) {
      u16(0xFFFF);
      u16(schema);
      u16(static_cast<std::uint16_t>(class_name.size()));
      buf.insert(buf.end(), class_name.begin(), class_name.end());
      class_slot[class_name] = alloc_slot();
      return alloc_slot();
    }
    const int slot = it->second;
    if (slot < 0x7FFF) {
      u16(static_cast<std::uint16_t>(0x8000u | static_cast<std::uint16_t>(slot)));
    } else {
      u16(0x7FFF);
      u32(0x80000000u | static_cast<std::uint32_t>(slot));
    }
    return alloc_slot();
  }

  void encode_pid(std::uint64_t pid) {
    std::uint8_t mask = 0;
    std::array<std::uint8_t, 8> payload{};
    std::size_t plen = 0;
    for (int bit = 0; bit < 8; ++bit) {
      const auto byte_val = static_cast<std::uint8_t>((pid >> (8 * bit)) & 0xFF);
      if (byte_val != 0) {
        mask = static_cast<std::uint8_t>(mask | (1u << bit));
        payload[plen++] = byte_val;
      }
    }
    u8(mask);
    buf.insert(buf.end(), payload.begin(), payload.begin() + static_cast<std::ptrdiff_t>(plen));
  }

  std::size_t entity_preamble(std::uint64_t pid = 0) {
    null_ref();
    const std::size_t pid_off = buf.size();
    encode_pid(pid);
    return pid_off;
  }

  std::size_t write_attr_bool(const std::string& key, bool value) {
    str(key);
    u8(kBlankAttrBool);
    const std::size_t off = buf.size();
    u8(value ? 1 : 0);
    return off;
  }

  std::size_t write_attr_int32(const std::string& key, std::int32_t value) {
    str(key);
    u8(kBlankAttrInt32);
    const std::size_t off = buf.size();
    i32(value);
    return off;
  }

  std::size_t write_attr_double(const std::string& key, double value) {
    str(key);
    u8(kBlankAttrDouble);
    const std::size_t off = buf.size();
    f64(value);
    return off;
  }

  void write_attr_entry(const BlankAttrEntry& entry) {
    str(entry.key);
    u8(entry.tag);
    if (entry.tag == kBlankAttrBool) {
      u8(entry.bool_val ? 1 : 0);
    } else if (entry.tag == kBlankAttrInt32) {
      i32(entry.i32_val);
    } else if (entry.tag == kBlankAttrTime) {
      u32(entry.u32_val);
    } else if (entry.tag == kBlankAttrDouble) {
      f64(entry.f64_val);
    } else if (entry.tag == kBlankAttrString) {
      str(entry.str_val);
    } else {
      throw std::logic_error("unsupported attribute tag");
    }
  }

  void write_typed_attr_value(const AttributeValue& v) {
    if (std::holds_alternative<AttributeNull>(v)) {
      u8(kBlankAttrNull);
    } else if (const auto* bv = std::get_if<AttributeByte>(&v)) {
      u8(kBlankAttrByte);
      u8(bv->value);
    } else if (const auto* sv = std::get_if<AttributeShort>(&v)) {
      u8(kBlankAttrShort);
      i16(sv->value);
    } else if (const auto* iv = std::get_if<std::int32_t>(&v)) {
      u8(kBlankAttrInt32);
      i32(*iv);
    } else if (const auto* fv = std::get_if<AttributeFloat>(&v)) {
      if (!std::isfinite(fv->value)) throw SkpWriteError("non-finite float attribute value");
      u8(kBlankAttrFloat);
      f32(fv->value);
    } else if (const auto* dv = std::get_if<double>(&v)) {
      if (!std::isfinite(*dv)) throw SkpWriteError("non-finite double attribute value");
      u8(kBlankAttrDouble);
      f64(*dv);
    } else if (const auto* bl = std::get_if<AttributeBool>(&v)) {
      u8(kBlankAttrBool);
      u8(bl->value ? 1 : 0);
    } else if (const auto* cv = std::get_if<AttributeColor>(&v)) {
      u8(kBlankAttrColor);
      rgba(cv->rgba);
    } else if (const auto* tv = std::get_if<AttributeTimestamp>(&v)) {
      u8(kBlankAttrTime);
      u32(tv->value);
    } else if (const auto* strv = std::get_if<std::string>(&v)) {
      u8(kBlankAttrString);
      str(*strv);
    } else if (const auto* arr = std::get_if<AttributeArray>(&v)) {
      u8(kBlankAttrArray);
      u32(static_cast<std::uint32_t>(arr->items.size()));
      for (const auto& item : arr->items) write_typed_attr_value(item);
    } else if (const auto* lv = std::get_if<AttributeLength>(&v)) {
      if (!std::isfinite(lv->value)) throw SkpWriteError("non-finite length attribute value");
      u8(kBlankAttrLength);
      f64(lv->value);
    } else if (const auto* pt = std::get_if<AttributePoint3d>(&v)) {
      for (double c : pt->coords)
        if (!std::isfinite(c)) throw SkpWriteError("non-finite Point3d attribute value");
      u8(kBlankAttrPoint3d);
      for (double c : pt->coords) f64(c);
    } else if (const auto* vec = std::get_if<AttributeVector3d>(&v)) {
      for (double c : vec->coords)
        if (!std::isfinite(c)) throw SkpWriteError("non-finite Vector3d attribute value");
      u8(kBlankAttrVector3d);
      for (double c : vec->coords) f64(c);
    }
  }

  void write_typed_attr_dict(const std::string& dict_name,
                             const std::vector<OrderedAttributeEntry>& entries) {
    new_object("CAttributeNamed", 1);
    entity_preamble(0);
    u32(0);
    str(dict_name);
    for (const auto& [k, val] : entries) {
      str(k);
      write_typed_attr_value(val);
    }
    str("");
    u32(0);
  }

  std::pair<int, std::size_t> write_skfont(const std::string& face_name, std::uint32_t point_size,
                                           std::uint64_t pid, std::uint16_t flags = 0,
                                           bool use_world_size = false, double world_size = 1.0) {
    const int slot = new_object("CSkFont", 1);
    const std::size_t pid_off = entity_preamble(pid);
    str(face_name);
    u16(flags);
    u32(point_size);
    u8(use_world_size ? 1 : 0);
    f64(world_size);
    return {slot, pid_off};
  }

  std::size_t write_style_properties(const std::map<int, double>& overrides) {
    u32(static_cast<std::uint32_t>(kDefaultStyleProperties.size()));
    const std::size_t items_start = buf.size();
    for (const auto& prop : kDefaultStyleProperties) {
      u32(prop.key_id);
      if (!prop.kind) {
        u32(0);
        continue;
      }
      const auto it = overrides.find(static_cast<int>(prop.key_id));
      const double value = it != overrides.end() ? it->second : prop.value;
      u32(1);
      u32(*prop.kind);
      if (*prop.kind == kStyleBool) {
        u8(value != 0.0 ? 1 : 0);
      } else if (*prop.kind == kStyleUint32) {
        u32(static_cast<std::uint32_t>(static_cast<std::int64_t>(value)));
      } else if (*prop.kind == kStyleFloat32) {
        f32(static_cast<float>(value));
      } else if (*prop.kind == kStyleFloat64) {
        f64(value);
      } else {
        throw std::logic_error("unsupported style property kind");
      }
    }
    return items_start;
  }

  struct SkpStyleOffsets {
    int slot;
    std::size_t pid_offset;
    std::size_t guid_offset;
    std::size_t items_offset;
  };

  SkpStyleOffsets write_skp_style(const std::string& name, const std::string& description,
                                  const std::string& guid, std::uint64_t pid,
                                  const std::map<int, double>& overrides) {
    const int slot = new_object("CSkpStyle", 2);
    const std::size_t pid_off = entity_preamble(pid);
    const std::size_t guid_off = buf.size();
    uuid(guid);
    str("");  // source .style path
    u32(3);   // style format version = 3
    str(name);
    str(description);
    const std::size_t items_off = write_style_properties(overrides);
    return {slot, pid_off, guid_off, items_off};
  }
};

inline BlankDocument build_blank_v17(const ClassicDefaults& defaults = ClassicDefaults{}) {
  BlankDocument doc;
  doc.dim_font_name = defaults.dim_font_name;
  doc.dim_font_flags = defaults.dim_font_flags;
  doc.dim_font_point_size = defaults.dim_font_point_size;
  doc.dim_font_use_world_size = defaults.dim_font_use_world_size;
  doc.dim_font_world_size = defaults.dim_font_world_size;

  BlankArchiveBuilder b(defaults);
  b.write_file_header(doc);
  b.write_version_map();
  b.write_model_preamble(doc);
  b.write_options_providers(doc);
  b.write_model_properties(doc);
  b.write_model_camera(doc);
  b.write_rendering_options(doc);
  b.write_component_and_material_manager(doc);
  b.write_layer_manager(doc);
  b.write_definition_and_root_lists(doc);
  b.write_shadow_info(doc);
  b.write_page_list();
  b.write_model_axes();
  const int dim_font_slot = b.write_dimension_style(doc);
  b.write_text_style_and_font_manager(doc, dim_font_slot);
  b.write_style_manager(doc);
  b.write_watermark_manager_and_trailer();

  doc.tail_ref_positions = doc.font_tail_refs;
  doc.tail_ref_positions.insert(doc.tail_ref_positions.end(), doc.style_tail_refs.begin(),
                                doc.style_tail_refs.end());
  doc.data = std::move(b.buf);
  return doc;
}

// ---------------------------------------------------------------------------------------------
// Classic defaults extraction for `open_existing()`.
// ---------------------------------------------------------------------------------------------

inline std::uint16_t blank_read_u16_le(const ByteBuffer& data, std::size_t pos) {
  return static_cast<std::uint16_t>(data[pos]) |
         static_cast<std::uint16_t>(static_cast<std::uint16_t>(data[pos + 1]) << 8u);
}

inline std::uint32_t blank_read_u32_le(const ByteBuffer& data, std::size_t pos) {
  return static_cast<std::uint32_t>(data[pos]) | (static_cast<std::uint32_t>(data[pos + 1]) << 8u) |
         (static_cast<std::uint32_t>(data[pos + 2]) << 16u) |
         (static_cast<std::uint32_t>(data[pos + 3]) << 24u);
}

inline std::int32_t blank_read_i32_le(const ByteBuffer& data, std::size_t pos) {
  return static_cast<std::int32_t>(blank_read_u32_le(data, pos));
}

inline float blank_read_f32_le(const ByteBuffer& data, std::size_t pos) {
  const std::uint32_t bits = blank_read_u32_le(data, pos);
  float v = 0.0f;
  std::memcpy(&v, &bits, sizeof(v));
  return v;
}

inline double blank_read_f64_le(const ByteBuffer& data, std::size_t pos) {
  std::uint64_t bits = 0;
  for (int i = 0; i < 8; ++i) {
    bits |= static_cast<std::uint64_t>(data[pos + static_cast<std::size_t>(i)]) << (8 * i);
  }
  double v = 0.0;
  std::memcpy(&v, &bits, sizeof(v));
  return v;
}

inline std::optional<std::size_t> blank_find_subarray(
    const ByteBuffer& haystack, const std::uint8_t* needle, std::size_t needle_len,
    std::size_t start = 0, std::size_t end = static_cast<std::size_t>(-1)) {
  if (end > haystack.size()) end = haystack.size();
  if (needle_len == 0 || end <= start || end - start < needle_len) return std::nullopt;
  const auto first = haystack.begin() + static_cast<std::ptrdiff_t>(start);
  const auto last = haystack.begin() + static_cast<std::ptrdiff_t>(end);
  const auto it = std::search(first, last, needle, needle + needle_len);
  if (it == last) return std::nullopt;
  return static_cast<std::size_t>(it - haystack.begin());
}

inline std::optional<std::size_t> blank_find_class_decl(const ByteBuffer& raw,
                                                        const char* class_name,
                                                        std::uint16_t min_schema,
                                                        std::uint16_t max_schema) {
  const std::size_t name_len = std::strlen(class_name);
  if (raw.size() < 6u + name_len) return std::nullopt;
  const std::size_t limit = raw.size() - (6u + name_len);
  for (std::size_t i = 0; i <= limit; ++i) {
    if (raw[i] != 0xFFu || raw[i + 1u] != 0xFFu) continue;
    const std::uint16_t schema = blank_read_u16_le(raw, i + 2u);
    if (schema < min_schema || schema > max_schema) continue;
    if (blank_read_u16_le(raw, i + 4u) != name_len) continue;
    if (std::memcmp(raw.data() + i + 6u, class_name, name_len) == 0) return i;
  }
  return std::nullopt;
}

inline std::optional<std::size_t> blank_find_style_fmt_marker(const ByteBuffer& raw,
                                                              std::size_t start) {
  if (raw.size() < 7u) return std::nullopt;
  const std::size_t limit = raw.size() - 7u;
  for (std::size_t i = start; i <= limit; ++i) {
    const std::uint8_t b0 = raw[i];
    if (b0 >= 1u && b0 <= 5u && raw[i + 1u] == 0u && raw[i + 2u] == 0u && raw[i + 3u] == 0u &&
        raw[i + 4u] == 0xFFu && raw[i + 5u] == 0xFEu && raw[i + 6u] == 0xFFu) {
      return i;
    }
  }
  return std::nullopt;
}

inline void blank_append_utf8(std::string& out, std::uint32_t cp) {
  if (cp < 0x80u) {
    out.push_back(static_cast<char>(cp));
  } else if (cp < 0x800u) {
    out.push_back(static_cast<char>(0xC0u | (cp >> 6u)));
    out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
  } else if (cp < 0x10000u) {
    out.push_back(static_cast<char>(0xE0u | (cp >> 12u)));
    out.push_back(static_cast<char>(0x80u | ((cp >> 6u) & 0x3Fu)));
    out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
  } else {
    out.push_back(static_cast<char>(0xF0u | (cp >> 18u)));
    out.push_back(static_cast<char>(0x80u | ((cp >> 12u) & 0x3Fu)));
    out.push_back(static_cast<char>(0x80u | ((cp >> 6u) & 0x3Fu)));
    out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
  }
}

inline std::optional<std::pair<std::string, std::size_t>> blank_read_utf16_at(
    const ByteBuffer& data, std::size_t pos) {
  if (pos + 4u > data.size() || data[pos] != 0xFFu || data[pos + 1u] != 0xFEu ||
      data[pos + 2u] != 0xFFu) {
    return std::nullopt;
  }
  std::uint32_t count = data[pos + 3u];
  std::size_t p = pos + 4u;
  if (count == 0xFFu) {
    if (p + 2u > data.size()) return std::nullopt;
    count = blank_read_u16_le(data, p);
    p += 2u;
    if (count == 0xFFFFu) {
      if (p + 4u > data.size()) return std::nullopt;
      count = blank_read_u32_le(data, p);
      p += 4u;
    }
  }
  if (count > 16384u) return std::nullopt;
  const std::size_t byte_len = static_cast<std::size_t>(count) * 2u;
  if (p + byte_len > data.size()) return std::nullopt;
  std::string text;
  text.reserve(count);
  for (std::uint32_t i = 0; i < count; ++i) {
    const std::uint16_t u0 = blank_read_u16_le(data, p + static_cast<std::size_t>(i) * 2u);
    if (u0 >= 0xD800u && u0 <= 0xDBFFu && i + 1u < count) {
      const std::uint16_t u1 = blank_read_u16_le(data, p + static_cast<std::size_t>(i + 1u) * 2u);
      if (u1 >= 0xDC00u && u1 <= 0xDFFFu) {
        const std::uint32_t cp = 0x10000u + ((static_cast<std::uint32_t>(u0 - 0xD800u) << 10u) |
                                             static_cast<std::uint32_t>(u1 - 0xDC00u));
        blank_append_utf8(text, cp);
        ++i;
        continue;
      }
    }
    blank_append_utf8(text, u0);
  }
  return std::make_pair(std::move(text), p + byte_len);
}

inline std::optional<std::size_t> blank_skip_pid_at(const ByteBuffer& data, std::size_t pos,
                                                    bool has_pid) {
  if (!has_pid) return pos;
  if (pos >= data.size()) return std::nullopt;
  std::uint8_t mask = data[pos];
  std::size_t p = pos + 1u;
  while (mask != 0) {
    p += static_cast<std::size_t>(mask & 1u);
    mask >>= 1u;
  }
  return p <= data.size() ? std::optional<std::size_t>(p) : std::nullopt;
}

struct ParsedSkFontBody {
  std::string face_name;
  std::uint16_t flags;
  std::uint32_t point_size;
  bool use_world_size;
  double world_size;
  std::size_t end;
};

inline std::optional<ParsedSkFontBody> blank_parse_skfont_body_at(const ByteBuffer& data,
                                                                  std::size_t pos, bool has_pid,
                                                                  bool has_preamble = true) {
  std::size_t p0 = pos;
  if (has_preamble) {
    if (pos + 2u > data.size() || blank_read_u16_le(data, pos) != 0u) return std::nullopt;
    const auto skipped = blank_skip_pid_at(data, pos + 2u, has_pid);
    if (!skipped) return std::nullopt;
    p0 = *skipped;
  }
  const auto face_res = blank_read_utf16_at(data, p0);
  if (!face_res) return std::nullopt;
  const std::string& face_name = face_res->first;
  const std::size_t p = face_res->second;
  if (face_name.empty() || face_name.size() > 128u) return std::nullopt;
  for (unsigned char c : face_name) {
    if (c < 32u) return std::nullopt;
  }
  if (p + 15u > data.size()) return std::nullopt;
  const std::uint16_t flags = blank_read_u16_le(data, p);
  const std::uint32_t point_size = blank_read_u32_le(data, p + 2u);
  const std::uint8_t use_world_u8 = data[p + 6u];
  const double world_size = blank_read_f64_le(data, p + 7u);
  if (flags > 15u || point_size < 1u || point_size > 512u || use_world_u8 > 1u) {
    return std::nullopt;
  }
  if (!std::isfinite(world_size) || world_size <= 0.0 || world_size > 1e6) return std::nullopt;
  return ParsedSkFontBody{face_name, flags, point_size, use_world_u8 != 0u, world_size, p + 15u};
}

inline bool blank_parse_rendering_options_at(const ByteBuffer& raw, std::size_t pos, int ver,
                                             int ro_schema, bool has_pid, ClassicDefaults& defaults,
                                             bool seed_pre_style_defaults) {
  std::size_t rp = pos;
  if (ver >= 6) {
    if (pos + 2u > raw.size() || blank_read_u16_le(raw, pos) != 0u) return false;
    const auto rp0 = blank_skip_pid_at(raw, pos + 2u, has_pid);
    if (!rp0) return false;
    rp = *rp0;
  }

  auto need = [&](std::size_t n) -> bool { return rp + n <= raw.size(); };
  if (!need(45u)) return false;

  std::map<int, double> style_out;
  if (seed_pre_style_defaults) {
    style_out[1008] = 0.0;
    style_out[1009] = 4.0;
    style_out[1010] = 0.0;
    style_out[1011] = 5.0;
    style_out[1001] = 0.0;
    style_out[7008] = 1.0;
    style_out[7012] = 0.0;
    style_out[4007] = static_cast<double>(pack_abgr(0, 0, 0, 0));
    style_out[7001] = static_cast<double>(pack_abgr(255, 0, 0, 255));
    style_out[5000] = 1.0;
    style_out[2008] = 0.5;
    style_out[1015] = 0.0;
  }

  const std::uint32_t render_mode = blank_read_u32_le(raw, rp);
  rp += 4u;
  if (render_mode > 6u) return false;
  style_out[2001] = static_cast<double>(render_mode);

  const std::uint8_t model_transp = raw[rp];
  const std::uint8_t mat_transp = raw[rp + 1u];
  rp += 2u;
  if (model_transp > 1u || mat_transp > 1u) return false;
  style_out[2004] = model_transp != 0u ? 1.0 : 0.0;
  style_out[2005] = mat_transp != 0u ? 1.0 : 0.0;

  if (!need(1u)) return false;
  const std::uint8_t jitter = raw[rp];
  rp += 1u;
  if (jitter > 1u) return false;
  style_out[1012] = jitter != 0u ? 1.0 : 0.0;

  if (ro_schema >= 38) {
    if (!need(1u) || raw[rp] > 1u) return false;
    rp += 1u;  // SectionCutDrawEdges (v19+)
  }

  if (!need(24u)) return false;
  const std::uint32_t edge_disp = blank_read_u32_le(raw, rp);
  rp += 4u;
  if (edge_disp > 4u) return false;
  style_out[1000] = static_cast<double>(edge_disp);

  for (int sid : {4000, 1014, 7000, 7002}) {
    style_out[sid] =
        static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
    rp += 4u;
  }

  if (!need(18u)) return false;
  const std::uint8_t disp_shadows = raw[rp];
  const std::uint8_t disp_inst_axes = raw[rp + 1u];
  const std::uint8_t cbt = raw[rp + 2u];
  const std::uint8_t tex_flag = raw[rp + 3u];
  rp += 4u;
  if (disp_shadows > 1u || disp_inst_axes > 1u || cbt > 1u || tex_flag > 1u) return false;
  const std::uint32_t edge_color_mode = blank_read_u32_le(raw, rp);
  rp += 4u;
  const std::uint8_t extend_lines = raw[rp];
  rp += 1u;
  const std::uint32_t line_ext = blank_read_u32_le(raw, rp);
  rp += 4u;
  const std::uint8_t draw_sil = raw[rp];
  rp += 1u;
  const std::uint32_t sil_width = blank_read_u32_le(raw, rp);
  rp += 4u;
  if (extend_lines > 1u || draw_sil > 1u || edge_color_mode > 4u) return false;

  style_out[7011] = cbt != 0u ? 1.0 : 0.0;
  style_out[2007] = tex_flag != 0u ? 1.0 : 0.0;
  style_out[1002] = static_cast<double>(edge_color_mode);
  style_out[1004] = extend_lines != 0u ? 1.0 : 0.0;
  style_out[1005] = static_cast<double>(line_ext);
  style_out[1006] = draw_sil != 0u ? 1.0 : 0.0;
  style_out[1007] = static_cast<double>(sil_width);

  std::uint8_t draw_profiles_only = 0u;
  if (ro_schema >= 28) {
    if (!need(11u)) return false;
    const std::uint8_t dq = raw[rp];
    const std::uint32_t dq_w = blank_read_u32_le(raw, rp + 1u);
    const std::uint8_t le = raw[rp + 5u];
    const std::uint32_t le_w = blank_read_u32_le(raw, rp + 6u);
    draw_profiles_only = raw[rp + 10u];
    rp += 11u;
    if (dq > 1u || le > 1u || draw_profiles_only > 1u) return false;
    style_out[1008] = dq != 0u ? 1.0 : 0.0;
    style_out[1009] = static_cast<double>(dq_w);
    style_out[1010] = le != 0u ? 1.0 : 0.0;
    style_out[1011] = static_cast<double>(le_w);
  }

  if (!need(1u)) return false;
  const std::uint8_t draw_hidden = raw[rp];
  rp += 1u;
  if (draw_hidden > 1u) return false;
  std::uint8_t draw_hidden_obj = draw_hidden;
  if (ro_schema >= 39) {
    if (!need(1u) || raw[rp] > 1u) return false;
    draw_hidden_obj = raw[rp];
    rp += 1u;
  }
  style_out[7010] = (draw_hidden != 0u || draw_hidden_obj != 0u) ? 1.0 : 0.0;
  style_out[7017] = draw_hidden != 0u ? 1.0 : 0.0;
  style_out[7018] = draw_hidden_obj != 0u ? 1.0 : 0.0;

  if (!need(30u)) return false;
  rp += 4u;  // reserved u32
  style_out[2002] =
      static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
  rp += 4u;
  style_out[2003] =
      static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
  rp += 4u;
  const double inactive_fade = blank_read_f64_le(raw, rp);
  const double instance_fade = blank_read_f64_le(raw, rp + 8u);
  rp += 16u;
  const std::uint8_t inactive_hidden = raw[rp];
  const std::uint8_t instance_hidden = raw[rp + 1u];
  rp += 2u;
  if (!std::isfinite(inactive_fade) || !std::isfinite(instance_fade)) return false;
  if (inactive_hidden > 1u || instance_hidden > 1u) return false;

  std::uint8_t display_fog = 0u;
  Color4 fog_color = defaults.fog_color;
  std::uint8_t fog_use_bk = 1u;
  double fog_start = -1.0;
  double fog_end = -1.0;
  std::uint8_t display_text = 1u;
  std::uint8_t display_dims = 1u;
  if (ro_schema >= 32) {
    if (!need(34u)) return false;
    display_fog = raw[rp];
    fog_color = {raw[rp + 1u], raw[rp + 2u], raw[rp + 3u], raw[rp + 4u]};
    fog_use_bk = raw[rp + 5u];
    fog_start = blank_read_f64_le(raw, rp + 6u);
    fog_end = blank_read_f64_le(raw, rp + 14u);
    const std::uint32_t edge_type = blank_read_u32_le(raw, rp + 26u);
    const std::uint8_t disp_axes = raw[rp + 30u];
    display_text = raw[rp + 31u];
    display_dims = raw[rp + 32u];
    const std::uint8_t hide_cgeom = raw[rp + 33u];
    rp += 34u;
    if (!std::isfinite(fog_start) || !std::isfinite(fog_end)) return false;
    if (display_fog > 1u || fog_use_bk > 1u || disp_axes > 1u || display_text > 1u ||
        display_dims > 1u || hide_cgeom > 1u) {
      return false;
    }
    style_out[1001] = static_cast<double>(edge_type);
    style_out[7008] = disp_axes != 0u ? 1.0 : 0.0;
    style_out[7012] = hide_cgeom != 0u ? 1.0 : 0.0;
  }

  if (!need(4u)) return false;
  style_out[4001] =
      static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
  rp += 4u;
  if (ro_schema >= 25) {
    if (!need(4u)) return false;
    style_out[4007] =
        static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
    rp += 4u;
  }

  if (!need(31u)) return false;
  style_out[4003] =
      static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
  rp += 4u;
  const std::uint8_t draw_horizon = raw[rp];
  const std::uint8_t draw_ground = raw[rp + 1u];
  const std::uint8_t draw_under = raw[rp + 2u];
  rp += 3u;
  if (draw_horizon > 1u || draw_ground > 1u || draw_under > 1u) return false;
  const std::uint32_t ground_transp = blank_read_u32_le(raw, rp);
  rp += 4u;
  style_out[4002] = draw_horizon != 0u ? 1.0 : 0.0;
  style_out[4004] = draw_ground != 0u ? 1.0 : 0.0;
  style_out[4006] = draw_under != 0u ? 1.0 : 0.0;
  style_out[4005] = static_cast<double>(ground_transp);

  for (int sid : {7003, 7004, 7005}) {
    style_out[sid] =
        static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
    rp += 4u;
  }
  const std::uint32_t sec_cut_w = blank_read_u32_le(raw, rp);
  const std::uint32_t sec_disp_mode = blank_read_u32_le(raw, rp + 4u);
  rp += 8u;
  style_out[7014] = static_cast<double>(sec_cut_w);
  style_out[7013] = static_cast<double>(sec_disp_mode);

  if (ro_schema >= 37) {
    if (!need(5u)) return false;
    style_out[7016] =
        static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
    const std::uint8_t sec_filled = raw[rp + 4u];
    rp += 5u;
    if (sec_filled > 1u) return false;
    style_out[7015] = sec_filled != 0u ? 1.0 : 0.0;
  }

  if (!need(14u)) return false;
  const std::uint32_t transp_sort = blank_read_u32_le(raw, rp);
  const std::uint8_t edge_halo = raw[rp + 4u];
  const double crease_angle = blank_read_f64_le(raw, rp + 5u);
  const std::uint8_t show_view_name = raw[rp + 13u];
  rp += 14u;
  if (edge_halo > 1u || show_view_name > 1u || !std::isfinite(crease_angle)) return false;
  style_out[2006] = static_cast<double>(transp_sort);
  style_out[1016] = edge_halo != 0u ? 1.0 : 0.0;

  if (ro_schema >= 28) {
    if (!need(4u)) return false;
    style_out[7001] =
        static_cast<double>(pack_abgr(raw[rp], raw[rp + 1u], raw[rp + 2u], raw[rp + 3u]));
    rp += 4u;
  }
  if (ro_schema >= 32) {
    if (!need(1u) || raw[rp] > 1u) return false;
    style_out[5000] = raw[rp] != 0u ? 1.0 : 0.0;
    rp += 1u;
  }
  if (ro_schema >= 35) {
    if (!need(8u)) return false;
    const double tfac = blank_read_f64_le(raw, rp);
    rp += 8u;
    if (!std::isfinite(tfac)) return false;
    style_out[2008] = tfac;
  }
  if (ro_schema >= 36) {
    if (!need(19u)) return false;
    const std::uint8_t dbe = raw[rp];
    const std::uint8_t mp_bg = raw[rp + 1u];
    const double mp_bg_op = blank_read_f64_le(raw, rp + 2u);
    const std::uint8_t mp_fg = raw[rp + 10u];
    const double mp_fg_op = blank_read_f64_le(raw, rp + 11u);
    rp += 19u;
    if (dbe > 1u || mp_bg > 1u || mp_fg > 1u || !std::isfinite(mp_bg_op) ||
        !std::isfinite(mp_fg_op)) {
      return false;
    }
    style_out[1015] = dbe != 0u ? 1.0 : 0.0;
    style_out[8000] = mp_bg != 0u ? 1.0 : 0.0;
    style_out[8001] = mp_bg_op;
    style_out[8002] = mp_fg != 0u ? 1.0 : 0.0;
    style_out[8003] = mp_fg_op;
  }

  defaults.display_shadows = disp_shadows != 0u;
  defaults.display_instance_axes = disp_inst_axes != 0u;
  defaults.draw_profiles_only = draw_profiles_only != 0u;
  defaults.inactive_fade = inactive_fade;
  defaults.instance_fade = instance_fade;
  defaults.inactive_hidden = inactive_hidden != 0u;
  defaults.instance_hidden = instance_hidden != 0u;
  defaults.display_fog = display_fog != 0u;
  defaults.fog_color = fog_color;
  defaults.fog_use_bk_color = fog_use_bk != 0u;
  defaults.fog_start_dist = fog_start;
  defaults.fog_end_dist = fog_end;
  defaults.display_text = display_text != 0u;
  defaults.display_dims = display_dims != 0u;
  defaults.crease_angle_rad = crease_angle;
  defaults.show_view_name = show_view_name != 0u;

  for (const auto& [sid, sval] : style_out) {
    defaults.working_style_items[sid] = sval;
    if (!defaults.saved_style_items.count(sid)) defaults.saved_style_items[sid] = sval;
  }
  return true;
}

inline ClassicDefaults extract_classic_defaults(const ByteBuffer& raw) {
  ClassicDefaults defaults;

  const auto s0 = blank_read_utf16_at(raw, 0u);
  if (!s0 || s0->first != kFileMagicText) return defaults;
  const auto s1 = blank_read_utf16_at(raw, s0->second);
  if (!s1) return defaults;
  const std::string& ver_str = s1->first;
  const std::size_t p = s1->second;
  int ver = 0;
  if (ver_str.size() >= 3u && ver_str[0] == '{') {
    for (std::size_t i = 1u; i < ver_str.size() && ver_str[i] >= '0' && ver_str[i] <= '9'; ++i) {
      ver = ver * 10 + (ver_str[i] - '0');
    }
  }
  const bool has_pid = ver >= 17;

  // 1. Header GUID, timestamp, and CVersionMap schema table.
  static constexpr std::uint8_t kVmapDecl[17] = {
      0xFF, 0xFF, 0x00, 0x00, 0x0B, 0x00, 'C', 'V', 'e', 'r', 's', 'i', 'o', 'n', 'M', 'a', 'p',
  };
  std::map<std::string, int> vmap;
  std::optional<std::size_t> vmap_end;
  const auto vmap_decl_pos = blank_find_subarray(raw, kVmapDecl, sizeof(kVmapDecl), p);
  if (p + 20u <= raw.size()) {
    const auto s_note = blank_read_utf16_at(raw, p + 16u);
    if (s_note && s_note->second + 4u + sizeof(kVmapDecl) <= raw.size()) {
      const std::size_t after_ts = s_note->second + 4u;
      if (std::memcmp(raw.data() + after_ts, kVmapDecl, sizeof(kVmapDecl)) == 0) {
        defaults.model_guid = bytes_le_to_uuid(raw, p);
        defaults.has_model_guid = true;
        defaults.save_timestamp = blank_read_u32_le(raw, s_note->second);
      }
    }
  }
  if (vmap_decl_pos) {
    std::size_t vp = *vmap_decl_pos + sizeof(kVmapDecl);
    while (vp < raw.size()) {
      const auto sr = blank_read_utf16_at(raw, vp);
      if (!sr) break;
      vp = sr->second;
      if (sr->first == kVersionMapSentinel) {
        vmap_end = vp;
        break;
      }
      if (vp + 4u > raw.size()) break;
      vmap[sr->first] = static_cast<int>(blank_read_u32_le(raw, vp));
      vp += 4u;
    }
  }

  // 2. Model CCamera (CCamera class declaration in v4+, or inline SU3 camera after CVersionMap).
  const auto cam_decl = blank_find_class_decl(raw, "CCamera", 1, 5);
  std::optional<std::size_t> cam_end;
  if (cam_decl) {
    const std::uint16_t cam_schema = blank_read_u16_le(raw, *cam_decl + 2u);
    const std::size_t cp = *cam_decl + 6u + 7u;
    if (cp + 139u <= raw.size()) {
      const double ex = blank_read_f64_le(raw, cp);
      const double ey = blank_read_f64_le(raw, cp + 8u);
      const double ez = blank_read_f64_le(raw, cp + 16u);
      const double tx = blank_read_f64_le(raw, cp + 24u);
      const double ty = blank_read_f64_le(raw, cp + 32u);
      const double tz = blank_read_f64_le(raw, cp + 40u);
      const double ux = blank_read_f64_le(raw, cp + 48u);
      const double uy = blank_read_f64_le(raw, cp + 56u);
      const double uz = blank_read_f64_le(raw, cp + 64u);
      const double cnear = blank_read_f64_le(raw, cp + 72u);
      const double cfar = blank_read_f64_le(raw, cp + 80u);
      const std::uint8_t persp = raw[cp + 88u];
      const double fov = blank_read_f64_le(raw, cp + 89u);
      const double ortho_h = blank_read_f64_le(raw, cp + 97u);
      const double wx = blank_read_f64_le(raw, cp + 105u);
      const double wy = blank_read_f64_le(raw, cp + 113u);
      const double wz = blank_read_f64_le(raw, cp + 121u);
      const double aspect = blank_read_f64_le(raw, cp + 129u);
      const std::uint8_t fov_h = raw[cp + 137u];
      const std::uint8_t cflag = raw[cp + 138u];
      const auto desc_res = blank_read_utf16_at(raw, cp + 139u);
      const double vals[17] = {ex,    ey,   ez,  tx,      ty, tz, ux, uy,    uz,
                               cnear, cfar, fov, ortho_h, wx, wy, wz, aspect};
      bool floats_ok = true;
      for (double v : vals) {
        if (!std::isfinite(v)) floats_ok = false;
      }
      if (desc_res && floats_ok && fov > 0.0 && ortho_h >= 0.0) {
        defaults.camera_eye = {ex, ey, ez};
        defaults.camera_target = {tx, ty, tz};
        defaults.camera_up = {ux, uy, uz};
        defaults.camera_clip_near = cnear;
        defaults.camera_clip_far = cfar;
        defaults.camera_perspective = persp != 0u;
        defaults.camera_fov = fov;
        defaults.camera_ortho_height = ortho_h;
        defaults.camera_window_params = {wx, wy, wz};
        defaults.camera_aspect_ratio = aspect;
        defaults.camera_fov_is_height = fov_h != 0u;
        defaults.camera_flag = cflag;
        defaults.camera_description = desc_res->first;
        const std::size_t cp2 = desc_res->second;
        const std::size_t tail_cam_bytes = ver >= 6 ? 33u : 10u;
        if (cp2 + tail_cam_bytes <= raw.size()) {
          cam_end = cp2 + tail_cam_bytes;
          if (cam_schema >= 3u && ver >= 6) {
            const double iw = blank_read_f64_le(raw, cp2);
            const std::uint8_t is2d = raw[cp2 + 8u];
            const double s2d = blank_read_f64_le(raw, cp2 + 9u);
            const double cx2d = blank_read_f64_le(raw, cp2 + 17u);
            const double cy2d = blank_read_f64_le(raw, cp2 + 25u);
            if (std::isfinite(iw) && std::isfinite(s2d) && std::isfinite(cx2d) &&
                std::isfinite(cy2d)) {
              defaults.camera_image_width = iw;
              defaults.camera_is_2d = is2d != 0u;
              defaults.camera_scale_2d = s2d;
              defaults.camera_center_2d = {cx2d, cy2d};
            }
          }
        }
      }
    }
  } else if (ver == 3 && vmap_end && *vmap_end + 21u <= raw.size()) {
    std::size_t sp3 = *vmap_end + 12u;  // u32(0), u32(1), u32(codepage)
    const std::uint16_t prev_ref = blank_read_u16_le(raw, sp3);
    sp3 += 2u;
    if (prev_ref == 0xFFFFu && sp3 + 12u <= raw.size()) {
      const std::uint16_t cname_len = blank_read_u16_le(raw, sp3 + 2u);
      sp3 += 4u + cname_len;
      if (sp3 + 8u <= raw.size()) {
        const std::uint32_t dib_len = blank_read_u32_le(raw, sp3 + 4u);
        sp3 += 8u + static_cast<std::size_t>(dib_len);
      }
    }
    if (sp3 + 7u <= raw.size()) {
      sp3 += 7u;  // u32(1) + 3 zero bytes
      const auto desc3 = blank_read_utf16_at(raw, sp3);
      if (desc3 && desc3->second + 129u <= raw.size()) {
        defaults.model_description = desc3->first;
        const std::size_t cp3 = desc3->second;
        const double ex = blank_read_f64_le(raw, cp3);
        const double ey = blank_read_f64_le(raw, cp3 + 8u);
        const double ez = blank_read_f64_le(raw, cp3 + 16u);
        const double dx = blank_read_f64_le(raw, cp3 + 24u);
        const double dy = blank_read_f64_le(raw, cp3 + 32u);
        const double dz = blank_read_f64_le(raw, cp3 + 40u);
        const double ux = blank_read_f64_le(raw, cp3 + 48u);
        const double uy = blank_read_f64_le(raw, cp3 + 56u);
        const double uz = blank_read_f64_le(raw, cp3 + 64u);
        const double cnear = blank_read_f64_le(raw, cp3 + 72u);
        const double cfar = blank_read_f64_le(raw, cp3 + 80u);
        const std::uint8_t persp = raw[cp3 + 88u];
        const double fov = blank_read_f64_le(raw, cp3 + 89u);
        const double ortho_h = blank_read_f64_le(raw, cp3 + 97u);
        const double wx = blank_read_f64_le(raw, cp3 + 105u);
        const double wy = blank_read_f64_le(raw, cp3 + 113u);
        const double wz = blank_read_f64_le(raw, cp3 + 121u);
        const double vals3[16] = {ex, ey,    ez,   dx,  dy,      dz, ux, uy,
                                  uz, cnear, cfar, fov, ortho_h, wx, wy, wz};
        bool floats3_ok = true;
        for (double v : vals3) {
          if (!std::isfinite(v)) floats3_ok = false;
        }
        const double dlen3 = std::sqrt(dx * dx + dy * dy + dz * dz);
        if (floats3_ok && dlen3 > 1e-12 && fov > 0.0 && ortho_h >= 0.0) {
          defaults.camera_eye = {ex, ey, ez};
          defaults.camera_target = {ex + dx / dlen3, ey + dy / dlen3, ez + dz / dlen3};
          defaults.camera_up = {ux, uy, uz};
          defaults.camera_clip_near = cnear;
          defaults.camera_clip_far = cfar;
          defaults.camera_perspective = persp != 0u;
          defaults.camera_fov = fov;
          defaults.camera_ortho_height = ortho_h;
          defaults.camera_window_params = {wx, wy, wz};
          cam_end = cp3 + 129u;
        }
      }
    }
  }

  const std::size_t prefix_end =
      cam_decl ? *cam_decl : (cam_end ? *cam_end : std::min<std::size_t>(raw.size(), 65536u));

  // 3. OptionsProviders (in prefix before CCamera on v7+, or in document tail on v3..v6).
  auto read_provider = [&](const std::string& pname) -> std::map<std::string, double> {
    const ByteBuffer marker = encode_utf16_ascii_or_utf8(pname);
    auto idx = blank_find_subarray(raw, marker.data(), marker.size(), 0u, prefix_end);
    std::size_t limit = prefix_end;
    if (!idx) {
      idx = blank_find_subarray(raw, marker.data(), marker.size(), 0u, raw.size());
      limit = raw.size();
    }
    std::map<std::string, double> entries;
    if (!idx) return entries;
    std::size_t op = *idx + marker.size();
    while (op < limit) {
      const auto kr = blank_read_utf16_at(raw, op);
      if (!kr) return {};
      const std::string& key = kr->first;
      op = kr->second;
      if (key.empty()) return entries;
      if (op >= limit) return {};
      const std::uint8_t tag = raw[op++];
      if (tag == kBlankAttrBool && op + 1u <= limit) {
        entries[key] = raw[op] != 0u ? 1.0 : 0.0;
        op += 1u;
      } else if (tag == kBlankAttrInt32 && op + 4u <= limit) {
        entries[key] = static_cast<double>(blank_read_i32_le(raw, op));
        op += 4u;
      } else if (tag == kBlankAttrDouble && op + 8u <= limit) {
        entries[key] = blank_read_f64_le(raw, op);
        op += 8u;
      } else {
        return {};
      }
    }
    return {};
  };

  const auto page_opts = read_provider("PageOptions");
  if (auto it = page_opts.find("ShowTransition"); it != page_opts.end())
    defaults.show_transition = it->second != 0.0;
  if (auto it = page_opts.find("TransitionTime"); it != page_opts.end())
    defaults.transition_time = it->second;

  const auto slide_opts = read_provider("SlideshowOptions");
  if (auto it = slide_opts.find("LoopSlideshow"); it != slide_opts.end())
    defaults.loop_slideshow = it->second != 0.0;
  if (auto it = slide_opts.find("SlideTime"); it != slide_opts.end())
    defaults.slide_time = it->second;

  const auto unit_opts = read_provider("UnitsOptions");
  if (auto it = unit_opts.find("LengthPrecision"); it != unit_opts.end())
    defaults.length_precision = static_cast<std::int32_t>(it->second);
  if (auto it = unit_opts.find("LengthFormat"); it != unit_opts.end())
    defaults.length_format = static_cast<std::int32_t>(it->second);
  if (auto it = unit_opts.find("LengthUnit"); it != unit_opts.end())
    defaults.length_unit = static_cast<std::int32_t>(it->second);
  if (auto it = unit_opts.find("LengthSnapEnabled"); it != unit_opts.end())
    defaults.length_snap_enabled = it->second != 0.0;
  if (auto it = unit_opts.find("LengthSnapLength"); it != unit_opts.end())
    defaults.length_snap_length = it->second;
  if (auto it = unit_opts.find("AnglePrecision"); it != unit_opts.end())
    defaults.angle_precision = static_cast<std::int32_t>(it->second);
  if (auto it = unit_opts.find("AngleSnapEnabled"); it != unit_opts.end())
    defaults.angle_snap_enabled = it->second != 0.0;
  if (auto it = unit_opts.find("SnapAngle"); it != unit_opts.end())
    defaults.snap_angle = it->second;
  if (auto it = unit_opts.find("SuppressUnitsDisplay"); it != unit_opts.end())
    defaults.suppress_units_display = it->second != 0.0;
  if (auto it = unit_opts.find("ForceInchDisplay"); it != unit_opts.end())
    defaults.force_inch_display = it->second != 0.0;
  if (!unit_opts.empty()) {
    auto it_au = unit_opts.find("AreaUnit");
    defaults.area_unit =
        it_au != unit_opts.end() ? static_cast<std::int32_t>(it_au->second) : defaults.length_unit;
    auto it_vu = unit_opts.find("VolumeUnit");
    defaults.volume_unit =
        it_vu != unit_opts.end() ? static_cast<std::int32_t>(it_vu->second) : defaults.length_unit;
    auto it_ap = unit_opts.find("AreaPrecision");
    defaults.area_precision =
        it_ap != unit_opts.end() ? static_cast<std::int32_t>(it_ap->second) : 2;
    auto it_vp = unit_opts.find("VolumePrecision");
    defaults.volume_precision =
        it_vp != unit_opts.end() ? static_cast<std::int32_t>(it_vp->second) : 2;
  }

  // 4. CSkpStyle saved + working styles (v6+), or pre-style fallback ("Style" / "") on v3..v5,
  //    followed by live CRenderingOptions (v3..v20).
  const auto style_decl = blank_find_class_decl(raw, "CSkpStyle", 1, 2);
  if (style_decl) {
    const std::uint16_t style_schema = blank_read_u16_le(raw, *style_decl + 2u);
    const std::size_t style_decl_end = *style_decl + 6u + 9u;

    struct ParsedStyle {
      std::optional<std::string> guid;
      std::string name;
      std::string desc;
      std::map<int, double> items;
      std::size_t end;
    };

    auto parse_style_body = [&](std::size_t sp0) -> std::optional<ParsedStyle> {
      std::size_t sp = sp0;
      if (sp + 2u > raw.size() || blank_read_u16_le(raw, sp) != 0u) return std::nullopt;
      const auto sp2 = blank_skip_pid_at(raw, sp + 2u, has_pid);
      if (!sp2) return std::nullopt;
      sp = *sp2;
      std::optional<std::string> sguid;
      if (style_schema >= 2u || ver >= 6) {
        if (sp + 16u > raw.size()) return std::nullopt;
        sguid = bytes_le_to_uuid(raw, sp);
        sp += 16u;
      }
      const auto r_path = blank_read_utf16_at(raw, sp);
      if (!r_path || r_path->second + 4u > raw.size()) return std::nullopt;
      sp = r_path->second;
      const std::uint32_t fmt_ver = blank_read_u32_le(raw, sp);
      if (fmt_ver > 10u) return std::nullopt;
      sp += 4u;
      const auto r_name = blank_read_utf16_at(raw, sp);
      if (!r_name) return std::nullopt;
      const auto r_desc = blank_read_utf16_at(raw, r_name->second);
      if (!r_desc || r_desc->second + 4u > raw.size()) return std::nullopt;
      sp = r_desc->second;
      const std::uint32_t nprops = blank_read_u32_le(raw, sp);
      if (nprops > 256u) return std::nullopt;
      sp += 4u;
      std::map<int, double> items;
      for (std::uint32_t k = 0; k < nprops; ++k) {
        if (sp + 8u > raw.size()) return std::nullopt;
        const std::uint32_t prop_id = blank_read_u32_le(raw, sp);
        const std::uint32_t valid = blank_read_u32_le(raw, sp + 4u);
        sp += 8u;
        if (valid == 0u) continue;
        if (sp + 4u > raw.size()) return std::nullopt;
        const std::uint32_t kind = blank_read_u32_le(raw, sp);
        sp += 4u;
        if (kind == kStyleBool && sp + 1u <= raw.size()) {
          items[static_cast<int>(prop_id)] = raw[sp] != 0u ? 1.0 : 0.0;
          sp += 1u;
        } else if (kind == kStyleInt32 && sp + 4u <= raw.size()) {
          items[static_cast<int>(prop_id)] = static_cast<double>(blank_read_i32_le(raw, sp));
          sp += 4u;
        } else if ((kind == kStyleUint32 || kind == kStyleColor) && sp + 4u <= raw.size()) {
          items[static_cast<int>(prop_id)] = static_cast<double>(blank_read_u32_le(raw, sp));
          sp += 4u;
        } else if (kind == kStyleFloat32 && sp + 4u <= raw.size()) {
          items[static_cast<int>(prop_id)] = static_cast<double>(blank_read_f32_le(raw, sp));
          sp += 4u;
        } else if (kind == kStyleFloat64 && sp + 8u <= raw.size()) {
          items[static_cast<int>(prop_id)] = blank_read_f64_le(raw, sp);
          sp += 8u;
        } else {
          return std::nullopt;
        }
      }
      return ParsedStyle{std::move(sguid), r_name->first, r_desc->first, std::move(items), sp};
    };

    std::vector<ParsedStyle> parsed_styles;
    if (const auto first_st = parse_style_body(style_decl_end)) {
      parsed_styles.push_back(*first_st);
      std::size_t scan_pos = first_st->end;
      while (scan_pos + 20u < raw.size()) {
        const auto idx3 = blank_find_style_fmt_marker(raw, scan_pos);
        if (!idx3) break;
        bool found_next = false;
        const std::size_t start_cand =
            *idx3 > 96u ? std::max(first_st->end, *idx3 - 96u) : first_st->end;
        const std::size_t end_cand = *idx3 > 18u ? *idx3 - 18u : start_cand;
        for (std::size_t cand_sp = start_cand; cand_sp < end_cand; ++cand_sp) {
          if (const auto st_next = parse_style_body(cand_sp); st_next && st_next->end > *idx3) {
            parsed_styles.push_back(*st_next);
            scan_pos = st_next->end;
            found_next = true;
            break;
          }
        }
        if (!found_next) scan_pos = *idx3 + 4u;
      }
    }

    if (!parsed_styles.empty()) {
      const auto& saved = parsed_styles.front();
      const auto& working = parsed_styles.back();
      if (saved.guid && !saved.guid->empty()) defaults.saved_style_guid = *saved.guid;
      defaults.saved_style_name = saved.name;
      defaults.saved_style_description = saved.desc;
      defaults.saved_style_items = saved.items;

      if (working.guid && !working.guid->empty()) {
        defaults.working_style_guid = *working.guid;
      } else if (saved.guid && !saved.guid->empty()) {
        defaults.working_style_guid = *saved.guid;
      }
      defaults.working_style_name = working.name;
      defaults.working_style_description = working.desc;
      defaults.working_style_items = working.items;
      if (working.end < raw.size() && raw[working.end] <= 1u) {
        defaults.active_style_changed = raw[working.end] != 0u;
      }
    }
  } else if (ver > 0 && ver <= 5) {
    defaults.saved_style_name = "Style";
    defaults.saved_style_description.clear();
    defaults.working_style_name = "Style";
    defaults.working_style_description.clear();
  }

  int default_ro_schema = 36;
  switch (ver) {
    case 3:
      default_ro_schema = 22;
      break;
    case 4:
      default_ro_schema = 25;
      break;
    case 5:
      default_ro_schema = 28;
      break;
    case 6:
      default_ro_schema = 32;
      break;
    case 7:
      default_ro_schema = 35;
      break;
    case 18:
      default_ro_schema = 37;
      break;
    case 19:
      default_ro_schema = 38;
      break;
    case 20:
      default_ro_schema = 39;
      break;
    default:
      break;
  }
  const auto it_ro = vmap.find("CRenderingOptions");
  const int ro_schema = it_ro != vmap.end() ? it_ro->second : default_ro_schema;
  if (cam_end && ver >= 3) {
    defaults.parsed_rendering_options = blank_parse_rendering_options_at(
        raw, *cam_end, ver, ro_schema, has_pid, defaults, !style_decl && ver <= 5);
  }

  // 5. Model CShadowInfo (first valid CShadowInfo after camera, immediately before CPageList).
  std::size_t pos = cam_end ? *cam_end : prefix_end;
  for (;;) {
    const auto idx =
        blank_find_subarray(raw, kUtf16StringMarker.data(), kUtf16StringMarker.size(), pos);
    if (!idx || *idx < 5u || *idx + 70u > raw.size()) break;
    const std::uint8_t dst = raw[*idx - 1u];
    if (dst <= 1u) {
      if (const auto rcity = blank_read_utf16_at(raw, *idx); rcity && rcity->first.size() <= 128u) {
        if (const auto rcountry = blank_read_utf16_at(raw, rcity->second);
            rcountry && rcountry->first.size() <= 128u && rcountry->second + 63u <= raw.size()) {
          const std::size_t ep = rcountry->second;
          const double lon = blank_read_f64_le(raw, ep);
          const double lat = blank_read_f64_le(raw, ep + 8u);
          const double tz = blank_read_f64_le(raw, ep + 16u);
          const double nx = blank_read_f64_le(raw, ep + 24u);
          const double ny = blank_read_f64_le(raw, ep + 32u);
          const double nz = blank_read_f64_le(raw, ep + 40u);
          const std::uint8_t f0 = raw[ep + 48u];
          const std::uint8_t f1 = raw[ep + 49u];
          const std::uint8_t f2 = raw[ep + 50u];
          const std::uint8_t f3 = raw[ep + 51u];
          const std::uint32_t light = blank_read_u32_le(raw, ep + 52u);
          const std::uint32_t dark = blank_read_u32_le(raw, ep + 56u);
          const std::uint8_t use_sun = raw[ep + 60u];
          const std::uint16_t next_u16 = blank_read_u16_le(raw, ep + 61u);
          const double nlen = std::hypot(nx, ny);
          if (std::isfinite(lon) && std::isfinite(lat) && std::isfinite(tz) && std::isfinite(nx) &&
              std::isfinite(ny) && std::isfinite(nz) && lon >= -180.5 && lon <= 180.5 &&
              lat >= -90.5 && lat <= 90.5 && tz >= -24.5 && tz <= 24.5 && nlen >= 0.99 &&
              nlen <= 1.01 && f0 <= 1u && f1 <= 1u && f2 <= 1u && f3 <= 1u && use_sun <= 1u &&
              light <= 100u && dark <= 100u && next_u16 == 0u) {
            defaults.shadow_time = blank_read_u32_le(raw, *idx - 5u);
            defaults.daylight_savings = dst != 0u;
            defaults.city = rcity->first;
            defaults.country = rcountry->first;
            defaults.longitude = lon;
            defaults.latitude = lat;
            defaults.tz_offset = tz;
            defaults.north_x = nx;
            defaults.north_y = ny;
            defaults.north_z = nz;
            defaults.display_north = f0 != 0u;
            defaults.display_on_all_faces = f1 != 0u;
            defaults.display_on_ground_plane = f2 != 0u;
            defaults.edges_cast_shadows = f3 != 0u;
            defaults.shadow_light = light;
            defaults.shadow_dark = dark;
            defaults.use_sun_for_all_shading = use_sun != 0u;
            break;
          }
        }
      }
    }
    pos = *idx + 3u;
  }

  // 6. Model CAttributeNamed dictionaries (before CMaterial/CLayer/CComponentDefinition).
  std::size_t entity_sec_end = raw.size();
  for (const char* cls_name : {"CMaterial", "CLayer", "CComponentDefinition"}) {
    if (const auto cpos = blank_find_class_decl(raw, cls_name, 0, 0xFFFFu);
        cpos && *cpos < entity_sec_end) {
      entity_sec_end = *cpos;
    }
  }
  {
    auto read_typed_val = [&](auto& self, std::size_t p_in, std::size_t limit,
                              int depth) -> std::optional<std::pair<AttributeValue, std::size_t>> {
      if (depth > 64 || p_in >= limit) return std::nullopt;
      const std::uint8_t tag = raw[p_in++];
      if (tag == kBlankAttrNull) return std::make_pair(AttributeValue{AttributeNull{}}, p_in);
      if (tag == kBlankAttrByte) {
        if (p_in + 1u > limit) return std::nullopt;
        return std::make_pair(AttributeValue{AttributeByte{raw[p_in]}}, p_in + 1u);
      }
      if (tag == kBlankAttrShort) {
        if (p_in + 2u > limit) return std::nullopt;
        return std::make_pair(
            AttributeValue{AttributeShort{static_cast<std::int16_t>(blank_read_u16_le(raw, p_in))}},
            p_in + 2u);
      }
      if (tag == kBlankAttrInt32) {
        if (p_in + 4u > limit) return std::nullopt;
        return std::make_pair(AttributeValue{blank_read_i32_le(raw, p_in)}, p_in + 4u);
      }
      if (tag == kBlankAttrFloat) {
        if (p_in + 4u > limit) return std::nullopt;
        const float fv = blank_read_f32_le(raw, p_in);
        if (!std::isfinite(fv)) return std::nullopt;
        return std::make_pair(AttributeValue{AttributeFloat{fv}}, p_in + 4u);
      }
      if (tag == kBlankAttrDouble) {
        if (p_in + 8u > limit) return std::nullopt;
        const double dv = blank_read_f64_le(raw, p_in);
        if (!std::isfinite(dv)) return std::nullopt;
        return std::make_pair(AttributeValue{dv}, p_in + 8u);
      }
      if (tag == kBlankAttrBool) {
        if (p_in + 1u > limit) return std::nullopt;
        return std::make_pair(AttributeValue{AttributeBool{raw[p_in] != 0u}}, p_in + 1u);
      }
      if (tag == kBlankAttrColor) {
        if (p_in + 4u > limit) return std::nullopt;
        return std::make_pair(AttributeValue{AttributeColor{
                                  {raw[p_in], raw[p_in + 1u], raw[p_in + 2u], raw[p_in + 3u]}}},
                              p_in + 4u);
      }
      if (tag == kBlankAttrTime) {
        if (p_in + 4u > limit) return std::nullopt;
        return std::make_pair(AttributeValue{AttributeTimestamp{blank_read_u32_le(raw, p_in)}},
                              p_in + 4u);
      }
      if (tag == kBlankAttrString) {
        const auto sr = blank_read_utf16_at(raw, p_in);
        if (!sr || sr->second > limit) return std::nullopt;
        return std::make_pair(AttributeValue{sr->first}, sr->second);
      }
      if (tag == kBlankAttrArray) {
        if (p_in + 4u > limit) return std::nullopt;
        const std::uint32_t cnt = blank_read_u32_le(raw, p_in);
        if (cnt > 100000u) return std::nullopt;
        std::size_t q = p_in + 4u;
        std::vector<AttributeValue> items;
        items.reserve(cnt);
        for (std::uint32_t idx_i = 0; idx_i < cnt; ++idx_i) {
          const auto elem = self(self, q, limit, depth + 1);
          if (!elem) return std::nullopt;
          items.push_back(std::move(elem->first));
          q = elem->second;
        }
        return std::make_pair(AttributeValue{AttributeArray{std::move(items)}}, q);
      }
      if (tag == kBlankAttrLength) {
        if (p_in + 8u > limit) return std::nullopt;
        const double lv = blank_read_f64_le(raw, p_in);
        if (!std::isfinite(lv)) return std::nullopt;
        return std::make_pair(AttributeValue{AttributeLength{lv}}, p_in + 8u);
      }
      if (tag == kBlankAttrPoint3d || tag == kBlankAttrVector3d) {
        if (p_in + 24u > limit) return std::nullopt;
        const double x = blank_read_f64_le(raw, p_in);
        const double y = blank_read_f64_le(raw, p_in + 8u);
        const double z = blank_read_f64_le(raw, p_in + 16u);
        if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(z)) return std::nullopt;
        if (tag == kBlankAttrPoint3d)
          return std::make_pair(AttributeValue{AttributePoint3d{{x, y, z}}}, p_in + 24u);
        return std::make_pair(AttributeValue{AttributeVector3d{{x, y, z}}}, p_in + 24u);
      }
      return std::nullopt;
    };

    const ByteBuffer sub_entity(raw.begin(),
                                raw.begin() + static_cast<std::ptrdiff_t>(entity_sec_end));
    if (const auto cls_pos = blank_find_class_decl(sub_entity, "CAttributeContainer", 0, 0xFFFFu)) {
      const std::size_t gap = has_pid ? 5u : 4u;
      std::map<int, std::size_t> counts;
      for (std::size_t i = *cls_pos; i + 4u + gap + 3u <= entity_sec_end; ++i) {
        const bool ok = raw[i] != 0u && (raw[i + 1u] & 0x80u) != 0u &&
                        !(raw[i] == 0xFFu && raw[i + 1u] == 0xFFu) && raw[i + 2u] == 0u &&
                        raw[i + 3u] == 0u && (!has_pid || raw[i + 4u] == 0u) &&
                        raw[i + 4u + gap] == 0xFFu && raw[i + 4u + gap + 1u] == 0xFEu &&
                        raw[i + 4u + gap + 2u] == 0xFFu;
        if (ok) {
          const int t = static_cast<int>(blank_read_u16_le(raw, i) & 0x7FFFu);
          counts[t] += 1u;
        }
      }
      int named_guess = 3;
      std::size_t best_c = 0;
      for (const auto& [t, c] : counts) {
        if (c > best_c) {
          best_c = c;
          named_guess = t;
        }
      }
      int next_slot = std::max(named_guess - 2, 1);
      std::optional<int> cslot;
      std::optional<int> nslot;

      auto parse_named_body =
          [&](std::size_t pos_n) -> std::optional<std::pair<OrderedAttributeDict, std::size_t>> {
        if (pos_n + 2u > entity_sec_end || blank_read_u16_le(raw, pos_n) != 0u) return std::nullopt;
        auto pn = blank_skip_pid_at(raw, pos_n + 2u, has_pid);
        if (!pn || *pn + 4u > entity_sec_end) return std::nullopt;
        std::size_t q = *pn + 4u;
        const auto nr = blank_read_utf16_at(raw, q);
        if (!nr || nr->second > entity_sec_end) return std::nullopt;
        OrderedAttributeDict dict{nr->first, {}};
        std::map<std::string, std::size_t> kidx;
        q = nr->second;
        while (q < entity_sec_end) {
          const auto kr = blank_read_utf16_at(raw, q);
          if (!kr) return std::nullopt;
          q = kr->second;
          if (kr->first.empty()) {
            if (ver >= 7) {
              if (q + 4u > entity_sec_end) return std::nullopt;
              q += 4u;
            }
            return std::make_pair(std::move(dict), q);
          }
          const auto vr = read_typed_val(read_typed_val, q, entity_sec_end, 0);
          if (!vr) return std::nullopt;
          auto it = kidx.find(kr->first);
          if (it != kidx.end()) {
            dict.entries[it->second].second = vr->first;
          } else {
            kidx[kr->first] = dict.entries.size();
            dict.entries.emplace_back(kr->first, vr->first);
          }
          q = vr->second;
        }
        return std::nullopt;
      };

      auto parse_container_at =
          [&](std::size_t start_c,
              bool is_decl) -> std::optional<std::pair<OrderedAttributeDictList, std::size_t>> {
        std::size_t q = start_c;
        if (is_decl) {
          if (q + 25u > entity_sec_end) return std::nullopt;
          q += 25u;
          cslot = next_slot++;
          next_slot++;
        } else {
          if (q + 2u > entity_sec_end) return std::nullopt;
          q += 2u;
          next_slot++;
        }
        if (q + 2u > entity_sec_end || blank_read_u16_le(raw, q) != 0u) return std::nullopt;
        const auto q_pid = blank_skip_pid_at(raw, q + 2u, has_pid);
        if (!q_pid) return std::nullopt;
        q = *q_pid;
        OrderedAttributeDictList dicts;
        while (q + 2u <= entity_sec_end) {
          const std::uint16_t tag = blank_read_u16_le(raw, q);
          if (tag == 0u) return std::make_pair(std::move(dicts), q + 2u);
          if (tag == 0xFFFFu) {
            if (q + 21u > entity_sec_end || blank_read_u16_le(raw, q + 4u) != 15u ||
                std::memcmp(raw.data() + q + 6u, "CAttributeNamed", 15u) != 0) {
              return std::nullopt;
            }
            nslot = next_slot++;
            next_slot++;
            const auto nb = parse_named_body(q + 21u);
            if (!nb) return std::nullopt;
            dicts.push_back(std::move(nb->first));
            q = nb->second;
          } else if ((tag & 0x8000u) != 0u) {
            const int rslot = static_cast<int>(tag & 0x7FFFu);
            if (nslot && rslot != *nslot) return std::nullopt;
            if (!nslot) nslot = rslot;
            next_slot++;
            const auto nb = parse_named_body(q + 2u);
            if (!nb) return std::nullopt;
            dicts.push_back(std::move(nb->first));
            q = nb->second;
          } else {
            return std::nullopt;
          }
        }
        return std::nullopt;
      };

      OrderedAttributeDictList all_dicts;
      if (const auto first_res = parse_container_at(*cls_pos, true)) {
        std::size_t scan_p = first_res->second;
        const bool first_empty = first_res->first.empty();
        for (auto& d_item : first_res->first) all_dicts.push_back(std::move(d_item));
        if (first_empty && scan_p < entity_sec_end) {
          const ByteBuffer rem_buf(raw.begin() + static_cast<std::ptrdiff_t>(scan_p),
                                   raw.begin() + static_cast<std::ptrdiff_t>(entity_sec_end));
          if (const auto nd_rel = blank_find_class_decl(rem_buf, "CAttributeNamed", 0, 0xFFFFu)) {
            const std::size_t nd_abs = scan_p + *nd_rel;
            const std::size_t back = has_pid ? 5u : 4u;
            if (nd_abs >= back) {
              const std::uint16_t cref = blank_read_u16_le(raw, nd_abs - back);
              if ((cref & 0x8000u) != 0u && cref != 0xFFFFu) {
                cslot = static_cast<int>(cref & 0x7FFFu);
                if (!counts.empty()) next_slot = std::max(named_guess - 1, *cslot + 1);
              }
            }
          }
        }
        if (cslot && (0x8000u | static_cast<unsigned>(*cslot)) < 0xFFFFu) {
          const std::uint16_t tval = static_cast<std::uint16_t>(0x8000u | *cslot);
          const std::uint8_t tneedle[2] = {static_cast<std::uint8_t>(tval & 0xFFu),
                                           static_cast<std::uint8_t>((tval >> 8u) & 0xFFu)};
          std::size_t cpos = scan_p;
          while (cpos + 2u <= entity_sec_end) {
            const auto at = blank_find_subarray(raw, tneedle, 2u, cpos, entity_sec_end);
            if (!at) break;
            const int saved_slot = next_slot;
            const std::optional<int> saved_nslot = nslot;
            if (const auto sub_res = parse_container_at(*at, false)) {
              for (auto& d_item : sub_res->first) all_dicts.push_back(std::move(d_item));
              cpos = std::max(sub_res->second, *at + 1u);
            } else {
              next_slot = saved_slot;
              nslot = saved_nslot;
              cpos = *at + 1u;
            }
          }
        }
        for (const auto& d_item : all_dicts) {
          if (d_item.name == "ModelProperties") continue;
          auto ex = std::find_if(defaults.model_attribute_dicts.begin(),
                                 defaults.model_attribute_dicts.end(),
                                 [&](const auto& x) { return x.name == d_item.name; });
          if (ex == defaults.model_attribute_dicts.end()) {
            defaults.model_attribute_dicts.push_back(d_item);
          } else {
            for (const auto& entry : d_item.entries) {
              auto eit = std::find_if(ex->entries.begin(), ex->entries.end(),
                                      [&](const auto& p_kv) { return p_kv.first == entry.first; });
              if (eit != ex->entries.end())
                eit->second = entry.second;
              else
                ex->entries.emplace_back(entry.first, entry.second);
            }
          }
        }
      }
    }
  }
  const ByteBuffer georef_name = encode_utf16_ascii_or_utf8("GeoReference");
  ByteBuffer georef_marker = {0, 0, 0, 0};
  georef_marker.insert(georef_marker.end(), georef_name.begin(), georef_name.end());
  if (const auto georef_idx = blank_find_subarray(raw, georef_marker.data(), georef_marker.size(),
                                                  0u, entity_sec_end)) {
    std::size_t gp = *georef_idx + georef_marker.size();
    std::vector<BlankAttrEntry> geo_entries;
    while (gp < entity_sec_end) {
      const auto kr = blank_read_utf16_at(raw, gp);
      if (!kr) break;
      gp = kr->second;
      if (kr->first.empty()) {
        defaults.geo_reference_entries = std::move(geo_entries);
        break;
      }
      if (gp >= entity_sec_end) break;
      const std::uint8_t gtag = raw[gp++];
      BlankAttrEntry entry;
      entry.key = kr->first;
      entry.tag = gtag;
      if (gtag == kBlankAttrBool && gp + 1u <= entity_sec_end) {
        entry.bool_val = raw[gp++] != 0u;
        geo_entries.push_back(std::move(entry));
      } else if (gtag == kBlankAttrInt32 && gp + 4u <= entity_sec_end) {
        entry.i32_val = blank_read_i32_le(raw, gp);
        gp += 4u;
        geo_entries.push_back(std::move(entry));
      } else if (gtag == kBlankAttrTime && gp + 4u <= entity_sec_end) {
        entry.u32_val = blank_read_u32_le(raw, gp);
        gp += 4u;
        geo_entries.push_back(std::move(entry));
      } else if (gtag == kBlankAttrDouble && gp + 8u <= entity_sec_end) {
        const double gval = blank_read_f64_le(raw, gp);
        if (!std::isfinite(gval)) break;
        entry.f64_val = gval;
        gp += 8u;
        geo_entries.push_back(std::move(entry));
      } else if (gtag == kBlankAttrString) {
        const auto sr = blank_read_utf16_at(raw, gp);
        if (!sr || sr->second > entity_sec_end) break;
        entry.str_val = sr->first;
        gp = sr->second;
        geo_entries.push_back(std::move(entry));
      } else {
        break;
      }
    }
  }

  // 7. CDimensionStyle & CTextStyle CSkFont records in the tail before CSkpStyleManager.
  const std::size_t font_search_end = style_decl ? *style_decl : raw.size();
  const std::size_t font_search_start =
      font_search_end > 1024u ? std::max(prefix_end, font_search_end - 1024u) : prefix_end;
  std::vector<ParsedSkFontBody> found_fonts;
  std::size_t fpos = font_search_start;
  const bool has_font_preamble = ver >= 4;
  while (fpos + 20u <= font_search_end) {
    const auto f_idx = blank_find_subarray(raw, kUtf16StringMarker.data(),
                                           kUtf16StringMarker.size(), fpos, font_search_end);
    if (!f_idx) break;
    std::optional<ParsedSkFontBody> parsed_font;
    const std::size_t min_back = has_font_preamble ? 2u : 0u;
    const std::size_t max_back = has_font_preamble ? (has_pid ? 10u : 2u) : 0u;
    for (std::size_t back = min_back; back <= max_back; ++back) {
      if (*f_idx < back || *f_idx - back < font_search_start) continue;
      const auto pf = blank_parse_skfont_body_at(raw, *f_idx - back, has_pid, has_font_preamble);
      if (pf && pf->end > *f_idx) {
        parsed_font = pf;
        break;
      }
    }
    if (parsed_font) {
      found_fonts.push_back(*parsed_font);
      fpos = parsed_font->end;
    } else {
      fpos = *f_idx + 3u;
    }
  }

  if (found_fonts.size() >= 2u) {
    const auto& df = found_fonts[found_fonts.size() - 2u];
    const auto& tf = found_fonts[found_fonts.size() - 1u];
    defaults.dim_font_name = df.face_name;
    defaults.dim_font_flags = df.flags;
    defaults.dim_font_point_size = df.point_size;
    defaults.dim_font_use_world_size = df.use_world_size;
    defaults.dim_font_world_size = df.world_size;
    defaults.text_font_name = tf.face_name;
    defaults.text_font_flags = tf.flags;
    defaults.text_font_point_size = tf.point_size;
    defaults.text_font_use_world_size = tf.use_world_size;
    defaults.text_font_world_size = tf.world_size;
  } else if (found_fonts.size() == 1u) {
    const auto& df = found_fonts[0];
    defaults.dim_font_name = df.face_name;
    defaults.dim_font_flags = df.flags;
    defaults.dim_font_point_size = df.point_size;
    defaults.dim_font_use_world_size = df.use_world_size;
    defaults.dim_font_world_size = df.world_size;
    defaults.text_font_name = df.face_name;
    defaults.text_font_flags = df.flags;
    defaults.text_font_point_size = df.point_size;
    defaults.text_font_use_world_size = df.use_world_size;
    defaults.text_font_world_size = df.world_size;
  }

  return defaults;
}

std::unique_ptr<SkpBuilder> create_with_blank_document(
    BlankDocument doc, std::optional<std::array<std::uint8_t, 16>> model_guid = std::nullopt);

}  // namespace detail
}  // namespace openskp
