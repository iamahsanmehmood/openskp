#include <algorithm>
#include <cctype>
#include <limits>
#include <miniz.h>
#include <regex>
#include <set>

#include "internal.hpp"

namespace openskp {

// Declared here (defined below, outside the anonymous namespace) so it's
// independently unit-testable via internal.hpp, the same way build_scene_raw
// and friends are - the anonymous-namespace members below it that call it
// (attr()) never leave this translation unit, but the decoder itself is a
// small, self-contained piece worth exercising directly.
std::string decode_xml_entities(const std::string& value);

namespace {
struct Zip {
  mz_zip_archive z{};
  std::vector<std::string> names;

  Zip(const ByteBuffer& d, std::size_t off) {
    if (!mz_zip_reader_init_mem(&z, d.data() + off, d.size() - off, 0))
      throw SkpParseError("Invalid ZIP container", ParseStage::zip_extract);
    auto n = mz_zip_reader_get_num_files(&z);
    for (mz_uint i = 0; i < n; ++i) {
      mz_zip_archive_file_stat s{};
      if (mz_zip_reader_file_stat(&z, i, &s) && !s.m_is_directory) names.emplace_back(s.m_filename);
    }
  }

  ~Zip() { mz_zip_reader_end(&z); }

  Zip(const Zip&) = delete;

  std::optional<ByteBuffer> get(const std::string& name) {
    int i = mz_zip_reader_locate_file(&z, name.c_str(), nullptr, 0);
    if (i < 0) return {};
    mz_zip_archive_file_stat s{};
    if (!mz_zip_reader_file_stat(&z, i, &s)) return {};
    validate_entry_size(s);
    ByteBuffer b(static_cast<std::size_t>(s.m_uncomp_size));
    if (!mz_zip_reader_extract_to_mem(&z, i, b.data(), b.size(), 0)) return {};
    return b;
  }

 private:
  // A ZIP entry's declared uncompressed size (m_uncomp_size) is untrusted
  // central-directory metadata - it can be set independently of what the
  // compressed stream actually decompresses to, and even when genuine,
  // DEFLATE can expand highly compressible data by three orders of
  // magnitude. mz_zip_reader_extract_to_heap allocates up to that declared
  // size with no ceiling of its own. Real production model.dat entries are
  // observed at ~10x compression, so both limits below leave generous
  // headroom for legitimate files while rejecting the kind of declared-size
  // lie or extreme ratio a genuine file would never need.
  static constexpr std::uint64_t kMaxUncompressedEntryBytes = 16ull * 1024 * 1024 * 1024;  // 16 GB
  static constexpr std::uint64_t kMaxCompressionRatio = 1000;
  static constexpr std::uint64_t kRatioCheckThresholdBytes = 1024ull * 1024;  // 1 MB

  static void validate_entry_size(const mz_zip_archive_file_stat& s) {
    auto declared = s.m_uncomp_size;
    if (declared == 0) return;

    if (declared > std::numeric_limits<std::size_t>::max()) {
      throw SkpParseError("ZIP entry '" + std::string(s.m_filename) + "' declares " +
                              std::to_string(declared) +
                              " bytes, exceeding addressable memory limits",
                          ParseStage::zip_extract);
    }

    if (declared > kMaxUncompressedEntryBytes) {
      throw SkpParseError("ZIP entry '" + std::string(s.m_filename) + "' declares " +
                              std::to_string(declared) + " bytes uncompressed, exceeding the " +
                              std::to_string(kMaxUncompressedEntryBytes) + "-byte safety ceiling",
                          ParseStage::zip_extract);
    }

    if (declared >= kRatioCheckThresholdBytes) {
      auto compressed = s.m_comp_size;
      if (compressed == 0 || declared / compressed > kMaxCompressionRatio) {
        throw SkpParseError("ZIP entry '" + std::string(s.m_filename) +
                                "' declares an implausible compression ratio (" +
                                std::to_string(declared) + " bytes from " +
                                std::to_string(compressed) +
                                " bytes compressed) - likely a decompression bomb",
                            ParseStage::zip_extract);
      }
    }
  }
};

std::size_t zip_offset(const ByteBuffer& d) {
  for (std::size_t i = 0; i + 4 <= d.size() && i < 4096; ++i)
    if (d[i] == 'P' && d[i + 1] == 'K' && d[i + 2] == 3 && d[i + 3] == 4) return i;
  return std::string::npos;
}

// Throws if a top-level record declares more bytes than the data holds.
// tlv_headers() stops quietly at such a record, so a model.dat cut short anywhere
// inside its single F401 record would parse as a model with no geometry and
// no error. Real files end exactly where their last top-level record does.
// Records nested inside it are deliberately left lenient: in real files some
// container payloads end with bytes that are not records, and a strict check
// there would reject valid models.
void require_complete_top_level(const ByteBuffer& d, const std::vector<TlvHeader>& records) {
  const auto p = records.empty() ? 0 : records.back().offset + 6 + records.back().size;
  if (d.size() - p >= 6) {
    const auto n = read_u32(d, p + 2);
    throw SkpParseError("model.dat is truncated: the top-level record declares " +
                            std::to_string(n) + " bytes but only " +
                            std::to_string(d.size() - p - 6) + " remain",
                        ParseStage::tlv_walk, {}, {}, tag_at(d, p), p);
  }
}

std::string str(const ByteBuffer& b) { return {reinterpret_cast<const char*>(b.data()), b.size()}; }

// Decodes the 5 predefined XML entities plus numeric character references
// (&#39;, &#x27;) in a raw attribute value extracted by regex rather than a
// real XML parser. A real material name legitimately contains "<"/">" -
// SketchUp's own "&lt;auto&gt;" default-material naming convention - so
// without this, names like that come through still escaped instead of as
// the literal characters a real XML parser (this project's other four
// ports all use one) would produce. A single regex pass, not five
// sequential replacements: sequential replacement would double-decode
// "&amp;lt;" into "<" instead of the correct "&lt;".
std::string normalize_xml_eol(const std::string& raw) {
  std::string out;
  out.reserve(raw.size());
  for (std::size_t i = 0; i < raw.size(); ++i) {
    if (raw[i] == '\r') {
      if (i + 1 < raw.size() && raw[i + 1] == '\n') ++i;
      out += '\n';
    } else {
      out += raw[i];
    }
  }
  return out;
}

std::optional<std::string> attr_opt(const std::string& s, const std::string& key) {
  std::regex r("(?:^|\\s)" + key + "\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)')", std::regex::icase);
  std::smatch m;
  if (!std::regex_search(s, m, r)) return std::nullopt;
  const std::string raw = m[1].matched ? m[1].str() : m[2].str();
  return decode_xml_entities(normalize_xml_eol(raw));
}

std::string attr(const std::string& s, const std::string& key) {
  return attr_opt(s, key).value_or("");
}

int integer(const std::string& s, int fallback) {
  try {
    return s.empty() ? fallback : std::stoi(s);
  } catch (...) {
    return fallback;
  }
}

double number(const std::string& s, double fallback) {
  try {
    return s.empty() ? fallback : std::stod(s);
  } catch (...) {
    return fallback;
  }
}

std::string basename(const std::string& s) {
  auto p = s.find_last_of('/');
  return p == std::string::npos ? s : s.substr(p + 1);
}

std::string strip_leading_rel_prefix(std::string s) {
  std::replace(s.begin(), s.end(), '\\', '/');
  std::size_t a = 0;
  std::size_t b = s.size();
  while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
  while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
  s = s.substr(a, b - a);
  while (true) {
    if (s.rfind("./", 0) == 0) {
      s.erase(0, 2);
    } else if (!s.empty() && s[0] == '/') {
      s.erase(0, 1);
    } else {
      break;
    }
  }
  return s;
}

std::string ascii_lower(std::string s) {
  for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
  return s;
}

std::shared_ptr<RawMaterial> material_xml(Zip& zip, const std::string& path,
                                          const ByteBuffer& bytes) {
  auto xml = str(bytes);
  std::regex tag("<(?:[A-Za-z_][\\w.-]*:)?material\\b([^>]*)>", std::regex::icase);
  std::smatch m;
  if (!std::regex_search(xml, m, tag)) return {};
  auto a = m[1].str();
  auto out = std::make_shared<RawMaterial>();
  out->name = attr_opt(a, "name").value_or("unknown");
  out->r = integer(attr(a, "colorRed"), 128);
  out->g = integer(attr(a, "colorGreen"), 128);
  out->b = integer(attr(a, "colorBlue"), 128);
  if (attr(a, "useTrans") == "1")
    out->transparency = std::clamp(1.0 - number(attr(a, "trans"), 0), 0.0, 1.0);
  out->colorized = attr(a, "type") == "2";
  out->colorize_type = integer(attr(a, "colorizeType"), 0);
  std::regex tr("<(?:[A-Za-z_][\\w.-]*:)?texture\\b([^>]*)>", std::regex::icase);
  if (std::regex_search(xml, m, tr)) {
    auto ta = m[1].str();
    RawTexture t;
    t.filename = attr(ta, "textureFilename");
    t.x_scale = number(attr(ta, "xScale"), 0);
    t.y_scale = number(attr(ta, "yScale"), 0);
    {
      auto ac_str = attr(ta, "avgColor");
      std::size_t s0 = 0;
      std::size_t s1 = ac_str.size();
      while (s0 < s1 && std::isspace(static_cast<unsigned char>(ac_str[s0]))) ++s0;
      while (s1 > s0 && std::isspace(static_cast<unsigned char>(ac_str[s1 - 1]))) --s1;
      if (s0 < s1) {
        bool all_digits = true;
        std::uint64_t val = 0;
        for (std::size_t i = s0; i < s1; ++i) {
          const char ch = ac_str[i];
          if (ch < '0' || ch > '9') {
            all_digits = false;
            break;
          }
          val = val * 10u + static_cast<std::uint64_t>(ch - '0');
          if (val > 0xFFFFFFFFULL) {
            all_digits = false;
            break;
          }
        }
        if (all_digits) {
          t.avg_color = Color4{static_cast<std::uint8_t>(val & 0xFFu),
                               static_cast<std::uint8_t>((val >> 8) & 0xFFu),
                               static_cast<std::uint8_t>((val >> 16) & 0xFFu),
                               static_cast<std::uint8_t>((val >> 24) & 0xFFu)};
        }
      }
    }
    auto slash = path.find_last_of('/');
    auto folder = slash == std::string::npos ? std::string{} : path.substr(0, slash);

    // 1. Image named by textureFilename.
    if (!t.filename.empty()) {
      auto fn_clean = strip_leading_rel_prefix(t.filename);
      for (const auto& cand :
           {folder.empty() ? t.filename : (folder + "/" + t.filename),
            (folder.empty() || fn_clean.empty()) ? fn_clean : (folder + "/" + fn_clean),
            fn_clean}) {
        if (!cand.empty() && (t.data = zip.get(cand))) break;
      }
    }

    // 2. <mat:images><mat:image path="..."> (same folder or another material's folder).
    if (!t.data) {
      std::regex imgs_re(
          "<(?:[A-Za-z_][\\w.-]*:)?images\\b[^>]*>([\\s\\S]*?)</(?:[A-Za-z_][\\w.-]*:)?images>",
          std::regex::icase);
      std::smatch imgs_m;
      const std::string imgs_src = std::regex_search(xml, imgs_m, imgs_re) ? imgs_m[1].str() : xml;
      std::regex ir("<(?:[A-Za-z_][\\w.-]*:)?image\\b([^>]*)", std::regex::icase);
      for (auto it = std::sregex_iterator(imgs_src.begin(), imgs_src.end(), ir);
           it != std::sregex_iterator() && !t.data; ++it) {
        auto ip = strip_leading_rel_prefix(attr((*it)[1].str(), "path"));
        if (ip.empty()) continue;
        for (const auto& c : {folder.empty() ? ip : (folder + "/" + ip), ip}) {
          if (!c.empty() && (t.data = zip.get(c))) {
            if (t.filename.empty()) t.filename = basename(c);
            break;
          }
        }
      }
    }

    // 3. Folder fallback — never pick a file listed by <mat:pbrMR> or thumbnail.*.
    if (!t.data) {
      std::set<std::string> excluded;
      std::regex pbr_re(
          "<(?:[A-Za-z_][\\w.-]*:)?pbrMR\\b[^>]*>([\\s\\S]*?)</(?:[A-Za-z_][\\w.-]*:)?pbrMR>",
          std::regex::icase);
      std::smatch pbr_m;
      if (std::regex_search(xml, pbr_m, pbr_re)) {
        const std::string pbr_body = pbr_m[1].str();
        std::regex sub_re("<(?!/)(?:[A-Za-z_][\\w.-]*:)?[A-Za-z_][\\w.-]*\\b([^>]*)>");
        for (auto it = std::sregex_iterator(pbr_body.begin(), pbr_body.end(), sub_re);
             it != std::sregex_iterator(); ++it) {
          const std::string sub_attrs = (*it)[1].str();
          for (const char* key : {"path", "file_name"}) {
            auto rel = strip_leading_rel_prefix(attr(sub_attrs, key));
            if (!rel.empty()) {
              excluded.insert(rel);
              if (!folder.empty()) excluded.insert(folder + "/" + rel);
            }
          }
        }
      }

      const std::string prefix = folder.empty() ? std::string{} : (folder + "/");
      for (const auto& n : zip.names) {
        if (n.rfind(prefix, 0) != 0 || n == path || (!n.empty() && n.back() == '/')) continue;
        const std::string base = basename(n);
        const std::string base_low = ascii_lower(base);
        if ((base_low.size() >= 4 && base_low.substr(base_low.size() - 4) == ".xml") ||
            base_low == "thumbnail" || base_low.rfind("thumbnail.", 0) == 0) {
          continue;
        }
        if (excluded.count(n) || excluded.count(base)) continue;
        t.data = zip.get(n);
        if (t.data) {
          if (t.filename.empty()) t.filename = base;
          break;
        }
      }
    }

    out->texture = std::move(t);
  }
  return out;
}

// Every `name="value"` attribute of a tag's attribute text, entity-decoded.
std::map<std::string, std::string> attributes(const std::string& s) {
  std::map<std::string, std::string> out;
  std::regex r("([A-Za-z_][\\w.:-]*)\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)')");
  for (auto i = std::sregex_iterator(s.begin(), s.end(), r); i != std::sregex_iterator(); ++i)
    out[(*i)[1].str()] = decode_xml_entities((*i)[2].matched ? (*i)[2].str() : (*i)[3].str());
  return out;
}

// Watermarks of style.xml item 5001: `<screenimage>` entries, each naming its
// image inside the SKP ZIP. Image bytes are filled in by the caller.
std::vector<StyleWatermark> style_watermarks(const std::string& wmlist) {
  std::vector<StyleWatermark> out;
  std::regex si(
      "<(?:[A-Za-z_][\\w.-]*:)?screenimage\\b([^>]*?)(?:/>|>([\\s\\S]*?)"
      "</(?:[A-Za-z_][\\w.-]*:)?screenimage>)",
      std::regex::icase);
  std::regex im("<(?:[A-Za-z_][\\w.-]*:)?image\\b([^>]*)>", std::regex::icase);
  for (auto i = std::sregex_iterator(wmlist.begin(), wmlist.end(), si); i != std::sregex_iterator();
       ++i) {
    StyleWatermark w;
    w.attributes = attributes((*i)[1].str());
    w.attributes.erase("name");
    w.name = attr((*i)[1].str(), "name");
    if (w.name == "<MODEL SPACE>") continue;  // separator between under- and overlays
    auto body = (*i)[2].str();
    std::smatch m;
    if (std::regex_search(body, m, im)) {
      w.image_path = attr(m[1].str(), "path");
      w.file_name = attr(m[1].str(), "file_name");
    }
    out.push_back(std::move(w));
  }
  return out;
}

std::optional<RawStyle> style_xml(const ByteBuffer& bytes) {
  auto xml = str(bytes);
  std::regex st("<(?:[A-Za-z_][\\w.-]*:)?style\\b([^>]*)>", std::regex::icase);
  std::smatch m;
  if (!std::regex_search(xml, m, st)) return {};
  RawStyle o;
  o.name = attr(m[1].str(), "name");
  o.description = attr(m[1].str(), "desc");
  std::regex item(
      "<(?:[A-Za-z_][\\w.-]*:)?item\\b([^>]*)>([\\s\\S]*?)</(?:[A-Za-z_][\\w.-]*:)?item>",
      std::regex::icase);
  std::regex vr(
      "<(?:[A-Za-z_][\\w.-]*:)?variant\\b([^>]*)>([\\s\\S]*?)</(?:[A-Za-z_][\\w.-]*:)?variant>",
      std::regex::icase);
  for (auto i = std::sregex_iterator(xml.begin(), xml.end(), item); i != std::sregex_iterator();
       ++i) {
    auto id = integer(attr((*i)[1].str(), "id"), -1);
    if (id < 0) continue;
    std::smatch v;
    auto body = (*i)[2].str();
    if (!std::regex_search(body, v, vr)) continue;
    StyleItem it;
    it.type = integer(attr(v[1].str(), "type"), 0);
    it.value = v[2].str();
    auto first = it.value.find_first_not_of(" \t\r\n");
    auto last = it.value.find_last_not_of(" \t\r\n");
    it.value =
        first == std::string::npos ? std::string{} : it.value.substr(first, last - first + 1);
    // Faces: 2002 front, 2003 back, as signed-int32 ABGR (R in the low byte);
    // variant type 4 in current SketchUp, 5 in older files.
    // The 4000-series items are background/sky/ground, not face colors.
    if (id == 2002 || id == 2003) {
      try {
        auto n = static_cast<std::uint32_t>(std::stoll(it.value));
        Color3 c{std::uint8_t(n), std::uint8_t(n >> 8), std::uint8_t(n >> 16)};
        (id == 2002 ? o.front_color : o.back_color) = c;
      } catch (...) {
      }
    }
    o.items[id] = std::move(it);
  }
  if (auto wm = o.items.find(5001); wm != o.items.end())
    o.watermarks = style_watermarks(wm->second.value);
  return o;
}

std::optional<std::pair<Color3, Color3>> model_face_colors(const ByteBuffer& model_dat) {
  static constexpr std::array<std::uint8_t, 6> kFrontTag{0x5C, 0x73, 0x04, 0x00, 0x00, 0x00};
  static constexpr std::array<std::uint8_t, 6> kBackTag{0x5D, 0x73, 0x04, 0x00, 0x00, 0x00};
  for (std::size_t at = 0; at + 20 <= model_dat.size(); ++at) {
    if (std::equal(kFrontTag.begin(), kFrontTag.end(), model_dat.begin() + at) &&
        std::equal(kBackTag.begin(), kBackTag.end(), model_dat.begin() + at + 10)) {
      return std::make_pair(Color3{model_dat[at + 6], model_dat[at + 7], model_dat[at + 8]},
                            Color3{model_dat[at + 16], model_dat[at + 17], model_dat[at + 18]});
    }
  }
  return std::nullopt;
}

bool model_color_by_tag(const ByteBuffer& model_dat) {
  auto u16 = [&](std::size_t off) -> std::uint16_t {
    return static_cast<std::uint16_t>(model_dat[off] | (model_dat[off + 1] << 8));
  };
  auto u32 = [&](std::size_t off) -> std::uint32_t {
    return static_cast<std::uint32_t>(model_dat[off]) |
           (static_cast<std::uint32_t>(model_dat[off + 1]) << 8) |
           (static_cast<std::uint32_t>(model_dat[off + 2]) << 16) |
           (static_cast<std::uint32_t>(model_dat[off + 3]) << 24);
  };
  for (std::size_t at = 0; at + 12 <= model_dat.size(); ++at) {
    if (model_dat[at] == 0xFB && model_dat[at + 1] == 0x01 && model_dat[at + 6] == 0x3C &&
        model_dat[at + 7] == 0x73) {
      const auto outer_len = static_cast<std::size_t>(u32(at + 2));
      const auto inner_len = static_cast<std::size_t>(u32(at + 8));
      if (outer_len >= 6 && outer_len - 6 == inner_len &&
          inner_len <= model_dat.size() - (at + 12)) {
        std::size_t p = at + 12;
        const std::size_t end = p + inner_len;
        while (p + 6 <= end) {
          const auto tag = u16(p);
          const auto sz = static_cast<std::size_t>(u32(p + 2));
          p += 6;
          if (sz > end - p) break;
          if (tag == 0x7347 && sz == 1 && model_dat[p] <= 1) {
            return model_dat[p] == 1;
          }
          p += sz;
        }
      }
    }
  }
  return false;
}

// Style catalog (model.dat record 0602 > 7869). 7969 lists the model's
// styles as 6C6B entries (DC05 > DE05 entity id, 6F6B name = the style's
// folder under styles/), 7A69 holds the current style's id, 7B69 the current
// style's working copy (its own 6C6B, folder "<name>_1"), and 7C69 is 1 when
// the current style was edited without updating it.
struct CurrentStyle {
  std::string folder;
  std::string working_copy;
  bool modified{};
};

// Model Info > Units (model.dat record 0002 > A861 > A961). Each AA61 is an options provider:
// AB61 its name, AC61 its options, each an AD61 key followed by an A438 value whose only record
// tells the type: A738 an int32, A938 a double, AA38 a bool.
std::optional<UnitsOptions> units_options(const ByteBuffer& manager) {
  auto options_of = [](const ByteBuffer& provider) -> std::optional<ByteBuffer> {
    bool units = false;
    std::optional<ByteBuffer> options;
    for (auto& [tag, value] : parse_flat(provider)) {
      if (tag == "AB61") units = str(value) == "UnitsOptions";
      if (tag == "AC61") options = value;
    }
    return units ? options : std::nullopt;
  };
  for (auto& [t1, providers] : parse_flat(manager)) {
    if (t1 != "A861") continue;
    for (auto& [t2, list] : parse_flat(providers)) {
      if (t2 != "A961") continue;
      for (auto& [t3, provider] : parse_flat(list)) {
        if (t3 != "AA61") continue;
        auto options = options_of(provider);
        if (!options) continue;
        std::optional<int> unit, format, precision;
        std::string key;
        for (auto& [tag, value] : parse_flat(*options)) {
          if (tag == "AD61") key = str(value);
          if (tag != "A438") continue;
          for (auto& [type, number] : parse_flat(value)) {
            if (type != "A738" || number.size() != 4) continue;
            if (key == "LengthUnit") unit = read_i32(number, 0);
            if (key == "LengthFormat") format = read_i32(number, 0);
            if (key == "LengthPrecision") precision = read_i32(number, 0);
          }
          key.clear();
        }
        if (unit && format && precision) return UnitsOptions{*unit, *format, *precision};
        return std::nullopt;
      }
    }
  }
  return std::nullopt;
}

CurrentStyle current_style(const ByteBuffer& catalog) {
  auto field = [](const ByteBuffer& entry, const char* tag) -> std::optional<ByteBuffer> {
    for (auto& [t, v] : parse_flat(entry))
      if (t == tag) return v;
    return std::nullopt;
  };
  std::vector<std::pair<ByteBuffer, std::string>> listed;
  std::optional<ByteBuffer> current_id;
  CurrentStyle out;
  for (auto& [tag, value] : parse_flat(catalog)) {
    if (tag == "7969") {
      for (auto& [t, entry] : parse_flat(value)) {
        if (t != "6C6B") continue;
        auto name = field(entry, "6F6B");
        auto ids = field(entry, "DC05");
        auto id = ids ? field(*ids, "DE05") : std::nullopt;
        if (name && id) listed.push_back({*id, str(*name)});
      }
    } else if (tag == "7A69") {
      current_id = value;
    } else if (tag == "7C69") {
      out.modified = !value.empty() && value[0] != 0;
    } else if (tag == "7B69") {
      for (auto& [t, entry] : parse_flat(value))
        if (t == "6C6B")
          if (auto name = field(entry, "6F6B")) out.working_copy = str(*name);
    }
  }
  for (auto& [id, name] : listed)
    if (current_id && id == *current_id) out.folder = name;
  return out;
}

// The model's current view (FA01 > 34BC); unset without eye and target.
std::optional<ViewCamera> view_camera(const ByteBuffer& record) {
  auto raw = parse_camera(record);
  if (!raw.eye || !raw.target) return std::nullopt;
  ViewCamera cam;
  cam.eye = *raw.eye;
  cam.target = *raw.target;
  if (raw.up) cam.up = *raw.up;
  cam.fov = raw.fov;
  cam.parallel = raw.parallel;
  cam.ortho_height = raw.ortho_height;
  return cam;
}

// VFF model.dat wraps the file's definition list inside container tags
// F901 -> 7017 -> 7117 -> 7C15. We unwrap this container into individual
// 7C15 headers upfront so memory is bounded to one definition at a time,
// mirroring Python's _unwrap_definitions_container (Issue #264).
std::vector<TlvHeader> unwrap_definitions_container(const ByteBuffer& data, std::size_t offset,
                                                    std::size_t size) {
  auto level = tlv_headers(data, offset + 6, offset + 6 + size);
  for (const char* expected_tag : {"7017", "7117"}) {
    auto it = std::find_if(level.begin(), level.end(), [&](const TlvHeader& h) {
      return tag_at(data, h.offset) == expected_tag;
    });
    if (it == level.end()) return {};
    level = tlv_headers(data, it->offset + 6, it->offset + 6 + it->size);
  }
  std::vector<TlvHeader> defs;
  for (const auto& h : level) {
    if (tag_at(data, h.offset) == "7C15") {
      defs.push_back(h);
    }
  }
  return defs;
}

std::vector<TlvHeader> model_records(const ByteBuffer& data) {
  if (auto wrapped = wrapped_model_records(
          data.size(), [&](std::size_t p) { return read_u16(data, p); },
          [&](std::size_t p) { return read_u32(data, p + 2); }))
    return std::move(*wrapped);
  auto hs = tlv_headers(data, 0, data.size());
  require_complete_top_level(data, hs);
  if (hs.size() == 1 && data.at(hs[0].offset) == 0xf4 && data.at(hs[0].offset + 1) == 1)
    hs = tlv_headers(data, hs[0].offset + 6, hs[0].offset + 6 + hs[0].size);

  std::vector<TlvHeader> expanded_hs;
  expanded_hs.reserve(hs.size());
  for (const auto& h : hs) {
    if (tag_at(data, h.offset) == "F901") {
      auto def_headers = unwrap_definitions_container(data, h.offset, h.size);
      if (!def_headers.empty()) {
        expanded_hs.insert(expanded_hs.end(), def_headers.begin(), def_headers.end());
        continue;
      }
    }
    expanded_hs.push_back(h);
  }
  return expanded_hs;
}
}  // namespace

// Decodes the 5 predefined XML entities plus numeric character references
// (&#39;, &#x27;) in a raw attribute value extracted by regex rather than a
// real XML parser. A real material name legitimately contains "<"/">" -
// SketchUp's own "&lt;auto&gt;" default-material naming convention - so
// without this, names like that come through still escaped instead of as
// the literal characters a real XML parser (this project's other four
// ports all use one) would produce. A single regex pass, not five
// sequential replacements: sequential replacement would double-decode
// "&amp;lt;" into "<" instead of the correct "&lt;".
std::string decode_xml_entities(const std::string& value) {
  static const std::regex entity("&(lt|gt|amp|apos|quot|#[0-9]+|#[xX][0-9a-fA-F]+);");
  std::string out;
  out.reserve(value.size());
  auto begin = std::sregex_iterator(value.begin(), value.end(), entity);
  auto end = std::sregex_iterator();
  std::size_t lastPos = 0;
  for (auto it = begin; it != end; ++it) {
    const auto& m = *it;
    out.append(value, lastPos, static_cast<std::size_t>(m.position()) - lastPos);
    const std::string name = m[1].str();
    if (name == "lt") {
      out += '<';
    } else if (name == "gt") {
      out += '>';
    } else if (name == "amp") {
      out += '&';
    } else if (name == "apos") {
      out += '\'';
    } else if (name == "quot") {
      out += '"';
    } else if (name[0] == '#') {
      try {
        const bool hex = name.size() > 1 && (name[1] == 'x' || name[1] == 'X');
        const unsigned long codePoint =
            std::stoul(name.substr(hex ? 2 : 1), nullptr, hex ? 16 : 10);
        // UTF-8 encode. SketchUp material/style names are practically
        // always within the BMP, but handle the full range regardless.
        if (codePoint <= 0x7F) {
          out += static_cast<char>(codePoint);
        } else if (codePoint <= 0x7FF) {
          out += static_cast<char>(0xC0 | (codePoint >> 6));
          out += static_cast<char>(0x80 | (codePoint & 0x3F));
        } else if (codePoint <= 0xFFFF) {
          out += static_cast<char>(0xE0 | (codePoint >> 12));
          out += static_cast<char>(0x80 | ((codePoint >> 6) & 0x3F));
          out += static_cast<char>(0x80 | (codePoint & 0x3F));
        } else {
          out += static_cast<char>(0xF0 | (codePoint >> 18));
          out += static_cast<char>(0x80 | ((codePoint >> 12) & 0x3F));
          out += static_cast<char>(0x80 | ((codePoint >> 6) & 0x3F));
          out += static_cast<char>(0x80 | (codePoint & 0x3F));
        }
      } catch (...) {
        out += m[0].str();  // malformed numeric reference - leave as-is
      }
    } else {
      out += m[0].str();
    }
    lastPos = static_cast<std::size_t>(m.position() + m.length());
  }
  out.append(value, lastPos, std::string::npos);
  return out;
}

static std::optional<ByteBuffer> read_vff_zip(
    const ByteBuffer& data, std::size_t off, RawParsed& p,
    std::vector<std::pair<std::string, std::shared_ptr<RawMaterial>>>& raw_materials,
    const ParseOptions& o);

RawParsed full_parse(const ByteBuffer& data, const ParseOptions& o) {
  emit_log(o, LogLevel::information, "Parsing buffer (" + std::to_string(data.size()) + " bytes)");
  if (!valid_header(data))
    throw SkpParseError("Not a valid SketchUp file (bad header magic)", ParseStage::header);
  if (is_legacy(data)) {
    emit_log(o, LogLevel::debug, "Detected legacy MFC container; routing to legacy walker");
    return parse_legacy(data, o);
  }
  RawParsed p;
  p.version = extract_version(data);
  auto off = zip_offset(data);
  if (off == std::string::npos)
    throw SkpParseError("No ZIP container found", ParseStage::zip_extract);
  std::vector<std::pair<std::string, std::shared_ptr<RawMaterial>>> raw_materials;
  std::optional<ByteBuffer> model;
  try {
    model = read_vff_zip(data, off, p, raw_materials, o);
  } catch (const SkpParseError&) {
    throw;
  } catch (const std::bad_alloc&) {
    throw;
  } catch (const std::exception& e) {
    throw SkpParseError(std::string("Invalid or damaged ZIP container: ") + e.what(),
                        ParseStage::zip_extract, {}, {}, {}, {}, {}, std::current_exception());
  } catch (...) {
    throw SkpParseError("Invalid or damaged ZIP container", ParseStage::zip_extract, {}, {}, {}, {},
                        {}, std::current_exception());
  }
  std::vector<TlvHeader> hs;
  try {
    hs = model_records(*model);
  } catch (const SkpParseError&) {
    throw;
  } catch (const std::bad_alloc&) {
    throw;
  } catch (const std::exception& e) {
    throw SkpParseError(std::string("Failed while scanning TLV headers: ") + e.what(),
                        ParseStage::tlv_walk, {}, {}, {}, {}, {}, std::current_exception());
  } catch (...) {
    throw SkpParseError("Failed while scanning TLV headers", ParseStage::tlv_walk, {}, {}, {}, {},
                        {}, std::current_exception());
  }

  std::map<std::string, Vec3> vertex_positions;
  const TlvNode* page_node = nullptr;
  std::vector<TlvNode> page_node_owner;  // keeps page_node's subtree alive past the loop

  auto total = hs.size();
  CurrentStyle current;
  std::map<EntityId, std::string> line_styles;
  std::map<std::string, EntityId> layer_styles;
  std::map<std::string, std::string> layer_folder_to_name;
  for (std::size_t i = 0; i < total; ++i) {
    std::string tag;
    try {
      auto one = parse_tlv_recursive(*model, hs[i].offset, hs[i].offset + 6 + hs[i].size);
      if (one.empty()) {
        emit_log(o, LogLevel::debug,
                 "Failed to parse record at offset " + std::to_string(hs[i].offset));
        continue;
      }
      tag = one[0].tag;
      // The model's current view: FA01 > 34BC.
      if (tag == "FA01")
        for (auto& [t, record] : parse_flat(one[0].payload))
          if (t == "BC34") p.camera = view_camera(record);
      // The model's shadow settings: 0402 > 9065.
      if (tag == "0402")
        for (auto& [t, record] : parse_flat(one[0].payload))
          if (t == "9065") p.shadow_info = parse_shadow_info(record);
      if (tag == "0002" && !p.units_options) p.units_options = units_options(one[0].payload);
      if (tag == "0E02")
        for (const auto& [t, behavior] : parse_flat(one[0].payload))
          if (t == "581B")
            for (const auto& [field, value] : parse_flat(behavior))
              if (field == "5A1B" && value.size() == 4) p.root.no_scale_mask = read_u32(value, 0);
      if (tag == "0602")
        for (auto& [t, catalog] : parse_flat(one[0].payload))
          if (t == "7869") current = current_style(catalog);
      collect_layers(one, p.layer_id_to_name, p.layer_hidden, layer_styles, &layer_folder_to_name);
      collect_line_styles(one, line_styles);
      collect_material_ids(one, p.material_id_to_name);
      collect_definitions(one, p.definitions);
      scan_vertex_positions(one[0], vertex_positions);
      if (!page_node) {
        if (auto* found = find_page_node(one[0])) {
          page_node_owner.push_back(*found);
          page_node = &page_node_owner.back();
        }
      }
      if (one[0].tag == "F601") {
        collect_geometry(one[0].children, p.root.builder);
        collect_model_attribute_dictionaries(one[0], p.model_attribute_dicts);
        p.root.parsed_dictionaries = p.model_attribute_dicts;
      }
    } catch (const SkpParseError&) {
      throw;
    } catch (const std::bad_alloc&) {
      throw;
    } catch (...) {
      throw SkpParseError("Failed while processing record", ParseStage::tlv_walk, i, total, tag,
                          hs[i].offset, {}, std::current_exception());
    }
    if (i % progress_interval == 0 || i + 1 == total)
      emit_progress(o, ParseStage::tlv_walk, i + 1, total);
  }
  for (auto& s : p.styles) {
    s.active = !current.folder.empty() && s.folder == current.folder;
    s.modified = s.active && current.modified;
    s.working_copy = !current.working_copy.empty() && s.folder == current.working_copy;
  }
  try {
    p.pages = parse_pages(page_node);
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    emit_log(o, LogLevel::debug, "Failed to parse pages");
  }
  try {
    assign_vff_annotations(*model, hs, vertex_positions, p);
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    emit_log(o, LogLevel::debug, "Failed to parse annotations");
  }
  try {
    assign_vff_sections(*model, hs, p);
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    emit_log(o, LogLevel::debug, "Failed to parse section planes");
  }
  for (const auto& item : layer_styles)
    if (line_styles.count(item.second))
      p.layer_line_styles[item.first] = line_styles.at(item.second);
  for (const auto& item : p.layer_id_to_name) {
    p.layer_persistent_ids[item.second] = item.first;
    if (item.first) p.layer_persistent_id_aliases[item.second].insert(item.first);
  }
  std::set<std::string> real_material_folders;
  for (const auto& item : p.material_id_to_name) real_material_folders.insert(item.second);
  for (auto& [folder, m] : raw_materials) {
    const auto exact_layer = layer_folder_to_name.find(folder);
    const bool has_exact_layer = exact_layer != layer_folder_to_name.end();
    if ((has_exact_layer || m->name.rfind("Layer_", 0) == 0) &&
        !real_material_folders.count(folder)) {
      auto layer_name = has_exact_layer ? exact_layer->second : m->name.substr(6);
      if (!p.layer_colors.count(layer_name)) p.layer_order.push_back(layer_name);
      p.layer_colors[layer_name] = {std::uint8_t(m->r), std::uint8_t(m->g), std::uint8_t(m->b)};
      p.layer_hidden.try_emplace(layer_name, false);
    } else {
      p.materials[m->name] = m;
      if (!folder.empty()) p.materials_by_folder[folder] = m;
    }
  }
  for (const auto& item : p.material_id_to_name) {
    auto material = p.materials.find(item.second);
    if (material != p.materials.end()) material->second->native_pid = item.first;
    auto folder = p.materials_by_folder.find(item.second);
    if (folder != p.materials_by_folder.end()) folder->second->native_pid = item.first;
  }
  try {
    p.face_colors = model_face_colors(*model);
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    emit_log(o, LogLevel::debug, "Failed to parse model face colours");
  }
  try {
    p.color_by_tag = model_color_by_tag(*model);
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    emit_log(o, LogLevel::debug, "Failed to parse model color_by_tag");
  }
  model.reset();
  if (!p.layer_id_to_name.count(1)) p.layer_id_to_name[1] = "Layer0";
  if (!p.layer_colors.count("Layer0")) {
    p.layer_order.push_back("Layer0");
    p.layer_colors["Layer0"] = {136, 136, 136};
  }
  if (!p.layer_hidden.count("Layer0")) p.layer_hidden["Layer0"] = false;
  emit_log(o, LogLevel::information,
           "Parse complete: " + std::to_string(p.definitions.size()) + " defs");
  return p;
}

static std::optional<ByteBuffer> read_vff_zip(
    const ByteBuffer& data, std::size_t off, RawParsed& p,
    std::vector<std::pair<std::string, std::shared_ptr<RawMaterial>>>& raw_materials,
    const ParseOptions& o) {
  Zip zip(data, off);
  for (auto& n : zip.names)
    if (n.rfind("materials/", 0) == 0 && n.size() >= 12 &&
        n.substr(n.size() - 12) == "material.xml") {
      if (auto b = zip.get(n))
        if (auto m = material_xml(zip, n, *b)) {
          auto slash = n.find('/', 10);
          auto folder = n.substr(10, slash == std::string::npos ? std::string::npos : slash - 10);
          raw_materials.emplace_back(std::move(folder), std::move(m));
        }
    }
  for (auto& n : zip.names)
    if (n.rfind("styles/", 0) == 0 && n.size() >= 9 && n.substr(n.size() - 9) == "style.xml")
      if (auto b = zip.get(n))
        if (auto s = style_xml(*b)) {
          if (n.size() > 17) s->folder = n.substr(7, n.size() - 17);  // styles/<folder>/style.xml
          // A style's own images sit in its folder ("./2.jpg"); the current style's
          // watermark images are at the ZIP root ("watermarks/Watermark1.jpg").
          for (auto& w : s->watermarks) {
            auto path = w.image_path;
            while (path.rfind("./", 0) == 0) path.erase(0, 2);
            while (!path.empty() && path[0] == '/') path.erase(0, 1);
            if (path.empty()) continue;
            for (const auto& candidate : {"styles/" + s->folder + "/" + path, path})
              if ((w.image = zip.get(candidate))) break;
          }
          p.styles.push_back(std::move(*s));
        }
  // Units (meta/meta.dat) - VFF-only; legacy files carry no equivalent
  // container.
  try {
    if (auto meta = zip.get("meta/meta.dat")) p.units = read_meta_units(*meta);
  } catch (const std::bad_alloc&) {
    throw;
  } catch (...) {
    p.units = std::nullopt;
    emit_log(o, LogLevel::debug, "Failed to read units from meta/meta.dat");
  }
  auto model = zip.get("model.dat");
  if (!model) throw SkpParseError("model.dat not found in ZIP container", ParseStage::zip_extract);
  return model;
}
}  // namespace openskp
