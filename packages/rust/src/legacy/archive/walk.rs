//! Slot-base discovery and the complete classic archive walk.
//!
//! What: bootstraps the absolute store-map base from the material/layer
//! prefix and walks definitions and root entities on an [`Archive`].
//!
//! Why: keeping the walker separate from the per-class readers keeps each
//! source module below the 2,000-line local ratchet while preserving the
//! same traversal order and slot-base probing semantics.

use super::{is_class_ref, Archive, Value};
use crate::internal::{read_u16, read_u32, Error, Result};
use crate::legacy::{find_empty_root_after_v20_filler, LegacyObject, FIRST_V4};

/// The finished walk: the archive (its slot table holds every object), the
/// root entity list, and the layers and materials in file order.
pub(crate) struct WalkResult<'a> {
    pub ar: Archive<'a>,
    pub root: Vec<LegacyObject>,
    pub layers: Vec<(u64, Value)>,
    pub materials: Vec<(u64, Option<Value>)>,
}

// Bootstrap the absolute slot base: parse material 1 with a throwaway
// archive; material 2's class-ref tag names CMaterial's true slot.
pub(crate) fn bootstrap_two_materials(data: &[u8], ver: i32, mat_hdr: usize) -> Result<u64> {
    let mut boot = Archive::new(data, ver);
    boot.next = 1 << 20;
    boot.base = 1 << 20;
    boot.r.p = mat_hdr;
    boot.object(Some("CMaterial"))?;
    let tag = read_u16(data, boot.r.p)?;
    if tag == 0x7fff {
        boot.r.u16()?;
        let big = boot.r.u32()?;
        if big & 0x8000_0000 == 0 {
            return Err(Error::runtime("cannot bootstrap the slot base"));
        }
        return Ok(u64::from(big & 0x7fff_ffff));
    }
    if tag == 0xffff || tag & 0x8000 == 0 {
        return Err(Error::runtime("cannot bootstrap the slot base"));
    }
    Ok(u64::from(tag & 0x7fff))
}

// Slot-base candidates for files where the two-material trick is unavailable
// (0 or 1 materials).
//
// Parse the model prefix (materials, layer list) with a throwaway base; the
// object right after the layer list is the definition-list anchor - an
// ABSOLUTE back-ref to the active layer, an object we just allocated
// relatively. Each walked layer yields one candidate base; with a single
// layer (the common case) the answer is exact.
pub(crate) fn probe_layer_anchor_bases(
    data: &[u8],
    ver: i32,
    start: usize,
    mat_count: u32,
) -> Result<Vec<u64>> {
    let mut boot = Archive::new(data, ver);
    const B0: u64 = 1 << 20;
    boot.next = B0;
    boot.base = B0;
    boot.r.p = start;
    for _ in 0..mat_count {
        boot.object(Some("CMaterial"))?;
    }
    boot.r.u32()?;
    if ver >= 17 {
        boot.r.u8()?;
    }
    // SketchUp 3 writes no layer count: the layer records simply run until
    // the definition-list anchor, which collect_trailing_layers (below)
    // already stops at. Reading a count here would consume the first layer
    // record and reject every single-material V3 file.
    let mut layer_count = 0;
    if ver >= FIRST_V4 {
        layer_count = boot.r.u32()?;
        if !(1..=100_000).contains(&layer_count) {
            return Err(Error::runtime("implausible layer count in base probe"));
        }
    }
    let mut layer_slots = Vec::new();
    for _ in 0..layer_count {
        let q = boot.object(Some("CLayer"))?;
        if !q.name.is_empty() {
            layer_slots.push(q.slot);
        }
    }
    boot.collect_trailing_layers(Some(&mut layer_slots), None, true)?;
    let anchor = boot.object(None)?;
    if &*anchor.name != "premodel" {
        // under the throwaway base every absolute back-ref classifies as
        // premodel; anything else means the prefix did not parse
        return Err(Error::runtime(format!(
            "base probe: anchor resolved to {}",
            anchor.name
        )));
    }
    let s = anchor.slot as i64;
    Ok(layer_slots
        .into_iter()
        .map(|rel| s - (rel as i64 - B0 as i64))
        .filter(|&c| c > 0 && (c as u64) < B0)
        .map(|c| c as u64)
        .collect())
}

// Tries each candidate base in turn, returning the first one that walks
// cleanly. Every candidate but the right one dies almost immediately (the
// slot numbers it hands out disagree with the file's own class-refs), while
// the right one only fails where the file really differs from what we know.
// So when none parses, return the failure that got FURTHEST into the file -
// not the last candidate's, which is the earliest to fail and says nothing
// useful.
pub(crate) fn walk_with_bases<'a>(
    data: &'a [u8],
    ver: i32,
    start: usize,
    mat_count: u32,
    bases: &[u64],
) -> Result<WalkResult<'a>> {
    const MAX_BASE_CANDIDATES: usize = 1024;
    let mut best: Option<(Error, usize)> = None;
    for &base in bases.iter().take(MAX_BASE_CANDIDATES) {
        let mut ar = Archive::new(data, ver);
        match walk_model_on(&mut ar, data, ver, start, mat_count, base) {
            Ok((root, layers, materials)) => {
                return Ok(WalkResult {
                    ar,
                    root,
                    layers,
                    materials,
                })
            }
            Err(e) => {
                if e.kind == crate::internal::ErrorKind::DepthLimit {
                    return Err(e);
                }
                let at = ar.r.p;
                if best.as_ref().is_none_or(|(_, best_at)| at > *best_at) {
                    best = Some((e, at));
                }
            }
        }
    }
    Err(best.map_or_else(
        || Error::runtime("no viable slot base candidate"),
        |(e, _)| e,
    ))
}

// True when the bytes at `at` begin a CComponentDefinition entry: its
// first-use class declaration, a class-ref to its known slot, or an object
// back-reference to a CComponentDefinition already in the store map.
pub(super) fn definition_starts_at(ar: &Archive, at: usize) -> bool {
    let d = ar.r.d;
    if at + 26 <= d.len()
        && d[at] == 0xff
        && d[at + 1] == 0xff
        && &d[at + 6..at + 26] == b"CComponentDefinition"
    {
        return true;
    }
    if ar
        .class_slot
        .get("CComponentDefinition")
        .is_some_and(|&cs| is_class_ref(d, at, cs))
    {
        return true;
    }
    if at + 2 > d.len() {
        return false;
    }
    let tag = u16::from_le_bytes([d[at], d[at + 1]]);
    let mut slot: u64 = if tag == 0x7fff {
        if at + 6 > d.len() {
            return false;
        }
        let big = u32::from_le_bytes([d[at + 2], d[at + 3], d[at + 4], d[at + 5]]);
        if big & 0x8000_0000 != 0 {
            return false;
        }
        u64::from(big)
    } else if tag == 0 || tag & 0x8000 != 0 {
        return false;
    } else {
        u64::from(tag)
    };
    if !ar.burns.is_empty() && slot >= ar.burns[0].0 {
        let Some(w) = ar.translate_ref(slot) else {
            return false;
        };
        slot = w;
    }
    ar.slots
        .get(&slot)
        .is_some_and(|e| !e.cls && &*e.name == "CComponentDefinition")
}

type Walked = (
    Vec<LegacyObject>,
    Vec<(u64, Value)>,
    Vec<(u64, Option<Value>)>,
);

// The walk proper, on a caller-owned archive so the caller can report how far
// it got when it fails.
fn walk_model_on(
    ar: &mut Archive,
    data: &[u8],
    ver: i32,
    start: usize,
    mat_count: u32,
    base: u64,
) -> Result<Walked> {
    ar.next = base;
    ar.base = base;
    ar.walk_start = start;
    ar.r.p = start;
    let mut mats = Vec::new();
    let mut layers: Vec<(u64, Value)> = Vec::new();
    for _ in 0..mat_count {
        let q = ar.object(Some("CMaterial"))?;
        mats.push((q.slot, q.v));
    }
    ar.r.u32()?;
    if ver >= 17 {
        ar.r.u8()?;
    }
    // SketchUp 3 writes no layer count: the layer records simply run until the
    // definition-list anchor, which the loop below already stops at (a
    // back-ref, not a layer record).
    let lc: u32 = if ver < FIRST_V4 { 1 << 30 } else { ar.r.u32()? };
    if lc > 100_000 && ver >= FIRST_V4 {
        return Err(Error::runtime("invalid layer count"));
    }
    // lc counts REAL layers. SketchUp 2020 interleaves a null object-ref after
    // each layer record (a separator, not a layer), so count parsed layers
    // instead, skip the separators, and stop early if the next tag is a
    // back-ref (the definition-list anchor) - a v20 variant where the count
    // over-includes separators.
    while layers.len() < lc as usize {
        if ar.r.p + 2 > data.len() {
            break;
        }
        let tag = read_u16(data, ar.r.p)?;
        if tag == 0 {
            ar.r.p += 2;
            continue;
        }
        if tag != 0xffff
            && tag & 0x8000 == 0
            && !(tag == 0x7fff
                && ar.r.p + 6 <= data.len()
                && read_u32(data, ar.r.p + 2)? & 0x8000_0000 != 0)
        {
            break;
        }
        let q = ar.object(Some("CLayer"))?;
        let Some(v) = q.v else { continue };
        layers.push((q.slot, v));
    }
    // trailing separators (and any layer records past the declared count)
    ar.collect_trailing_layers(None, Some(&mut layers), false)?;
    ar.layer_slots = layers.iter().map(|(s, _)| *s).collect();
    let anchor = ar.object(None)?;
    if &*anchor.name != "CLayer" {
        return Err(Error::runtime("definition anchor is not a layer"));
    }
    let mut dc = ar.r.u32()?;
    if dc > 1_000_000 {
        if let Some(retry) = ar.retry_count_after_v20_filler(ar.r.p - 4, 1_000_000) {
            dc = retry;
            if !definition_starts_at(ar, ar.r.p) {
                // A model with NO component definitions has no definition
                // count to find: SketchUp 2020 writes its filler where the
                // count would be, and the first count behind it is the ROOT
                // entity count. A real definition count is always followed by
                // a definition record; anything else means this is the root
                // count, so put it back.
                dc = 0;
                ar.r.p -= 4;
            }
        } else if let Some(root_count_at) = find_empty_root_after_v20_filler(data, ar.r.p - 4) {
            // No count behind the filler at all: an entirely empty model,
            // whose root count is 0 (the retry only accepts counts > 0).
            dc = 0;
            ar.r.p = root_count_at;
        }
    }
    if dc > 1_000_000 {
        return Err(Error::runtime("invalid definition count"));
    }
    // Older SketchUp files (e.g. v7) can write a definition count that is
    // higher than the definitions that actually follow, jumping straight to
    // the root entity count (#853). Stop once the cursor no longer points at
    // a CComponentDefinition record so the root count is not misread.
    for _ in 0..dc {
        if !definition_starts_at(ar, ar.r.p) {
            break;
        }
        ar.object(Some("CComponentDefinition"))?;
    }
    let cs = ar.class_slot.get("CComponentDefinition").copied();
    while ar.r.p + 2 <= data.len() {
        let p = ar.r.p;
        let t = read_u16(data, p)?;
        let mut yes = cs.is_some_and(|cs| u64::from(t) == (0x8000 | cs));
        if !yes && t == 0xffff && p + 26 <= data.len() {
            yes = &data[p + 6..p + 26] == b"CComponentDefinition";
        }
        if !yes {
            break;
        }
        ar.object(None)?;
    }
    let mut root_count = ar.r.u32()?;
    if root_count > 5_000_000 {
        if let Some(retry) = ar.retry_count_after_v20_filler(ar.r.p - 4, 5_000_000) {
            root_count = retry;
        }
    }
    if root_count > 5_000_000 {
        return Err(Error::runtime("implausible root entity count"));
    }
    let root = ar.entity_list(root_count, true)?;
    Ok((root, layers, mats))
}
