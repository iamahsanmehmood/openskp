//! Merges the overlapping holes of a face into the boundary of their union
//! (openskp#285), the job Shapely does for the Python port.
//!
//! Earcut needs simple, disjoint hole rings, but a file can hold two hole
//! loops that share real area, such as a slot recorded as two full circles.

use std::collections::BTreeMap;

use crate::earcut::EarPoint;
use crate::model::EntityId;

type Point = [f64; 2];

/// A face with overlapping holes, cut into polygons earcut can take.
pub struct MergedHoles {
    /// Each polygon's outer ring, then its holes. The first one has the face's
    /// own boundary; any other is an island that the merged holes surround.
    pub polygons: Vec<Vec<Vec<EarPoint>>>,
    /// Where the holes cross each other: vertices the file does not have,
    /// under the ids [`merge_overlapping_holes`] got from its `new_id`.
    pub new_points: Vec<(EntityId, Point)>,
    /// The face's area without its holes.
    pub area: f64,
}

/// Twice the signed area of triangle `a`, `b`, `c`.
fn cross(a: Point, b: Point, c: Point) -> f64 {
    (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

/// Signed area, positive when counter-clockwise. Relative to the first point,
/// so that a face far from the origin keeps its precision.
pub fn signed_area(points: &[Point]) -> f64 {
    let Some(&o) = points.first() else {
        return 0.0;
    };
    points.windows(2).map(|w| cross(o, w[0], w[1])).sum::<f64>() / 2.0
}

/// Even-odd test: whether `p` is inside `ring`.
fn contains(ring: &[Point], p: Point) -> bool {
    let mut inside = false;
    for (i, a) in ring.iter().enumerate() {
        let b = ring[(i + 1) % ring.len()];
        if (a[1] > p[1]) != (b[1] > p[1])
            && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]
        {
            inside = !inside;
        }
    }
    inside
}

/// The points of all rings and their crossings. Points closer than `eps` are
/// one point.
struct Points {
    eps: f64,
    at: Vec<Point>,
}

impl Points {
    fn add(&mut self, p: Point) -> usize {
        let found = self
            .at
            .iter()
            .position(|q| (q[0] - p[0]).hypot(q[1] - p[1]) <= self.eps);
        found.unwrap_or_else(|| {
            self.at.push(p);
            self.at.len() - 1
        })
    }

    /// The points on segment `a`-`b`, from `a` to `b`, both included.
    fn along(&self, a: usize, b: usize) -> Vec<usize> {
        let (p, q) = (self.at[a], self.at[b]);
        let d = [q[0] - p[0], q[1] - p[1]];
        let length = d[0].hypot(d[1]);
        let mut on: Vec<(f64, usize)> = Vec::new();
        for (i, r) in self.at.iter().enumerate() {
            if i == a || i == b {
                continue;
            }
            let t = ((r[0] - p[0]) * d[0] + (r[1] - p[1]) * d[1]) / length;
            if t > 0.0 && t < length && (cross(p, q, *r) / length).abs() <= self.eps {
                on.push((t, i));
            }
        }
        on.sort_by(|x, y| x.0.total_cmp(&y.0));
        let mut out = vec![a];
        out.extend(on.into_iter().map(|(_, i)| i));
        out.push(b);
        out
    }

    fn ring(&self, ring: &[usize]) -> Vec<Point> {
        ring.iter().map(|&i| self.at[i]).collect()
    }
}

/// Where segments `a`-`b` and `c`-`d` cross, if they are not parallel.
fn crossing(a: Point, b: Point, c: Point, d: Point) -> Option<Point> {
    let (u, v) = ([b[0] - a[0], b[1] - a[1]], [d[0] - c[0], d[1] - c[1]]);
    let det = u[0] * v[1] - u[1] * v[0];
    if det.abs() <= 1e-12 * u[0].hypot(u[1]) * v[0].hypot(v[1]) {
        return None;
    }
    let w = [c[0] - a[0], c[1] - a[1]];
    let t = (w[0] * v[1] - w[1] * v[0]) / det;
    let s = (w[0] * u[1] - w[1] * u[0]) / det;
    ((0.0..=1.0).contains(&t) && (0.0..=1.0).contains(&s))
        .then(|| [a[0] + t * u[0], a[1] + t * u[1]])
}

/// Boundary loops of the union of counter-clockwise `rings`: outer boundaries
/// counter-clockwise, islands clockwise. `None` if a loop does not close.
fn union_loops(points: &mut Points, rings: &[Vec<usize>]) -> Option<Vec<Vec<usize>>> {
    let edges = |ring: &[usize]| -> Vec<(usize, usize)> {
        (0..ring.len())
            .map(|i| (ring[i], ring[(i + 1) % ring.len()]))
            .collect()
    };
    let ring_edges: Vec<_> = rings.iter().map(|r| edges(r)).collect();
    for (i, first) in ring_edges.iter().enumerate() {
        for second in &ring_edges[i + 1..] {
            for &(a, b) in first {
                for &(c, d) in second {
                    let [a, b, c, d] = [a, b, c, d].map(|k| points.at[k]);
                    if let Some(p) = crossing(a, b, c, d) {
                        points.add(p);
                    }
                }
            }
        }
    }

    // Every ring cut at every point on it: piece -> the rings it belongs to.
    let mut pieces: BTreeMap<(usize, usize), Vec<usize>> = BTreeMap::new();
    for (r, ring) in ring_edges.iter().enumerate() {
        for &(a, b) in ring {
            for w in points.along(a, b).windows(2) {
                pieces.entry((w[0], w[1])).or_default().push(r);
            }
        }
    }
    // A piece bounds the union unless another ring has it inside, or has the
    // same piece with its own area on the other side.
    let outlines: Vec<Vec<Point>> = rings.iter().map(|r| points.ring(r)).collect();
    let mut next: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
    for (&(a, b), on) in &pieces {
        if pieces.contains_key(&(b, a)) {
            continue;
        }
        let (p, q) = (points.at[a], points.at[b]);
        let middle = [(p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0];
        let covered =
            |(r, outline): (usize, &Vec<Point>)| !on.contains(&r) && contains(outline, middle);
        if !outlines.iter().enumerate().any(covered) {
            next.entry(a).or_default().push(b);
        }
    }

    let mut loops = Vec::new();
    while let Some((&start, _)) = next.iter().find(|(_, to)| !to.is_empty()) {
        let mut ring = vec![start];
        let mut from = start;
        let mut at = next.get_mut(&start)?.pop()?;
        while at != start {
            ring.push(at);
            // Where loops touch, the sharpest left turn stays on the same one.
            let (p, q) = (points.at[from], points.at[at]);
            let turn = |&to: &usize| {
                let r = points.at[to];
                let (u, v) = ([q[0] - p[0], q[1] - p[1]], [r[0] - q[0], r[1] - q[1]]);
                (u[0] * v[1] - u[1] * v[0]).atan2(u[0] * v[0] + u[1] * v[1])
            };
            let choices = next.get_mut(&at)?;
            let best = (0..choices.len())
                .max_by(|&i, &j| turn(&choices[i]).total_cmp(&turn(&choices[j])))?;
            from = at;
            at = choices.swap_remove(best);
        }
        loops.push(ring);
    }
    Some(loops)
}

/// Replaces the holes of `loops` (`loops[0]` is the outer boundary) by their
/// union. `None` when no two holes share real area; a shared edge or point is
/// not an overlap.
pub fn merge_overlapping_holes(
    loops: &[Vec<EarPoint>],
    mut new_id: impl FnMut() -> EntityId,
) -> Option<MergedHoles> {
    if loops.len() < 3 {
        return None;
    }
    let bounds: Vec<[f64; 4]> = loops
        .iter()
        .map(|ring| {
            ring.iter().fold(
                [f64::MAX, f64::MAX, f64::MIN, f64::MIN],
                |[x0, y0, x1, y1], p| [x0.min(p.x), y0.min(p.y), x1.max(p.x), y1.max(p.y)],
            )
        })
        .collect();
    let apart =
        |a: &[f64; 4], b: &[f64; 4]| a[2] <= b[0] || b[2] <= a[0] || a[3] <= b[1] || b[3] <= a[1];
    let holes = &bounds[1..];
    if holes
        .iter()
        .enumerate()
        .all(|(i, a)| holes[i + 1..].iter().all(|b| apart(a, b)))
    {
        return None;
    }

    let size = (bounds[0][2] - bounds[0][0]).max(bounds[0][3] - bounds[0][1]);
    let mut points = Points {
        eps: size * 1e-9,
        at: Vec::new(),
    };
    let mut ids: BTreeMap<usize, EntityId> = BTreeMap::new();
    let mut rings: Vec<Vec<usize>> = Vec::new();
    let (mut smallest, mut total) = (f64::MAX, 0.0);
    for hole in &loops[1..] {
        let mut ring: Vec<usize> = Vec::with_capacity(hole.len());
        for p in hole {
            let i = points.add([p.x, p.y]);
            ids.entry(i).or_insert(p.id);
            if ring.last() != Some(&i) {
                ring.push(i);
            }
        }
        if ring.len() > 1 && ring.first() == ring.last() {
            ring.pop();
        }
        let area = signed_area(&points.ring(&ring));
        if ring.len() < 3 || area == 0.0 {
            continue;
        }
        if area < 0.0 {
            ring.reverse();
        }
        smallest = smallest.min(area.abs());
        total += area.abs();
        rings.push(ring);
    }
    let merged = union_loops(&mut points, &rings)?;
    let areas: Vec<f64> = merged
        .iter()
        .map(|ring| signed_area(&points.ring(ring)))
        .collect();
    let union_area: f64 = areas.iter().sum();
    // The thresholds of the Python port.
    let shared = total - union_area;
    if shared <= 1e-9 || shared <= smallest * 1e-6 {
        return None;
    }

    let mut new_points = Vec::new();
    let mut polygons = vec![vec![loops[0].clone()]];
    let mut outlines: Vec<Vec<Point>> = vec![Vec::new()];
    let mut ring_of = |ring: &[usize]| -> Vec<EarPoint> {
        ring.iter()
            .map(|&i| {
                let [x, y] = points.at[i];
                let id = *ids.entry(i).or_insert_with(|| {
                    let id = new_id();
                    new_points.push((id, [x, y]));
                    id
                });
                EarPoint { x, y, id }
            })
            .collect()
    };
    for (ring, _) in merged.iter().zip(&areas).filter(|(_, &a)| a < 0.0) {
        polygons.push(vec![ring_of(ring)]);
        outlines.push(points.ring(ring));
    }
    for (ring, _) in merged.iter().zip(&areas).filter(|(_, &a)| a > 0.0) {
        // A hole of an island belongs to the smallest island around it.
        let (p, q) = (points.at[ring[0]], points.at[ring[1]]);
        let middle = [(p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0];
        let home = (1..outlines.len())
            .filter(|&k| contains(&outlines[k], middle))
            .min_by(|&i, &j| {
                let area = |k: usize| signed_area(&outlines[k]).abs();
                area(i).total_cmp(&area(j))
            })
            .unwrap_or(0);
        polygons[home].push(ring_of(ring));
    }
    let outer: Vec<Point> = loops[0].iter().map(|p| [p.x, p.y]).collect();
    Some(MergedHoles {
        polygons,
        new_points,
        area: signed_area(&outer).abs() - union_area,
    })
}
