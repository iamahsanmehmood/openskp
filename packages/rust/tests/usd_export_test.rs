//! OpenUSD export; mirrors `packages/python/tests/test_usd_export.py`.

use std::path::PathBuf;

use openskp::{
    build_instanced_scene, build_scene, export_usd_instanced, to_usda, to_usda_instanced,
    GlbPrimitive, InstancedMeshResource, InstancedNode, InstancedScene, LocalPrimitive,
    ParseOptions, Scene, UsdError, UsdOptions,
};

fn read(path: &str) -> Vec<u8> {
    std::fs::read(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(path)).unwrap()
}

const CHAIR: &str = "../../examples/web-viewer/samples/chair_and_table.skp";
const TEXTURED: &str = "tests/fixtures/capilla_quiroz_v17.skp";

fn balanced(text: &str) -> bool {
    text.matches('{').count() == text.matches('}').count()
}

fn node(name: &str, resource: Option<&str>, children: Vec<InstancedNode>) -> InstancedNode {
    InstancedNode {
        name: name.to_string(),
        mesh_resource_id: resource.map(String::from),
        children,
        ..InstancedNode::default()
    }
}

fn triangle_scene(children: Vec<InstancedNode>) -> InstancedScene {
    InstancedScene {
        mesh_resources: vec![InstancedMeshResource {
            id: "cube".to_string(),
            definition_name: "3 Cubes".to_string(),
            primitives: vec![LocalPrimitive {
                positions: vec![0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.5, 0.0],
                normals: [0.0, 0.0, 1.0].repeat(3),
                uvs: vec![0.0, 0.0, 1.0, 0.0, 0.0, 0.25],
                indices: vec![0, 1, 2],
                ..LocalPrimitive::default()
            }],
            ..InstancedMeshResource::default()
        }],
        scene_hierarchy: node("ROOT", None, children),
        ..InstancedScene::default()
    }
}

#[test]
fn places_each_resource_by_reference() {
    let mut moved = node("Cube", Some("cube"), vec![]);
    moved.matrix[12] = 0.762;
    let mut hidden = node("Hidden", Some("cube"), vec![]);
    hidden.hidden = Some(true);
    let both = node(
        "Both",
        Some("cube"),
        vec![node("Cube", Some("cube"), vec![])],
    );
    let scene = triangle_scene(vec![
        node("Cube", Some("cube"), vec![]),
        moved,
        hidden,
        both,
        node("Empty", None, vec![]),
    ]);
    let text = to_usda_instanced(&scene, &UsdOptions::default())
        .unwrap()
        .usda;

    assert!(text.starts_with("#usda 1.0\n"));
    assert!(text.contains("defaultPrim = \"World\""));
    assert!(text.contains("def Xform \"_3_Cubes\""), "{text}");
    let reference = "prepend references = </World/_Prototypes/_3_Cubes>";
    assert_eq!(text.matches(reference).count(), 4);
    // Siblings of one name get a suffix.
    assert!(text.contains("def Xform \"Cube_1\" ("));
    // A translation is the last row of USD's row-vector matrix.
    assert!(text.contains("(0.762, 0, 0, 1)"));
    // A node with a mesh and children keeps the mesh on a child of its own.
    assert!(text.contains("def Xform \"Both\"\n"));
    assert!(text.contains("def Xform \"Geometry\" ("));
    assert!(!text.contains("Hidden") && !text.contains("Empty"));
    // glTF's V runs down, USD's up.
    assert!(text.contains("primvars:st = [(0, 1), (1, 1), (0, 0.75)]"));
    assert!(text.contains("extent = [(0, 0, 0), (1, 0.5, 0)]"));
    assert!(balanced(&text));
}

#[test]
fn a_textured_model_writes_its_images_next_to_the_document() {
    let scene = build_instanced_scene(&read(TEXTURED), &ParseOptions::default()).unwrap();
    let dir = std::env::temp_dir().join(format!("openskp_usd_{}", std::process::id()));
    let path = dir.join("nested/capilla.usda");
    export_usd_instanced(&scene, &path, &UsdOptions::default()).unwrap();
    let text = std::fs::read_to_string(&path).unwrap();
    for part in [
        "uniform token info:id = \"UsdUVTexture\"",
        "uniform token info:id = \"UsdPrimvarReader_float2\"",
        "token inputs:sourceColorSpace = \"sRGB\"",
        "string inputs:varname = \"st\"",
    ] {
        assert!(text.contains(part), "{part}");
    }
    let mut images = 0;
    for rest in text.split("asset inputs:file = @./").skip(1) {
        let rel = rest.split('@').next().unwrap();
        let image = path.parent().unwrap().join(rel);
        assert!(std::fs::metadata(image).unwrap().len() > 0);
        images += 1;
    }
    assert!(images > 0);
    std::fs::remove_dir_all(&dir).unwrap();

    let plain = UsdOptions {
        textures: false,
        ..UsdOptions::default()
    };
    let doc = to_usda_instanced(&scene, &plain).unwrap();
    assert!(!doc.usda.contains("UsdUVTexture") && doc.textures.is_empty());

    let with_dir = |dir: &str| {
        let options = UsdOptions {
            texture_dir: dir.to_string(),
            ..UsdOptions::default()
        };
        to_usda_instanced(&scene, &options)
    };
    let windows = with_dir(r"assets\tex").unwrap();
    assert!(windows.usda.contains("@./assets/tex/tex_"));
    assert_eq!(
        with_dir("bad@dir"),
        Err(UsdError::InvalidTextureDir("bad@dir".to_string()))
    );
}

#[test]
fn a_baked_scene_writes_each_primitive_as_a_mesh() {
    let scene = build_scene(&read(CHAIR), &ParseOptions::default()).unwrap();
    let text = to_usda(&scene, &UsdOptions::default()).unwrap().usda;
    assert!(!text.contains("_Prototypes"));
    let meshes = scene.surface_primitives().len();
    assert_eq!(text.matches("def Mesh \"").count(), meshes);
    assert!(balanced(&text));
}

#[test]
fn a_far_mesh_keeps_its_origin_in_double_precision() {
    let scene = Scene {
        glb_primitives: vec![GlbPrimitive {
            positions: vec![0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
            indices: vec![0, 1, 2],
            geom_name: "far".to_string(),
            origin: [3_000_000.125, 0.0, -1.5e13],
            ..GlbPrimitive::default()
        }],
        ..Scene::default()
    };
    let text = to_usda(&scene, &UsdOptions::default()).unwrap().usda;
    // Same digits as Python's `%.12g`.
    assert!(
        text.contains("double3 xformOp:translate = (3000000.125, 0, -1.5e+13)"),
        "{text}"
    );
}

#[test]
fn a_face_stays_double_sided_when_its_unpainted_back_is_dropped() {
    let mut scene = triangle_scene(vec![node("A", Some("cube"), vec![])]);
    scene.gltf_materials = vec![Default::default()];
    let sided = |scene: &InstancedScene| {
        let text = to_usda_instanced(scene, &UsdOptions::default())
            .unwrap()
            .usda;
        text.contains("bool doubleSided = 1")
    };
    assert!(!sided(&scene));
    let mut back = scene.mesh_resources[0].primitives[0].clone();
    back.unpainted_back = true;
    scene.mesh_resources[0].primitives.push(back);
    assert!(sided(&scene));
    // A painted front next to it is single-sided: it has a back of its own.
    scene.gltf_materials[0].name = "Red".to_string();
    assert!(!sided(&scene));
}
