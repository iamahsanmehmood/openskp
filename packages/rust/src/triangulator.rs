//! Face normals and planar-face triangulation (`triangulator.hpp` /
//! `triangulator.cpp`).

use std::collections::BTreeMap;

use crate::earcut::{earcut_2d, earcut_disjoint, EarPoint};
use crate::hole_union::{merge_overlapping_holes, signed_area, MergedHoles};
use crate::model::{EntityId, Vec3, Vertex};

/// Newell's-method unit normal of a polygon, or `None` for fewer than three
/// points or a degenerate (zero-area) polygon.
pub fn compute_face_normal(points: &[Vec3]) -> Option<Vec3> {
    if points.len() < 3 {
        return None;
    }
    let mut normal = [0.0; 3];
    for i in 0..points.len() {
        let current = &points[i];
        let next = &points[(i + 1) % points.len()];
        normal[0] += (current[1] - next[1]) * (current[2] + next[2]);
        normal[1] += (current[2] - next[2]) * (current[0] + next[0]);
        normal[2] += (current[0] - next[0]) * (current[1] + next[1]);
    }
    let length = (normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]).sqrt();
    if !length.is_finite() || length < 1e-12 {
        return None;
    }
    for value in &mut normal {
        *value /= length;
    }
    Some(normal)
}

/// Triangulates a planar face given as vertex-id loops (`loops[0]` the outer
/// boundary, the rest holes) in the plane of `normal`. Returns vertex-id
/// triples; empty when a general-path loop references a vertex missing from
/// `vertices`.
///
/// Holes that overlap each other are cut only roughly: their exact outline
/// needs vertices the face does not have, which this result cannot name. The
/// scene builders add them.
pub fn triangulate_face_3d(
    vertices: &BTreeMap<EntityId, Vertex>,
    loops: &[Vec<EntityId>],
    normal: Vec3,
) -> Vec<[EntityId; 3]> {
    triangulate_with(
        |id| vertices.get(&id).map(|q| [q.x, q.y, q.z]),
        loops,
        normal,
        None,
    )
}

/// Vertices the triangulation of faces with overlapping holes added where the
/// holes cross. Their ids count down from the largest one, far from any a file
/// uses.
#[derive(Default)]
pub(crate) struct AddedVertices(Vec<Vec3>);

impl AddedVertices {
    pub(crate) fn get(&self, id: EntityId) -> Option<Vec3> {
        let index = usize::try_from(EntityId::MAX.checked_sub(id)?).ok()?;
        self.0.get(index).copied()
    }

    fn id_after(&self, count: usize) -> EntityId {
        EntityId::MAX - (self.0.len() + count) as EntityId
    }
}

/// Triangulates a face whose holes were merged. `None` when the triangles do
/// not cover its area, as for a hole that crosses itself or the outer
/// boundary.
fn triangulate_merged(merged: &MergedHoles) -> Option<Vec<[EntityId; 3]>> {
    let mut triangles = Vec::new();
    let mut covered = 0.0;
    for polygon in &merged.polygons {
        let at: BTreeMap<EntityId, [f64; 2]> = polygon
            .iter()
            .flatten()
            .map(|p| (p.id, [p.x, p.y]))
            .collect();
        for triangle in earcut_disjoint(polygon) {
            covered += signed_area(&triangle.map(|id| at[&id])).abs();
            triangles.push(triangle);
        }
    }
    ((covered - merged.area).abs() <= 1e-6 * merged.area).then_some(triangles)
}

/// Whether to split the quad along its 0-2 diagonal. A concave quad whose
/// reflex corner is 1 or 3 has that diagonal outside it: triangles (0,1,2) and
/// (0,2,3) then turn opposite ways and cover more than the face, and the 1-3
/// split covers exactly the face. A self-intersecting or warped quad can fail
/// the turn test with the 1-3 split no better, so 1-3 is taken only when it
/// covers less area.
fn split_quad_along_02(lookup: &impl Fn(EntityId) -> Option<Vec3>, quad: &[EntityId]) -> bool {
    let mut p = [[0.0; 3]; 4];
    for (slot, &id) in p.iter_mut().zip(quad) {
        match lookup(id) {
            Some(v) => *slot = v,
            None => return true,
        }
    }
    // Twice the area vector of triangle (a, b, c).
    let area2 = |a: usize, b: usize, c: usize| {
        let u = [p[b][0] - p[a][0], p[b][1] - p[a][1], p[b][2] - p[a][2]];
        let v = [p[c][0] - p[a][0], p[c][1] - p[a][1], p[c][2] - p[a][2]];
        [
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        ]
    };
    let dot = |a: Vec3, b: Vec3| a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    let (t012, t023) = (area2(0, 1, 2), area2(0, 2, 3));
    if dot(t012, t023) >= 0.0 {
        return true;
    }
    let (t123, t130) = (area2(1, 2, 3), area2(1, 3, 0));
    dot(t123, t123).sqrt() + dot(t130, t130).sqrt()
        >= dot(t012, t012).sqrt() + dot(t023, t023).sqrt()
}

/// [`triangulate_face_3d`] over any vertex lookup (the scene builders read the
/// builder's own `id -> position` map instead of copying it into `Vertex`es).
/// With `added`, overlapping holes are cut as their union, and the vertices
/// that takes go there.
pub(crate) fn triangulate_with(
    lookup: impl Fn(EntityId) -> Option<Vec3>,
    loops: &[Vec<EntityId>],
    mut n: Vec3,
    added: Option<&mut AddedVertices>,
) -> Vec<[EntityId; 3]> {
    if loops.is_empty() {
        return Vec::new();
    }
    if loops.len() == 1 && loops[0].len() == 3 {
        return vec![[loops[0][0], loops[0][1], loops[0][2]]];
    }
    if loops.len() == 1 && loops[0].len() == 4 {
        let q = &loops[0];
        if split_quad_along_02(&lookup, q) {
            return vec![[q[0], q[1], q[2]], [q[0], q[2], q[3]]];
        }
        return vec![[q[1], q[2], q[3]], [q[1], q[3], q[0]]];
    }
    let len = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt();
    if !len.is_finite() || len < 1e-6 {
        n = [0.0, 0.0, 1.0];
    } else {
        for x in &mut n {
            *x /= len;
        }
    }
    let seed: Vec3 = if n[0].abs() < 0.9 {
        [1.0, 0.0, 0.0]
    } else {
        [0.0, 1.0, 0.0]
    };
    let mut u = [
        n[1] * seed[2] - n[2] * seed[1],
        n[2] * seed[0] - n[0] * seed[2],
        n[0] * seed[1] - n[1] * seed[0],
    ];
    let len = (u[0] * u[0] + u[1] * u[1] + u[2] * u[2]).sqrt();
    if len < 1e-12 {
        u = [1.0, 0.0, 0.0];
    } else {
        for x in &mut u {
            *x /= len;
        }
    }
    let v = [
        n[1] * u[2] - n[2] * u[1],
        n[2] * u[0] - n[0] * u[2],
        n[0] * u[1] - n[1] * u[0],
    ];
    let mut projected = Vec::with_capacity(loops.len());
    for lp in loops {
        let mut p = Vec::with_capacity(lp.len());
        for &id in lp {
            let Some(q) = lookup(id) else {
                return Vec::new();
            };
            p.push(EarPoint {
                x: q[0] * u[0] + q[1] * u[1] + q[2] * u[2],
                y: q[0] * v[0] + q[1] * v[1] + q[2] * v[2],
                id,
            });
        }
        projected.push(p);
    }
    if let Some(added) = added {
        let mut count = 0;
        let merged = merge_overlapping_holes(&projected, || {
            count += 1;
            added.id_after(count - 1)
        });
        if let Some(merged) = merged {
            if let Some(triangles) = triangulate_merged(&merged) {
                // Back to 3D on the plane of the outer boundary.
                let origin = lookup(loops[0][0]).unwrap_or_default();
                let d = origin[0] * n[0] + origin[1] * n[1] + origin[2] * n[2];
                added.0.extend(
                    merged
                        .new_points
                        .iter()
                        .map(|(_, [x, y])| [0, 1, 2].map(|k| x * u[k] + y * v[k] + d * n[k])),
                );
                return triangles;
            }
        }
    }
    let triangles = earcut_2d(projected);
    if !triangles.is_empty() {
        return triangles;
    }
    // Fan triangulation fallback for outer loop when earcut yields no triangles
    // (e.g. degenerate or self-touching polygons), matching Python's _core.py.
    let outer = &loops[0];
    if outer.len() < 3 {
        return Vec::new();
    }
    (1..outer.len() - 1)
        .map(|i| [outer[0], outer[i], outer[i + 1]])
        .collect()
}
