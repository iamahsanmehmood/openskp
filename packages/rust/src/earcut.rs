//! 2D ear-clipping polygon triangulation with hole support, ported from
//! Mapbox's "earcut" (https://github.com/mapbox/earcut) — the same algorithm
//! used by the Python, TypeScript, .NET, Dart, and C++ ports.
//!
//! Arena-indexed (zero `unsafe`, zero heap pointer cycles), O(n log n) with
//! Z-order spatial hashing for large polygons, and proper Eberly hole
//! bridging (sorted left-to-right with ray-cast visibility checks). When two
//! or more hole loops genuinely overlap, falls back to triangulating the outer
//! boundary alone and discarding triangles whose centroid lies inside any
//! hole (openskp#285); the scene builders merge such holes first
//! (`hole_union.rs`).
//!
//! ISC License
//!
//! Copyright (c) 2026, Mapbox
//!
//! Permission to use, copy, modify, and/or distribute this software for any purpose
//! with or without fee is hereby granted, provided that the above copyright notice
//! and this permission notice appear in all copies.
//!
//! THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
//! REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
//! FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
//! INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS
//! OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
//! TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF
//! THIS SOFTWARE.

use crate::model::EntityId;

/// One projected 2D vertex, tagged with the source vertex id.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct EarPoint {
    pub x: f64,
    pub y: f64,
    pub id: EntityId,
}

const NONE: usize = usize::MAX;

#[derive(Clone, Copy)]
struct Node {
    i: usize,
    x: f64,
    y: f64,
    prev: usize,
    next: usize,
    z: u32,
    has_z: bool,
    prev_z: usize,
    next_z: usize,
    steiner: bool,
}

struct Earcut {
    nodes: Vec<Node>,
}

impl Earcut {
    fn new(capacity: usize) -> Self {
        Self {
            nodes: Vec::with_capacity(capacity),
        }
    }

    fn triangulate(&mut self, data: &[f64], hole_indices: &[usize]) -> Vec<usize> {
        self.nodes.clear();
        let has_holes = !hole_indices.is_empty();
        let outer_len = if has_holes {
            hole_indices[0] * 2
        } else {
            data.len()
        };
        let mut outer_node = self.linked_list(data, 0, outer_len, true);
        let mut triangles = Vec::new();
        if outer_node == NONE || self.nodes[outer_node].next == self.nodes[outer_node].prev {
            return triangles;
        }

        let mut min_x = 0.0;
        let mut min_y = 0.0;
        let mut inv_size = 0.0;

        if has_holes {
            outer_node = self.eliminate_holes(data, hole_indices, outer_node);
            if outer_node == NONE {
                return triangles;
            }
        }

        if data.len() > 80 * 2 {
            min_x = data[0];
            min_y = data[1];
            let mut max_x = min_x;
            let mut max_y = min_y;
            let mut idx = 2;
            while idx < outer_len {
                let px = data[idx];
                let py = data[idx + 1];
                if px < min_x {
                    min_x = px;
                }
                if py < min_y {
                    min_y = py;
                }
                if px > max_x {
                    max_x = px;
                }
                if py > max_y {
                    max_y = py;
                }
                idx += 2;
            }
            let span = (max_x - min_x).max(max_y - min_y);
            inv_size = if span != 0.0 && span.is_finite() {
                32767.0 / span
            } else {
                0.0
            };
        }

        self.earcut_linked(outer_node, &mut triangles, min_x, min_y, inv_size, 0);
        triangles
    }

    fn new_node(&mut self, vertex_index: usize, x: f64, y: f64) -> usize {
        let handle = self.nodes.len();
        self.nodes.push(Node {
            i: vertex_index,
            x,
            y,
            prev: NONE,
            next: NONE,
            z: 0,
            has_z: false,
            prev_z: NONE,
            next_z: NONE,
            steiner: false,
        });
        handle
    }

    fn insert_node(&mut self, vertex_index: usize, x: f64, y: f64, last: usize) -> usize {
        let p = self.new_node(vertex_index, x, y);
        if last == NONE {
            self.nodes[p].prev = p;
            self.nodes[p].next = p;
        } else {
            let last_next = self.nodes[last].next;
            self.nodes[p].next = last_next;
            self.nodes[p].prev = last;
            self.nodes[last_next].prev = p;
            self.nodes[last].next = p;
        }
        p
    }

    fn remove_node(&mut self, p: usize) {
        let p_prev = self.nodes[p].prev;
        let p_next = self.nodes[p].next;
        self.nodes[p_next].prev = p_prev;
        self.nodes[p_prev].next = p_next;

        let p_prev_z = self.nodes[p].prev_z;
        let p_next_z = self.nodes[p].next_z;
        if p_prev_z != NONE {
            self.nodes[p_prev_z].next_z = p_next_z;
        }
        if p_next_z != NONE {
            self.nodes[p_next_z].prev_z = p_prev_z;
        }
    }

    fn signed_area(data: &[f64], start: usize, end: usize) -> f64 {
        if end <= start + 1 {
            return 0.0;
        }
        let mut sum = 0.0;
        let mut j = end - 2;
        let mut idx = start;
        while idx < end {
            sum += (data[j] - data[idx]) * (data[idx + 1] + data[j + 1]);
            j = idx;
            idx += 2;
        }
        sum
    }

    fn area(&self, p: usize, q: usize, r: usize) -> f64 {
        (self.nodes[q].y - self.nodes[p].y) * (self.nodes[r].x - self.nodes[q].x)
            - (self.nodes[q].x - self.nodes[p].x) * (self.nodes[r].y - self.nodes[q].y)
    }

    fn equals(&self, p1: usize, p2: usize) -> bool {
        self.nodes[p1].x == self.nodes[p2].x && self.nodes[p1].y == self.nodes[p2].y
    }

    fn sign(v: f64) -> i32 {
        if v > 0.0 {
            1
        } else if v < 0.0 {
            -1
        } else {
            0
        }
    }

    fn on_segment(&self, p: usize, q: usize, r: usize) -> bool {
        self.nodes[q].x <= self.nodes[p].x.max(self.nodes[r].x)
            && self.nodes[q].x >= self.nodes[p].x.min(self.nodes[r].x)
            && self.nodes[q].y <= self.nodes[p].y.max(self.nodes[r].y)
            && self.nodes[q].y >= self.nodes[p].y.min(self.nodes[r].y)
    }

    fn intersects(&self, p1: usize, q1: usize, p2: usize, q2: usize) -> bool {
        let o1 = Self::sign(self.area(p1, q1, p2));
        let o2 = Self::sign(self.area(p1, q1, q2));
        let o3 = Self::sign(self.area(p2, q2, p1));
        let o4 = Self::sign(self.area(p2, q2, q1));
        if o1 != o2 && o3 != o4 {
            return true;
        }
        if o1 == 0 && self.on_segment(p1, p2, q1) {
            return true;
        }
        if o2 == 0 && self.on_segment(p1, q2, q1) {
            return true;
        }
        if o3 == 0 && self.on_segment(p2, p1, q2) {
            return true;
        }
        if o4 == 0 && self.on_segment(p2, q1, q2) {
            return true;
        }
        false
    }

    fn intersects_polygon(&self, a: usize, b: usize) -> bool {
        let mut p = a;
        loop {
            let p_next = self.nodes[p].next;
            if self.nodes[p].i != self.nodes[a].i
                && self.nodes[p_next].i != self.nodes[a].i
                && self.nodes[p].i != self.nodes[b].i
                && self.nodes[p_next].i != self.nodes[b].i
                && self.intersects(p, p_next, a, b)
            {
                return true;
            }
            p = p_next;
            if p == a {
                break;
            }
        }
        false
    }

    fn locally_inside(&self, a: usize, b: usize) -> bool {
        let a_prev = self.nodes[a].prev;
        let a_next = self.nodes[a].next;
        if self.area(a_prev, a, a_next) < 0.0 {
            self.area(a, b, a_next) >= 0.0 && self.area(a, a_prev, b) >= 0.0
        } else {
            self.area(a, b, a_prev) < 0.0 || self.area(a, a_next, b) < 0.0
        }
    }

    fn middle_inside(&self, a: usize, b: usize) -> bool {
        let mut p = a;
        let mut is_inside = false;
        let px = (self.nodes[a].x + self.nodes[b].x) * 0.5;
        let py = (self.nodes[a].y + self.nodes[b].y) * 0.5;
        loop {
            let p_next = self.nodes[p].next;
            if ((self.nodes[p].y > py) != (self.nodes[p_next].y > py))
                && self.nodes[p_next].y != self.nodes[p].y
                && (px
                    < (self.nodes[p_next].x - self.nodes[p].x) * (py - self.nodes[p].y)
                        / (self.nodes[p_next].y - self.nodes[p].y)
                        + self.nodes[p].x)
            {
                is_inside = !is_inside;
            }
            p = p_next;
            if p == a {
                break;
            }
        }
        is_inside
    }

    #[allow(clippy::too_many_arguments)]
    fn point_in_triangle(
        ax: f64,
        ay: f64,
        bx: f64,
        by: f64,
        cx: f64,
        cy: f64,
        px: f64,
        py: f64,
    ) -> bool {
        (cx - px) * (ay - py) >= (ax - px) * (cy - py)
            && (ax - px) * (by - py) >= (bx - px) * (ay - py)
            && (bx - px) * (cy - py) >= (cx - px) * (by - py)
    }

    #[allow(clippy::too_many_arguments)]
    fn point_in_triangle_except_first(
        ax: f64,
        ay: f64,
        bx: f64,
        by: f64,
        cx: f64,
        cy: f64,
        px: f64,
        py: f64,
    ) -> bool {
        !(ax == px && ay == py) && Self::point_in_triangle(ax, ay, bx, by, cx, cy, px, py)
    }

    fn is_valid_diagonal(&self, a: usize, b: usize) -> bool {
        let a_prev = self.nodes[a].prev;
        let a_next = self.nodes[a].next;
        let b_prev = self.nodes[b].prev;
        let b_next = self.nodes[b].next;
        self.nodes[a_next].i != self.nodes[b].i
            && self.nodes[a_prev].i != self.nodes[b].i
            && !self.intersects_polygon(a, b)
            && ((self.locally_inside(a, b)
                && self.locally_inside(b, a)
                && self.middle_inside(a, b)
                && (self.area(a_prev, a, b_prev) != 0.0 || self.area(a, b_prev, b) != 0.0))
                || (self.equals(a, b)
                    && self.area(a_prev, a, a_next) > 0.0
                    && self.area(b_prev, b, b_next) > 0.0))
    }

    fn split_polygon(&mut self, a: usize, b: usize) -> usize {
        let a2 = self.new_node(self.nodes[a].i, self.nodes[a].x, self.nodes[a].y);
        let b2 = self.new_node(self.nodes[b].i, self.nodes[b].x, self.nodes[b].y);
        let an = self.nodes[a].next;
        let bp = self.nodes[b].prev;

        self.nodes[a].next = b;
        self.nodes[b].prev = a;

        self.nodes[a2].next = an;
        self.nodes[an].prev = a2;

        self.nodes[b2].next = a2;
        self.nodes[a2].prev = b2;

        self.nodes[bp].next = b2;
        self.nodes[b2].prev = bp;

        b2
    }

    fn linked_list(&mut self, data: &[f64], start: usize, end: usize, clockwise: bool) -> usize {
        if end <= start + 1 {
            return NONE;
        }
        let mut last = NONE;
        if clockwise == (Self::signed_area(data, start, end) > 0.0) {
            let mut idx = start;
            while idx < end {
                last = self.insert_node(idx / 2, data[idx], data[idx + 1], last);
                idx += 2;
            }
        } else {
            let mut idx = end;
            while idx > start {
                idx -= 2;
                last = self.insert_node(idx / 2, data[idx], data[idx + 1], last);
            }
        }
        if last != NONE && self.equals(last, self.nodes[last].next) {
            self.remove_node(last);
            last = self.nodes[last].next;
        }
        last
    }

    fn filter_points(&mut self, start: usize, end_opt: usize) -> usize {
        if start == NONE {
            return NONE;
        }
        let mut end = if end_opt == NONE { start } else { end_opt };
        let mut p = start;
        loop {
            let mut again = false;
            if !self.nodes[p].steiner
                && (self.equals(p, self.nodes[p].next)
                    || self.area(self.nodes[p].prev, p, self.nodes[p].next) == 0.0)
            {
                self.remove_node(p);
                p = self.nodes[p].prev;
                end = p;
                if p == self.nodes[p].next {
                    break;
                }
                again = true;
            } else {
                p = self.nodes[p].next;
            }
            if !again && p == end {
                break;
            }
        }
        end
    }

    fn z_order(x: f64, y: f64, min_x: f64, min_y: f64, inv_size: f64) -> u32 {
        let sx = ((x - min_x) * inv_size).clamp(0.0, 32767.0);
        let sy = ((y - min_y) * inv_size).clamp(0.0, 32767.0);
        let mut xi = sx as u32;
        let mut yi = sy as u32;

        xi = (xi | (xi << 8)) & 0x00FF_00FF;
        xi = (xi | (xi << 4)) & 0x0F0F_0F0F;
        xi = (xi | (xi << 2)) & 0x3333_3333;
        xi = (xi | (xi << 1)) & 0x5555_5555;

        yi = (yi | (yi << 8)) & 0x00FF_00FF;
        yi = (yi | (yi << 4)) & 0x0F0F_0F0F;
        yi = (yi | (yi << 2)) & 0x3333_3333;
        yi = (yi | (yi << 1)) & 0x5555_5555;

        xi | (yi << 1)
    }

    fn index_curve(&mut self, start: usize, min_x: f64, min_y: f64, inv_size: f64) {
        let mut p = start;
        loop {
            if !self.nodes[p].has_z {
                self.nodes[p].z =
                    Self::z_order(self.nodes[p].x, self.nodes[p].y, min_x, min_y, inv_size);
                self.nodes[p].has_z = true;
            }
            self.nodes[p].prev_z = self.nodes[p].prev;
            self.nodes[p].next_z = self.nodes[p].next;
            p = self.nodes[p].next;
            if p == start {
                break;
            }
        }
        let prev_z = self.nodes[p].prev_z;
        self.nodes[prev_z].next_z = NONE;
        self.nodes[p].prev_z = NONE;
        self.sort_linked(p);
    }

    fn sort_linked(&mut self, mut list: usize) -> usize {
        let mut in_size = 1usize;
        loop {
            let mut p = list;
            list = NONE;
            let mut tail = NONE;
            let mut num_merges = 0usize;

            while p != NONE {
                num_merges += 1;
                let mut q = p;
                let mut p_size = 0usize;
                for _ in 0..in_size {
                    p_size += 1;
                    q = self.nodes[q].next_z;
                    if q == NONE {
                        break;
                    }
                }
                let mut q_size = in_size;

                while p_size > 0 || (q_size > 0 && q != NONE) {
                    let e = if p_size != 0
                        && (q_size == 0 || q == NONE || self.nodes[p].z <= self.nodes[q].z)
                    {
                        let cur = p;
                        p = self.nodes[p].next_z;
                        p_size -= 1;
                        cur
                    } else {
                        let cur = q;
                        q = self.nodes[q].next_z;
                        q_size -= 1;
                        cur
                    };
                    if tail != NONE {
                        self.nodes[tail].next_z = e;
                    } else {
                        list = e;
                    }
                    self.nodes[e].prev_z = tail;
                    tail = e;
                }
                p = q;
            }
            if tail != NONE {
                self.nodes[tail].next_z = NONE;
            }
            in_size *= 2;
            if num_merges <= 1 {
                break;
            }
        }
        list
    }

    fn is_ear(&self, ear: usize) -> bool {
        let a = self.nodes[ear].prev;
        let b = ear;
        let c = self.nodes[ear].next;
        if self.area(a, b, c) >= 0.0 {
            return false;
        }
        let (ax, ay) = (self.nodes[a].x, self.nodes[a].y);
        let (bx, by) = (self.nodes[b].x, self.nodes[b].y);
        let (cx, cy) = (self.nodes[c].x, self.nodes[c].y);
        let x0 = ax.min(bx).min(cx);
        let y0 = ay.min(by).min(cy);
        let x1 = ax.max(bx).max(cx);
        let y1 = ay.max(by).max(cy);

        let mut p = self.nodes[c].next;
        while p != a {
            if self.nodes[p].x >= x0
                && self.nodes[p].x <= x1
                && self.nodes[p].y >= y0
                && self.nodes[p].y <= y1
                && Self::point_in_triangle_except_first(
                    ax,
                    ay,
                    bx,
                    by,
                    cx,
                    cy,
                    self.nodes[p].x,
                    self.nodes[p].y,
                )
                && self.area(self.nodes[p].prev, p, self.nodes[p].next) >= 0.0
            {
                return false;
            }
            p = self.nodes[p].next;
        }
        true
    }

    fn is_ear_hashed(&self, ear: usize, min_x: f64, min_y: f64, inv_size: f64) -> bool {
        let a = self.nodes[ear].prev;
        let b = ear;
        let c = self.nodes[ear].next;
        if self.area(a, b, c) >= 0.0 {
            return false;
        }
        let (ax, ay) = (self.nodes[a].x, self.nodes[a].y);
        let (bx, by) = (self.nodes[b].x, self.nodes[b].y);
        let (cx, cy) = (self.nodes[c].x, self.nodes[c].y);
        let x0 = ax.min(bx).min(cx);
        let y0 = ay.min(by).min(cy);
        let x1 = ax.max(bx).max(cx);
        let y1 = ay.max(by).max(cy);

        let min_z = Self::z_order(x0, y0, min_x, min_y, inv_size);
        let max_z = Self::z_order(x1, y1, min_x, min_y, inv_size);

        let mut p = self.nodes[ear].prev_z;
        let mut n = self.nodes[ear].next_z;

        let blocks = |cand: usize| -> bool {
            self.nodes[cand].x >= x0
                && self.nodes[cand].x <= x1
                && self.nodes[cand].y >= y0
                && self.nodes[cand].y <= y1
                && cand != a
                && cand != c
                && Self::point_in_triangle_except_first(
                    ax,
                    ay,
                    bx,
                    by,
                    cx,
                    cy,
                    self.nodes[cand].x,
                    self.nodes[cand].y,
                )
                && self.area(self.nodes[cand].prev, cand, self.nodes[cand].next) >= 0.0
        };

        while p != NONE && self.nodes[p].z >= min_z && n != NONE && self.nodes[n].z <= max_z {
            if blocks(p) {
                return false;
            }
            p = self.nodes[p].prev_z;
            if blocks(n) {
                return false;
            }
            n = self.nodes[n].next_z;
        }
        while p != NONE && self.nodes[p].z >= min_z {
            if blocks(p) {
                return false;
            }
            p = self.nodes[p].prev_z;
        }
        while n != NONE && self.nodes[n].z <= max_z {
            if blocks(n) {
                return false;
            }
            n = self.nodes[n].next_z;
        }
        true
    }

    fn cure_local_intersections(&mut self, mut start: usize, triangles: &mut Vec<usize>) -> usize {
        let mut p = start;
        loop {
            let a = self.nodes[p].prev;
            let p_next = self.nodes[p].next;
            let b = self.nodes[p_next].next;
            if !self.equals(a, b)
                && self.intersects(a, p, p_next, b)
                && self.locally_inside(a, b)
                && self.locally_inside(b, a)
            {
                triangles.push(self.nodes[a].i);
                triangles.push(self.nodes[p].i);
                triangles.push(self.nodes[b].i);
                self.remove_node(p);
                self.remove_node(p_next);
                p = b;
                start = b;
            }
            p = self.nodes[p].next;
            if p == start {
                break;
            }
        }
        self.filter_points(p, NONE)
    }

    fn split_earcut(
        &mut self,
        start: usize,
        triangles: &mut Vec<usize>,
        min_x: f64,
        min_y: f64,
        inv_size: f64,
    ) {
        let mut a = start;
        loop {
            let mut b = self.nodes[self.nodes[a].next].next;
            while b != self.nodes[a].prev {
                if self.nodes[a].i != self.nodes[b].i && self.is_valid_diagonal(a, b) {
                    let c = self.split_polygon(a, b);
                    let a_next = self.nodes[a].next;
                    let c_next = self.nodes[c].next;
                    let a_filtered = self.filter_points(a, a_next);
                    let c_filtered = self.filter_points(c, c_next);
                    self.earcut_linked(a_filtered, triangles, min_x, min_y, inv_size, 0);
                    self.earcut_linked(c_filtered, triangles, min_x, min_y, inv_size, 0);
                    return;
                }
                b = self.nodes[b].next;
            }
            a = self.nodes[a].next;
            if a == start {
                break;
            }
        }
    }

    fn earcut_linked(
        &mut self,
        mut ear: usize,
        triangles: &mut Vec<usize>,
        min_x: f64,
        min_y: f64,
        inv_size: f64,
        pass: u8,
    ) {
        if ear == NONE {
            return;
        }
        if pass == 0 && inv_size != 0.0 {
            self.index_curve(ear, min_x, min_y, inv_size);
        }

        let mut stop = ear;
        while self.nodes[ear].prev != self.nodes[ear].next {
            let prev = self.nodes[ear].prev;
            let next = self.nodes[ear].next;
            let is_valid = if inv_size != 0.0 {
                self.is_ear_hashed(ear, min_x, min_y, inv_size)
            } else {
                self.is_ear(ear)
            };
            if is_valid {
                triangles.push(self.nodes[prev].i);
                triangles.push(self.nodes[ear].i);
                triangles.push(self.nodes[next].i);
                self.remove_node(ear);
                ear = self.nodes[next].next;
                stop = ear;
                continue;
            }
            ear = next;
            if ear == stop {
                if pass == 0 {
                    let filtered = self.filter_points(ear, NONE);
                    self.earcut_linked(filtered, triangles, min_x, min_y, inv_size, 1);
                } else if pass == 1 {
                    let filtered = self.filter_points(ear, NONE);
                    if filtered != NONE {
                        ear = self.cure_local_intersections(filtered, triangles);
                        self.earcut_linked(ear, triangles, min_x, min_y, inv_size, 2);
                    }
                } else if pass == 2 {
                    self.split_earcut(ear, triangles, min_x, min_y, inv_size);
                }
                break;
            }
        }
    }

    fn get_leftmost(&self, start: usize) -> usize {
        let mut p = start;
        let mut leftmost = start;
        loop {
            if self.nodes[p].x < self.nodes[leftmost].x
                || (self.nodes[p].x == self.nodes[leftmost].x
                    && self.nodes[p].y < self.nodes[leftmost].y)
            {
                leftmost = p;
            }
            p = self.nodes[p].next;
            if p == start {
                break;
            }
        }
        leftmost
    }

    fn sector_contains_sector(&self, m: usize, p: usize) -> bool {
        self.area(self.nodes[m].prev, m, self.nodes[p].prev) < 0.0
            && self.area(self.nodes[p].next, m, self.nodes[m].next) < 0.0
    }

    fn find_hole_bridge(&self, hole: usize, outer_node: usize) -> usize {
        let mut p = outer_node;
        let hx = self.nodes[hole].x;
        let hy = self.nodes[hole].y;
        let mut qx = f64::NEG_INFINITY;
        let mut m = NONE;

        if self.equals(hole, p) {
            return p;
        }
        loop {
            let p_next = self.nodes[p].next;
            if self.equals(hole, p_next) {
                return p_next;
            }
            if hy <= self.nodes[p].y
                && hy >= self.nodes[p_next].y
                && self.nodes[p_next].y != self.nodes[p].y
            {
                let x = self.nodes[p].x
                    + (hy - self.nodes[p].y) * (self.nodes[p_next].x - self.nodes[p].x)
                        / (self.nodes[p_next].y - self.nodes[p].y);
                if x <= hx && x > qx {
                    qx = x;
                    m = if self.nodes[p].x < self.nodes[p_next].x {
                        p
                    } else {
                        p_next
                    };
                    if x == hx {
                        return m;
                    }
                }
            }
            p = p_next;
            if p == outer_node {
                break;
            }
        }

        if m == NONE {
            return NONE;
        }

        let stop = m;
        let mx = self.nodes[m].x;
        let my = self.nodes[m].y;
        let mut tan_min = f64::INFINITY;
        p = m;

        loop {
            if hx >= self.nodes[p].x
                && self.nodes[p].x >= mx
                && hx != self.nodes[p].x
                && Self::point_in_triangle(
                    if hy < my { hx } else { qx },
                    hy,
                    mx,
                    my,
                    if hy < my { qx } else { hx },
                    hy,
                    self.nodes[p].x,
                    self.nodes[p].y,
                )
            {
                let tan_val = (hy - self.nodes[p].y).abs() / (hx - self.nodes[p].x);
                if self.locally_inside(p, hole)
                    && (tan_val < tan_min
                        || (tan_val == tan_min
                            && (self.nodes[p].x > self.nodes[m].x
                                || (self.nodes[p].x == self.nodes[m].x
                                    && self.sector_contains_sector(m, p)))))
                {
                    m = p;
                    tan_min = tan_val;
                }
            }
            p = self.nodes[p].next;
            if p == stop {
                break;
            }
        }

        m
    }

    fn eliminate_hole(&mut self, hole: usize, outer_node: usize) -> usize {
        let bridge = self.find_hole_bridge(hole, outer_node);
        if bridge == NONE {
            return outer_node;
        }
        let bridge_reverse = self.split_polygon(bridge, hole);
        let br_next = self.nodes[bridge_reverse].next;
        self.filter_points(bridge_reverse, br_next);
        let b_next = self.nodes[bridge].next;
        self.filter_points(bridge, b_next)
    }

    fn eliminate_holes(
        &mut self,
        data: &[f64],
        hole_indices: &[usize],
        outer_node: usize,
    ) -> usize {
        let mut queue = Vec::with_capacity(hole_indices.len());
        for (idx, &h_start) in hole_indices.iter().enumerate() {
            let start = h_start * 2;
            let end = if idx + 1 < hole_indices.len() {
                hole_indices[idx + 1] * 2
            } else {
                data.len()
            };
            let list = self.linked_list(data, start, end, false);
            if list == NONE {
                continue;
            }
            if list == self.nodes[list].next {
                self.nodes[list].steiner = true;
            }
            queue.push(self.get_leftmost(list));
        }

        let nodes = &self.nodes;
        let slope_of = |h: usize| -> f64 {
            let nxt = nodes[h].next;
            let dx = nodes[nxt].x - nodes[h].x;
            let dy = nodes[nxt].y - nodes[h].y;
            if dx == 0.0 {
                if dy > 0.0 {
                    f64::INFINITY
                } else if dy < 0.0 {
                    f64::NEG_INFINITY
                } else {
                    0.0
                }
            } else {
                dy / dx
            }
        };

        queue.sort_by(|&a, &b| {
            nodes[a]
                .x
                .total_cmp(&nodes[b].x)
                .then_with(|| nodes[a].y.total_cmp(&nodes[b].y))
                .then_with(|| slope_of(a).total_cmp(&slope_of(b)))
        });

        let mut result = outer_node;
        for hole in queue {
            result = self.eliminate_hole(hole, result);
        }
        result
    }
}

/// Ray-casting point-in-polygon (even-odd rule): true when `(x, y)` lies
/// strictly inside the closed ring.
fn point_in_polygon(x: f64, y: f64, polygon: &[EarPoint]) -> bool {
    let mut inside_result = false;
    let n = polygon.len();
    if n == 0 {
        return false;
    }
    let mut j = n - 1;
    for i in 0..n {
        let (xi, yi) = (polygon[i].x, polygon[i].y);
        let (xj, yj) = (polygon[j].x, polygon[j].y);
        let intersects = ((yi > y) != (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi);
        if intersects {
            inside_result = !inside_result;
        }
        j = i;
    }
    inside_result
}

fn any_vertex_inside(points: &[EarPoint], polygon: &[EarPoint]) -> bool {
    points.iter().any(|p| point_in_polygon(p.x, p.y, polygon))
}

/// True when at least one pair of hole loops (index 1+) shares real area,
/// detected by a vertex of one lying inside the other.
fn holes_overlap(loops: &[Vec<EarPoint>]) -> bool {
    for i in 1..loops.len() {
        for j in (i + 1)..loops.len() {
            if any_vertex_inside(&loops[i], &loops[j]) || any_vertex_inside(&loops[j], &loops[i]) {
                return true;
            }
        }
    }
    false
}

/// Fallback for overlapping holes: triangulate the outer boundary alone and
/// drop every triangle whose centroid lies inside any hole.
fn triangulate_by_filtering_holes(loops: &[Vec<EarPoint>]) -> Vec<[EntityId; 3]> {
    let outer = &loops[0];
    let mut flat_outer = Vec::with_capacity(outer.len() * 2);
    for p in outer {
        flat_outer.push(p.x);
        flat_outer.push(p.y);
    }
    let mut earcut = Earcut::new(outer.len() + 4);
    let tri_indices = earcut.triangulate(&flat_outer, &[]);
    let mut result = Vec::with_capacity(tri_indices.len() / 3);
    for tri in tri_indices.as_chunks::<3>().0 {
        let a = outer[tri[0]];
        let b = outer[tri[1]];
        let c = outer[tri[2]];
        let cx = (a.x + b.x + c.x) / 3.0;
        let cy = (a.y + b.y + c.y) / 3.0;
        let inside_any_hole = loops[1..].iter().any(|hole| point_in_polygon(cx, cy, hole));
        if !inside_any_hole {
            result.push([a.id, b.id, c.id]);
        }
    }
    result
}

/// Triangulates `loops[0]` (outer boundary) minus `loops[1..]` (holes),
/// returning vertex-id triples.
pub fn earcut_2d(loops: Vec<Vec<EarPoint>>) -> Vec<[EntityId; 3]> {
    if loops.is_empty() || loops[0].len() < 3 {
        return Vec::new();
    }
    if loops.len() > 2 && holes_overlap(&loops) {
        return triangulate_by_filtering_holes(&loops);
    }
    earcut_disjoint(&loops)
}

/// [`earcut_2d`] for holes known not to overlap.
pub fn earcut_disjoint(loops: &[Vec<EarPoint>]) -> Vec<[EntityId; 3]> {
    let total_verts: usize = loops.iter().map(Vec::len).sum();
    let mut all_ids = Vec::with_capacity(total_verts);
    let mut flat_coords = Vec::with_capacity(total_verts * 2);
    let mut hole_indices = Vec::with_capacity(loops.len().saturating_sub(1));

    for (l, ring) in loops.iter().enumerate() {
        if l > 0 {
            if ring.is_empty() {
                continue;
            }
            hole_indices.push(all_ids.len());
        }
        for p in ring {
            all_ids.push(p.id);
            flat_coords.push(p.x);
            flat_coords.push(p.y);
        }
    }

    let mut earcut = Earcut::new(total_verts + hole_indices.len() * 2 + 8);
    let tri_indices = earcut.triangulate(&flat_coords, &hole_indices);
    let mut out = Vec::with_capacity(tri_indices.len() / 3);
    for tri in tri_indices.as_chunks::<3>().0 {
        out.push([all_ids[tri[0]], all_ids[tri[1]], all_ids[tri[2]]]);
    }
    out
}
