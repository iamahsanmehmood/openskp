// Ear-clipping polygon triangulation with hole support, ported from Mapbox's
// "earcut" (https://github.com/mapbox/earcut) - the same algorithm already used
// by the Python, TypeScript, .NET, and Dart ports. Keeps C++ dependency-free
// while handling arbitrary concave polygons and multi-hole rings without bridge
// intersections.
//
// ISC License
//
// Copyright (c) 2026, Mapbox
//
// Permission to use, copy, modify, and/or distribute this software for any purpose
// with or without fee is hereby granted, provided that the above copyright notice
// and this permission notice appear in all copies.
//
// THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
// REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
// FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
// INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS
// OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
// TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF
// THIS SOFTWARE.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <vector>

#include "internal.hpp"

namespace openskp {
namespace {
namespace earcut_detail {

constexpr std::size_t kNone = std::numeric_limits<std::size_t>::max();

struct Node {
  std::size_t i{};
  double x{};
  double y{};
  std::size_t prev{kNone};
  std::size_t next{kNone};
  std::uint32_t z{};
  bool has_z{false};
  std::size_t prev_z{kNone};
  std::size_t next_z{kNone};
  bool steiner{false};
};

class Earcut {
 public:
  std::vector<std::size_t> triangulate(const std::vector<double>& data,
                                       const std::vector<std::size_t>& hole_indices) {
    nodes_.clear();
    const bool has_holes = !hole_indices.empty();
    const std::size_t outer_len = has_holes ? hole_indices[0] * 2u : data.size();
    nodes_.reserve(data.size() / 2u + hole_indices.size() * 2u + 8u);

    std::size_t outer_node = linked_list(data, 0u, outer_len, true);
    std::vector<std::size_t> triangles;
    if (outer_node == kNone || nodes_[outer_node].next == nodes_[outer_node].prev) {
      return triangles;
    }

    double min_x = 0.0;
    double min_y = 0.0;
    double inv_size = 0.0;

    if (has_holes) {
      outer_node = eliminate_holes(data, hole_indices, outer_node);
      if (outer_node == kNone) return triangles;
    }

    if (data.size() > 80u * 2u) {
      min_x = data[0];
      min_y = data[1];
      double max_x = min_x;
      double max_y = min_y;
      for (std::size_t idx = 2u; idx < outer_len; idx += 2u) {
        const double px = data[idx];
        const double py = data[idx + 1u];
        if (px < min_x) min_x = px;
        if (py < min_y) min_y = py;
        if (px > max_x) max_x = px;
        if (py > max_y) max_y = py;
      }
      inv_size = std::max(max_x - min_x, max_y - min_y);
      inv_size = (inv_size != 0.0 && std::isfinite(inv_size)) ? (32767.0 / inv_size) : 0.0;
    }

    earcut_linked(outer_node, triangles, min_x, min_y, inv_size, 0);
    return triangles;
  }

 private:
  std::vector<Node> nodes_;

  std::size_t new_node(std::size_t vertex_index, double x, double y) {
    const std::size_t handle = nodes_.size();
    Node n;
    n.i = vertex_index;
    n.x = x;
    n.y = y;
    nodes_.push_back(n);
    return handle;
  }

  std::size_t insert_node(std::size_t vertex_index, double x, double y, std::size_t last) {
    const std::size_t p = new_node(vertex_index, x, y);
    if (last == kNone) {
      nodes_[p].prev = p;
      nodes_[p].next = p;
    } else {
      const std::size_t last_next = nodes_[last].next;
      nodes_[p].next = last_next;
      nodes_[p].prev = last;
      nodes_[last_next].prev = p;
      nodes_[last].next = p;
    }
    return p;
  }

  void remove_node(std::size_t p) {
    const std::size_t p_prev = nodes_[p].prev;
    const std::size_t p_next = nodes_[p].next;
    nodes_[p_next].prev = p_prev;
    nodes_[p_prev].next = p_next;

    const std::size_t p_prev_z = nodes_[p].prev_z;
    const std::size_t p_next_z = nodes_[p].next_z;
    if (p_prev_z != kNone) nodes_[p_prev_z].next_z = p_next_z;
    if (p_next_z != kNone) nodes_[p_next_z].prev_z = p_prev_z;
  }

  static double signed_area(const std::vector<double>& data, std::size_t start, std::size_t end) {
    if (end <= start + 1u) return 0.0;
    double sum = 0.0;
    std::size_t j = end - 2u;
    for (std::size_t idx = start; idx < end; idx += 2u) {
      sum += (data[j] - data[idx]) * (data[idx + 1u] + data[j + 1u]);
      j = idx;
    }
    return sum;
  }

  double area(std::size_t p, std::size_t q, std::size_t r) const {
    return (nodes_[q].y - nodes_[p].y) * (nodes_[r].x - nodes_[q].x) -
           (nodes_[q].x - nodes_[p].x) * (nodes_[r].y - nodes_[q].y);
  }

  bool equals(std::size_t p1, std::size_t p2) const {
    return nodes_[p1].x == nodes_[p2].x && nodes_[p1].y == nodes_[p2].y;
  }

  static int sign(double v) { return v > 0.0 ? 1 : (v < 0.0 ? -1 : 0); }

  bool on_segment(std::size_t p, std::size_t q, std::size_t r) const {
    return nodes_[q].x <= std::max(nodes_[p].x, nodes_[r].x) &&
           nodes_[q].x >= std::min(nodes_[p].x, nodes_[r].x) &&
           nodes_[q].y <= std::max(nodes_[p].y, nodes_[r].y) &&
           nodes_[q].y >= std::min(nodes_[p].y, nodes_[r].y);
  }

  bool intersects(std::size_t p1, std::size_t q1, std::size_t p2, std::size_t q2) const {
    const int o1 = sign(area(p1, q1, p2));
    const int o2 = sign(area(p1, q1, q2));
    const int o3 = sign(area(p2, q2, p1));
    const int o4 = sign(area(p2, q2, q1));
    if (o1 != o2 && o3 != o4) return true;
    if (o1 == 0 && on_segment(p1, p2, q1)) return true;
    if (o2 == 0 && on_segment(p1, q2, q1)) return true;
    if (o3 == 0 && on_segment(p2, p1, q2)) return true;
    if (o4 == 0 && on_segment(p2, q1, q2)) return true;
    return false;
  }

  bool intersects_polygon(std::size_t a, std::size_t b) const {
    std::size_t p = a;
    do {
      const std::size_t p_next = nodes_[p].next;
      if (nodes_[p].i != nodes_[a].i && nodes_[p_next].i != nodes_[a].i &&
          nodes_[p].i != nodes_[b].i && nodes_[p_next].i != nodes_[b].i &&
          intersects(p, p_next, a, b)) {
        return true;
      }
      p = p_next;
    } while (p != a);
    return false;
  }

  bool locally_inside(std::size_t a, std::size_t b) const {
    const std::size_t a_prev = nodes_[a].prev;
    const std::size_t a_next = nodes_[a].next;
    return area(a_prev, a, a_next) < 0.0 ? (area(a, b, a_next) >= 0.0 && area(a, a_prev, b) >= 0.0)
                                         : (area(a, b, a_prev) < 0.0 || area(a, a_next, b) < 0.0);
  }

  bool middle_inside(std::size_t a, std::size_t b) const {
    std::size_t p = a;
    bool is_inside = false;
    const double px = (nodes_[a].x + nodes_[b].x) * 0.5;
    const double py = (nodes_[a].y + nodes_[b].y) * 0.5;
    do {
      const std::size_t p_next = nodes_[p].next;
      if (((nodes_[p].y > py) != (nodes_[p_next].y > py)) && nodes_[p_next].y != nodes_[p].y &&
          (px < (nodes_[p_next].x - nodes_[p].x) * (py - nodes_[p].y) /
                        (nodes_[p_next].y - nodes_[p].y) +
                    nodes_[p].x)) {
        is_inside = !is_inside;
      }
      p = p_next;
    } while (p != a);
    return is_inside;
  }

  static bool point_in_triangle(double ax, double ay, double bx, double by, double cx, double cy,
                                double px, double py) {
    return (cx - px) * (ay - py) >= (ax - px) * (cy - py) &&
           (ax - px) * (by - py) >= (bx - px) * (ay - py) &&
           (bx - px) * (cy - py) >= (cx - px) * (by - py);
  }

  static bool point_in_triangle_except_first(double ax, double ay, double bx, double by, double cx,
                                             double cy, double px, double py) {
    return !(ax == px && ay == py) && point_in_triangle(ax, ay, bx, by, cx, cy, px, py);
  }

  bool is_valid_diagonal(std::size_t a, std::size_t b) const {
    const std::size_t a_prev = nodes_[a].prev;
    const std::size_t a_next = nodes_[a].next;
    const std::size_t b_prev = nodes_[b].prev;
    const std::size_t b_next = nodes_[b].next;
    return nodes_[a_next].i != nodes_[b].i && nodes_[a_prev].i != nodes_[b].i &&
           !intersects_polygon(a, b) &&
           ((locally_inside(a, b) && locally_inside(b, a) && middle_inside(a, b) &&
             (area(a_prev, a, b_prev) != 0.0 || area(a, b_prev, b) != 0.0)) ||
            (equals(a, b) && area(a_prev, a, a_next) > 0.0 && area(b_prev, b, b_next) > 0.0));
  }

  std::size_t split_polygon(std::size_t a, std::size_t b) {
    const std::size_t a2 = new_node(nodes_[a].i, nodes_[a].x, nodes_[a].y);
    const std::size_t b2 = new_node(nodes_[b].i, nodes_[b].x, nodes_[b].y);
    const std::size_t an = nodes_[a].next;
    const std::size_t bp = nodes_[b].prev;

    nodes_[a].next = b;
    nodes_[b].prev = a;

    nodes_[a2].next = an;
    nodes_[an].prev = a2;

    nodes_[b2].next = a2;
    nodes_[a2].prev = b2;

    nodes_[bp].next = b2;
    nodes_[b2].prev = bp;

    return b2;
  }

  std::size_t linked_list(const std::vector<double>& data, std::size_t start, std::size_t end,
                          bool clockwise) {
    if (end <= start + 1u) return kNone;
    std::size_t last = kNone;
    if (clockwise == (signed_area(data, start, end) > 0.0)) {
      for (std::size_t idx = start; idx < end; idx += 2u) {
        last = insert_node(idx / 2u, data[idx], data[idx + 1u], last);
      }
    } else {
      for (std::size_t idx = end; idx > start; idx -= 2u) {
        const std::size_t k = idx - 2u;
        last = insert_node(k / 2u, data[k], data[k + 1u], last);
      }
    }
    if (last != kNone && equals(last, nodes_[last].next)) {
      remove_node(last);
      last = nodes_[last].next;
    }
    return last;
  }

  std::size_t filter_points(std::size_t start, std::size_t end = kNone) {
    if (start == kNone) return kNone;
    if (end == kNone) end = start;
    std::size_t p = start;
    bool again = false;
    do {
      again = false;
      if (!nodes_[p].steiner &&
          (equals(p, nodes_[p].next) || area(nodes_[p].prev, p, nodes_[p].next) == 0.0)) {
        remove_node(p);
        p = end = nodes_[p].prev;
        if (p == nodes_[p].next) break;
        again = true;
      } else {
        p = nodes_[p].next;
      }
    } while (again || p != end);
    return end;
  }

  static std::uint32_t z_order(double x, double y, double min_x, double min_y, double inv_size) {
    const double sx = std::clamp((x - min_x) * inv_size, 0.0, 32767.0);
    const double sy = std::clamp((y - min_y) * inv_size, 0.0, 32767.0);
    std::uint32_t xi = static_cast<std::uint32_t>(sx);
    std::uint32_t yi = static_cast<std::uint32_t>(sy);

    xi = (xi | (xi << 8u)) & 0x00FF00FFu;
    xi = (xi | (xi << 4u)) & 0x0F0F0F0Fu;
    xi = (xi | (xi << 2u)) & 0x33333333u;
    xi = (xi | (xi << 1u)) & 0x55555555u;

    yi = (yi | (yi << 8u)) & 0x00FF00FFu;
    yi = (yi | (yi << 4u)) & 0x0F0F0F0Fu;
    yi = (yi | (yi << 2u)) & 0x33333333u;
    yi = (yi | (yi << 1u)) & 0x55555555u;

    return xi | (yi << 1u);
  }

  void index_curve(std::size_t start, double min_x, double min_y, double inv_size) {
    std::size_t p = start;
    do {
      if (!nodes_[p].has_z) {
        nodes_[p].z = z_order(nodes_[p].x, nodes_[p].y, min_x, min_y, inv_size);
        nodes_[p].has_z = true;
      }
      nodes_[p].prev_z = nodes_[p].prev;
      nodes_[p].next_z = nodes_[p].next;
      p = nodes_[p].next;
    } while (p != start);

    const std::size_t prev_z = nodes_[p].prev_z;
    nodes_[prev_z].next_z = kNone;
    nodes_[p].prev_z = kNone;
    sort_linked(p);
  }

  std::size_t sort_linked(std::size_t list) {
    std::size_t num_merges = 0u;
    std::size_t in_size = 1u;
    do {
      std::size_t p = list;
      list = kNone;
      std::size_t tail = kNone;
      num_merges = 0u;

      while (p != kNone) {
        ++num_merges;
        std::size_t q = p;
        std::size_t p_size = 0u;
        for (std::size_t idx = 0u; idx < in_size; ++idx) {
          ++p_size;
          q = nodes_[q].next_z;
          if (q == kNone) break;
        }
        std::size_t q_size = in_size;

        while (p_size > 0u || (q_size > 0u && q != kNone)) {
          std::size_t e = kNone;
          if (p_size != 0u && (q_size == 0u || q == kNone || nodes_[p].z <= nodes_[q].z)) {
            e = p;
            p = nodes_[p].next_z;
            --p_size;
          } else {
            e = q;
            q = nodes_[q].next_z;
            --q_size;
          }
          if (tail != kNone) {
            nodes_[tail].next_z = e;
          } else {
            list = e;
          }
          nodes_[e].prev_z = tail;
          tail = e;
        }
        p = q;
      }
      if (tail != kNone) nodes_[tail].next_z = kNone;
      in_size *= 2u;
    } while (num_merges > 1u);
    return list;
  }

  bool is_ear(std::size_t ear) const {
    const std::size_t a = nodes_[ear].prev;
    const std::size_t b = ear;
    const std::size_t c = nodes_[ear].next;
    if (area(a, b, c) >= 0.0) return false;

    const double ax = nodes_[a].x, ay = nodes_[a].y;
    const double bx = nodes_[b].x, by = nodes_[b].y;
    const double cx = nodes_[c].x, cy = nodes_[c].y;
    const double x0 = std::min({ax, bx, cx}), y0 = std::min({ay, by, cy});
    const double x1 = std::max({ax, bx, cx}), y1 = std::max({ay, by, cy});

    std::size_t p = nodes_[c].next;
    while (p != a) {
      if (nodes_[p].x >= x0 && nodes_[p].x <= x1 && nodes_[p].y >= y0 && nodes_[p].y <= y1 &&
          point_in_triangle_except_first(ax, ay, bx, by, cx, cy, nodes_[p].x, nodes_[p].y) &&
          area(nodes_[p].prev, p, nodes_[p].next) >= 0.0) {
        return false;
      }
      p = nodes_[p].next;
    }
    return true;
  }

  bool is_ear_hashed(std::size_t ear, double min_x, double min_y, double inv_size) const {
    const std::size_t a = nodes_[ear].prev;
    const std::size_t b = ear;
    const std::size_t c = nodes_[ear].next;
    if (area(a, b, c) >= 0.0) return false;

    const double ax = nodes_[a].x, ay = nodes_[a].y;
    const double bx = nodes_[b].x, by = nodes_[b].y;
    const double cx = nodes_[c].x, cy = nodes_[c].y;
    const double x0 = std::min({ax, bx, cx}), y0 = std::min({ay, by, cy});
    const double x1 = std::max({ax, bx, cx}), y1 = std::max({ay, by, cy});

    const std::uint32_t min_z = z_order(x0, y0, min_x, min_y, inv_size);
    const std::uint32_t max_z = z_order(x1, y1, min_x, min_y, inv_size);

    std::size_t p = nodes_[ear].prev_z;
    std::size_t n = nodes_[ear].next_z;

    auto blocks = [&](std::size_t cand) -> bool {
      return nodes_[cand].x >= x0 && nodes_[cand].x <= x1 && nodes_[cand].y >= y0 &&
             nodes_[cand].y <= y1 && cand != a && cand != c &&
             point_in_triangle_except_first(ax, ay, bx, by, cx, cy, nodes_[cand].x,
                                            nodes_[cand].y) &&
             area(nodes_[cand].prev, cand, nodes_[cand].next) >= 0.0;
    };

    while (p != kNone && nodes_[p].z >= min_z && n != kNone && nodes_[n].z <= max_z) {
      if (blocks(p)) return false;
      p = nodes_[p].prev_z;
      if (blocks(n)) return false;
      n = nodes_[n].next_z;
    }
    while (p != kNone && nodes_[p].z >= min_z) {
      if (blocks(p)) return false;
      p = nodes_[p].prev_z;
    }
    while (n != kNone && nodes_[n].z <= max_z) {
      if (blocks(n)) return false;
      n = nodes_[n].next_z;
    }
    return true;
  }

  std::size_t cure_local_intersections(std::size_t start, std::vector<std::size_t>& triangles) {
    std::size_t p = start;
    do {
      const std::size_t a = nodes_[p].prev;
      const std::size_t p_next = nodes_[p].next;
      const std::size_t b = nodes_[p_next].next;
      if (!equals(a, b) && intersects(a, p, p_next, b) && locally_inside(a, b) &&
          locally_inside(b, a)) {
        triangles.push_back(nodes_[a].i);
        triangles.push_back(nodes_[p].i);
        triangles.push_back(nodes_[b].i);
        remove_node(p);
        remove_node(p_next);
        p = start = b;
      }
      p = nodes_[p].next;
    } while (p != start);
    return filter_points(p);
  }

  void split_earcut(std::size_t start, std::vector<std::size_t>& triangles, double min_x,
                    double min_y, double inv_size) {
    std::size_t a = start;
    do {
      std::size_t b = nodes_[nodes_[a].next].next;
      while (b != nodes_[a].prev) {
        if (nodes_[a].i != nodes_[b].i && is_valid_diagonal(a, b)) {
          const std::size_t c = split_polygon(a, b);
          const std::size_t a_filtered = filter_points(a, nodes_[a].next);
          const std::size_t c_filtered = filter_points(c, nodes_[c].next);
          earcut_linked(a_filtered, triangles, min_x, min_y, inv_size, 0);
          earcut_linked(c_filtered, triangles, min_x, min_y, inv_size, 0);
          return;
        }
        b = nodes_[b].next;
      }
      a = nodes_[a].next;
    } while (a != start);
  }

  void earcut_linked(std::size_t ear, std::vector<std::size_t>& triangles, double min_x,
                     double min_y, double inv_size, int pass) {
    if (ear == kNone) return;
    if (pass == 0 && inv_size != 0.0) index_curve(ear, min_x, min_y, inv_size);

    std::size_t stop = ear;
    while (nodes_[ear].prev != nodes_[ear].next) {
      const std::size_t prev = nodes_[ear].prev;
      const std::size_t next = nodes_[ear].next;
      if (inv_size != 0.0 ? is_ear_hashed(ear, min_x, min_y, inv_size) : is_ear(ear)) {
        triangles.push_back(nodes_[prev].i);
        triangles.push_back(nodes_[ear].i);
        triangles.push_back(nodes_[next].i);
        remove_node(ear);
        ear = nodes_[next].next;
        stop = ear;
        continue;
      }
      ear = next;
      if (ear == stop) {
        if (pass == 0) {
          earcut_linked(filter_points(ear), triangles, min_x, min_y, inv_size, 1);
        } else if (pass == 1) {
          const std::size_t filtered = filter_points(ear);
          if (filtered != kNone) {
            ear = cure_local_intersections(filtered, triangles);
            earcut_linked(ear, triangles, min_x, min_y, inv_size, 2);
          }
        } else if (pass == 2) {
          split_earcut(ear, triangles, min_x, min_y, inv_size);
        }
        break;
      }
    }
  }

  std::size_t get_leftmost(std::size_t start) const {
    std::size_t p = start;
    std::size_t leftmost = start;
    do {
      if (nodes_[p].x < nodes_[leftmost].x ||
          (nodes_[p].x == nodes_[leftmost].x && nodes_[p].y < nodes_[leftmost].y)) {
        leftmost = p;
      }
      p = nodes_[p].next;
    } while (p != start);
    return leftmost;
  }

  bool sector_contains_sector(std::size_t m, std::size_t p) const {
    return area(nodes_[m].prev, m, nodes_[p].prev) < 0.0 &&
           area(nodes_[p].next, m, nodes_[m].next) < 0.0;
  }

  std::size_t find_hole_bridge(std::size_t hole, std::size_t outer_node) const {
    std::size_t p = outer_node;
    const double hx = nodes_[hole].x;
    const double hy = nodes_[hole].y;
    double qx = -std::numeric_limits<double>::infinity();
    std::size_t m = kNone;

    if (equals(hole, p)) return p;
    do {
      const std::size_t p_next = nodes_[p].next;
      if (equals(hole, p_next)) return p_next;
      if (hy <= nodes_[p].y && hy >= nodes_[p_next].y && nodes_[p_next].y != nodes_[p].y) {
        const double x = nodes_[p].x + (hy - nodes_[p].y) * (nodes_[p_next].x - nodes_[p].x) /
                                           (nodes_[p_next].y - nodes_[p].y);
        if (x <= hx && x > qx) {
          qx = x;
          m = nodes_[p].x < nodes_[p_next].x ? p : p_next;
          if (x == hx) return m;
        }
      }
      p = p_next;
    } while (p != outer_node);

    if (m == kNone) return kNone;

    const std::size_t stop = m;
    const double mx = nodes_[m].x;
    const double my = nodes_[m].y;
    double tan_min = std::numeric_limits<double>::infinity();
    p = m;

    do {
      if (hx >= nodes_[p].x && nodes_[p].x >= mx && hx != nodes_[p].x &&
          point_in_triangle(hy < my ? hx : qx, hy, mx, my, hy < my ? qx : hx, hy, nodes_[p].x,
                            nodes_[p].y)) {
        const double tan_val = std::abs(hy - nodes_[p].y) / (hx - nodes_[p].x);
        if (locally_inside(p, hole) &&
            (tan_val < tan_min || (tan_val == tan_min && (nodes_[p].x > nodes_[m].x ||
                                                          (nodes_[p].x == nodes_[m].x &&
                                                           sector_contains_sector(m, p)))))) {
          m = p;
          tan_min = tan_val;
        }
      }
      p = nodes_[p].next;
    } while (p != stop);

    return m;
  }

  std::size_t eliminate_hole(std::size_t hole, std::size_t outer_node) {
    const std::size_t bridge = find_hole_bridge(hole, outer_node);
    if (bridge == kNone) return outer_node;
    const std::size_t bridge_reverse = split_polygon(bridge, hole);
    filter_points(bridge_reverse, nodes_[bridge_reverse].next);
    return filter_points(bridge, nodes_[bridge].next);
  }

  std::size_t eliminate_holes(const std::vector<double>& data,
                              const std::vector<std::size_t>& hole_indices,
                              std::size_t outer_node) {
    std::vector<std::size_t> queue;
    queue.reserve(hole_indices.size());
    for (std::size_t idx = 0u; idx < hole_indices.size(); ++idx) {
      const std::size_t start = hole_indices[idx] * 2u;
      const std::size_t end =
          (idx + 1u < hole_indices.size()) ? hole_indices[idx + 1u] * 2u : data.size();
      const std::size_t list = linked_list(data, start, end, false);
      if (list == kNone) continue;
      if (list == nodes_[list].next) nodes_[list].steiner = true;
      queue.push_back(get_leftmost(list));
    }

    auto slope_of = [&](std::size_t h) -> double {
      const std::size_t nxt = nodes_[h].next;
      const double dx = nodes_[nxt].x - nodes_[h].x;
      const double dy = nodes_[nxt].y - nodes_[h].y;
      if (dx == 0.0) {
        if (dy > 0.0) return std::numeric_limits<double>::infinity();
        if (dy < 0.0) return -std::numeric_limits<double>::infinity();
        return 0.0;
      }
      return dy / dx;
    };

    std::sort(queue.begin(), queue.end(), [&](std::size_t a, std::size_t b) {
      if (nodes_[a].x != nodes_[b].x) return nodes_[a].x < nodes_[b].x;
      if (nodes_[a].y != nodes_[b].y) return nodes_[a].y < nodes_[b].y;
      const double sa = slope_of(a);
      const double sb = slope_of(b);
      if (std::isnan(sa) || std::isnan(sb)) return !std::isnan(sa) && std::isnan(sb);
      return sa < sb;
    });

    std::size_t result = outer_node;
    for (std::size_t hole : queue) {
      result = eliminate_hole(hole, result);
    }
    return result;
  }
};

bool point_in_polygon(double x, double y, const std::vector<EarPoint>& polygon) {
  bool inside_result = false;
  const std::size_t n = polygon.size();
  for (std::size_t i = 0u, j = n - 1u; i < n; j = i++) {
    const double xi = polygon[i].x;
    const double yi = polygon[i].y;
    const double xj = polygon[j].x;
    const double yj = polygon[j].y;
    const bool hit = ((yi > y) != (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi);
    if (hit) inside_result = !inside_result;
  }
  return inside_result;
}

bool any_vertex_inside(const std::vector<EarPoint>& points, const std::vector<EarPoint>& polygon) {
  for (const auto& p : points) {
    if (point_in_polygon(p.x, p.y, polygon)) return true;
  }
  return false;
}

bool holes_overlap(const std::vector<std::vector<EarPoint>>& loops) {
  for (std::size_t i = 1u; i < loops.size(); ++i) {
    for (std::size_t j = i + 1u; j < loops.size(); ++j) {
      if (any_vertex_inside(loops[i], loops[j]) || any_vertex_inside(loops[j], loops[i])) {
        return true;
      }
    }
  }
  return false;
}

std::vector<std::array<EntityId, 3>> triangulate_by_filtering_holes(
    const std::vector<std::vector<EarPoint>>& loops) {
  const auto& outer = loops[0];
  std::vector<double> flat_outer;
  flat_outer.reserve(outer.size() * 2u);
  for (const auto& p : outer) {
    flat_outer.push_back(p.x);
    flat_outer.push_back(p.y);
  }
  Earcut earcut;
  const auto tri_indices = earcut.triangulate(flat_outer, {});
  std::vector<std::array<EntityId, 3>> result;
  result.reserve(tri_indices.size() / 3u);
  for (std::size_t t = 0u; t + 2u < tri_indices.size(); t += 3u) {
    const auto& a = outer[tri_indices[t]];
    const auto& b = outer[tri_indices[t + 1u]];
    const auto& c = outer[tri_indices[t + 2u]];
    const double cx = (a.x + b.x + c.x) / 3.0;
    const double cy = (a.y + b.y + c.y) / 3.0;
    bool inside_any_hole = false;
    for (std::size_t h = 1u; h < loops.size(); ++h) {
      if (point_in_polygon(cx, cy, loops[h])) {
        inside_any_hole = true;
        break;
      }
    }
    if (!inside_any_hole) {
      result.push_back({a.id, b.id, c.id});
    }
  }
  return result;
}

}  // namespace earcut_detail
}  // namespace

std::vector<std::array<EntityId, 3>> earcut_2d(std::vector<std::vector<EarPoint>> loops) {
  if (loops.empty() || loops[0].size() < 3u) return {};
  if (loops.size() > 2u && earcut_detail::holes_overlap(loops)) {
    return earcut_detail::triangulate_by_filtering_holes(loops);
  }

  std::vector<EntityId> all_ids;
  std::vector<double> flat_coords;
  std::vector<std::size_t> hole_indices;
  std::size_t total_verts = 0u;
  for (const auto& loop : loops) total_verts += loop.size();
  all_ids.reserve(total_verts);
  flat_coords.reserve(total_verts * 2u);
  if (loops.size() > 1u) hole_indices.reserve(loops.size() - 1u);

  for (std::size_t l = 0u; l < loops.size(); ++l) {
    if (l > 0u) {
      if (loops[l].empty()) continue;
      hole_indices.push_back(all_ids.size());
    }
    for (const auto& p : loops[l]) {
      all_ids.push_back(p.id);
      flat_coords.push_back(p.x);
      flat_coords.push_back(p.y);
    }
  }

  earcut_detail::Earcut earcut;
  const auto tri_indices = earcut.triangulate(flat_coords, hole_indices);
  std::vector<std::array<EntityId, 3>> out;
  out.reserve(tri_indices.size() / 3u);
  for (std::size_t t = 0u; t + 2u < tri_indices.size(); t += 3u) {
    out.push_back(
        {all_ids[tri_indices[t]], all_ids[tri_indices[t + 1u]], all_ids[tri_indices[t + 2u]]});
  }
  return out;
}

}  // namespace openskp
