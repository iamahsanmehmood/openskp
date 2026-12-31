use std::collections::BTreeMap;

use super::common::{bytes, concat, f64s, tlv};
use openskp::internal::{
    build_model, collect_definitions, collect_geometry, parse_tlv_recursive, FaceLoops,
    GeometryBuilder, RawDefinition, RawFace, RawParsed,
};
use openskp::{AttributeKind, ParseOptions, ParsedAttrDictionaries, ParsedAttribute};

fn geometry(b: &[u8]) -> GeometryBuilder {
    let mut builder = GeometryBuilder::default();
    collect_geometry(&parse_tlv_recursive(b, 0, b.len()).unwrap(), &mut builder).unwrap();
    builder
}

fn uv_payload(front: Option<&[f64]>, back: Option<&[f64]>) -> Vec<u8> {
    let side = |tag: &str, m: &[f64]| {
        tlv(
            tag,
            &tlv(
                "1327",
                &concat(&[&tlv("1427", &[1]), &tlv("1527", &f64s(m))]),
            ),
        )
    };
    let mut sides = Vec::new();
    if let Some(f) = front {
        sides.extend(side("1127", f));
    }
    if let Some(b) = back {
        sides.extend(side("1227", b));
    }
    concat(&[
        &tlv("DE05", &[0x2a]),
        &tlv("DD05", &tlv("B136", &tlv("B236", &tlv("1027", &sides)))),
    ])
}

#[test]
fn reads_instance_material_and_default() {
    let painted = geometry(&tlv(
        "6419",
        &concat(&[
            &tlv("6719", &[5]),
            &tlv("D007", &tlv("D107", &[0x33, 0x73])),
        ]),
    ));
    assert_eq!(painted.instances.len(), 1);
    assert_eq!(painted.instances[0].ref_idx, Some(5));
    assert_eq!(painted.instances[0].material_id, Some(0x7333));

    let unpainted = geometry(&tlv("6419", &tlv("6719", &[5])));
    assert_eq!(unpainted.instances.len(), 1);
    assert!(unpainted.instances[0].material_id.is_none());
}

#[test]
fn extracts_front_and_back_uv_transforms() {
    let front = [0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 96.0, -96.0, 1.0];
    let back: Vec<f64> = front.iter().map(|v| v * 2.0).collect();
    let face_data = concat(&[
        &tlv("DE05", &[0x2a]),
        &tlv("D007", &tlv("DC05", &uv_payload(Some(&front), Some(&back)))),
    ]);
    let builder = geometry(&tlv("AC0D", &face_data));
    let face = &builder.faces[&0x2a];
    let Some(face_uv) = face.uv.as_deref() else {
        panic!("uv payload must be present");
    };
    assert_eq!(
        face_uv.transform.as_ref().map(|m| m.to_vec()),
        Some(front.to_vec())
    );
    assert_eq!(
        face_uv.transform_back.as_ref().map(|m| m.to_vec()),
        Some(back.to_vec())
    );
}

#[test]
fn leaves_uv_transforms_empty_without_mapping_block() {
    let builder = geometry(&tlv(
        "AC0D",
        &concat(&[
            &tlv("DE05", &[0x2a]),
            &tlv("D007", &tlv("DC05", &tlv("DE05", &[0x2a]))),
        ]),
    ));
    let face = &builder.faces[&0x2a];
    assert!(face.uv.is_none());
    assert!(face.attribute.is_none());
}

#[test]
fn extracts_wrapped_image_placement() {
    let builder = geometry(&tlv("9013", &tlv("401F", &tlv("6419", &tlv("6719", &[7])))));
    assert_eq!(builder.instances.len(), 1);
    assert_eq!(builder.instances[0].ref_idx, Some(7));
}

#[test]
fn marks_image_and_always_faces_camera_definitions() {
    let image = tlv(
        "7C15",
        &concat(&[
            &tlv("DE05", &[1]),
            &tlv("7E15", &bytes("imagen#1")),
            &tlv("8315", &[2]),
        ]),
    );
    let billboard = tlv(
        "7C15",
        &concat(&[
            &tlv("DE05", &[2]),
            &tlv("7E15", &bytes("Susan")),
            &tlv("581B", &concat(&[&tlv("5D1B", &[1]), &tlv("5E1B", &[1])])),
        ]),
    );
    let ordinary = tlv(
        "7C15",
        &concat(&[
            &tlv("DE05", &[3]),
            &tlv("7E15", &bytes("Chair")),
            &tlv("581B", &concat(&[&tlv("5D1B", &[0]), &tlv("5E1B", &[0])])),
        ]),
    );
    let all = concat(&[&image, &billboard, &ordinary]);
    let mut definitions: BTreeMap<i64, RawDefinition> = BTreeMap::new();
    collect_definitions(
        &parse_tlv_recursive(&all, 0, all.len()).unwrap(),
        &mut definitions,
    )
    .unwrap();

    assert!(definitions[&1].is_image);
    assert!(!definitions[&2].is_image);
    assert!(definitions[&2].always_faces_camera);
    assert!(definitions[&2].shadows_face_sun);
    assert!(!definitions[&3].always_faces_camera);
    assert!(!definitions[&3].shadows_face_sun);
}

#[test]
fn extracts_back_material_and_edge_flags() {
    let face_builder = geometry(&tlv(
        "AC0D",
        &concat(&[&tlv("DE05", &[0x2a]), &tlv("AF0D", &[0x85, 0x8b, 0x06])]),
    ));
    let face = &face_builder.faces[&0x2a];
    assert!(face.material_id.is_none());
    assert_eq!(face.back_material_id, Some(0x068b85));

    let edge = |id: u8, flags: u8| {
        tlv(
            "B80B",
            &concat(&[&tlv("DE05", &[id]), &tlv("D007", &tlv("D307", &[flags]))]),
        )
    };
    let edge_builder = geometry(&concat(&[&edge(1, 0x06), &edge(2, 0x07), &edge(3, 0x1e)]));
    assert_eq!(edge_builder.edge_flags[&1], 0x06);
    assert_eq!(edge_builder.edge_flags[&2], 0x07);
    assert_eq!(edge_builder.edge_flags[&3], 0x1e);
}

// Python port extension: an edge's own D007 > D207 layer id and its BB0B curve.
#[test]
fn extracts_edge_layer_and_curve() {
    let e = tlv(
        "B80B",
        &concat(&[
            &tlv("DE05", &[9]),
            &tlv("D007", &tlv("D207", &[0x12, 0x01])),
            &tlv("BB0B", &[0x40]),
        ]),
    );
    let b = geometry(&e);
    assert_eq!(b.edge_layers[&9], 0x0112);
    assert_eq!(b.edge_curves[&9], 0x40);
}

#[test]
fn section_plane_text_dimension_defaults_empty() {
    let builder = GeometryBuilder::default();
    assert!(builder.section_planes.is_empty());
    assert!(builder.texts.is_empty());
    assert!(builder.dimensions.is_empty());
}

// Multi-value-type decoding for attribute dictionaries. A 6419 instance's
// D007/DC05 payload holds a B436 (dictionary name) node followed by a sibling
// B536 (entries) node holding B636 (key) / A438 (type-tagged value) pairs.

fn entry_value(inner: &[u8]) -> Vec<u8> {
    tlv("A438", inner)
}

fn entry(key: &str, inner: &[u8]) -> Vec<u8> {
    concat(&[&tlv("B636", &bytes(key)), &entry_value(inner)])
}

fn named_dict(name: &str, entries: &[u8]) -> Vec<u8> {
    concat(&[&tlv("B436", &bytes(name)), &tlv("B536", entries)])
}

fn attribute_dicts_for(dc05: &[u8]) -> ParsedAttrDictionaries {
    geometry(&tlv("6419", &tlv("D007", &tlv("DC05", dc05))))
        .instances
        .remove(0)
        .attribute_dicts
}

#[test]
fn attribute_dictionaries_group_entries_by_dictionary_name() {
    let dicts = attribute_dicts_for(&named_dict(
        "fbd-einfo",
        &entry("code", &tlv("AD38", &bytes("Ks"))),
    ));
    assert_eq!(dicts["fbd-einfo"]["code"], "Ks");
}

// Every named dictionary lands on attribute_dicts with native types;
// properties remains the stringified view of dynamic_attributes.
#[test]
fn attribute_dictionaries_keep_two_dictionaries_distinct() {
    let builder = geometry(&tlv(
        "6419",
        &tlv(
            "D007",
            &tlv(
                "DC05",
                &concat(&[
                    &named_dict(
                        "dynamic_attributes",
                        &entry("width", &tlv("AD38", &bytes("10"))),
                    ),
                    &named_dict("SU_InstanceSet", &entry("Owner", &tlv("AD38", &bytes("")))),
                    &named_dict("FrameBuilder", &entry("name", &tlv("AD38", &bytes("W-2")))),
                ]),
            ),
        ),
    ));
    let instance = &builder.instances[0];
    assert_eq!(instance.properties["width"], "10");
    assert_eq!(instance.attribute_dicts["FrameBuilder"]["name"], "W-2");
    assert_eq!(
        instance.attribute_dicts["dynamic_attributes"]["width"],
        "10"
    );
    assert_eq!(instance.attribute_dicts["SU_InstanceSet"]["Owner"], "");
}

#[test]
fn attribute_dictionaries_decode_length_and_float_as_distinct_tags_both_f64() {
    let entries = concat(&[
        &entry("depth", &tlv("AF38", &f64s(&[15.5]))),
        &entry("price", &tlv("A938", &f64s(&[120.0]))),
    ]);
    let dicts = attribute_dicts_for(&named_dict("fbd-einfo", &entries));
    let depth = &dicts["fbd-einfo"]["depth"];
    let price = &dicts["fbd-einfo"]["price"];
    // Same f64 payload; AF38 keeps its Length kind so it can be written back.
    assert_eq!(depth.kind(), AttributeKind::Length);
    assert_eq!(depth.number(), 15.5);
    assert_eq!(price.kind(), AttributeKind::Float);
    assert_eq!(price.number(), 120.0);
    assert_eq!(depth.to_string(), "15.5");
    assert_eq!(price.to_string(), "120");
}

// `set_attribute(..., Time.at(1700000000))` in SketchUp 2025: A438 { AC38 u32 }.
#[test]
fn attribute_dictionaries_decode_time_value() {
    let entries = concat(&[
        &entry("time", &tlv("AC38", &1_700_000_000u32.to_le_bytes())),
        &entry("late", &tlv("AC38", &u32::MAX.to_le_bytes())),
        &entry("short", &tlv("AC38", &[1, 2, 3])),
    ]);
    let dicts = attribute_dicts_for(&named_dict("d", &entries));
    assert_eq!(dicts["d"]["time"], ParsedAttribute::Time(1_700_000_000));
    assert_eq!(dicts["d"]["late"], ParsedAttribute::Time(4_294_967_295));
    assert_eq!(dicts["d"]["late"].to_string(), "4294967295");
    assert_eq!(dicts["d"]["short"], ParsedAttribute::Null);
}

// SketchUp 2024 `set_attribute(..., true)` on a face or instance: A438 { AA38 01 }.
#[test]
fn attribute_dictionaries_decode_boolean_value() {
    let entries = concat(&[
        &entry("is_a_face", &tlv("AA38", &[1])),
        &entry("flag", &tlv("AA38", &[0])),
    ]);
    let dicts = attribute_dicts_for(&named_dict("SPIRIT_ELEMENT_DICT", &entries));
    let yes = &dicts["SPIRIT_ELEMENT_DICT"]["is_a_face"];
    let no = &dicts["SPIRIT_ELEMENT_DICT"]["flag"];
    assert_eq!(*yes, ParsedAttribute::Boolean(true));
    assert_eq!(yes.integer(), 1);
    assert_eq!(*no, ParsedAttribute::Boolean(false));
    assert_eq!(no.integer(), 0);
    assert_eq!(yes.to_string(), "1");
}

#[test]
fn attribute_dictionaries_decode_integer_value() {
    let dicts = attribute_dicts_for(&named_dict(
        "fbd-einfo",
        &entry("angle", &tlv("A738", &(-7i32).to_le_bytes())),
    ));
    let angle = &dicts["fbd-einfo"]["angle"];
    assert_eq!(angle.kind(), AttributeKind::Integer);
    assert_eq!(angle.integer(), -7);
    assert_eq!(angle.to_string(), "-7");
}

#[test]
fn attribute_dictionaries_decode_empty_a438_as_null() {
    let dicts = attribute_dicts_for(&named_dict("fbd-einfo", &entry("child_thickness", &[])));
    assert_eq!(dicts["fbd-einfo"]["child_thickness"], ParsedAttribute::Null);
    assert_eq!(dicts["fbd-einfo"]["child_thickness"].to_string(), "");
}

#[test]
fn attribute_dictionaries_decode_point3d_and_vector3d() {
    let point = tlv("B438", &f64s(&[0.0, 0.807085, 14.6551]));
    let vector = tlv("B538", &f64s(&[1.0, 0.0, 0.0]));
    let entries = concat(&[&entry("end_pos", &point), &entry("vector_new", &vector)]);
    let dicts = attribute_dicts_for(&named_dict("fbd-einfo", &entries));
    let end_pos = &dicts["fbd-einfo"]["end_pos"];
    let vector_new = &dicts["fbd-einfo"]["vector_new"];
    assert_eq!(end_pos.kind(), AttributeKind::Vec);
    assert_eq!(*end_pos, ParsedAttribute::Point3d([0.0, 0.807085, 14.6551]));
    assert_eq!(vector_new.kind(), AttributeKind::Vec);
    assert_eq!(*vector_new, ParsedAttribute::Vector3d([1.0, 0.0, 0.0]));
    assert_eq!(end_pos.to_string(), "0,0.807085,14.6551");
    assert_eq!(vector_new.to_string(), "1,0,0");
}

#[test]
fn attribute_dictionaries_decode_empty_array() {
    let dicts = attribute_dicts_for(&named_dict(
        "fbd-einfo",
        &entry("added_bolt_holes", &tlv("AE38", &[])),
    ));
    let holes = &dicts["fbd-einfo"]["added_bolt_holes"];
    assert_eq!(holes.kind(), AttributeKind::Array);
    assert!(holes.array().is_empty());
    assert_eq!(holes.to_string(), "");
}

#[test]
fn attribute_dictionaries_decode_array_of_floats() {
    let elems = concat(&[
        &entry_value(&tlv("A938", &f64s(&[0.728]))),
        &entry_value(&tlv("A938", &f64s(&[11.358]))),
        &entry_value(&tlv("A938", &f64s(&[14.655]))),
    ]);
    let dicts = attribute_dicts_for(&named_dict(
        "fbd-einfo",
        &entry("flangeholes", &tlv("AE38", &elems)),
    ));
    let holes = &dicts["fbd-einfo"]["flangeholes"];
    assert_eq!(holes.kind(), AttributeKind::Array);
    assert_eq!(holes.array().len(), 3);
    assert_eq!(holes.array()[0].number(), 0.728);
    assert_eq!(holes.to_string(), "0.728,11.358,14.655");
}

// fbd-profile-cords style [[x, y], [x, y]] - an array of arrays.
#[test]
fn attribute_dictionaries_decode_nested_array() {
    let inner1 = concat(&[
        &entry_value(&tlv("A938", &f64s(&[25.17]))),
        &entry_value(&tlv("A938", &f64s(&[0.07]))),
    ]);
    let inner2 = concat(&[
        &entry_value(&tlv("A938", &f64s(&[25.17]))),
        &entry_value(&tlv("A938", &f64s(&[15.35]))),
    ]);
    let outer = concat(&[
        &entry_value(&tlv("AE38", &inner1)),
        &entry_value(&tlv("AE38", &inner2)),
    ]);
    let dicts = attribute_dicts_for(&named_dict(
        "fbd-einfo",
        &entry("lip_side1_cords", &tlv("AE38", &outer)),
    ));
    let cords = &dicts["fbd-einfo"]["lip_side1_cords"];
    assert_eq!(cords.kind(), AttributeKind::Array);
    assert_eq!(cords.array().len(), 2);
    assert_eq!(cords.array()[0].kind(), AttributeKind::Array);
    assert_eq!(cords.to_string(), "25.17,0.07,25.17,15.35");
}

#[test]
fn attribute_dictionaries_keep_commas_for_leading_empty_array_elements() {
    let leading_null = concat(&[&entry_value(&[]), &entry_value(&tlv("AD38", &bytes("x")))]);
    let two_nulls = concat(&[&entry_value(&[]), &entry_value(&[])]);
    let leading_empty_str = concat(&[
        &entry_value(&tlv("AD38", &[])),
        &entry_value(&tlv("AD38", &bytes("x"))),
    ]);
    let leading_empty_arr = concat(&[
        &entry_value(&tlv("AE38", &[])),
        &entry_value(&tlv("AD38", &bytes("x"))),
    ]);
    let middle_null = concat(&[
        &entry_value(&tlv("A738", &1i32.to_le_bytes())),
        &entry_value(&[]),
        &entry_value(&tlv("AD38", &bytes("x"))),
    ]);
    let trailing_null = concat(&[&entry_value(&tlv("AD38", &bytes("x"))), &entry_value(&[])]);
    let entries = concat(&[
        &entry("leading_null", &tlv("AE38", &leading_null)),
        &entry("two_nulls", &tlv("AE38", &two_nulls)),
        &entry("leading_empty_str", &tlv("AE38", &leading_empty_str)),
        &entry("leading_empty_arr", &tlv("AE38", &leading_empty_arr)),
        &entry("middle_null", &tlv("AE38", &middle_null)),
        &entry("trailing_null", &tlv("AE38", &trailing_null)),
    ]);
    let dicts = attribute_dicts_for(&named_dict("dynamic_attributes", &entries));
    let props = openskp::stringify_attr_dict(&dicts["dynamic_attributes"]);
    assert_eq!(props["leading_null"], ",x");
    assert_eq!(props["two_nulls"], ",");
    assert_eq!(props["leading_empty_str"], ",x");
    assert_eq!(props["leading_empty_arr"], ",x");
    assert_eq!(props["middle_null"], "1,,x");
    assert_eq!(props["trailing_null"], "x,");
}

// A type tag this decoder doesn't know is left as Null rather than
// misinterpreted.
#[test]
fn attribute_dictionaries_leave_unrecognized_value_tag_as_null() {
    let dicts = attribute_dicts_for(&named_dict(
        "fbd-einfo",
        &entry("mystery", &tlv("EE99", &[0x01, 0x02])),
    ));
    assert_eq!(dicts["fbd-einfo"]["mystery"], ParsedAttribute::Null);
    assert_eq!(dicts["fbd-einfo"]["mystery"].to_string(), "");
}

#[test]
fn reads_the_from_position_of_a_construction_point() {
    let point = |rest: &[&[u8]]| {
        tlv(
            "6C42",
            &concat(&[&tlv("6D42", &f64s(&[1.0, 2.0, 3.0])), &concat(rest)]),
        )
    };
    let from = tlv("6E42", &f64s(&[4.0, 5.0, 6.0]));
    let builder = geometry(&tlv(
        "9213",
        &concat(&[
            &point(&[&from, &tlv("6F42", &[1])]),
            &point(&[&from, &tlv("6F42", &[0])]),
            // Neither block, and both cut short: a plain point.
            &point(&[]),
            &point(&[&tlv("6E42", &f64s(&[4.0, 5.0])), &tlv("6F42", &[])]),
        ]),
    ));
    let read: Vec<_> = builder
        .construction_points
        .iter()
        .map(|p| (p.position, p.from_position, p.display_as_line))
        .collect();
    let position = [1.0, 2.0, 3.0];
    assert_eq!(
        read,
        [
            (position, [4.0, 5.0, 6.0], true),
            (position, [4.0, 5.0, 6.0], false),
            (position, [0.0; 3], false),
            (position, [0.0; 3], false),
        ]
    );
}

#[test]
fn extracts_vff_construction_point_and_line() {
    let builder = geometry(&concat(&[
        &tlv(
            "9213",
            &tlv(
                "6C42",
                &concat(&[
                    &tlv("6D42", &f64s(&[1.0, 2.0, 3.0])),
                    &tlv("6E42", &f64s(&[0.0, 0.0, 0.0])),
                    &tlv("6F42", &[0]),
                ]),
            ),
        ),
        &tlv(
            "9113",
            &concat(&[
                &tlv(
                    "6942",
                    &tlv("6A42", &f64s(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 12.0])),
                ),
                &tlv(
                    "6942",
                    &tlv("6A42", &f64s(&[0.0, 0.0, 4.0, 0.0, 0.0, 1.0, -1e30, 1e30])),
                ),
            ]),
        ),
    ]));
    assert_eq!(builder.construction_points.len(), 1);
    assert_eq!(builder.construction_points[0].position, [1.0, 2.0, 3.0]);
    // No drawing-element base: visible, default layer.
    assert!(!builder.construction_points[0].hidden);
    assert!(builder.construction_points[0].layer.is_empty());
    assert_eq!(builder.construction_lines.len(), 2);
    assert!(builder.construction_lines[0].start.is_some());
    assert_eq!(builder.construction_lines[0].end.unwrap()[0], 12.0);
    assert!(builder.construction_lines[1].start.is_none());
    assert!(builder.construction_lines[1].end.is_none());
    assert_eq!(builder.construction_lines[1].point[2], 4.0);
    assert!(!builder.construction_lines[0].hidden);
    assert!(builder.construction_lines[0].layer.is_empty());
}

// Ported from the C++ geometry_test.cpp (openskp#475).
#[test]
fn reads_vff_guide_hidden_flag_and_layer() {
    // 6842 > D007 > D307 display flags (0x06 base, +0x01 hidden), D207 layer id.
    let drawbase = |flags: u8, layer: Option<u8>| {
        let d307 = tlv("D307", &[flags]);
        let d007 = match layer {
            Some(l) => concat(&[&tlv("D207", &[l]), &d307]),
            None => d307,
        };
        tlv("6842", &tlv("D007", &d007))
    };
    let builder = geometry(&concat(&[
        &tlv(
            "9213",
            &concat(&[
                &tlv(
                    "6C42",
                    &concat(&[&drawbase(0x07, None), &tlv("6D42", &f64s(&[1.0, 2.0, 3.0]))]),
                ),
                &tlv(
                    "6C42",
                    &concat(&[
                        &drawbase(0x06, Some(4)),
                        &tlv("6D42", &f64s(&[4.0, 5.0, 6.0])),
                    ]),
                ),
            ]),
        ),
        &tlv(
            "9113",
            &tlv(
                "6942",
                &concat(&[
                    &drawbase(0x07, Some(3)),
                    &tlv("6A42", &f64s(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 12.0])),
                ]),
            ),
        ),
    ]));
    let points = &builder.construction_points;
    assert_eq!(points.len(), 2);
    assert!(points[0].hidden);
    assert!(points[0].layer.is_empty());
    assert!(!points[1].hidden);
    assert_eq!(points[1].layer, "4");
    let lines = &builder.construction_lines;
    assert_eq!(lines.len(), 1);
    assert!(lines[0].hidden);
    assert_eq!(lines[0].layer, "3");
}

// Ported from the C++ geometry_test.cpp (openskp#1009).
#[test]
fn reads_vff_guide_attribute_dictionaries() {
    // Same place as on edges and faces: 6842 > D007 > DC05, beside the display
    // flags and layer.
    let drawbase = |tag: &str| {
        let dicts = named_dict("MyPlugin", &entry("tag", &tlv("AD38", &bytes(tag))));
        tlv(
            "6842",
            &tlv(
                "D007",
                &concat(&[&tlv("DC05", &dicts), &tlv("D307", &[0x07])]),
            ),
        )
    };
    let builder = geometry(&concat(&[
        &tlv(
            "9213",
            &concat(&[
                &tlv(
                    "6C42",
                    &concat(&[&drawbase("point"), &tlv("6D42", &f64s(&[1.0, 2.0, 3.0]))]),
                ),
                &tlv("6C42", &tlv("6D42", &f64s(&[4.0, 5.0, 6.0]))),
            ]),
        ),
        &tlv(
            "9113",
            &tlv(
                "6942",
                &concat(&[
                    &drawbase("line"),
                    &tlv("6A42", &f64s(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 12.0])),
                ]),
            ),
        ),
    ]));
    let points = &builder.construction_points;
    assert_eq!(points.len(), 2);
    assert_eq!(points[0].attribute_dictionaries["MyPlugin"]["tag"], "point");
    assert!(points[0].hidden);
    assert!(points[1].attribute_dictionaries.is_empty());
    let lines = &builder.construction_lines;
    assert_eq!(lines.len(), 1);
    assert_eq!(lines[0].attribute_dictionaries["MyPlugin"]["tag"], "line");
}

// A varint wider than 64 bits is an error, not a silent truncation.
#[test]
fn oversized_entity_id_is_an_error() {
    let bad = tlv(
        "C409",
        &concat(&[&tlv("DE05", &[1; 9]), &tlv("C509", &f64s(&[0.0, 0.0, 0.0]))]),
    );
    let mut builder = GeometryBuilder::default();
    let nodes = parse_tlv_recursive(&bad, 0, bad.len()).unwrap();
    assert!(collect_geometry(&nodes, &mut builder).is_err());
}

#[test]
fn vff_definition_and_instance_guids_use_canonical_uuid_order() {
    let native = [
        0xc5, 0xe9, 0x14, 0x16, 0x0b, 0x8c, 0x33, 0x40, 0x88, 0x81, 0xdd, 0xe6, 0x2e, 0x6e, 0x2d,
        0x80,
    ];
    let canonical = "1614E9C58C0B40338881DDE62E6E2D80";
    let def_bytes = tlv(
        "7C15",
        &concat(&[
            &tlv("DE05", &[1]),
            &tlv("7D15", &native),
            &tlv("7E15", &bytes("Shelf")),
        ]),
    );
    let mut raw = RawParsed::default();
    let nodes = parse_tlv_recursive(&def_bytes, 0, def_bytes.len()).unwrap();
    collect_definitions(&nodes, &mut raw.definitions).unwrap();
    raw.root.builder = geometry(&tlv("6419", &tlv("6819", &native)));
    assert_eq!(raw.definitions.len(), 1);
    assert_eq!(raw.definitions[&1].guid, canonical);
    assert_eq!(raw.root.builder.instances.len(), 1);
    assert_eq!(raw.root.builder.instances[0].ref_guid, canonical);
    assert!(raw.root.builder.instances[0].ref_idx.is_none());
    let model = build_model(raw, &ParseOptions::default());
    assert_eq!(model.root().instances[0].guid, model.definitions[&1].guid);
}

#[test]
fn definition_dictionaries_keep_native_types_without_child_attributes() {
    let values = concat(&[
        &entry("flag", &tlv("AA38", &[1])),
        &entry("count", &tlv("A738", &(-7i32).to_le_bytes())),
        &entry("nothing", &[]),
        &entry(
            "values",
            &tlv(
                "AE38",
                &concat(&[
                    &entry_value(&tlv("A938", &f64s(&[2.5]))),
                    &entry_value(&tlv("AD38", &bytes("abc"))),
                ]),
            ),
        ),
    ]);
    let plugin_dict = named_dict("Plugin", &values);
    let own = tlv("8813", &tlv("D007", &tlv("DC05", &plugin_dict)));
    let child_dict = named_dict("Plugin", &entry("flag", &tlv("AA38", &[0])));
    let child = tlv(
        "6419",
        &concat(&[&tlv("6719", &[2]), &tlv("D007", &tlv("DC05", &child_dict))]),
    );
    let raw_bytes = concat(&[
        &tlv("7C15", &concat(&[&tlv("DE05", &[1]), &own, &child])),
        &tlv("7C15", &concat(&[&tlv("DE05", &[2]), &child])),
    ]);
    let mut raw = RawParsed::default();
    let nodes = parse_tlv_recursive(&raw_bytes, 0, raw_bytes.len()).unwrap();
    collect_definitions(&nodes, &mut raw.definitions).unwrap();
    assert_eq!(raw.definitions.len(), 2);
    let model = build_model(raw, &ParseOptions::default());
    let attrs = &model.definitions[&1].parsed_dictionaries["Plugin"];
    assert_eq!(attrs["flag"], ParsedAttribute::Boolean(true));
    assert_eq!(attrs["count"], ParsedAttribute::Integer(-7));
    assert_eq!(attrs["nothing"], ParsedAttribute::Null);
    let array = attrs["values"].array();
    assert_eq!(array.len(), 2);
    assert_eq!(array[0], ParsedAttribute::Float(2.5));
    assert_eq!(array[1], ParsedAttribute::String("abc".into()));
    assert!(model.definitions[&2].parsed_dictionaries.is_empty());
    assert_eq!(model.definitions[&1].instances.len(), 1);
    assert_eq!(
        model.definitions[&1].instances[0].attribute_dictionaries["Plugin"]["flag"],
        ParsedAttribute::Boolean(false)
    );
}

/// Why: the streaming reader walks VFF records as zero-copy spans instead of a
/// parsed TlvNode tree, so both views of the same TLV bytes must produce the
/// exact same GeometryBuilder for nested containers (a vertex, an edge with
/// display/layer/curve attributes and a component instance).
#[test]
fn span_view_matches_tree_collectors() {
    let records = concat(&[
        &tlv(
            "C409",
            &concat(&[&tlv("DE05", &[1]), &tlv("C509", &f64s(&[1.0, 2.0, 3.0]))]),
        ),
        &tlv(
            "B80B",
            &concat(&[
                &tlv("DE05", &[2]),
                &tlv("B90B", &[1]),
                &tlv("BA0B", &[3]),
                &tlv("D007", &concat(&[&tlv("D307", &[18]), &tlv("D207", &[1])])),
                &tlv("BB0B", &[4]),
            ]),
        ),
        &tlv(
            "6419",
            &concat(&[
                &tlv("DE05", &[7]),
                &tlv("6519", &bytes("Shelf")),
                &tlv("6719", &[1]),
                &tlv("6619", &f64s(&[1.0; 13])),
            ]),
        ),
    ]);
    // Wrap in a container so both views iterate the same siblings.
    let wrapped = tlv("F401", &records);

    let nodes = parse_tlv_recursive(&wrapped, 0, wrapped.len()).unwrap();
    let mut from_tree = GeometryBuilder::default();
    collect_geometry(&nodes, &mut from_tree).unwrap();

    let root =
        match openskp::internal::geometry::SpanNode::try_new(&wrapped, 0, wrapped.len() - 6, 0) {
            Ok(root) => root,
            Err(e) => panic!("root span must fit its buffer: {e}"),
        };
    let mut from_spans = GeometryBuilder::default();
    collect_geometry(std::iter::once(root), &mut from_spans).unwrap();

    assert_eq!(from_spans, from_tree);
    assert_eq!(from_spans.vertices.len(), 1);
    assert_eq!(from_spans.edges.len(), 1);
    assert_eq!(from_spans.instances.len(), 1);
}

/// Why: `RawFace` stores the common no-hole face as `FaceLoops::Single` with
/// no extra outer Vec allocation, and only promotes to `FaceLoops::Multi` for
/// a face with holes; the public `Face::loops` shape must stay identical.
#[test]
fn face_loops_single_and_multi_round_trip_to_public_loops() {
    let co = |edge: u8| {
        tlv(
            "A00F",
            &concat(&[&tlv("A10F", &[edge]), &tlv("A20F", &[0])]),
        )
    };
    let loop_tlv = |edges: &[u8]| {
        let children: Vec<Vec<u8>> = edges.iter().map(|&e| co(e)).collect();
        let refs: Vec<&[u8]> = children.iter().map(Vec::as_slice).collect();
        tlv("9411", &concat(&refs))
    };
    let face = |id: u8, edges: &[&[u8]]| {
        let loops: Vec<Vec<u8>> = edges.iter().map(|es| loop_tlv(es)).collect();
        let refs: Vec<&[u8]> = loops.iter().map(Vec::as_slice).collect();
        tlv(
            "AC0D",
            &concat(&[&tlv("DE05", &[id]), &tlv("AE0D", &concat(&refs))]),
        )
    };
    let data = concat(&[
        &face(1, &[&[1, 2, 3]]),
        &face(2, &[&[1, 2, 4, 5], &[6, 7, 8]]),
    ]);
    let builder = geometry(&data);
    assert!(matches!(builder.faces[&1].loops, FaceLoops::Single(ref v) if v.len() == 3));
    assert!(matches!(builder.faces[&2].loops, FaceLoops::Multi(ref v) if v.len() == 2));

    let mut parsed = RawParsed::default();
    parsed.root.builder = builder;
    let model = build_model(parsed, &ParseOptions::default());
    assert_eq!(model.root().faces[&1].loops.len(), 1);
    assert_eq!(model.root().faces[&1].loops[0].len(), 3);
    assert_eq!(model.root().faces[&2].loops.len(), 2);
    assert_eq!(model.root().faces[&2].loops[0].len(), 4);
    assert_eq!(model.root().faces[&2].loops[1].len(), 3);
}

/// Why: boxing the rare UV and attribute payloads is what keeps RawFace small
/// (about 136 bytes instead of 408) for every face in a large model; a face
/// with no DC05 mapping or dictionaries must not allocate either box, while a
/// face that has them must still expose them through the public Face.
#[test]
fn raw_face_boxes_uv_and_attributes_only_when_present() {
    #[cfg(target_pointer_width = "64")]
    assert_eq!(std::mem::size_of::<RawFace>(), 136);

    let plain = geometry(&tlv(
        "AC0D",
        &concat(&[
            &tlv("DE05", &[1]),
            &tlv("D007", &tlv("DC05", &tlv("DE05", &[1]))),
        ]),
    ));
    assert!(plain.faces[&1].uv.is_none());
    assert!(plain.faces[&1].attribute.is_none());

    let front = [0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 96.0, -96.0, 1.0];
    let dict = named_dict("Plugin", &entry("k", &tlv("AD38", &bytes("v"))));
    let dc05 = concat(&[&uv_payload(Some(&front), None), &dict]);
    let rich = geometry(&tlv(
        "AC0D",
        &concat(&[&tlv("DE05", &[2]), &tlv("D007", &tlv("DC05", &dc05))]),
    ));
    let face = &rich.faces[&2];
    assert!(face.uv.is_some());
    assert!(face.attribute.is_some());

    let mut parsed = RawParsed::default();
    parsed.root.builder = rich;
    let model = build_model(parsed, &ParseOptions::default());
    let public = &model.root().faces[&2];
    assert_eq!(public.uv_transform, Some(front));
    assert_eq!(
        public.attribute_dictionaries["Plugin"]["k"],
        ParsedAttribute::String("v".into())
    );
}
