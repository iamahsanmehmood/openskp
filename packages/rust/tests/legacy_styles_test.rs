mod common;

use common::{fixture, read_fixture};
use openskp::{ParseOptions, SkpFile, SkpModel, Style};

fn displayed(model: &SkpModel) -> Option<&Style> {
    model.styles.iter().find(|s| s.working_copy)
}

#[test]
fn reads_material_transparency_of_a_classic_file() {
    for year in ["2017", "2020"] {
        for on in [false, true] {
            let name = format!(
                "style_transparency_{}_{}.skp",
                if on { "on" } else { "off" },
                year
            );
            let model = SkpFile::open(fixture(&name))
                .unwrap()
                .parse(&ParseOptions::default())
                .unwrap();

            assert_eq!(model.styles.len(), 2, "{name}");
            assert_eq!(model.styles[0].name, "[Simple Style]", "{name}");
            assert!(model.styles[0].active, "{name}");
            assert!(!model.styles[0].working_copy, "{name}");
            assert!(!model.styles[0].modified, "{name}");
            assert!(!model.styles[1].active, "{name}");
            assert!(model.styles[1].working_copy, "{name}");

            let style = displayed(&model).expect("working copy");
            let item = style.items.get(&2005).expect("item 2005");
            assert_eq!(item.r#type, 1, "{name}");
            assert_eq!(item.value, if on { "1" } else { "0" }, "{name}");
        }
    }
}

#[test]
fn spells_option_values_like_a_style_xml() {
    let model = SkpFile::open(fixture("style_transparency_on_2020.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    assert!(!model.styles.is_empty());
    let style = &model.styles[0];
    assert_eq!(
        style.description,
        "[Default face colors. Blue sky and gray background color.]"
    );
    assert_eq!(style.front_color, Some([255, 255, 255]));
    assert_eq!(style.back_color, Some([162, 183, 198]));
    assert_eq!(style.items[&1007].r#type, 4);
    assert_eq!(style.items[&1007].value, "2");
    assert_eq!(style.items[&2003].value, "-3754078");
    assert_eq!(style.items[&2008].r#type, 7);
    assert_eq!(style.items[&2008].value, "0.65");
    assert!(!style.items.contains_key(&5001));
}

#[test]
fn agrees_with_the_current_format() {
    for on in [false, true] {
        let name = if on {
            "style_transparency_on_2021.skp"
        } else {
            "style_transparency_off_2021.skp"
        };
        let model = SkpFile::open(fixture(name))
            .unwrap()
            .parse(&ParseOptions::default())
            .unwrap();
        let style = displayed(&model).expect("working copy");
        assert_eq!(style.items[&2005].r#type, 1);
        assert_eq!(style.items[&2005].value, if on { "1" } else { "0" });
    }
}

#[test]
fn finds_a_style_stored_in_a_scene() {
    let model = SkpFile::open(fixture("gondola_v20.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(model.styles.len(), 2);
    assert_eq!(model.styles[0].name, "[Architectural Design Style]");
    assert!(model.styles[0].active);
    assert!(model.styles[1].working_copy);
    assert_eq!(model.styles[1].items[&2005].value, "1");
}

#[test]
fn reads_styles_of_older_versions() {
    for name in [
        "nesting_v6.skp",
        "nesting_2013.skp",
        "capilla_quiroz_v17.skp",
        "zero_material_custom_layer_v18.skp",
        "legacy_v2019_synthetic.skp",
    ] {
        let model = SkpFile::open(fixture(name))
            .unwrap()
            .parse(&ParseOptions::default())
            .unwrap();
        assert_eq!(model.styles.len(), 2, "{name}");
        assert!(model.styles[0].active, "{name}");
        assert!(model.styles[1].working_copy, "{name}");
        assert!(model.styles[1].items.contains_key(&2005), "{name}");
    }
}

#[test]
fn ignores_style_like_bytes_outside_a_style_object() {
    let mut data = read_fixture("style_transparency_off_2017.skp");
    let empty_string = [0xFFu8, 0xFE, 0xFF, 0x00];
    let mut fake = vec![0x41u8; 16];
    for i in 0..3 {
        fake.extend_from_slice(&empty_string);
        if i == 0 {
            fake.extend_from_slice(&[3, 0, 0, 0]);
        }
    }
    fake.extend_from_slice(&[8, 0, 0, 0]);
    for id in 0..8u8 {
        fake.extend_from_slice(&[id, 0x10, 0, 0, 0, 0, 0, 0]);
    }
    data.extend_from_slice(&fake);

    let model = SkpFile::from_buffer(data)
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(model.styles.len(), 2);
    assert!(model.styles[1].working_copy);
    assert_eq!(model.styles[1].items[&2005].value, "0");
}

#[test]
fn scans_a_tail_of_oversized_string_headers_quickly() {
    let mut data = read_fixture("style_transparency_off_2017.skp");
    let header: [u8; 29] = [
        0x80, 0x00, 0x00, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41,
        0x41, 0x41, 0x41, 0x41, 0xFF, 0xFE, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x10, 0x00,
    ];
    for _ in 0..40000 {
        data.extend_from_slice(&header);
    }

    let model = SkpFile::from_buffer(data)
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(model.styles.len(), 2);
}

#[test]
fn leaves_styles_empty_without_any() {
    let model = SkpFile::open(fixture("legacy_v5_synthetic.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    assert!(model.styles.is_empty());
}

#[test]
fn scene_preserves_exact_material_opacity_on_transparency_fixtures() {
    for year in ["2017", "2020", "2021"] {
        for on in [false, true] {
            let name = format!(
                "style_transparency_{}_{}.skp",
                if on { "on" } else { "off" },
                year
            );
            let file = SkpFile::open(fixture(&name)).unwrap();
            let baked = file.build_scene(&ParseOptions::default()).unwrap();
            assert_eq!(baked.gltf_materials.len(), 1, "{name}");
            let a = baked.gltf_materials[0]
                .pbr_metallic_roughness
                .base_color_factor[3];
            assert!((a - 0.3).abs() < 1e-12, "{name}: baked alpha={a}");

            let inst = file
                .build_instanced_scene(&ParseOptions::default())
                .unwrap();
            assert_eq!(inst.gltf_materials.len(), 1, "{name}");
            let ia = inst.gltf_materials[0]
                .pbr_metallic_roughness
                .base_color_factor[3];
            assert!((ia - 0.3).abs() < 1e-12, "{name}: instanced alpha={ia}");
        }
    }
}

#[test]
fn baked_scene_registers_front_before_back_on_unpainted_fixture() {
    let baked = SkpFile::open(fixture("SU_File.skp"))
        .unwrap()
        .build_scene(&ParseOptions::default())
        .unwrap();
    assert_eq!(baked.gltf_materials.len(), 2);
    assert_eq!(
        baked.gltf_materials[0]
            .pbr_metallic_roughness
            .base_color_factor,
        [1.0, 1.0, 1.0, 1.0]
    );
    assert_eq!(
        baked.gltf_materials[1]
            .pbr_metallic_roughness
            .base_color_factor,
        [164.0 / 255.0, 178.0 / 255.0, 187.0 / 255.0, 1.0]
    );
}
