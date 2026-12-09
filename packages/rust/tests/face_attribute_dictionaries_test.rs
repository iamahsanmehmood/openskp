use std::path::PathBuf;

use openskp::{ParseOptions, ParsedAttribute, SkpFile};

fn python_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../python/tests/fixtures")
        .join(name)
}

#[test]
fn vff_2025_face_attribute_dictionaries() {
    let model = SkpFile::open(python_fixture("attribute_bool_time_2025.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.root().faces.len(), 1);
    let face = model.root().faces.values().next().unwrap();
    let mut dict_names: Vec<&str> = face
        .attribute_dictionaries
        .keys()
        .map(String::as_str)
        .collect();
    dict_names.sort();
    assert_eq!(dict_names, vec!["stage3", "stage3_other"]);

    let stage3 = &face.attribute_dictionaries["stage3"];
    assert_eq!(stage3["string"], ParsedAttribute::String("hello".into()));
    assert_eq!(stage3["int"], ParsedAttribute::Integer(42));
    assert_eq!(stage3["float"], ParsedAttribute::Float(1.5));
    assert_eq!(stage3["bool_true"], ParsedAttribute::Boolean(true));
    assert_eq!(stage3["bool_false"], ParsedAttribute::Boolean(false));
    assert_eq!(stage3["nothing"], ParsedAttribute::Null);
    assert_eq!(stage3["length"], ParsedAttribute::Length(60.0));
    assert_eq!(stage3["point"], ParsedAttribute::Point3d([1.0, 2.0, 3.0]));
    assert_eq!(stage3["vector"], ParsedAttribute::Vector3d([4.0, 5.0, 6.0]));
    assert_eq!(stage3["timestamp"], ParsedAttribute::Time(1_700_000_000));
    assert_eq!(
        stage3["array"],
        ParsedAttribute::Array(vec![
            ParsedAttribute::Integer(1),
            ParsedAttribute::String("two".into()),
            ParsedAttribute::Float(3.5),
            ParsedAttribute::Boolean(true),
        ])
    );
    assert_eq!(
        stage3["nested"],
        ParsedAttribute::Array(vec![
            ParsedAttribute::Integer(1),
            ParsedAttribute::Array(vec![
                ParsedAttribute::Integer(2),
                ParsedAttribute::Array(vec![
                    ParsedAttribute::Integer(3),
                    ParsedAttribute::Integer(4),
                ]),
            ]),
        ])
    );
    assert_eq!(
        face.attribute_dictionaries["stage3_other"]["key"],
        ParsedAttribute::String("value".into())
    );

    for defn in model.definitions.values() {
        assert!(!defn.faces.is_empty());
        for def_face in defn.faces.values() {
            assert!(def_face.attribute_dictionaries.is_empty());
        }
    }
}

#[test]
fn vff_face_uv_multiple_dicts_empty_dict_and_component_face() {
    let model = SkpFile::open(python_fixture("face_attribute_dictionaries_vff.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.root().faces.len(), 2);
    let attributed: Vec<_> = model
        .root()
        .faces
        .values()
        .filter(|f| !f.attribute_dictionaries.is_empty())
        .collect();
    let plain: Vec<_> = model
        .root()
        .faces
        .values()
        .filter(|f| f.attribute_dictionaries.is_empty())
        .collect();
    assert_eq!(attributed.len(), 1);
    assert_eq!(plain.len(), 1);

    let uv_face = attributed[0];
    assert!(uv_face.uv_transform.is_some());
    let mut names: Vec<&str> = uv_face
        .attribute_dictionaries
        .keys()
        .map(String::as_str)
        .collect();
    names.sort();
    assert_eq!(names, vec!["empty_bag", "panel_info", "qa_notes"]);

    let panel_info = &uv_face.attribute_dictionaries["panel_info"];
    assert_eq!(panel_info["code"], ParsedAttribute::String("P-101".into()));
    assert_eq!(panel_info["count"], ParsedAttribute::Integer(7));
    assert_eq!(panel_info["ratio"], ParsedAttribute::Float(0.75));
    assert_eq!(panel_info["flag"], ParsedAttribute::Boolean(true));
    assert_eq!(panel_info["span"], ParsedAttribute::Length(12.5));
    assert_eq!(
        panel_info["origin"],
        ParsedAttribute::Point3d([1.0, 2.0, 3.0])
    );
    assert_eq!(
        panel_info["axis"],
        ParsedAttribute::Vector3d([0.0, 0.0, 1.0])
    );
    assert_eq!(panel_info["stamp"], ParsedAttribute::Time(1_700_000_100));
    assert_eq!(
        panel_info["tags"],
        ParsedAttribute::Array(vec![
            ParsedAttribute::String("a".into()),
            ParsedAttribute::Integer(2),
            ParsedAttribute::Boolean(false),
        ])
    );
    assert_eq!(panel_info["empty_val"], ParsedAttribute::Null);
    assert_eq!(
        uv_face.attribute_dictionaries["qa_notes"]["grade"],
        ParsedAttribute::String("A".into())
    );
    assert!(uv_face.attribute_dictionaries["empty_bag"].is_empty());

    let panel_def = model
        .definitions
        .values()
        .find(|d| d.name == "PanelDef")
        .expect("PanelDef");
    assert_eq!(panel_def.faces.len(), 1);
    let comp_face = panel_def.faces.values().next().unwrap();
    assert_eq!(comp_face.attribute_dictionaries.len(), 1);
    assert_eq!(
        comp_face.attribute_dictionaries["comp_face"]["side"],
        ParsedAttribute::String("front".into())
    );
    assert_eq!(
        comp_face.attribute_dictionaries["comp_face"]["index"],
        ParsedAttribute::Integer(3)
    );
}

#[test]
fn classic_face_attribute_dictionaries_regression() {
    let model = SkpFile::open(python_fixture("legacy_attribute_dictionaries_2017.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    let sree = model
        .definitions
        .values()
        .find(|d| d.name == "Sree")
        .expect("Sree");
    assert_eq!(sree.faces.len(), 110);
    let marked: Vec<_> = sree
        .faces
        .values()
        .filter(|f| !f.attribute_dictionaries.is_empty())
        .collect();
    assert_eq!(marked.len(), 76);
    for f in marked {
        let names: Vec<&str> = f
            .attribute_dictionaries
            .keys()
            .map(String::as_str)
            .collect();
        assert_eq!(names, vec!["TT_Vertex2"]);
        let keys: Vec<&str> = f.attribute_dictionaries["TT_Vertex2"]
            .keys()
            .map(String::as_str)
            .collect();
        assert_eq!(keys, vec!["uv_marker"]);
    }

    let box_def = model
        .definitions
        .values()
        .find(|d| d.name == "dc_fixture_box")
        .expect("dc_fixture_box");
    assert_eq!(box_def.faces.len(), 6);
    assert!(box_def
        .faces
        .values()
        .all(|f| f.attribute_dictionaries.is_empty()));
}
