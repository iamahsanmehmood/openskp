//! Regression tests for #923:
//! 1. Classic top-level component definition list entries encoded as plain MFC
//!    object back-references (u16 in 1..=0x7FFE, or 0x7FFF + u32 without the
//!    class-ref high bit) to an already-serialized CComponentDefinition must
//!    continue the definition loop instead of stopping early and misreading
//!    the root entity list.
//! 2. Overstated definition counts (#853) must still stop cleanly before the
//!    root entity list.

mod common;

use common::fixture;
use openskp::{ParseOptions, SkpFile};

fn rewrite_backref_as_big_ref(raw: &[u8], high_bit: bool) -> Vec<u8> {
    let mut needle = [0u8; 6];
    needle[0..2].copy_from_slice(&12u16.to_le_bytes());
    needle[2..6].copy_from_slice(&105u32.to_le_bytes());

    let hits: Vec<usize> = raw
        .windows(needle.len())
        .enumerate()
        .filter_map(|(i, w)| (w == needle).then_some(i))
        .collect();
    assert_eq!(hits.len(), 1);
    let pos = hits[0];

    let mut out = Vec::with_capacity(raw.len() + 4);
    out.extend_from_slice(&raw[..pos]);
    out.extend_from_slice(&0x7fffu16.to_le_bytes());
    let big: u32 = if high_bit { 0x8000_0000 | 12 } else { 12 };
    out.extend_from_slice(&big.to_le_bytes());
    out.extend_from_slice(&raw[pos + 2..]);
    out
}

#[test]
fn top_level_definition_u16_backref_parses_all_root_entities() {
    let model = SkpFile::open(fixture("legacy_v7_def_backref.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    let mut names: Vec<&str> = model
        .definitions
        .values()
        .map(|d| d.name.as_str())
        .collect();
    names.sort_unstable();
    assert_eq!(names, vec!["A", "B"]);
    for def in model.definitions.values() {
        assert_eq!(def.faces.len(), 1);
        assert_eq!(def.edges.len(), 4);
    }
    let def_a = model
        .definitions
        .values()
        .find(|d| d.name == "A")
        .expect("definition A");
    let def_b = model
        .definitions
        .values()
        .find(|d| d.name == "B")
        .expect("definition B");
    assert_eq!(def_a.instances.len(), 1);
    assert_eq!(def_b.instances.len(), 0);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 100);
}

#[test]
fn top_level_definition_big_u32_backref_parses_all_root_entities() {
    let raw = std::fs::read(fixture("legacy_v7_def_backref.skp")).unwrap();
    let model = SkpFile::from_buffer(rewrite_backref_as_big_ref(&raw, false))
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    let mut names: Vec<&str> = model
        .definitions
        .values()
        .map(|d| d.name.as_str())
        .collect();
    names.sort_unstable();
    assert_eq!(names, vec!["A", "B"]);
    for def in model.definitions.values() {
        assert_eq!(def.faces.len(), 1);
        assert_eq!(def.edges.len(), 4);
    }
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 100);
}

#[test]
fn top_level_definition_big_class_ref_not_accepted_as_object_backref() {
    let raw = std::fs::read(fixture("legacy_v7_def_backref.skp")).unwrap();
    let res = SkpFile::from_buffer(rewrite_backref_as_big_ref(&raw, true))
        .parse(&ParseOptions::default());
    assert!(res.is_err());
}

#[test]
fn overstated_definition_count_r12_still_parses_all_root_entities() {
    let model = SkpFile::open(fixture("legacy_v7_def_overcount_r12.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    let mut names: Vec<&str> = model
        .definitions
        .values()
        .map(|d| d.name.as_str())
        .collect();
    names.sort_unstable();
    assert_eq!(names, vec!["A", "B"]);
    for def in model.definitions.values() {
        assert_eq!(def.faces.len(), 1);
        assert_eq!(def.edges.len(), 4);
    }
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 12);
}
