//! VFF geometry, layer, material-id and definition collection
//! (`geometry.cpp`).

use std::collections::BTreeMap;

use super::bytes::{
    is_container, parse_flat, parse_varint, read_f64, read_i32, read_u32, u32_at, MAX_TLV_DEPTH,
};
use super::{
    guid_from_windows_bytes, hex_upper, projection_direction, text, Error, FaceLoops,
    GeometryBuilder, RawArcFrame, RawDefinition, RawFace, RawFaceAttrs, RawFaceUv, RawInstance,
    Result, Tag, TlvNode,
};
use crate::model::{
    stringify_attr_dict, CoEdge, ConstructionLine, ConstructionPoint, EntityId, ParsedAttrDict,
    ParsedAttrDictionaries, ParsedAttribute, SectionPlane, Vec3,
};

// ── TLV views: parsed nodes and zero-copy spans ────────────────────────
//
// A VFF definition record (`7C15`) with tens of thousands of faces expands
// to hundreds of thousands of `TlvNode`s when materialised as a tree: every
// face normal, loop and co-edge is a 72-byte node with its own payload
// `Vec`. The collectors below are generic over [`TlvView`] so one
// implementation reads a record either as a parsed tree (`&TlvNode`) or in
// place as a [`SpanNode`] over the model.dat buffer, which allocates nothing.

/// A TLV record, viewed either as a node of a parsed [`TlvNode`] tree or as
/// an in-place span of the model.dat buffer.
pub(crate) trait TlvView<'a>: Copy {
    type Children: Iterator<Item = Self>;

    fn tag(self) -> Tag;
    /// The record's payload; empty for a container whose payload is its
    /// children (a parsed container node is left with an empty payload too).
    fn payload(self) -> &'a [u8];
    /// The record's offset in its source buffer.
    fn offset(self) -> u64;
    /// The record's direct children. Spans fail once a container with a
    /// non-empty payload sits at `MAX_TLV_DEPTH`, the point at which
    /// `parse_tlv_recursive` refuses to recurse.
    fn children(self) -> Result<Self::Children>;
}

impl<'a> TlvView<'a> for &'a TlvNode {
    type Children = std::slice::Iter<'a, TlvNode>;

    fn tag(self) -> Tag {
        self.tag
    }

    fn payload(self) -> &'a [u8] {
        &self.payload
    }

    fn offset(self) -> u64 {
        self.offset
    }

    fn children(self) -> Result<Self::Children> {
        Ok(self.children.iter())
    }
}

const SPAN_DEPTH_ERROR: &str = "TLV nesting depth exceeds maximum allowed limit (64)";

/// One TLV record read in place from the model.dat buffer.
#[derive(Clone, Copy)]
pub(crate) struct SpanNode<'a> {
    d: &'a [u8],
    tag: Tag,
    start: usize,
    end: usize,
    container: bool,
    depth: usize,
}

impl<'a> SpanNode<'a> {
    /// The record whose 6-byte header starts at `offset`; a top-level record
    /// sits at depth 0, like the sibling lists `parse_tlv_recursive` reads.
    /// Every bound is checked so a truncated or overflowing length cannot
    /// index out of the buffer (including on 32-bit wasm32).
    pub(crate) fn try_new(d: &'a [u8], offset: usize, size: usize, depth: usize) -> Result<Self> {
        let header_end = offset
            .checked_add(6)
            .ok_or_else(|| Error::out_of_range("TLV record header offset overflows"))?;
        let end = header_end
            .checked_add(size)
            .ok_or_else(|| Error::out_of_range("TLV record length overflows"))?;
        if end > d.len() || header_end > d.len() {
            return Err(Error::out_of_range("TLV record exceeds buffer"));
        }
        let (b0, b1) = (d[offset], d[offset + 1]);
        Ok(Self {
            d,
            tag: Tag::from_bytes(b0, b1),
            start: header_end,
            end,
            container: is_container(b0, b1),
            depth,
        })
    }
}

pub(crate) struct SpanChildren<'a> {
    d: &'a [u8],
    p: usize,
    z: usize,
    depth: usize,
}

impl<'a> Iterator for SpanChildren<'a> {
    type Item = SpanNode<'a>;

    fn next(&mut self) -> Option<SpanNode<'a>> {
        if self.z - self.p < 6 {
            return None;
        }
        let n = u32_at(self.d, self.p + 2) as usize;
        if n > self.z - self.p - 6 {
            return None;
        }
        let Some(node) = SpanNode::try_new(self.d, self.p, n, self.depth).ok() else {
            self.p = self.z;
            return None;
        };
        self.p += 6 + n;
        Some(node)
    }
}

impl<'a> TlvView<'a> for SpanNode<'a> {
    type Children = SpanChildren<'a>;

    fn tag(self) -> Tag {
        self.tag
    }

    fn payload(self) -> &'a [u8] {
        if self.container {
            &[]
        } else {
            &self.d[self.start..self.end]
        }
    }

    fn offset(self) -> u64 {
        (self.start - 6) as u64
    }

    fn children(self) -> Result<Self::Children> {
        if !self.container || self.end <= self.start {
            return Ok(SpanChildren {
                d: &[],
                p: 0,
                z: 0,
                depth: 0,
            });
        }
        if self.depth >= MAX_TLV_DEPTH {
            return Err(Error::out_of_range(SPAN_DEPTH_ERROR));
        }
        Ok(SpanChildren {
            d: self.d,
            p: self.start,
            z: self.end,
            depth: self.depth + 1,
        })
    }
}

/// Depth-first search for the first record tagged `t` among `nodes` and
/// their descendants.
pub(crate) fn find_node<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    t: &str,
) -> Result<Option<N>> {
    for n in nodes {
        if n.tag() == t {
            return Ok(Some(n));
        }
        if let Some(r) = find_node(n.children()?, t)? {
            return Ok(Some(r));
        }
    }
    Ok(None)
}

/// Every record tagged `t` among `nodes` and their descendants, depth-first.
fn find_all<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    t: &str,
    out: &mut Vec<N>,
) -> Result<()> {
    for n in nodes {
        if n.tag() == t {
            out.push(n);
        }
        find_all(n.children()?, t, out)?;
    }
    Ok(())
}

fn varint_all(p: &[u8]) -> Result<u64> {
    parse_varint(p, 0, p.len())
}

/// A guide's layer id (as text, `""` when absent) and hidden flag. Guides
/// (6942 / 6C42) wrap the usual drawing-element base in 6842: its D007
/// container holds D307 (display flags, base 0x06, +0x01 hidden) and D207
/// (layer entity id), the same leaves edges/faces/instances carry.
fn guide_drawbase<'a, N: TlvView<'a>>(e: N) -> Result<(String, bool)> {
    let hidden = find_node(e.children()?, "D307")?
        .and_then(|f| f.payload().first().copied())
        .is_some_and(|flags| flags & 0x01 != 0);
    let layer = match find_node(e.children()?, "D207")? {
        Some(l) if !l.payload().is_empty() => varint_all(l.payload())?.to_string(),
        _ => String::new(),
    };
    Ok((layer, hidden))
}

/// A guide's named dictionaries: 6842 > D007 > DC05, as on edges, faces and
/// instances.
fn guide_attribute_dictionaries<'a, N: TlvView<'a>>(e: N) -> Result<ParsedAttrDictionaries> {
    let mut out = ParsedAttrDictionaries::new();
    if let Some(base) = find_node(e.children()?, "D007")? {
        for x in base.children()?.filter(|x| x.tag() == "DC05") {
            extract_attribute_dictionaries(x.payload(), &mut out);
        }
    }
    Ok(out)
}

/// The record's entity id: a direct DE05 child, a DC05 child wrapping a DE05,
/// or (failing both) the first one found deeper down.
pub(crate) fn entity_id<'a, N: TlvView<'a>>(n: N) -> Result<Option<EntityId>> {
    for c in n.children()? {
        let p = c.payload();
        if c.tag() == "DE05" && !p.is_empty() {
            return Ok(Some(varint_all(p)? as EntityId));
        }
        if c.tag() == "DC05" && p.len() >= 6 && p[0] == 0xde && p[1] == 5 {
            let z = read_u32(p, 2)? as usize;
            if z <= p.len() - 6 {
                return Ok(Some(parse_varint(p, 6, z)? as EntityId));
            }
        }
    }
    for c in n.children()? {
        if let Some(v) = entity_id(c)? {
            return Ok(Some(v));
        }
    }
    Ok(None)
}

fn dc_id(p: &[u8]) -> Result<EntityId> {
    if p.len() >= 6 && p[0] == 0xde && p[1] == 5 {
        let z = read_u32(p, 2)? as usize;
        if z <= p.len() - 6 {
            return Ok(parse_varint(p, 6, z)? as EntityId);
        }
    }
    Ok(varint_all(p)? as EntityId)
}

fn flat_find<'a>(s: &[(Tag, &'a [u8])], t: &str) -> Option<&'a [u8]> {
    s.iter().find(|(tag, _)| *tag == t).map(|(_, p)| *p)
}

/// One side's texture placement.
#[derive(Default)]
struct UvSide {
    transform: Option<[f64; 9]>,
    projected: bool,
    projection: Option<Vec3>,
}

/// Front/back texture placement from a face's DC05 payload:
/// DD05 > B136 > B236 > 1027 > (1127 front | 1227 back) > 1327, holding 1427
/// (u32 flags, bit 1 = projected), 1527 (the 3x3 transform, 9 f64) and 1627
/// (the projection direction, 3 f64).
fn uv(p: &[u8]) -> (UvSide, UvSide) {
    let chain = || -> Option<&[u8]> {
        let mut q = flat_find(&parse_flat(p), "DD05")?;
        for t in ["B136", "B236", "1027"] {
            q = flat_find(&parse_flat(q), t)?;
        }
        Some(q)
    };
    let Some(sides) = chain() else {
        return Default::default();
    };
    fn floats<const N: usize>(x: &[u8]) -> Option<[f64; N]> {
        if x.len() != N * 8 {
            return None;
        }
        let mut m = [0.0; N];
        for (i, v) in m.iter_mut().enumerate() {
            *v = read_f64(x, i * 8).ok()?;
        }
        Some(m)
    }
    let sides = parse_flat(sides);
    let side = |t: &str| -> Option<UvSide> {
        let x = flat_find(&sides, t)?;
        let fields = parse_flat(flat_find(&parse_flat(x), "1327")?);
        let projected = flat_find(&fields, "1427")
            .filter(|f| f.len() >= 4)
            .is_some_and(|f| u32_at(f, 0) & 2 != 0);
        Some(UvSide {
            transform: flat_find(&fields, "1527").and_then(floats),
            projected,
            projection: flat_find(&fields, "1627")
                .filter(|_| projected)
                .and_then(floats)
                .and_then(projection_direction),
        })
    };
    (
        side("1127").unwrap_or_default(),
        side("1227").unwrap_or_default(),
    )
}

/// (tag, payload start, payload end) for one flat level of `p[a..z]`, without
/// recursing - used to walk a dictionary's siblings (its entries container is
/// a SIBLING of its B436 name node, not a child).
fn parse_flat_spans(p: &[u8], mut a: usize, z: usize) -> Vec<(Tag, usize, usize)> {
    let mut out = Vec::new();
    while a + 6 <= z {
        let n = u32_at(p, a + 2) as usize;
        if n > z - a - 6 {
            break;
        }
        out.push((Tag::from_bytes(p[a], p[a + 1]), a + 6, a + 6 + n));
        a += 6 + n;
    }
    out
}

// Tags worth descending into when walking attribute data (mirrors Python's
// _PROP_CONTAINER_TAGS exactly) - anything else's payload is raw data, never
// more nested TLV structure.
fn is_prop_container_tag(t: &Tag) -> bool {
    [
        "DD05", "B536", "B136", "B236", "B336", "B036", "A438", "AE38",
    ]
    .iter()
    .any(|c| t == c)
}

// A438 wraps exactly one attribute value: its payload holds a single nested
// span whose OWN tag says the real type (AD38 string, A938 Float / AF38
// Length double, A738 int32, B438/B538 a 3xf64 point/vector, AE38 a nested
// array, AA38 a one-byte boolean - what a SketchUp 2024 file stores for
// `set_attribute(..., true)` - and AC38 a time, u32 Unix seconds). An A438
// with no children or an unrecognized value tag is Null - a real, present
// key, not a missing key.
fn decode_a438_value(p: &[u8], a: usize, z: usize, depth: usize) -> ParsedAttribute {
    if depth > MAX_TLV_DEPTH {
        return ParsedAttribute::Null;
    }
    let spans = parse_flat_spans(p, a, z);
    let Some(&(tag, sa, sz)) = spans.first() else {
        return ParsedAttribute::Null;
    };
    let n = sz - sa;
    let f = |o: usize| read_f64(p, o).unwrap_or(0.0);
    if tag == "AD38" {
        return ParsedAttribute::String(text(&p[sa..sz]));
    }
    if tag == "AA38" && n == 1 {
        return ParsedAttribute::Boolean(p[sa] != 0);
    }
    if tag == "AF38" && n == 8 {
        return ParsedAttribute::Length(f(sa));
    }
    if tag == "A938" && n == 8 {
        return ParsedAttribute::Float(f(sa));
    }
    if tag == "A738" && n == 4 {
        return ParsedAttribute::Integer(i64::from(read_i32(p, sa).unwrap_or(0)));
    }
    if tag == "AC38" && n == 4 {
        return ParsedAttribute::Time(i64::from(read_u32(p, sa).unwrap_or(0)));
    }
    if tag == "B438" && n == 24 {
        return ParsedAttribute::Point3d([f(sa), f(sa + 8), f(sa + 16)]);
    }
    if tag == "B538" && n == 24 {
        return ParsedAttribute::Vector3d([f(sa), f(sa + 8), f(sa + 16)]);
    }
    if tag == "AE38" {
        let items = parse_flat_spans(p, sa, sz)
            .into_iter()
            .filter(|(t, _, _)| *t == "A438")
            .map(|(_, ca, cz)| decode_a438_value(p, ca, cz, depth + 1))
            .collect();
        return ParsedAttribute::Array(items);
    }
    ParsedAttribute::Null
}

fn extract_entries(p: &[u8], a: usize, z: usize, entries: &mut ParsedAttrDict, depth: usize) {
    if depth > MAX_TLV_DEPTH {
        return;
    }
    let mut key: Option<String> = None;
    for (tag, sa, sz) in parse_flat_spans(p, a, z) {
        if tag == "B636" {
            key = Some(text(&p[sa..sz]));
        } else if tag == "A438" {
            if let Some(k) = key.take() {
                entries.insert(k, decode_a438_value(p, sa, sz, depth + 1));
            }
        } else if is_prop_container_tag(&tag) {
            extract_entries(p, sa, sz, entries, depth + 1);
        }
    }
}

fn walk_dicts(p: &[u8], a: usize, z: usize, out: &mut ParsedAttrDictionaries, depth: usize) {
    if depth > MAX_TLV_DEPTH {
        return;
    }
    let here = parse_flat_spans(p, a, z);
    for (i, &(tag, sa, sz)) in here.iter().enumerate() {
        if tag == "B436" {
            let name = text(&p[sa..sz]);
            let mut entries = ParsedAttrDict::new();
            if let Some(&(_, ea, ez)) = here.get(i + 1) {
                extract_entries(p, ea, ez, &mut entries, depth + 1);
            }
            out.insert(name, entries);
        } else if is_prop_container_tag(&tag) {
            walk_dicts(p, sa, sz, out, depth + 1);
        }
    }
}

/// Every attribute dictionary in a DC05 payload, keyed by the dictionary's own
/// declared name (B436). Each dictionary is a B436 name node immediately
/// followed by a sibling entries container (typically B536) holding B636 key /
/// A438 value pairs; B436 can occur at any depth reachable through container
/// tags, so both walks recurse into every container-tagged node.
pub fn extract_attribute_dictionaries(p: &[u8], out: &mut ParsedAttrDictionaries) {
    walk_dicts(p, 0, p.len(), out, 0);
}

fn vec3_at(p: &[u8], o: usize) -> Result<[f64; 3]> {
    Ok([read_f64(p, o)?, read_f64(p, o + 8)?, read_f64(p, o + 16)?])
}

/// Collects vertices, edges, curves, faces, instances and construction
/// geometry from a list of records into `b`, descending into any other record
/// with children. Generic over [`TlvView`], so the same collector serves
/// both the parsed tree and zero-copy model spans.
pub fn collect_geometry<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    b: &mut GeometryBuilder,
) -> Result<()> {
    for e in nodes {
        let tag = e.tag();
        if tag == "C409" {
            let id = entity_id(e)?;
            if let (Some(id), Some(p)) = (id, find_node(e.children()?, "C509")?) {
                let pp = p.payload();
                if pp.len() >= 24 {
                    b.vertices.insert(id, vec3_at(pp, 0)?);
                }
            }
        } else if tag == "B80B" {
            let Some(id) = entity_id(e)? else { continue };
            let x = find_node(e.children()?, "B90B")?;
            let y = find_node(e.children()?, "BA0B")?;
            let mut a = None;
            let mut c = None;
            if let Some(x) = x.filter(|x| !x.payload().is_empty()) {
                a = Some(varint_all(x.payload())? as EntityId);
            }
            if let Some(y) = y.filter(|y| !y.payload().is_empty()) {
                c = Some(varint_all(y.payload())? as EntityId);
            }
            b.edges.insert(id, (a, c));
            for z in e.children()?.filter(|z| z.tag() == "D007") {
                for w in z.children()? {
                    if w.tag() == "D307" && !w.payload().is_empty() {
                        b.edge_flags.insert(id, i32::from(w.payload()[0]));
                    } else if w.tag() == "D207" && !w.payload().is_empty() {
                        // D207 = layer id, the same tag faces and instances
                        // carry (Python port's edge_layers).
                        b.edge_layers
                            .insert(id, varint_all(w.payload())? as EntityId);
                    }
                }
            }
            // BB0B = the parent Curve's entity id (Edge#curve).
            if let Some(bb) = find_node(e.children()?, "BB0B")? {
                let bp = bb.payload();
                if !bp.is_empty() {
                    let curve_id = varint_all(bp)?;
                    if curve_id != 0 {
                        b.edge_curves.insert(id, curve_id as EntityId);
                    }
                }
            }
        } else if tag == "2C4C" {
            // A Curve (384A: its entity id and edge count) and, when the curve
            // is an arc, 2D4C: 16 doubles - center, normal, the plane
            // constant, x axis, y axis, radius, start angle, end angle.
            let curve = find_node(e.children()?, "384A")?;
            let arc = find_node(e.children()?, "2D4C")?;
            if let (Some(curve), Some(arc)) = (curve, arc) {
                let ap = arc.payload();
                if ap.len() == 128 {
                    if let Some(id) = entity_id(curve)? {
                        let f = |i: usize| read_f64(ap, i * 8).unwrap_or(0.0);
                        b.arc_curves.insert(
                            id,
                            RawArcFrame {
                                center: [f(0), f(1), f(2)],
                                normal: [f(3), f(4), f(5)],
                                x_axis: [f(7), f(8), f(9)],
                                y_axis: [f(10), f(11), f(12)],
                                start_angle: f(14),
                                end_angle: f(15),
                            },
                        );
                    }
                }
            }
        } else if tag == "AC0D" {
            let Some(id) = entity_id(e)? else { continue };
            let mut f = RawFace::default();
            if let Some(n) = find_node(e.children()?, "AD0D")? {
                let np = n.payload();
                if np.len() >= 24 {
                    f.normal = vec3_at(np, 0)?;
                }
            }
            if let Some(l) = find_node(e.children()?, "AE0D")? {
                let mut loops = Vec::new();
                find_all(l.children()?, "9411", &mut loops)?;
                let mut face_loops = FaceLoops::default();
                for ln in loops {
                    let mut co = Vec::new();
                    let mut cs = Vec::new();
                    find_all(ln.children()?, "A00F", &mut cs)?;
                    for cn in cs {
                        let mut eid = None;
                        let mut ori = None;
                        for (t, v) in parse_flat(cn.payload()) {
                            if t == "A10F" {
                                eid = Some(varint_all(v)? as EntityId);
                            } else if t == "A20F" {
                                let raw_orientation = varint_all(v)?;
                                ori = Some(if raw_orientation == 0 { 1 } else { -1 });
                            }
                        }
                        if let (Some(edge_id), Some(orientation)) = (eid, ori) {
                            co.push(CoEdge {
                                edge_id,
                                orientation,
                            });
                        }
                    }
                    if !co.is_empty() {
                        face_loops.push_loop(co);
                    }
                }
                f.loops = face_loops;
            }
            let mut attrs = RawFaceAttrs::default();
            for d in e.children()?.filter(|d| d.tag() == "D007") {
                for x in d.children()? {
                    let xp = x.payload();
                    if x.tag() == "D107" && !xp.is_empty() {
                        f.material_id = Some(varint_all(xp)? as EntityId);
                    } else if x.tag() == "DC05" {
                        let (front, back) = uv(xp);
                        let face_uv = RawFaceUv {
                            transform: front.transform,
                            transform_back: back.transform,
                            projected: front.projected,
                            projected_back: back.projected,
                            projection: front.projection,
                            projection_back: back.projection,
                        };
                        f.uv = if face_uv.is_empty() {
                            None
                        } else {
                            Some(Box::new(face_uv))
                        };
                        extract_attribute_dictionaries(xp, &mut attrs.attribute_dicts);
                    } else if x.tag() == "D307" && !xp.is_empty() {
                        // D307 = display flags, same record edges read (base
                        // 0x06, +0x01 hidden).
                        f.hidden = xp[0] & 0x01 != 0;
                    } else if x.tag() == "D207" && !xp.is_empty() {
                        f.layer_id = Some(varint_all(xp)? as EntityId);
                    }
                }
            }
            if !attrs.is_empty() {
                f.attribute = Some(Box::new(attrs));
            }
            for x in e
                .children()?
                .filter(|x| x.tag() == "AF0D" && !x.payload().is_empty())
            {
                f.back_material_id = Some(varint_all(x.payload())? as EntityId);
            }
            b.add_face(id, f);
        } else if tag == "6419" {
            let mut i = RawInstance {
                offset: e.offset(),
                id: entity_id(e)?,
                ..Default::default()
            };
            let dc05 = match find_node(e.children()?, "D007")? {
                Some(d) => find_node(d.children()?, "DC05")?,
                None => None,
            };
            if let Some(dc05) = dc05 {
                let dp = dc05.payload();
                if !dp.is_empty() {
                    let mut idb = dp;
                    if idb.len() >= 6 && idb[0] == 0xde && idb[1] == 5 {
                        let z = u32_at(idb, 2) as usize;
                        if z <= idb.len() - 6 {
                            idb = &idb[6..6 + z];
                        }
                    }
                    i.persistent_id = hex_upper(idb);
                }
            }
            if let Some(g) = find_node(e.children()?, "6819")? {
                let gp = g.payload();
                if gp.len() == 16 {
                    i.ref_guid = guid_from_windows_bytes(gp)?;
                }
            }
            if let Some(r) = find_node(e.children()?, "6719")? {
                if !r.payload().is_empty() {
                    i.ref_idx = Some(varint_all(r.payload())? as EntityId);
                }
            }
            if let Some(n) = find_node(e.children()?, "6519")? {
                i.name = text(n.payload());
            }
            if let Some(m) = find_node(e.children()?, "6619")? {
                let mp = m.payload();
                if mp.len() >= 104 {
                    for q in 0..13 {
                        i.matrix.push(read_f64(mp, q * 8)?);
                    }
                }
            }
            for d in e.children()?.filter(|d| d.tag() == "D007") {
                for x in d.children()? {
                    let xp = x.payload();
                    if x.tag() == "D107" && !xp.is_empty() {
                        i.material_id = Some(varint_all(xp)? as EntityId);
                    } else if x.tag() == "D207" && !xp.is_empty() {
                        i.layer = varint_all(xp)?.to_string();
                    } else if x.tag() == "DC05" {
                        let mut all_dicts = ParsedAttrDictionaries::new();
                        extract_attribute_dictionaries(xp, &mut all_dicts);
                        for (dict_name, entries) in all_dicts {
                            if dict_name == "dynamic_attributes" {
                                i.properties = stringify_attr_dict(&entries);
                            }
                            i.attribute_dicts.insert(dict_name, entries);
                        }
                    } else if x.tag() == "D307" && !xp.is_empty() {
                        // D307 = display flags (base 0x06, +0x01 hidden).
                        i.hidden = xp[0] & 0x01 != 0;
                    }
                }
            }
            b.instances.push(i);
        } else if tag == "6942" {
            // VFF CConstructionLine (list 9113). Same 8-double body as legacy:
            // point + unit direction + start/end params; |param| >= 1e20 is
            // unbounded.
            if let Some(p) = find_node(e.children()?, "6A42")? {
                let pp = p.payload();
                if pp.len() >= 64 {
                    let point = vec3_at(pp, 0)?;
                    let direction = vec3_at(pp, 24)?;
                    const HUGE_PARAM: f64 = 1e20;
                    let start_param = read_f64(pp, 48)?;
                    let end_param = read_f64(pp, 56)?;
                    let at = |t: f64| {
                        [
                            point[0] + direction[0] * t,
                            point[1] + direction[1] * t,
                            point[2] + direction[2] * t,
                        ]
                    };
                    let (layer, hidden) = guide_drawbase(e)?;
                    b.construction_lines.push(ConstructionLine {
                        point,
                        direction,
                        start: (start_param.abs() < HUGE_PARAM).then(|| at(start_param)),
                        end: (end_param.abs() < HUGE_PARAM).then(|| at(end_param)),
                        layer,
                        hidden,
                        attribute_dictionaries: guide_attribute_dictionaries(e)?,
                        ..Default::default()
                    });
                }
            }
        } else if tag == "6C42" {
            // VFF CConstructionPoint (list 9213): 6D42 position, 6E42 the from
            // position, 6F42 u8 set when SketchUp draws the point as a line
            // back to it.
            if let Some(p) = find_node(e.children()?, "6D42")? {
                let pp = p.payload();
                if pp.len() >= 24 {
                    let (layer, hidden) = guide_drawbase(e)?;
                    let from_position = find_node(e.children()?, "6E42")?
                        .map(|f| f.payload())
                        .filter(|f| f.len() >= 24)
                        .map_or(Ok([0.0; 3]), |f| vec3_at(f, 0))?;
                    let display_as_line = find_node(e.children()?, "6F42")?
                        .and_then(|f| f.payload().first().copied())
                        .is_some_and(|flag| flag != 0);
                    b.construction_points.push(ConstructionPoint {
                        position: vec3_at(pp, 0)?,
                        from_position,
                        display_as_line,
                        layer,
                        hidden,
                        attribute_dictionaries: guide_attribute_dictionaries(e)?,
                        ..Default::default()
                    });
                }
            }
        } else if tag == "5C44" {
            // VFF CSectionPlane (pool 9313): 5D44 plane (4xf64), 5E44 name and
            // 5F44 symbol (UTF-8), D007 drawing-element base (D307 hidden
            // flag, D207 layer id) and its DC05 > DE05 entity id.
            let mut sp = SectionPlane::default();
            if let Some(p) = find_node(e.children()?, "5D44")? {
                let pp = p.payload();
                if pp.len() == 32 {
                    for (i, v) in sp.plane.iter_mut().enumerate() {
                        *v = read_f64(pp, i * 8)?;
                    }
                }
            }
            if let Some(n) = find_node(e.children()?, "5E44")? {
                sp.name = String::from_utf8_lossy(n.payload()).into_owned();
            }
            if let Some(n) = find_node(e.children()?, "5F44")? {
                sp.label = String::from_utf8_lossy(n.payload()).into_owned();
            }
            let (layer, hidden) = guide_drawbase(e)?;
            sp.layer = layer;
            sp.hidden = hidden;
            sp.id = entity_id(e)?;
            b.section_planes.push(sp);
        } else if tag == "9413" {
            // The active section plane of these entities: the var-int entity
            // id of one 5C44 plane (the VFF writer's T_ACTIVE_SECTION).
            let ep = e.payload();
            if !ep.is_empty() && ep.len() <= 8 {
                b.active_section_plane_id = Some(varint_all(ep)? as EntityId);
            }
        } else {
            collect_geometry(e.children()?, b)?;
        }
    }
    Ok(())
}

/// Layer ids -> names and visibility from every 993A layer-manager list.
#[cfg(test)]
pub fn collect_layers(
    ns: &[TlvNode],
    out: &mut BTreeMap<EntityId, String>,
    hidden: &mut BTreeMap<String, bool>,
) -> Result<()> {
    let mut unused = BTreeMap::new();
    collect_layers_with_styles(ns, out, hidden, &mut unused, None)
}

/// Layer ids -> names, visibility, line-style persistent ids, and the optional
/// `8F3C > C832 > CC32` folder map from every 993A layer-manager list.
pub fn collect_layers_with_styles<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    out: &mut BTreeMap<EntityId, String>,
    hidden: &mut BTreeMap<String, bool>,
    style_ids: &mut BTreeMap<String, EntityId>,
    mut folder_to_name: Option<&mut BTreeMap<String, String>>,
) -> Result<()> {
    for e in nodes {
        if e.tag() == "993A" {
            for c in e.children()?.filter(|c| c.tag() == "8C3C") {
                let d = find_node(c.children()?, "DC05")?;
                let n = find_node(c.children()?, "8D3C")?;
                if let (Some(d), Some(n)) = (d, n) {
                    let name = text(n.payload());
                    if !d.payload().is_empty() {
                        out.insert(dc_id(d.payload())?, name.clone());
                        if let Some(s) = find_node(c.children()?, "913C")? {
                            if !s.payload().is_empty() {
                                let sid = dc_id(s.payload())?;
                                if sid != 0 {
                                    style_ids.insert(name.clone(), sid);
                                }
                            }
                        }
                    }
                    if let Some(folders) = folder_to_name.as_deref_mut() {
                        if let Some(m) = find_node(c.children()?, "8F3C")? {
                            for (t, v) in parse_flat(m.payload()) {
                                if t == "C832" {
                                    for (it, iv) in parse_flat(v) {
                                        if it == "CC32" {
                                            folders.insert(text(iv), name.clone());
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                // 8E3C: a single byte, 1 = hidden / 0 = visible - the VFF
                // counterpart of the legacy layer-hidden flag, confirmed
                // against a real file's Tags panel.
                if let Some(n) = n {
                    if let Some(h) = find_node(c.children()?, "8E3C")? {
                        if !h.payload().is_empty() {
                            hidden.insert(text(n.payload()), h.payload()[0] == 1);
                        }
                    }
                }
            }
        }
        collect_layers_with_styles(
            e.children()?,
            out,
            hidden,
            style_ids,
            folder_to_name.as_deref_mut(),
        )?;
    }
    Ok(())
}

fn collect_line_styles_buf(p: &[u8], out: &mut BTreeMap<EntityId, String>) -> Result<()> {
    for (tag, body) in parse_flat(p) {
        if tag == "7640" {
            let mut id: EntityId = 0;
            let mut name = String::new();
            for (ctag, cbody) in parse_flat(body) {
                if ctag == "DC05" && !cbody.is_empty() {
                    id = dc_id(cbody)?;
                } else if ctag == "7740" {
                    name = text(cbody);
                }
            }
            if id != 0 && !name.is_empty() {
                out.insert(id, name);
            }
        } else if !body.is_empty() {
            collect_line_styles_buf(body, out)?;
        }
    }
    Ok(())
}

/// Line style persistent ids -> names (`0802 -> ... -> 7640 -> DC05 / 7740`).
pub fn collect_line_styles<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    out: &mut BTreeMap<EntityId, String>,
) -> Result<()> {
    for e in nodes {
        if e.tag() == "0802" && !e.payload().is_empty() {
            collect_line_styles_buf(e.payload(), out)?;
        } else {
            collect_line_styles(e.children()?, out)?;
        }
    }
    Ok(())
}

/// The model record (F601) carries the model entity's own attributes the same
/// way an instance does: an 8813 entity base holding a D007 container whose
/// DC05 payload lists the named dictionaries.
pub fn collect_model_attribute_dictionaries<'a, N: TlvView<'a>>(
    model: N,
    out: &mut ParsedAttrDictionaries,
) -> Result<()> {
    let Some(entity) = find_node(model.children()?, "8813")? else {
        return Ok(());
    };
    for d in entity.children()?.filter(|d| d.tag() == "D007") {
        for x in d.children()?.filter(|x| x.tag() == "DC05") {
            extract_attribute_dictionaries(x.payload(), out);
        }
    }
    Ok(())
}

/// Material ids -> names (C832 records: DC05 id, CC32 name).
pub fn collect_material_ids<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    out: &mut BTreeMap<EntityId, String>,
) -> Result<()> {
    for e in nodes {
        if e.tag() == "C832" {
            let d = find_node(e.children()?, "DC05")?;
            let n = find_node(e.children()?, "CC32")?;
            if let (Some(d), Some(n)) = (d, n) {
                if !d.payload().is_empty() {
                    out.insert(dc_id(d.payload())?, text(n.payload()));
                }
            }
        }
        collect_material_ids(e.children()?, out)?;
    }
    Ok(())
}

/// Component/group definitions (7C15 records) with their geometry.
pub fn collect_definitions<'a, N: TlvView<'a>>(
    nodes: impl IntoIterator<Item = N>,
    out: &mut BTreeMap<EntityId, RawDefinition>,
) -> Result<()> {
    for e in nodes {
        if e.tag() == "7C15" {
            let mut d = RawDefinition::default();
            for c in e.children()? {
                let p = c.payload();
                if c.tag() == "7D15" && p.len() == 16 {
                    d.guid = guid_from_windows_bytes(p)?;
                } else if c.tag() == "7E15" {
                    d.name = text(p);
                } else if c.tag() == "7F15" {
                    d.description = text(p);
                } else if c.tag() == "8315" && !p.is_empty() {
                    // Definition kind: 0 component, 1 group (what SketchUp's
                    // own API reports too), 2 the quad backing an Image.
                    let kind = varint_all(p)?;
                    d.is_image = kind == 2;
                    d.is_group = kind == 1;
                } else if c.tag() == "581B" {
                    for (t, v) in parse_flat(p) {
                        if t == "5A1B" && v.len() == 4 {
                            d.no_scale_mask = u32::from_le_bytes([v[0], v[1], v[2], v[3]]);
                        } else if t == "5D1B" && !v.is_empty() {
                            d.always_faces_camera = varint_all(v)? == 1;
                        } else if t == "5E1B" && !v.is_empty() {
                            d.shadows_face_sun = varint_all(v)? == 1;
                        }
                    }
                }
            }
            collect_geometry(e.children()?, &mut d.builder)?;
            // Only the definition's own entity base, never dictionaries on child instances/faces.
            collect_model_attribute_dictionaries(e, &mut d.parsed_dictionaries)?;
            if let Some(id) = entity_id(e)? {
                out.insert(id, d);
            }
        }
        collect_definitions(e.children()?, out)?;
    }
    Ok(())
}

#[cfg(test)]
mod span_tests {
    use super::*;

    /// `levels` nested `F401` containers (level 1 is the outermost record).
    fn nested(levels: usize) -> Vec<u8> {
        let mut data = Vec::with_capacity(levels * 6);
        for i in (1..=levels).rev() {
            data.extend_from_slice(&[0xF4, 0x01]);
            data.extend_from_slice(&(((i - 1) * 6) as u32).to_le_bytes());
        }
        data
    }

    fn walk<'a, N: TlvView<'a>>(n: N, out: &mut Vec<Tag>) -> Result<()> {
        for c in n.children()? {
            out.push(c.tag());
            walk(c, out)?;
        }
        Ok(())
    }

    /// Why: `7C15` definition records are streamed as spans instead of being
    /// materialised as a TlvNode tree, so the span walk must agree with the
    /// tree parser on its nesting bound: 65 levels (depth 64) are accepted and
    /// the 66th level is rejected rather than recursing without limit.
    #[test]
    fn span_reader_matches_tlv_tree_depth_limit() {
        for (levels, ok) in [(65usize, true), (66, false)] {
            let d = nested(levels);
            let Ok(root) = SpanNode::try_new(&d, 0, d.len() - 6, 0) else {
                panic!("root span must fit its buffer");
            };
            let mut tags = Vec::new();
            let res = walk(root, &mut tags);
            assert_eq!(res.is_ok(), ok, "{levels} levels");
            if ok {
                let tree = match super::super::bytes::parse_tlv_recursive(&d, 0, d.len()) {
                    Ok(tree) => tree,
                    Err(_) => panic!("{levels} nested levels must parse"),
                };
                fn count(ns: &[TlvNode]) -> usize {
                    ns.iter().map(|n| 1 + count(&n.children)).sum()
                }
                assert_eq!(tags.len(), count(&tree) - 1);
            }
        }
    }
}
