//! Attribute dictionaries on guide points and guide lines (openskp#1009): both writers, both
//! readers and `open_existing`. The classic bytes are compared with the C++ writer's in
//! `create_reference_test.rs`.

use openskp::create::{
    create, AttributeDict, AttributeValue, DefinitionOptions, FaceOptions, GroupOptions,
    GuideOptions, InstanceOptions, LayerOptions, OrderedAttributeDict,
};
use openskp::create_vff::{create_vff, VffCreateOptions};
use openskp::{
    open_existing, Definition, OrderedAttributeDictList, ParseOptions, ParsedAttrDictionaries,
    ParsedAttribute, SkpFile, SkpModel,
};

fn parse(bytes: Vec<u8>) -> SkpModel {
    SkpFile::from_buffer(bytes)
        .parse(&ParseOptions::default())
        .expect("parse")
}

fn dict(entries: &[(&str, AttributeValue)]) -> AttributeDict {
    entries
        .iter()
        .map(|(k, v)| ((*k).to_owned(), v.clone()))
        .collect()
}

fn dicts(tag: &str) -> OrderedAttributeDictList {
    vec![
        OrderedAttributeDict {
            name: "MyPlugin".to_owned(),
            entries: vec![
                ("tag".to_owned(), tag.into()),
                ("count".to_owned(), 7.into()),
                ("ratio".to_owned(), 1.25.into()),
                ("on".to_owned(), true.into()),
                (
                    "list".to_owned(),
                    AttributeValue::Array(vec![1.into(), "two".into()]),
                ),
            ],
        },
        OrderedAttributeDict {
            name: "Other".to_owned(),
            entries: vec![("name".to_owned(), "\u{53c2}\u{8003}".into())],
        },
    ]
}

fn tagged(tag: &str, layer: i32) -> GuideOptions {
    GuideOptions {
        layer: Some(layer),
        hidden: true,
        ordered_attribute_dicts: dicts(tag),
        ..Default::default()
    }
}

/// The builders share method names but no trait.
macro_rules! add_guides {
    ($target:expr, $layer:expr) => {{
        let t = &mut $target;
        t.add_construction_point([1.0, 2.0, 3.0], &tagged("point", $layer))
            .unwrap();
        t.add_construction_line(
            [0.0; 3],
            Some([10.0, 0.0, 0.0]),
            None,
            &tagged("finite", $layer),
        )
        .unwrap();
        t.add_construction_line(
            [0.0, 0.0, 4.0],
            None,
            Some([0.0, 0.0, 1.0]),
            &tagged("infinite", $layer),
        )
        .unwrap();
        // No dictionaries, right after guides that carry some.
        t.add_construction_point([7.0, 8.0, 9.0], &GuideOptions::default())
            .unwrap();
    }};
}

fn expect_dicts(actual: &ParsedAttrDictionaries, tag: &str) {
    assert_eq!(actual.len(), 2);
    let own = &actual["MyPlugin"];
    assert_eq!(own.len(), 5);
    assert_eq!(own["tag"], tag);
    assert_eq!(own["count"], ParsedAttribute::Integer(7));
    assert_eq!(own["ratio"], ParsedAttribute::Float(1.25));
    assert_eq!(own["on"], ParsedAttribute::Boolean(true));
    match &own["list"] {
        ParsedAttribute::Array(items) => {
            assert_eq!(items.len(), 2);
            assert_eq!(items[1], "two");
        }
        other => panic!("not an array: {other:?}"),
    }
    assert_eq!(actual["Other"]["name"], "\u{53c2}\u{8003}");
}

/// `classic`: the typed, ordered dictionaries are filled for classic files only.
fn expect_guides(defn: &Definition, classic: bool) {
    let typed = |tag: &str| if classic { dicts(tag) } else { Vec::new() };
    let points = &defn.construction_points;
    assert_eq!(points.len(), 2);
    expect_dicts(&points[0].attribute_dictionaries, "point");
    assert_eq!(points[0].typed_attribute_dictionaries, typed("point"));
    assert!(points[0].hidden);
    assert_eq!(points[0].layer, "Guides");
    assert!(points[1].attribute_dictionaries.is_empty());
    assert!(points[1].typed_attribute_dictionaries.is_empty());
    assert_eq!(points[1].position, [7.0, 8.0, 9.0]);
    let lines = &defn.construction_lines;
    assert_eq!(lines.len(), 2);
    for (line, tag) in lines.iter().zip(["finite", "infinite"]) {
        expect_dicts(&line.attribute_dictionaries, tag);
        assert_eq!(line.typed_attribute_dictionaries, typed(tag));
        assert!(line.hidden);
        assert_eq!(line.layer, "Guides");
    }
    assert!(lines[0].start.is_some() && lines[0].end.is_some());
    assert!(lines[1].start.is_none() && lines[1].end.is_none());
    // The guides' dictionaries stay on the guides.
    assert!(defn.parsed_dictionaries.is_empty());
}

fn definition<'a>(model: &'a SkpModel, name: &str) -> &'a Definition {
    let mut found = model.definitions.values().filter(|d| d.name == name);
    let defn = found.next().unwrap_or_else(|| panic!("no {name}"));
    assert!(found.next().is_none());
    defn
}

fn classic_file() -> Vec<u8> {
    let mut b = create();
    let guides = b.add_layer("Guides", &LayerOptions::default()).unwrap();
    let mut marker = b
        .add_component_definition("Marker", &DefinitionOptions::default())
        .unwrap();
    add_guides!(marker, guides);
    let marker = marker.close().unwrap();
    b.add_instance(marker, &InstanceOptions::default()).unwrap();
    add_guides!(b, guides);
    b.add_face(
        &[[0.0; 3], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
        &FaceOptions::default(),
    )
    .unwrap();
    b.to_bytes().unwrap()
}

#[test]
fn classic_guides_round_trip_at_root_and_in_definitions() {
    let model = parse(classic_file());
    expect_guides(model.root(), true);
    expect_guides(definition(&model, "Marker"), true);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().instances.len(), 1);
}

#[test]
fn open_existing_keeps_guide_dictionaries() {
    let path = std::env::temp_dir().join(format!(
        "openskp_guide_attributes_{}.skp",
        std::process::id()
    ));
    std::fs::write(&path, classic_file()).unwrap();
    let result = open_existing(&path);
    let _ = std::fs::remove_file(&path);
    let mut result = result.unwrap();
    assert!(result.warnings.is_empty(), "{:?}", result.warnings);
    let model = parse(result.builder.to_bytes().unwrap());
    expect_guides(model.root(), true);
    expect_guides(definition(&model, "Marker"), true);
}

#[test]
fn vff_guides_round_trip_at_root_in_definitions_and_nested_groups() {
    let mut b = create_vff(VffCreateOptions::default()).unwrap();
    let guides = b.add_layer("Guides", None, false, &[]).unwrap();
    let mut marker = b
        .add_component_definition("Marker", &DefinitionOptions::default())
        .unwrap();
    add_guides!(marker, guides);
    {
        let mut inner = marker
            .add_group(&GroupOptions {
                name: Some("Inner".to_owned()),
                ..Default::default()
            })
            .unwrap();
        add_guides!(inner, guides);
        inner.close().unwrap();
    }
    let marker = marker.close().unwrap();
    b.add_instance(&marker, &InstanceOptions::default())
        .unwrap();
    add_guides!(b, guides);

    let model = parse(b.to_bytes().unwrap());
    expect_guides(model.root(), false);
    expect_guides(definition(&model, "Marker"), false);
    expect_guides(definition(&model, "Inner"), false);
}

#[test]
fn every_attribute_input_works_and_conflicts_are_rejected_before_writing() {
    let own = GuideOptions {
        attributes: dict(&[("a", 1.into())]),
        ..Default::default()
    };
    let named = GuideOptions {
        attributes: dict(&[("a", 2.into())]),
        attribute_dict_name: "Named".to_owned(),
        ..Default::default()
    };
    let several = GuideOptions {
        attribute_dicts: vec![
            ("A".to_owned(), dict(&[("k", 3.into())])),
            ("B".to_owned(), dict(&[("k", 4.into())])),
        ],
        ..Default::default()
    };
    let conflict = GuideOptions {
        attributes: dict(&[("a", 1.into())]),
        ..several.clone()
    };
    macro_rules! exercise {
        ($b:expr) => {{
            let mut b = $b;
            assert!(b.add_construction_point([1.0; 3], &conflict).is_err());
            assert!(b
                .add_construction_line([0.0; 3], Some([1.0, 0.0, 0.0]), None, &conflict)
                .is_err());
            for options in [&own, &named, &several] {
                b.add_construction_point([4.0, 5.0, 6.0], options).unwrap();
            }
            let model = parse(b.to_bytes().unwrap());
            assert!(model.root().construction_lines.is_empty());
            let points = &model.root().construction_points;
            assert_eq!(points.len(), 3);
            let value = |i: usize, d: &str, k: &str| points[i].attribute_dictionaries[d][k].clone();
            assert_eq!(value(0, "attributes", "a"), ParsedAttribute::Integer(1));
            assert_eq!(value(1, "Named", "a"), ParsedAttribute::Integer(2));
            assert_eq!(value(2, "A", "k"), ParsedAttribute::Integer(3));
            assert_eq!(value(2, "B", "k"), ParsedAttribute::Integer(4));
        }};
    }
    exercise!(create());
    exercise!(create_vff(VffCreateOptions::default()).unwrap());
}
