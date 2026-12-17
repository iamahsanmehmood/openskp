//! Model and definition descriptions, the definition dictionaries of the
//! instanced scene, and `ParseOptions::single_surface`. Expected values are
//! what the Python package returns for the same files.

use std::path::PathBuf;

use openskp::{
    build_instanced_scene, build_scene, parse_skp, InstanceNode, InstancedNode, ParseOptions,
};

fn read(path: &str) -> Vec<u8> {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(path);
    std::fs::read(&path).unwrap_or_else(|e| panic!("{}: {e}", path.display()))
}

const CHAIR: &str = "../../examples/web-viewer/samples/chair_and_table.skp";

#[test]
fn reads_the_model_name_and_description_in_both_formats() {
    for fixture in [
        "tests/fixtures/annotation_colors_2018.skp",
        "tests/fixtures/annotation_colors_2027.skp",
    ] {
        let model = parse_skp(&read(fixture), &ParseOptions::default()).unwrap();
        assert_eq!(model.name, "Simple", "{fixture}");
        assert_eq!(
            model.description,
            "This is a general user modeling template with basic styling and simple colors.",
            "{fixture}"
        );
        // SketchUp's model-info record is not a dictionary of the model.
        assert!(!model.attribute_dictionaries.contains_key("ModelProperties"));
    }
    let unnamed = parse_skp(&read(CHAIR), &ParseOptions::default()).unwrap();
    assert_eq!(
        (unnamed.name.as_str(), unnamed.description.as_str()),
        ("", "")
    );
}

#[test]
fn reads_definition_descriptions_in_both_formats() {
    for (fixture, id) in [
        ("tests/fixtures/annotation_layers_legacy.skp", 15),
        ("tests/fixtures/annotation_layers_vff.skp", 50),
    ] {
        let model = parse_skp(&read(fixture), &ParseOptions::default()).unwrap();
        assert_eq!(model.definitions[&id].description, "Group", "{fixture}");
    }
}

#[test]
fn both_scenes_carry_the_same_definition_dictionaries() {
    fn compare(baked: &InstanceNode, instanced: &InstancedNode) -> usize {
        assert_eq!(
            baked.definition_attribute_dictionaries, instanced.definition_attribute_dictionaries,
            "{}",
            baked.path
        );
        assert_eq!(baked.children.len(), instanced.children.len());
        let below: usize = baked
            .children
            .iter()
            .zip(&instanced.children)
            .map(|(b, i)| compare(b, i))
            .sum();
        below + usize::from(!instanced.definition_attribute_dictionaries.is_empty())
    }
    for fixture in [CHAIR, "tests/fixtures/attribute_string_whitespace_2017.skp"] {
        let data = read(fixture);
        let o = ParseOptions::default();
        let baked = build_scene(&data, &o).unwrap();
        let instanced = build_instanced_scene(&data, &o).unwrap();
        assert!(
            compare(&baked.scene_hierarchy, &instanced.scene_hierarchy) > 0,
            "{fixture}"
        );
    }
}

#[test]
fn single_surface_emits_each_face_once_and_double_sided() {
    let data = read(CHAIR);
    let single = ParseOptions::default().with_single_surface(true);
    let tris = |o: &ParseOptions| -> (usize, usize) {
        let scene = build_scene(&data, o).unwrap();
        let n = scene.glb_primitives.iter().map(|p| p.indices.len() / 3);
        if o.single_surface {
            assert!(scene.gltf_materials.iter().all(|m| m.double_sided));
            assert!(scene
                .glb_primitives
                .iter()
                .all(|p| p.back_triangles.is_empty()));
        }
        (scene.glb_primitives.len(), n.sum())
    };
    let (double_prims, double_tris) = tris(&ParseOptions::default());
    let (single_prims, single_tris) = tris(&single);
    assert_eq!((double_prims, single_prims), (38, 24));
    assert!(single_tris < double_tris);

    let instanced = build_instanced_scene(&data, &single).unwrap();
    assert_eq!(instanced.gltf_materials.len(), 4);
    assert!(instanced.gltf_materials.iter().all(|m| m.double_sided));
}
