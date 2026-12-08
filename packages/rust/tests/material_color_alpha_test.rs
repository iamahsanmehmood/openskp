mod gltf_helper;

use std::collections::BTreeMap;
use std::path::PathBuf;

use gltf_helper::{load_glb, numbers, string};
use openskp::{to_glb, GlbOptions, GltfMaterial, ParseOptions, SkpFile};

fn python_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../python/tests/fixtures")
        .join(name)
}

#[test]
fn parse_ignores_classic_color_alpha_byte() {
    let skp = SkpFile::open(python_fixture(
        "material_color_alpha_without_opacity_flag.skp",
    ))
    .unwrap();
    let model = skp.parse(&ParseOptions::default()).unwrap();
    let by_name: BTreeMap<&str, _> = model
        .materials
        .iter()
        .map(|m| (m.name.as_str(), m))
        .collect();

    let alpha_no_flag = by_name["AlphaNoFlag"];
    assert_eq!(alpha_no_flag.color, [170, 205, 225, 255]);
    assert!((alpha_no_flag.transparency - 1.0).abs() < 1e-9);

    let alpha_flag_off_with_trans = by_name["AlphaFlagOffWithTrans"];
    assert_eq!(alpha_flag_off_with_trans.color, [220, 140, 80, 255]);
    assert!((alpha_flag_off_with_trans.transparency - 1.0).abs() < 1e-9);

    let alpha_with_flag = by_name["AlphaWithFlag"];
    assert_eq!(alpha_with_flag.color, [60, 160, 120, 255]);
    assert!((alpha_with_flag.transparency - 0.5).abs() < 1e-9);

    let normal = by_name["NormalTranslucent"];
    assert_eq!(normal.color, [40, 80, 200, 255]);
    assert!((normal.transparency - 0.4).abs() < 1e-9);
}

#[test]
fn scenes_and_glb_match_sketchup_opacity_and_alpha_mode() {
    let skp = SkpFile::open(python_fixture(
        "material_color_alpha_without_opacity_flag.skp",
    ))
    .unwrap();
    let opts = ParseOptions::default();
    let baked = skp.build_scene(&opts).unwrap();
    let instanced = skp.build_instanced_scene(&opts).unwrap();

    for mats in [&baked.gltf_materials, &instanced.gltf_materials] {
        let by_name: BTreeMap<&str, &GltfMaterial> = mats
            .iter()
            .filter(|m| !m.name.is_empty())
            .map(|m| (m.name.as_str(), m))
            .collect();

        assert!(
            (by_name["AlphaNoFlag"]
                .pbr_metallic_roughness
                .base_color_factor[3]
                - 1.0)
                .abs()
                < 1e-9
        );
        assert!(
            (by_name["AlphaFlagOffWithTrans"]
                .pbr_metallic_roughness
                .base_color_factor[3]
                - 1.0)
                .abs()
                < 1e-9
        );
        assert!(
            (by_name["AlphaWithFlag"]
                .pbr_metallic_roughness
                .base_color_factor[3]
                - 0.5)
                .abs()
                < 1e-9
        );
        assert!(
            (by_name["NormalTranslucent"]
                .pbr_metallic_roughness
                .base_color_factor[3]
                - 0.4)
                .abs()
                < 1e-9
        );
    }

    let glb_bytes = to_glb(&baked, &GlbOptions::default()).unwrap();
    let doc = load_glb(&glb_bytes);
    let mats = doc.json.find("materials").unwrap().as_array().unwrap();
    let mut by_name = BTreeMap::new();
    for m in mats {
        if let Some(name) = m.find("name").and_then(|v| v.as_str()) {
            by_name.insert(name, m);
        }
    }

    for opaque_name in ["AlphaNoFlag", "AlphaFlagOffWithTrans"] {
        let m = by_name[opaque_name];
        let bcf = numbers(m.find("pbrMetallicRoughness").unwrap(), "baseColorFactor");
        assert!((bcf[3] - 1.0).abs() < 1e-9);
        assert!(m.find("alphaMode").is_none());
    }

    let with_flag = by_name["AlphaWithFlag"];
    let bcf_with_flag = numbers(
        with_flag.find("pbrMetallicRoughness").unwrap(),
        "baseColorFactor",
    );
    assert!((bcf_with_flag[3] - 0.5).abs() < 1e-9);
    assert_eq!(string(with_flag, "alphaMode"), "BLEND");

    let normal = by_name["NormalTranslucent"];
    let bcf_normal = numbers(
        normal.find("pbrMetallicRoughness").unwrap(),
        "baseColorFactor",
    );
    assert!((bcf_normal[3] - 0.4).abs() < 1e-9);
    assert_eq!(string(normal, "alphaMode"), "BLEND");
}
