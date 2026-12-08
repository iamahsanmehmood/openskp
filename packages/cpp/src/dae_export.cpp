#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

#include <openskp/dae_export.hpp>

namespace openskp {
namespace {

constexpr const char* kFixedTimestamp = "1970-01-01T00:00:00Z";

constexpr std::array<std::pair<std::uint32_t, std::uint32_t>, 14> kNcNameStart = {{
    {0x41, 0x5A},
    {0x5F, 0x5F},
    {0x61, 0x7A},
    {0xC0, 0xD6},
    {0xD8, 0xF6},
    {0xF8, 0xFF},
    {0x0401, 0x040C},
    {0x040E, 0x044F},
    {0x0451, 0x045C},
    {0x045E, 0x045F},
    {0x3041, 0x3094},
    {0x30A1, 0x30FA},
    {0x4E00, 0x9FA5},
    {0xAC00, 0xD7A3},
}};

constexpr std::array<std::pair<std::uint32_t, std::uint32_t>, 4> kNcNameContExtra = {{
    {0x2D, 0x2E},
    {0x30, 0x39},
    {0xB7, 0xB7},
    {0x30FC, 0x30FE},
}};

template <std::size_t N>
bool in_ranges(std::uint32_t cp,
               const std::array<std::pair<std::uint32_t, std::uint32_t>, N>& ranges) {
  for (const auto& [lo, hi] : ranges) {
    if (cp >= lo && cp <= hi) return true;
  }
  return false;
}

std::vector<std::uint32_t> decode_utf8(const std::string& s) {
  std::vector<std::uint32_t> out;
  out.reserve(s.size());
  std::size_t i = 0;
  const std::size_t n = s.size();
  while (i < n) {
    const auto b0 = static_cast<unsigned char>(s[i]);
    if (b0 < 0x80) {
      out.push_back(b0);
      ++i;
    } else if ((b0 & 0xE0) == 0xC0 && i + 1 < n) {
      const auto b1 = static_cast<unsigned char>(s[i + 1]);
      if ((b1 & 0xC0) == 0x80) {
        std::uint32_t cp = ((b0 & 0x1FU) << 6) | (b1 & 0x3FU);
        out.push_back(cp >= 0x80 ? cp : 0xFFFD);
        i += 2;
      } else {
        out.push_back(0xFFFD);
        ++i;
      }
    } else if ((b0 & 0xF0) == 0xE0 && i + 2 < n) {
      const auto b1 = static_cast<unsigned char>(s[i + 1]);
      const auto b2 = static_cast<unsigned char>(s[i + 2]);
      if ((b1 & 0xC0) == 0x80 && (b2 & 0xC0) == 0x80) {
        std::uint32_t cp = ((b0 & 0x0FU) << 12) | ((b1 & 0x3FU) << 6) | (b2 & 0x3FU);
        if (cp >= 0x800 && !(cp >= 0xD800 && cp <= 0xDFFF)) {
          out.push_back(cp);
        } else {
          out.push_back(0xFFFD);
        }
        i += 3;
      } else {
        out.push_back(0xFFFD);
        ++i;
      }
    } else if ((b0 & 0xF8) == 0xF0 && i + 3 < n) {
      const auto b1 = static_cast<unsigned char>(s[i + 1]);
      const auto b2 = static_cast<unsigned char>(s[i + 2]);
      const auto b3 = static_cast<unsigned char>(s[i + 3]);
      if ((b1 & 0xC0) == 0x80 && (b2 & 0xC0) == 0x80 && (b3 & 0xC0) == 0x80) {
        std::uint32_t cp =
            ((b0 & 0x07U) << 18) | ((b1 & 0x3FU) << 12) | ((b2 & 0x3FU) << 6) | (b3 & 0x3FU);
        out.push_back((cp >= 0x10000 && cp <= 0x10FFFF) ? cp : 0xFFFD);
        i += 4;
      } else {
        out.push_back(0xFFFD);
        ++i;
      }
    } else {
      out.push_back(0xFFFD);
      ++i;
    }
  }
  return out;
}

void append_utf8(std::string& out, std::uint32_t cp) {
  if (cp < 0x80) {
    out.push_back(static_cast<char>(cp));
  } else if (cp < 0x800) {
    out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
    out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
  } else if (cp < 0x10000) {
    out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
    out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
    out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
  } else {
    out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
    out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
    out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
    out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
  }
}

std::string strip_invalid_xml(const std::string& input) {
  std::string out;
  out.reserve(input.size());
  for (std::uint32_t cp : decode_utf8(input)) {
    if (cp <= 0x1F && cp != 0x09 && cp != 0x0A && cp != 0x0D) continue;
    append_utf8(out, cp);
  }
  return out;
}

// IEEE-754 binary64 exact ties-to-even rounding to 6 decimal places, matching Python's round(x, 6).
double round6_even(double x) {
  if (!std::isfinite(x) || std::abs(x) >= 8589934592.0 || x == 0.0) return x;
  const double abs_scaled = std::abs(x * 1e6);
  if (abs_scaled < 4.5e12) {
    const double fl = std::floor(abs_scaled);
    const double frac = abs_scaled - fl;
    if (std::abs(frac - 0.5) > 1e-3) {
      const double fast_res = (frac > 0.5 ? fl + 1.0 : fl) / 1e6;
      return std::signbit(x) ? -fast_res : fast_res;
    }
  }
  std::uint64_t bits = 0;
  const double ax = std::abs(x);
  std::memcpy(&bits, &ax, sizeof(bits));
  const int raw_exp = static_cast<int>((bits >> 52) & 0x7FFULL);
  if (raw_exp == 0) return std::signbit(x) ? -0.0 : 0.0;
  const std::uint64_t mant = (1ULL << 52) | (bits & 0xFFFFFFFFFFFFFULL);
  const int shift = 1069 - raw_exp;
  if (shift >= 68) return std::signbit(x) ? -0.0 : 0.0;

  const std::uint64_t lo1 = (mant & 0xFFFFFFFFULL) * 15625ULL;
  const std::uint64_t hi1 = (mant >> 32) * 15625ULL;
  const std::uint64_t lo = lo1 + (hi1 << 32);
  const std::uint64_t hi = (hi1 >> 32) + (lo < lo1 ? 1ULL : 0ULL);

  std::uint64_t k = 0;
  std::uint64_t half_bit = 0;
  bool rest_nonzero = false;
  if (shift >= 64) {
    const int s = shift - 64;
    k = hi >> s;
    half_bit = s == 0 ? (lo >> 63) : ((hi >> (s - 1)) & 1ULL);
    if (s == 0) {
      rest_nonzero = (lo & 0x7FFFFFFFFFFFFFFFULL) != 0;
    } else if (s == 1) {
      rest_nonzero = lo != 0;
    } else {
      rest_nonzero = lo != 0 || (hi & ((1ULL << (s - 1)) - 1ULL)) != 0;
    }
  } else {
    k = (hi << (64 - shift)) | (lo >> shift);
    half_bit = (lo >> (shift - 1)) & 1ULL;
    rest_nonzero = shift > 1 && (lo & ((1ULL << (shift - 1)) - 1ULL)) != 0;
  }
  if (half_bit == 1ULL && (rest_nonzero || (k & 1ULL) == 1ULL)) {
    ++k;
  }
  const double res = static_cast<double>(k) / 1e6;
  return std::signbit(x) ? -res : res;
}

std::string fmt_float(double v) {
  if (v == 0.0) return "0";
  const double r = round6_even(v);
  if (r == 0.0) return "0";
  char buf[64];
  std::snprintf(buf, sizeof(buf), "%.6f", r);
  std::string s(buf);
  while (!s.empty() && s.back() == '0') s.pop_back();
  if (!s.empty() && s.back() == '.') s.pop_back();
  return (s.empty() || s == "-0") ? "0" : s;
}

std::string fmt_floats(const std::vector<double>& values) {
  std::string out;
  out.reserve(values.size() * 8);
  for (std::size_t i = 0; i < values.size(); ++i) {
    if (i > 0) out.push_back(' ');
    out.append(fmt_float(values[i]));
  }
  return out;
}

std::string effect_xml(const std::string& mid, const GltfMaterial* mat,
                       const std::optional<std::string>& image_id) {
  double r = 0.8, g = 0.8, b = 0.8, a = 1.0;
  if (mat != nullptr) {
    const auto& factor = mat->pbr_metallic_roughness.base_color_factor;
    r = factor[0];
    g = factor[1];
    b = factor[2];
    a = factor[3];
  }

  std::string params;
  std::string diffuse;
  if (image_id.has_value()) {
    params = "<newparam sid=\"" + *image_id + "-surface\"><surface type=\"2D\"><init_from>" +
             *image_id + "</init_from></surface></newparam><newparam sid=\"" + *image_id +
             "-sampler\"><sampler2D><source>" + *image_id +
             "-surface</source></sampler2D></newparam>";
    diffuse = "<texture texture=\"" + *image_id + "-sampler\" texcoord=\"UVSET0\"/>";
  } else {
    diffuse = "<color>" + fmt_floats({r, g, b}) + " 1</color>";
  }

  const std::string transparent =
      a < 0.999 ? "<transparent opaque=\"A_ONE\"><color>1 1 1 " + fmt_float(a) +
                      "</color></transparent><transparency><float>1</float></transparency>"
                : "";

  const std::string double_sided =
      (mat != nullptr && mat->double_sided)
          ? "<extra><technique "
            "profile=\"GOOGLEEARTH\"><double_sided>1</double_sided></technique></extra>"
          : "";

  return "<effect id=\"" + mid + "-fx\"><profile_COMMON>" + params +
         "<technique sid=\"COMMON\"><lambert><diffuse>" + diffuse + "</diffuse>" + transparent +
         "</lambert></technique></profile_COMMON>" + double_sided + "</effect>";
}

struct MaterialGroup {
  std::vector<double> pos;
  std::vector<double> nor;
  std::vector<double> uv;
  std::vector<std::uint64_t> idx;
};

}  // namespace

std::string dae_xml_text(const std::string& value) {
  const std::string cleaned = strip_invalid_xml(value);
  std::string out;
  out.reserve(cleaned.size());
  for (char c : cleaned) {
    switch (c) {
      case '&':
        out.append("&amp;");
        break;
      case '<':
        out.append("&lt;");
        break;
      case '>':
        out.append("&gt;");
        break;
      default:
        out.push_back(c);
        break;
    }
  }
  return out;
}

std::string dae_xml_attr(const std::string& value) {
  const std::string text = dae_xml_text(value);
  std::string out;
  out.reserve(text.size());
  for (char c : text) {
    switch (c) {
      case '"':
        out.append("&quot;");
        break;
      case '\n':
        out.append("&#10;");
        break;
      case '\r':
        out.append("&#13;");
        break;
      case '\t':
        out.append("&#9;");
        break;
      default:
        out.push_back(c);
        break;
    }
  }
  return out;
}

std::string dae_ncname(const std::string& value, const std::string& fallback) {
  const std::string text = strip_invalid_xml(value);
  if (text.empty()) return fallback;
  std::vector<std::uint32_t> cps = decode_utf8(text);
  if (cps.empty()) return fallback;
  for (std::uint32_t& cp : cps) {
    const bool valid = in_ranges(cp, kNcNameStart) || in_ranges(cp, kNcNameContExtra);
    if (!valid) cp = '_';
  }
  std::string out;
  out.reserve(text.size() + 1);
  if (!in_ranges(cps[0], kNcNameStart)) {
    out.push_back('_');
  }
  for (std::uint32_t cp : cps) {
    append_utf8(out, cp);
  }
  return out;
}

DaeDocument to_dae(const Scene& scene, const DaeOptions& options) {
  std::map<std::size_t, MaterialGroup> groups;
  for (const auto& prim : scene.glb_primitives) {
    if (options.include) {
      auto meta_it = scene.mesh_index.find(prim.geom_name);
      const MeshMetadata* meta = meta_it != scene.mesh_index.end() ? &meta_it->second : nullptr;
      if (!options.include(prim, meta)) continue;
    }
    const std::size_t count = prim.positions.size() / 3;
    if (prim.indices.empty() || count == 0) continue;
    auto& group = groups[prim.material_index];
    const std::uint64_t base = group.pos.size() / 3;
    const bool has_nor = prim.normals.size() == prim.positions.size();
    const bool has_uv = prim.uvs.size() == 2 * count;

    for (std::size_t i = 0; i < count; ++i) {
      const double x = static_cast<double>(prim.positions[3 * i]);
      const double y = static_cast<double>(prim.positions[3 * i + 1]);
      const double z = static_cast<double>(prim.positions[3 * i + 2]);
      group.pos.push_back(x);
      group.pos.push_back(-z);
      group.pos.push_back(y);

      if (has_nor) {
        const double nx = static_cast<double>(prim.normals[3 * i]);
        const double ny = static_cast<double>(prim.normals[3 * i + 1]);
        const double nz = static_cast<double>(prim.normals[3 * i + 2]);
        group.nor.push_back(nx);
        group.nor.push_back(-nz);
        group.nor.push_back(ny);
      } else {
        group.nor.push_back(0.0);
        group.nor.push_back(0.0);
        group.nor.push_back(1.0);
      }

      if (has_uv) {
        group.uv.push_back(static_cast<double>(prim.uvs[2 * i]));
        group.uv.push_back(static_cast<double>(prim.uvs[2 * i + 1]));
      } else {
        group.uv.push_back(0.0);
        group.uv.push_back(0.0);
      }
    }

    for (std::uint32_t idx : prim.indices) {
      group.idx.push_back(base + idx);
    }
  }

  std::string stripped = options.texture_dir;
  while (!stripped.empty() && stripped.front() == '/') stripped.erase(stripped.begin());
  while (!stripped.empty() && stripped.back() == '/') stripped.pop_back();
  const std::string prefix = stripped.empty() ? "" : (stripped + "/");

  std::map<std::size_t, std::string> images;
  std::map<std::string, ByteBuffer> textures;
  std::vector<std::string> effects;
  std::vector<std::string> materials;
  std::vector<std::string> geometries;
  std::vector<std::string> nodes;
  std::size_t triangles = 0;
  std::array<double, 3> lo = {std::numeric_limits<double>::infinity(),
                              std::numeric_limits<double>::infinity(),
                              std::numeric_limits<double>::infinity()};
  std::array<double, 3> hi = {-std::numeric_limits<double>::infinity(),
                              -std::numeric_limits<double>::infinity(),
                              -std::numeric_limits<double>::infinity()};

  for (const auto& [mi, group] : groups) {
    const GltfMaterial* mat =
        mi < scene.gltf_materials.size() ? &scene.gltf_materials[mi] : nullptr;
    const std::string mid = "material" + std::to_string(mi);
    const std::string raw_name = (mat != nullptr && !mat->name.empty()) ? mat->name : mid;
    const std::string label = dae_ncname(raw_name, mid);

    std::optional<std::string> image_id;
    if (mat != nullptr && mat->pbr_metallic_roughness.base_color_texture.has_value()) {
      const std::size_t ti = *mat->pbr_metallic_roughness.base_color_texture;
      if (ti < scene.textures.size()) {
        const SceneTexture& texture = scene.textures[ti];
        std::string ext;
        if (texture.mime_type == "image/png") {
          ext = "png";
        } else if (texture.mime_type == "image/jpeg") {
          ext = "jpg";
        } else {
          const auto slash = texture.mime_type.rfind('/');
          ext =
              slash != std::string::npos ? texture.mime_type.substr(slash + 1) : texture.mime_type;
        }
        image_id = "image" + std::to_string(ti);
        if (images.find(ti) == images.end()) {
          const std::string rel_path = prefix + "texture" + std::to_string(ti) + "." + ext;
          textures.emplace(rel_path, texture.data);
          images.emplace(ti, "<image id=\"" + *image_id + "\"><init_from>" +
                                 dae_xml_text(rel_path) + "</init_from></image>");
        }
      }
    }

    effects.push_back(effect_xml(mid, mat, image_id));
    materials.push_back("<material id=\"" + mid + "\" name=\"" + label +
                        "\"><instance_effect url=\"#" + mid + "-fx\"/></material>");

    for (std::size_t i = 0; i < group.pos.size(); i += 3) {
      for (std::size_t axis = 0; axis < 3; ++axis) {
        lo[axis] = std::min(lo[axis], group.pos[i + axis]);
        hi[axis] = std::max(hi[axis], group.pos[i + axis]);
      }
    }

    const std::size_t n_vert = group.pos.size() / 3;
    const std::size_t n_tri = group.idx.size() / 3;
    triangles += n_tri;
    const std::string gid = "geometry" + std::to_string(mi);
    const std::string xyz =
        "<param name=\"X\" type=\"float\"/><param name=\"Y\" type=\"float\"/><param name=\"Z\" "
        "type=\"float\"/>";
    std::string uv_source;
    std::string uv_input;
    if (image_id.has_value()) {
      uv_source =
          "<source id=\"" + gid + "-uv\"><float_array id=\"" + gid + "-uv-array\" count=\"" +
          std::to_string(group.uv.size()) + "\">" + fmt_floats(group.uv) +
          "</float_array><technique_common><accessor source=\"#" + gid + "-uv-array\" count=\"" +
          std::to_string(n_vert) +
          "\" stride=\"2\"><param name=\"S\" type=\"float\"/><param name=\"T\" type=\"float\"/>"
          "</accessor></technique_common></source>";
      uv_input = "<input semantic=\"TEXCOORD\" source=\"#" + gid + "-uv\" offset=\"0\" set=\"0\"/>";
    }

    std::string idx_str;
    idx_str.reserve(group.idx.size() * 4);
    for (std::size_t i = 0; i < group.idx.size(); ++i) {
      if (i > 0) idx_str.push_back(' ');
      idx_str.append(std::to_string(group.idx[i]));
    }

    geometries.push_back(
        "<geometry id=\"" + gid + "\" name=\"" + label + "\"><mesh><source id=\"" + gid +
        "-position\"><float_array id=\"" + gid + "-position-array\" count=\"" +
        std::to_string(group.pos.size()) + "\">" + fmt_floats(group.pos) +
        "</float_array><technique_common><accessor source=\"#" + gid +
        "-position-array\" count=\"" + std::to_string(n_vert) + "\" stride=\"3\">" + xyz +
        "</accessor></technique_common></source>" + "<source id=\"" + gid +
        "-normal\"><float_array id=\"" + gid + "-normal-array\" count=\"" +
        std::to_string(group.nor.size()) + "\">" + fmt_floats(group.nor) +
        "</float_array><technique_common><accessor source=\"#" + gid + "-normal-array\" count=\"" +
        std::to_string(n_vert) + "\" stride=\"3\">" + xyz +
        "</accessor></technique_common></source>" + uv_source + "<vertices id=\"" + gid +
        "-vertices\"><input semantic=\"POSITION\" source=\"#" + gid +
        "-position\"/></vertices><triangles material=\"" + mid + "\" count=\"" +
        std::to_string(n_tri) + "\"><input semantic=\"VERTEX\" source=\"#" + gid +
        "-vertices\" offset=\"0\"/><input semantic=\"NORMAL\" source=\"#" + gid +
        "-normal\" offset=\"0\"/>" + uv_input + "<p>" + idx_str +
        "</p></triangles></mesh></geometry>");

    const std::string bind_uv =
        image_id.has_value()
            ? "<bind_vertex_input semantic=\"UVSET0\" input_semantic=\"TEXCOORD\" input_set=\"0\"/>"
            : "";
    nodes.push_back(
        "<node id=\"node" + std::to_string(mi) + "\" name=\"" + label +
        "\"><instance_geometry url=\"#" + gid +
        "\"><bind_material><technique_common>"
        "<instance_material symbol=\"" +
        mid + "\" target=\"#" + mid + "\">" + bind_uv +
        "</instance_material></technique_common></bind_material></instance_geometry></node>");
  }

  std::string images_xml;
  if (!images.empty()) {
    images_xml = "<library_images>";
    for (const auto& [_, img] : images) images_xml.append(img);
    images_xml.append("</library_images>");
  }

  std::string scene_body;
  if (!nodes.empty()) {
    scene_body = "<library_effects>";
    for (const auto& s : effects) scene_body.append(s);
    scene_body.append("</library_effects><library_materials>");
    for (const auto& s : materials) scene_body.append(s);
    scene_body.append("</library_materials><library_geometries>");
    for (const auto& s : geometries) scene_body.append(s);
    scene_body.append(
        "</library_geometries><library_visual_scenes><visual_scene id=\"scene\" name=\"" +
        dae_ncname(options.name) + "\">");
    for (const auto& s : nodes) scene_body.append(s);
    scene_body.append(
        "</visual_scene></library_visual_scenes><scene><instance_visual_scene "
        "url=\"#scene\"/></scene>");
  }

  std::string xml =
      "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
      "<COLLADA xmlns=\"http://www.collada.org/2005/11/COLLADASchema\" version=\"1.4.1\">"
      "<asset><contributor><authoring_tool>OpenSKP</authoring_tool></contributor><created>" +
      std::string(kFixedTimestamp) + "</created><modified>" + std::string(kFixedTimestamp) +
      "</modified><unit name=\"meter\" meter=\"1\"/><up_axis>Z_UP</up_axis></asset>" + images_xml +
      scene_body + "</COLLADA>\n";

  DaeDocument doc;
  doc.xml = std::move(xml);
  doc.textures = std::move(textures);
  doc.triangle_count = triangles;
  if (triangles > 0) {
    doc.bounds = std::make_pair(lo, hi);
  }
  return doc;
}

DaeDocument export_dae(const Scene& scene, const std::filesystem::path& output_path,
                       const DaeOptions& options) {
  DaeOptions effective = options;
  const std::string stem = output_path.stem().string();
  effective.name = stem.empty() ? "model" : stem;

  DaeDocument doc = to_dae(scene, effective);
  const auto parent = output_path.parent_path();
  if (!parent.empty() && !std::filesystem::exists(parent)) {
    std::filesystem::create_directories(parent);
  }
  {
    std::ofstream out(output_path, std::ios::binary);
    if (!out) {
      throw std::runtime_error("Cannot open COLLADA output file: " + output_path.string());
    }
    out.write(doc.xml.data(), static_cast<std::streamsize>(doc.xml.size()));
    if (!out) {
      throw std::runtime_error("Failed to write COLLADA output file: " + output_path.string());
    }
  }
  const std::filesystem::path base_dir = parent.empty() ? std::filesystem::path(".") : parent;
  for (const auto& [rel, data] : doc.textures) {
    const auto target = base_dir / std::filesystem::path(rel);
    const auto target_parent = target.parent_path();
    if (!target_parent.empty() && !std::filesystem::exists(target_parent)) {
      std::filesystem::create_directories(target_parent);
    }
    std::ofstream tex_out(target, std::ios::binary);
    if (!tex_out) {
      throw std::runtime_error("Cannot open texture output file: " + target.string());
    }
    if (!data.empty()) {
      tex_out.write(reinterpret_cast<const char*>(data.data()),
                    static_cast<std::streamsize>(data.size()));
    }
    if (!tex_out) {
      throw std::runtime_error("Failed to write texture output file: " + target.string());
    }
  }
  return doc;
}

}  // namespace openskp
