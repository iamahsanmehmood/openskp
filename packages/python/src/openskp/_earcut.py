"""Dependency-free pure-Python port of Mapbox Earcut polygon triangulation.

Ported from Mapbox's ``earcut`` (https://github.com/mapbox/earcut), mirroring
the dependency-free ports in ``packages/cpp/src/earcut.cpp`` and
``packages/rust/src/earcut.rs``.

Used by :func:`openskp._core.triangulate_face_3d` whenever the compiled
``mapbox_earcut`` extension is not installed (for example in embedded
interpreters such as FreeCAD or environments without prebuilt wheels), so
concave and holed faces still triangulate to their exact area instead of
falling back to a convex-only triangle fan.

ISC License

Copyright (c) 2026, Mapbox

Permission to use, copy, modify, and/or distribute this software for any purpose
with or without fee is hereby granted, provided that the above copyright notice
and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS
OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF
THIS SOFTWARE.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple


class _Node:
    __slots__ = (
        "i",
        "x",
        "y",
        "prev",
        "next",
        "z",
        "prev_z",
        "next_z",
        "steiner",
    )

    def __init__(self, i: int, x: float, y: float) -> None:
        self.i: int = i
        self.x: float = x
        self.y: float = y
        self.prev: _Node = self
        self.next: _Node = self
        self.z: Optional[int] = None
        self.prev_z: Optional[_Node] = None
        self.next_z: Optional[_Node] = None
        self.steiner: bool = False


def _insert_node(i: int, x: float, y: float, last: Optional[_Node]) -> _Node:
    p = _Node(i, x, y)
    if last is None:
        p.prev = p
        p.next = p
    else:
        p.next = last.next
        p.prev = last
        last.next.prev = p
        last.next = p
    return p


def _remove_node(p: _Node) -> None:
    p.next.prev = p.prev
    p.prev.next = p.next
    if p.prev_z is not None:
        p.prev_z.next_z = p.next_z
    if p.next_z is not None:
        p.next_z.prev_z = p.prev_z


def _signed_area(coords: Sequence[Tuple[float, float]], start: int, end: int) -> float:
    if end <= start:
        return 0.0
    total = 0.0
    jx, jy = coords[end - 1]
    for idx in range(start, end):
        ix, iy = coords[idx]
        total += (jx - ix) * (iy + jy)
        jx, jy = ix, iy
    return total


def _area(p: _Node, q: _Node, r: _Node) -> float:
    return (q.y - p.y) * (r.x - q.x) - (q.x - p.x) * (r.y - q.y)


def _equals(p1: _Node, p2: _Node) -> bool:
    return p1.x == p2.x and p1.y == p2.y


def _sign(v: float) -> int:
    return 1 if v > 0.0 else (-1 if v < 0.0 else 0)


def _on_segment(p: _Node, q: _Node, r: _Node) -> bool:
    return (
        q.x <= (p.x if p.x > r.x else r.x)
        and q.x >= (p.x if p.x < r.x else r.x)
        and q.y <= (p.y if p.y > r.y else r.y)
        and q.y >= (p.y if p.y < r.y else r.y)
    )


def _intersects(p1: _Node, q1: _Node, p2: _Node, q2: _Node) -> bool:
    o1 = _sign(_area(p1, q1, p2))
    o2 = _sign(_area(p1, q1, q2))
    o3 = _sign(_area(p2, q2, p1))
    o4 = _sign(_area(p2, q2, q1))
    if o1 != o2 and o3 != o4:
        return True
    if o1 == 0 and _on_segment(p1, p2, q1):
        return True
    if o2 == 0 and _on_segment(p1, q2, q1):
        return True
    if o3 == 0 and _on_segment(p2, p1, q2):
        return True
    if o4 == 0 and _on_segment(p2, q1, q2):
        return True
    return False


def _intersects_polygon(a: _Node, b: _Node) -> bool:
    p = a
    ai = a.i
    bi = b.i
    while True:
        pn = p.next
        if p.i != ai and pn.i != ai and p.i != bi and pn.i != bi and _intersects(p, pn, a, b):
            return True
        p = pn
        if p is a:
            break
    return False


def _locally_inside(a: _Node, b: _Node) -> bool:
    if _area(a.prev, a, a.next) < 0.0:
        return _area(a, b, a.next) >= 0.0 and _area(a, a.prev, b) >= 0.0
    return _area(a, b, a.prev) < 0.0 or _area(a, a.next, b) < 0.0


def _middle_inside(a: _Node, b: _Node) -> bool:
    p = a
    inside = False
    px = (a.x + b.x) * 0.5
    py = (a.y + b.y) * 0.5
    while True:
        pn = p.next
        if ((p.y > py) != (pn.y > py)) and pn.y != p.y and (
            px < (pn.x - p.x) * (py - p.y) / (pn.y - p.y) + p.x
        ):
            inside = not inside
        p = pn
        if p is a:
            break
    return inside


def _point_in_triangle(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float,
    cy: float,
    px: float,
    py: float,
) -> bool:
    return (
        (cx - px) * (ay - py) >= (ax - px) * (cy - py)
        and (ax - px) * (by - py) >= (bx - px) * (ay - py)
        and (bx - px) * (cy - py) >= (cx - px) * (by - py)
    )


def _point_in_triangle_except_first(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float,
    cy: float,
    px: float,
    py: float,
) -> bool:
    return not (ax == px and ay == py) and _point_in_triangle(ax, ay, bx, by, cx, cy, px, py)


def _is_valid_diagonal(a: _Node, b: _Node) -> bool:
    return (
        a.next.i != b.i
        and a.prev.i != b.i
        and not _intersects_polygon(a, b)
        and (
            (
                _locally_inside(a, b)
                and _locally_inside(b, a)
                and _middle_inside(a, b)
                and (_area(a.prev, a, b.prev) != 0.0 or _area(a, b.prev, b) != 0.0)
            )
            or (
                _equals(a, b)
                and _area(a.prev, a, a.next) > 0.0
                and _area(b.prev, b, b.next) > 0.0
            )
        )
    )


def _split_polygon(a: _Node, b: _Node) -> _Node:
    a2 = _Node(a.i, a.x, a.y)
    b2 = _Node(b.i, b.x, b.y)
    an = a.next
    bp = b.prev

    a.next = b
    b.prev = a

    a2.next = an
    an.prev = a2

    b2.next = a2
    a2.prev = b2

    bp.next = b2
    b2.prev = bp

    return b2


def _linked_list(
    coords: Sequence[Tuple[float, float]],
    start: int,
    end: int,
    clockwise: bool,
) -> Optional[_Node]:
    if end <= start:
        return None
    last: Optional[_Node] = None
    if clockwise == (_signed_area(coords, start, end) > 0.0):
        for idx in range(start, end):
            x, y = coords[idx]
            last = _insert_node(idx, x, y, last)
    else:
        for idx in range(end - 1, start - 1, -1):
            x, y = coords[idx]
            last = _insert_node(idx, x, y, last)
    if last is not None and _equals(last, last.next):
        _remove_node(last)
        last = last.next
    return last


def _filter_points(start: Optional[_Node], end: Optional[_Node] = None) -> Optional[_Node]:
    if start is None:
        return None
    if end is None:
        end = start
    p = start
    while True:
        again = False
        if not p.steiner and (_equals(p, p.next) or _area(p.prev, p, p.next) == 0.0):
            _remove_node(p)
            p = end = p.prev
            if p is p.next:
                break
            again = True
        else:
            p = p.next
        if not again and p is end:
            break
    return end


def _z_order(x: float, y: float, min_x: float, min_y: float, inv_size: float) -> int:
    sx = (x - min_x) * inv_size
    sy = (y - min_y) * inv_size
    if not (sx > 0.0):
        xi = 0
    elif sx >= 32767.0:
        xi = 32767
    else:
        xi = int(sx)
    if not (sy > 0.0):
        yi = 0
    elif sy >= 32767.0:
        yi = 32767
    else:
        yi = int(sy)

    xi = (xi | (xi << 8)) & 0x00FF00FF
    xi = (xi | (xi << 4)) & 0x0F0F0F0F
    xi = (xi | (xi << 2)) & 0x33333333
    xi = (xi | (xi << 1)) & 0x55555555

    yi = (yi | (yi << 8)) & 0x00FF00FF
    yi = (yi | (yi << 4)) & 0x0F0F0F0F
    yi = (yi | (yi << 2)) & 0x33333333
    yi = (yi | (yi << 1)) & 0x55555555

    return xi | (yi << 1)


def _sort_linked(head: Optional[_Node]) -> Optional[_Node]:
    in_size = 1
    while True:
        p = head
        head = None
        tail: Optional[_Node] = None
        num_merges = 0

        while p is not None:
            num_merges += 1
            q = p
            p_size = 0
            for _ in range(in_size):
                p_size += 1
                q = q.next_z
                if q is None:
                    break
            q_size = in_size

            while p_size > 0 or (q_size > 0 and q is not None):
                if p_size != 0 and (q_size == 0 or q is None or p.z <= q.z):  # type: ignore[operator,union-attr]
                    e = p
                    p = p.next_z  # type: ignore[union-attr]
                    p_size -= 1
                else:
                    e = q
                    q = q.next_z  # type: ignore[union-attr]
                    q_size -= 1
                if tail is not None:
                    tail.next_z = e
                else:
                    head = e
                e.prev_z = tail  # type: ignore[union-attr]
                tail = e

            p = q

        if tail is not None:
            tail.next_z = None
        in_size *= 2
        if num_merges <= 1:
            break
    return head


def _index_curve(start: _Node, min_x: float, min_y: float, inv_size: float) -> None:
    p = start
    while True:
        if p.z is None:
            p.z = _z_order(p.x, p.y, min_x, min_y, inv_size)
        p.prev_z = p.prev
        p.next_z = p.next
        p = p.next
        if p is start:
            break
    if p.prev_z is not None:
        p.prev_z.next_z = None
    p.prev_z = None
    _sort_linked(p)


def _is_ear(ear: _Node) -> bool:
    a = ear.prev
    b = ear
    c = ear.next
    if _area(a, b, c) >= 0.0:
        return False

    ax, ay = a.x, a.y
    bx, by = b.x, b.y
    cx, cy = c.x, c.y

    x0 = ax if ax < bx else bx
    if cx < x0:
        x0 = cx
    y0 = ay if ay < by else by
    if cy < y0:
        y0 = cy
    x1 = ax if ax > bx else bx
    if cx > x1:
        x1 = cx
    y1 = ay if ay > by else by
    if cy > y1:
        y1 = cy

    p = c.next
    while p is not a:
        if (
            x0 <= p.x <= x1
            and y0 <= p.y <= y1
            and _point_in_triangle_except_first(ax, ay, bx, by, cx, cy, p.x, p.y)
            and _area(p.prev, p, p.next) >= 0.0
        ):
            return False
        p = p.next
    return True


def _is_ear_hashed(ear: _Node, min_x: float, min_y: float, inv_size: float) -> bool:
    a = ear.prev
    b = ear
    c = ear.next
    if _area(a, b, c) >= 0.0:
        return False

    ax, ay = a.x, a.y
    bx, by = b.x, b.y
    cx, cy = c.x, c.y

    x0 = ax if ax < bx else bx
    if cx < x0:
        x0 = cx
    y0 = ay if ay < by else by
    if cy < y0:
        y0 = cy
    x1 = ax if ax > bx else bx
    if cx > x1:
        x1 = cx
    y1 = ay if ay > by else by
    if cy > y1:
        y1 = cy

    min_z = _z_order(x0, y0, min_x, min_y, inv_size)
    max_z = _z_order(x1, y1, min_x, min_y, inv_size)

    p = ear.prev_z
    n = ear.next_z

    while p is not None and p.z >= min_z and n is not None and n.z <= max_z:  # type: ignore[operator]
        if (
            x0 <= p.x <= x1
            and y0 <= p.y <= y1
            and p is not a
            and p is not c
            and _point_in_triangle_except_first(ax, ay, bx, by, cx, cy, p.x, p.y)
            and _area(p.prev, p, p.next) >= 0.0
        ):
            return False
        p = p.prev_z

        if (
            x0 <= n.x <= x1
            and y0 <= n.y <= y1
            and n is not a
            and n is not c
            and _point_in_triangle_except_first(ax, ay, bx, by, cx, cy, n.x, n.y)
            and _area(n.prev, n, n.next) >= 0.0
        ):
            return False
        n = n.next_z

    while p is not None and p.z >= min_z:  # type: ignore[operator]
        if (
            x0 <= p.x <= x1
            and y0 <= p.y <= y1
            and p is not a
            and p is not c
            and _point_in_triangle_except_first(ax, ay, bx, by, cx, cy, p.x, p.y)
            and _area(p.prev, p, p.next) >= 0.0
        ):
            return False
        p = p.prev_z

    while n is not None and n.z <= max_z:  # type: ignore[operator]
        if (
            x0 <= n.x <= x1
            and y0 <= n.y <= y1
            and n is not a
            and n is not c
            and _point_in_triangle_except_first(ax, ay, bx, by, cx, cy, n.x, n.y)
            and _area(n.prev, n, n.next) >= 0.0
        ):
            return False
        n = n.next_z

    return True


def _cure_local_intersections(start: _Node, triangles: List[int]) -> Optional[_Node]:
    p = start
    while True:
        a = p.prev
        p_next = p.next
        b = p_next.next
        if (
            not _equals(a, b)
            and _intersects(a, p, p_next, b)
            and _locally_inside(a, b)
            and _locally_inside(b, a)
        ):
            triangles.append(a.i)
            triangles.append(p.i)
            triangles.append(b.i)
            _remove_node(p)
            _remove_node(p_next)
            p = start = b
        p = p.next
        if p is start:
            break
    return _filter_points(p)


def _split_earcut(
    start: _Node,
    triangles: List[int],
    min_x: float,
    min_y: float,
    inv_size: float,
) -> None:
    a = start
    while True:
        b = a.next.next
        while b is not a.prev:
            if a.i != b.i and _is_valid_diagonal(a, b):
                c = _split_polygon(a, b)
                a_filtered = _filter_points(a, a.next)
                c_filtered = _filter_points(c, c.next)
                _earcut_linked(a_filtered, triangles, min_x, min_y, inv_size, 0)
                _earcut_linked(c_filtered, triangles, min_x, min_y, inv_size, 0)
                return
            b = b.next
        a = a.next
        if a is start:
            break


def _earcut_linked(
    ear: Optional[_Node],
    triangles: List[int],
    min_x: float,
    min_y: float,
    inv_size: float,
    pass_num: int,
) -> None:
    if ear is None:
        return
    if pass_num == 0 and inv_size != 0.0:
        _index_curve(ear, min_x, min_y, inv_size)

    stop = ear
    while ear.prev is not ear.next:
        prev = ear.prev
        nxt = ear.next
        is_ear = _is_ear_hashed(ear, min_x, min_y, inv_size) if inv_size != 0.0 else _is_ear(ear)
        if is_ear:
            triangles.append(prev.i)
            triangles.append(ear.i)
            triangles.append(nxt.i)
            _remove_node(ear)
            ear = nxt.next
            stop = ear
            continue
        ear = nxt
        if ear is stop:
            if pass_num == 0:
                _earcut_linked(_filter_points(ear), triangles, min_x, min_y, inv_size, 1)
            elif pass_num == 1:
                filtered = _filter_points(ear)
                if filtered is not None:
                    ear = _cure_local_intersections(filtered, triangles)
                    _earcut_linked(ear, triangles, min_x, min_y, inv_size, 2)
            elif pass_num == 2:
                _split_earcut(ear, triangles, min_x, min_y, inv_size)
            break


def _get_leftmost(start: _Node) -> _Node:
    p = start
    leftmost = start
    while True:
        if p.x < leftmost.x or (p.x == leftmost.x and p.y < leftmost.y):
            leftmost = p
        p = p.next
        if p is start:
            break
    return leftmost


def _sector_contains_sector(m: _Node, p: _Node) -> bool:
    return _area(m.prev, m, p.prev) < 0.0 and _area(p.next, m, m.next) < 0.0


def _find_hole_bridge(hole: _Node, outer_node: _Node) -> Optional[_Node]:
    p = outer_node
    hx = hole.x
    hy = hole.y
    qx = -math.inf
    m: Optional[_Node] = None

    if _equals(hole, p):
        return p
    while True:
        pn = p.next
        if _equals(hole, pn):
            return pn
        if hy <= p.y and hy >= pn.y and pn.y != p.y:
            x = p.x + (hy - p.y) * (pn.x - p.x) / (pn.y - p.y)
            if x <= hx and x > qx:
                qx = x
                m = p if p.x < pn.x else pn
                if x == hx:
                    return m
        p = pn
        if p is outer_node:
            break

    if m is None:
        return None

    stop = m
    mx = m.x
    my = m.y
    tan_min = math.inf
    p = m

    while True:
        if (
            hx >= p.x >= mx
            and hx != p.x
            and _point_in_triangle(
                hx if hy < my else qx,
                hy,
                mx,
                my,
                qx if hy < my else hx,
                hy,
                p.x,
                p.y,
            )
        ):
            tan_val = abs(hy - p.y) / (hx - p.x)
            if _locally_inside(p, hole) and (
                tan_val < tan_min
                or (
                    tan_val == tan_min
                    and (p.x > m.x or (p.x == m.x and _sector_contains_sector(m, p)))
                )
            ):
                m = p
                tan_min = tan_val
        p = p.next
        if p is stop:
            break

    return m


def _eliminate_hole(hole: _Node, outer_node: _Node) -> Optional[_Node]:
    bridge = _find_hole_bridge(hole, outer_node)
    if bridge is None:
        return outer_node
    bridge_reverse = _split_polygon(bridge, hole)
    _filter_points(bridge_reverse, bridge_reverse.next)
    return _filter_points(bridge, bridge.next)


def _hole_sort_key(h: _Node) -> Tuple[float, float, int, float]:
    dx = h.next.x - h.x
    dy = h.next.y - h.y
    if dx == 0.0:
        slope = math.inf if dy > 0.0 else (-math.inf if dy < 0.0 else 0.0)
    else:
        slope = dy / dx
    if math.isnan(slope):
        return (h.x, h.y, 1, 0.0)
    return (h.x, h.y, 0, slope)


def _eliminate_holes(
    coords: Sequence[Tuple[float, float]],
    hole_indices: Sequence[int],
    outer_node: _Node,
) -> Optional[_Node]:
    queue: List[_Node] = []
    n_holes = len(hole_indices)
    total = len(coords)
    for idx in range(n_holes):
        start = hole_indices[idx]
        end = hole_indices[idx + 1] if idx + 1 < n_holes else total
        ring = _linked_list(coords, start, end, False)
        if ring is None:
            continue
        if ring is ring.next:
            ring.steiner = True
        queue.append(_get_leftmost(ring))

    queue.sort(key=_hole_sort_key)

    result: Optional[_Node] = outer_node
    for hole in queue:
        if result is None:
            return None
        result = _eliminate_hole(hole, result)
    return result


def earcut(
    coords: Sequence[Tuple[float, float]],
    hole_indices: Sequence[int] = (),
) -> List[int]:
    """Triangulate a 2D polygon with optional holes using Mapbox Earcut.

    Args:
        coords: Flat sequence of ``(x, y)`` vertex coordinates. The outer ring
            comes first, followed immediately by each hole ring.
        hole_indices: Start vertex indices into ``coords`` for each hole ring
            (empty when the polygon has no holes).

    Returns:
        Flat list of vertex indices into ``coords``, three per triangle,
        wound counter-clockwise in the 2D coordinate plane.
    """
    n_coords = len(coords)
    if n_coords < 3:
        return []

    has_holes = len(hole_indices) > 0
    outer_len = hole_indices[0] if has_holes else n_coords
    outer_node = _linked_list(coords, 0, outer_len, True)
    triangles: List[int] = []
    if outer_node is None or outer_node.next is outer_node.prev:
        return triangles

    min_x = 0.0
    min_y = 0.0
    inv_size = 0.0

    if has_holes:
        outer_node = _eliminate_holes(coords, hole_indices, outer_node)
        if outer_node is None:
            return triangles

    if n_coords > 80:
        min_x = max_x = coords[0][0]
        min_y = max_y = coords[0][1]
        for idx in range(1, outer_len):
            px, py = coords[idx]
            if px < min_x:
                min_x = px
            elif px > max_x:
                max_x = px
            if py < min_y:
                min_y = py
            elif py > max_y:
                max_y = py
        span = max(max_x - min_x, max_y - min_y)
        inv_size = (32767.0 / span) if (span != 0.0 and math.isfinite(span)) else 0.0

    _earcut_linked(outer_node, triangles, min_x, min_y, inv_size, 0)
    return triangles
