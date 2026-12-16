//! `Layer::id`, `SkpModel::layers_by_id` and `SkpModel::layer_by_id`: the
//! layer ids that faces, edges and the other entities hold, joined to the
//! layers they name, as Python's `Layer.id` and `SkpModel.layers_by_id`.

use openskp::{ParseOptions, SkpFile, SkpModel};
use std::path::PathBuf;

fn parse(name: &str) -> SkpModel {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures")
        .join(name);
    SkpFile::open(&path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap()
}

fn ids(m: &SkpModel) -> Vec<(String, Option<i64>)> {
    m.layers.iter().map(|l| (l.name.clone(), l.id)).collect()
}

#[test]
fn vff_layers_carry_the_ids_their_entities_name() {
    let m = parse("annotation_layers_vff.skp");
    assert_eq!(
        ids(&m),
        vec![
            ("Layer0".to_string(), Some(4)),
            ("引注文字".to_string(), Some(44)),
            ("参考元素".to_string(), Some(46)),
            ("尺寸标注".to_string(), Some(48)),
        ]
    );
    // Every id an entity holds names a layer.
    for f in m.root().faces.values() {
        if let Some(id) = f.layer_id {
            assert!(m.layer_by_id(id).is_some(), "face layer id {id}");
        }
    }
}

#[test]
fn the_default_layer_keeps_its_own_id_over_the_fallback_one() {
    // 2021+ readers also map id 1 to Layer0 when no record names it; the
    // layer's own id is still its `id`, and both ids find it.
    let m = parse("annotation_colors_2027.skp");
    assert_eq!(ids(&m), vec![("Layer0".to_string(), Some(13869))]);
    let by = m.layers_by_id();
    assert_eq!(by.keys().copied().collect::<Vec<_>>(), vec![1, 13869]);
    assert!(by.values().all(|l| l.name == "Layer0"));
}

#[test]
fn classic_layers_carry_their_slot_ids() {
    let m = parse("color_by_tag_2017.skp");
    assert_eq!(
        ids(&m),
        vec![
            ("Layer0".to_string(), Some(10)),
            ("Wall".to_string(), Some(11))
        ]
    );
    assert_eq!(m.layer_by_id(11).map(|l| l.name.as_str()), Some("Wall"));
    assert!(m.layer_by_id(999).is_none());
}
