mod common;

use std::collections::{BTreeMap, BTreeSet};
use std::error::Error;

use openskp::create::{
    create, DefinitionOptions, FaceOptions, GroupOptions, InstanceOptions, TextureMaterialOptions,
};
use openskp::{InstancedNode, InstancedScene, ParseOptions, Scene, SkpFile};

const INCH: f64 = 0.0254;

const PNG_1X1: &[u8] = &[
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
    0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0x38, 0x91, 0x62, 0x04,
    0x00, 0x03, 0x56, 0x01, 0x5F, 0xE8, 0x17, 0x84, 0x52, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E,
    0x44, 0xAE, 0x42, 0x60, 0x82,
];

fn r4_i(v: f32) -> i64 {
    ((v as f64) * 10_000.0).round() as i64
}

fn quad(x0: f64, y0: f64, z0: f64) -> [[f64; 3]; 4] {
    [
        [x0, y0, z0],
        [x0 + 10.0, y0, z0],
        [x0 + 10.0, y0 + 10.0, z0],
        [x0, y0 + 10.0, z0],
    ]
}

fn baked_tris_by_z(scene: &Scene) -> BTreeMap<i64, usize> {
    let mut out = BTreeMap::new();
    for prim in &scene.glb_primitives {
        for t in 0..(prim.indices.len() / 3) {
            let vi = prim.indices[3 * t] as usize;
            let z = ((prim.positions[3 * vi + 1] as f64) / INCH).round() as i64;
            *out.entry(z).or_insert(0) += 1;
        }
    }
    out
}

type UvMap = BTreeMap<(i64, i64), (i64, i64)>;

fn baked_textured_at_z(scene: &Scene, z_target: i64) -> (usize, usize, usize, UvMap, UvMap) {
    let mut front_uvs = BTreeMap::new();
    let mut back_uvs = BTreeMap::new();
    let (mut ft, mut bt, mut ds_t) = (0, 0, 0);
    for prim in &scene.glb_primitives {
        let mat = &scene.gltf_materials[prim.material_index];
        if mat.name != "SignTex" {
            continue;
        }
        let ds = mat.double_sided;
        let back_set: BTreeSet<u32> = prim.back_triangles.iter().copied().collect();
        for t in 0..(prim.indices.len() / 3) {
            let vi0 = prim.indices[3 * t] as usize;
            if (((prim.positions[3 * vi0 + 1] as f64) / INCH).round() as i64) != z_target {
                continue;
            }
            let is_back = back_set.contains(&(t as u32));
            if ds {
                ds_t += 1;
            }
            if is_back {
                bt += 1;
            } else {
                ft += 1;
            }
            let target = if is_back {
                &mut back_uvs
            } else {
                &mut front_uvs
            };
            for k in 0..3 {
                let vi = prim.indices[3 * t + k] as usize;
                let x = ((prim.positions[3 * vi] as f64) / INCH).round() as i64;
                let y = (-(prim.positions[3 * vi + 2] as f64) / INCH).round() as i64;
                target.insert((x, y), (r4_i(prim.uvs[2 * vi]), r4_i(prim.uvs[2 * vi + 1])));
            }
        }
    }
    (ft, bt, ds_t, front_uvs, back_uvs)
}

fn instanced_resource_uvs(
    instanced: &InstancedScene,
    res_id: &str,
) -> (usize, usize, usize, UvMap, UvMap) {
    let res = instanced
        .mesh_resources
        .iter()
        .find(|r| r.id == res_id)
        .expect("resource id");
    let mut front_uvs = BTreeMap::new();
    let mut back_uvs = BTreeMap::new();
    let (mut ft, mut bt, mut ds_t) = (0, 0, 0);
    for prim in &res.primitives {
        let mat = &instanced.gltf_materials[prim.material_index];
        let ds = mat.double_sided;
        let back_set: BTreeSet<u32> = prim.back_triangles.iter().copied().collect();
        for t in 0..(prim.indices.len() / 3) {
            let is_back = back_set.contains(&(t as u32));
            if ds {
                ds_t += 1;
            }
            if is_back {
                bt += 1;
            } else {
                ft += 1;
            }
            let target = if is_back {
                &mut back_uvs
            } else {
                &mut front_uvs
            };
            for k in 0..3 {
                let vi = prim.indices[3 * t + k] as usize;
                let x = ((prim.positions[3 * vi] as f64) / INCH).round() as i64;
                let y = (-(prim.positions[3 * vi + 2] as f64) / INCH).round() as i64;
                target.insert((x, y), (r4_i(prim.uvs[2 * vi]), r4_i(prim.uvs[2 * vi + 1])));
            }
        }
    }
    (ft, bt, ds_t, front_uvs, back_uvs)
}

fn build_writer_model() -> Result<SkpFile, Box<dyn Error>> {
    let tmp_png = std::env::temp_dir().join("openskp_754_rust_tex.png");
    std::fs::write(&tmp_png, PNG_1X1)?;
    let mut b = create();
    let sign_tex = b.add_texture_material_with_options(
        "SignTex",
        &tmp_png,
        &TextureMaterialOptions {
            applied_height: Some(20.0),
            applied_width: Some(10.0),
            filename: Some("tex.png".to_owned()),
            ..Default::default()
        },
    )?;
    let _ = std::fs::remove_file(&tmp_png);

    let def_opts = DefinitionOptions::default();
    let plain_face = FaceOptions::default();
    let hidden_face = FaceOptions {
        hidden: true,
        ..Default::default()
    };

    let mut hc = b.add_component_definition("HiddenCompDef", &def_opts)?;
    hc.add_face(&quad(0.0, 0.0, 1.0), &plain_face)?;
    let hidden_comp_def = hc.close()?;

    let mut grp = b.add_group(&GroupOptions {
        name: Some("HiddenGroup".to_owned()),
        translation: [60.0, 0.0, 39.0],
        hidden: true,
        ..Default::default()
    })?;
    grp.add_face(&quad(0.0, 0.0, 1.0), &plain_face)?;
    grp.close()?;

    let mut lf = b.add_component_definition("NestedLeafDef", &def_opts)?;
    lf.add_face(&quad(0.0, 0.0, 1.0), &plain_face)?;
    let leaf_def = lf.close()?;

    let mut ov = b.add_component_definition("OuterWithHiddenChildDef", &def_opts)?;
    ov.add_instance(
        leaf_def,
        &InstanceOptions {
            name: Some("InnerHiddenInst".to_owned()),
            hidden: true,
            ..Default::default()
        },
    )?;
    let outer_vis_def = ov.close()?;

    let mut oh = b.add_component_definition("OuterWithVisibleChildDef", &def_opts)?;
    oh.add_instance(
        leaf_def,
        &InstanceOptions {
            name: Some("InnerVisibleInst".to_owned()),
            hidden: false,
            ..Default::default()
        },
    )?;
    let outer_hid_def = oh.close()?;

    let mut md = b.add_component_definition("MixedFacesDef", &def_opts)?;
    md.add_face(&quad(0.0, 0.0, 1.0), &plain_face)?;
    md.add_face(&quad(0.0, 0.0, 6.0), &hidden_face)?;
    let mixed_def = md.close()?;

    let inh_pins = vec![
        ([0.0, 0.0, 1.0], [0.3, 0.4]),
        ([10.0, 0.0, 1.0], [2.3, 0.4]),
        ([0.0, 10.0, 1.0], [0.3, 1.9]),
    ];
    let mut idf = b.add_component_definition("InheritedBackDef", &def_opts)?;
    idf.add_face(
        &quad(0.0, 0.0, 1.0),
        &FaceOptions {
            material: Some(sign_tex),
            front_uv: Some(inh_pins),
            ..Default::default()
        },
    )?;
    let inh_def = idf.close()?;

    b.add_face(&quad(0.0, 0.0, 10.0), &plain_face)?;
    b.add_face(&quad(20.0, 0.0, 20.0), &hidden_face)?;
    b.add_instance(
        hidden_comp_def,
        &InstanceOptions {
            name: Some("HiddenCompInst".to_owned()),
            translation: [40.0, 0.0, 29.0],
            hidden: true,
            ..Default::default()
        },
    )?;
    b.add_instance(
        outer_vis_def,
        &InstanceOptions {
            name: Some("VisibleOuterInst".to_owned()),
            translation: [80.0, 0.0, 49.0],
            hidden: false,
            ..Default::default()
        },
    )?;
    b.add_instance(
        outer_hid_def,
        &InstanceOptions {
            name: Some("HiddenOuterInst".to_owned()),
            translation: [100.0, 0.0, 59.0],
            hidden: true,
            ..Default::default()
        },
    )?;
    b.add_instance(
        mixed_def,
        &InstanceOptions {
            name: Some("MixedCopyA".to_owned()),
            translation: [120.0, 0.0, 69.0],
            ..Default::default()
        },
    )?;
    b.add_instance(
        mixed_def,
        &InstanceOptions {
            name: Some("MixedCopyB".to_owned()),
            translation: [140.0, 0.0, 79.0],
            ..Default::default()
        },
    )?;

    let f_pins = vec![
        ([160.0, 0.0, 90.0], [0.0, 0.0]),
        ([170.0, 0.0, 90.0], [1.0, 0.0]),
        ([160.0, 10.0, 90.0], [0.0, 0.5]),
    ];
    let b_pins = vec![
        ([160.0, 0.0, 90.0], [0.25, 0.15]),
        ([170.0, 0.0, 90.0], [2.25, 0.15]),
        ([160.0, 10.0, 90.0], [0.25, 1.65]),
    ];
    b.add_face(
        &quad(160.0, 0.0, 90.0),
        &FaceOptions {
            material: Some(sign_tex),
            back_material: Some(sign_tex),
            front_uv: Some(f_pins),
            back_uv: Some(b_pins),
            ..Default::default()
        },
    )?;

    let same_pins = vec![
        ([180.0, 0.0, 100.0], [0.1, 0.2]),
        ([190.0, 0.0, 100.0], [1.1, 0.2]),
        ([180.0, 10.0, 100.0], [0.1, 1.2]),
    ];
    b.add_face(
        &quad(180.0, 0.0, 100.0),
        &FaceOptions {
            material: Some(sign_tex),
            back_material: Some(sign_tex),
            front_uv: Some(same_pins.clone()),
            back_uv: Some(same_pins),
            ..Default::default()
        },
    )?;

    b.add_instance(
        inh_def,
        &InstanceOptions {
            name: Some("PaintedParentInst".to_owned()),
            translation: [200.0, 0.0, 109.0],
            material: Some(sign_tex),
            ..Default::default()
        },
    )?;

    Ok(SkpFile::from_buffer(b.to_bytes()?))
}

fn assert_ground_truth(skp: &SkpFile) -> Result<(), Box<dyn Error>> {
    let opts = ParseOptions::default();
    let baked = skp.build_scene(&opts)?;
    assert_eq!(
        baked_tris_by_z(&baked),
        BTreeMap::from([(10, 4), (70, 4), (80, 4), (90, 4), (100, 2), (110, 4)])
    );
    let top_baked: BTreeMap<&str, _> = baked
        .scene_hierarchy
        .children
        .iter()
        .map(|n| (n.name.as_str(), n))
        .collect();
    assert_eq!(
        top_baked.keys().copied().collect::<Vec<_>>(),
        vec![
            "MixedCopyA",
            "MixedCopyB",
            "PaintedParentInst",
            "VisibleOuterInst"
        ]
    );
    assert!(top_baked["VisibleOuterInst"].children.is_empty());

    let (ft6, bt6, ds6, fuv6, buv6) = baked_textured_at_z(&baked, 90);
    assert_eq!((ft6, bt6, ds6), (2, 2, 0));
    assert_eq!(
        fuv6,
        BTreeMap::from([
            ((160, 0), (0, 0)),
            ((170, 0), (10000, 0)),
            ((170, 10), (10000, 5000)),
            ((160, 10), (0, 5000)),
        ])
    );
    assert_eq!(
        buv6,
        BTreeMap::from([
            ((160, 0), (2500, 1500)),
            ((170, 0), (22500, 1500)),
            ((170, 10), (22500, 16500)),
            ((160, 10), (2500, 16500)),
        ])
    );

    let (ft7, bt7, ds7, fuv7, buv7) = baked_textured_at_z(&baked, 100);
    assert_eq!((ft7, bt7, ds7), (2, 0, 2));
    assert_eq!(
        fuv7,
        BTreeMap::from([
            ((180, 0), (1000, 2000)),
            ((190, 0), (11000, 2000)),
            ((190, 10), (11000, 12000)),
            ((180, 10), (1000, 12000)),
        ])
    );
    assert!(buv7.is_empty());

    let (ft8, bt8, ds8, fuv8, buv8) = baked_textured_at_z(&baked, 110);
    assert_eq!((ft8, bt8, ds8), (2, 2, 0));
    assert_eq!(
        fuv8,
        BTreeMap::from([
            ((200, 0), (3000, 4000)),
            ((210, 0), (23000, 4000)),
            ((210, 10), (23000, 19000)),
            ((200, 10), (3000, 19000)),
        ])
    );
    assert_eq!(
        buv8,
        BTreeMap::from([
            ((200, 0), (0, 0)),
            ((210, 0), (10000, 0)),
            ((210, 10), (10000, 5000)),
            ((200, 10), (0, 5000)),
        ])
    );

    let all_opts = ParseOptions::new().with_include_hidden(true);
    let baked_all = skp.build_scene(&all_opts)?;
    assert_eq!(
        baked_tris_by_z(&baked_all),
        BTreeMap::from([
            (10, 4),
            (20, 4),
            (30, 4),
            (40, 4),
            (50, 4),
            (60, 4),
            (70, 4),
            (75, 4),
            (80, 4),
            (85, 4),
            (90, 4),
            (100, 2),
            (110, 4),
        ])
    );

    let inst = skp.build_instanced_scene(&opts)?;
    let top_inst: BTreeMap<&str, &InstancedNode> = inst
        .scene_hierarchy
        .children
        .iter()
        .map(|n| (n.name.as_str(), n))
        .collect();
    assert_eq!(top_inst["HiddenCompInst"].hidden, Some(true));
    assert_eq!(top_inst["HiddenGroup"].hidden, Some(true));
    assert_eq!(top_inst["VisibleOuterInst"].hidden, Some(false));
    assert_eq!(
        top_inst["VisibleOuterInst"].children[0].name,
        "InnerHiddenInst"
    );
    assert_eq!(top_inst["VisibleOuterInst"].children[0].hidden, Some(true));
    assert_eq!(top_inst["HiddenOuterInst"].hidden, Some(true));
    assert_eq!(
        top_inst["HiddenOuterInst"].children[0].name,
        "InnerVisibleInst"
    );
    assert_eq!(top_inst["HiddenOuterInst"].children[0].hidden, Some(false));

    assert_eq!(
        top_inst["MixedCopyA"].mesh_resource_id,
        top_inst["MixedCopyB"].mesh_resource_id
    );
    let res_tris = |s: &InstancedScene, id: &str| -> usize {
        s.mesh_resources
            .iter()
            .find(|r| r.id == id)
            .unwrap()
            .primitives
            .iter()
            .map(|p| p.indices.len() / 3)
            .sum()
    };
    assert_eq!(
        res_tris(
            &inst,
            top_inst["MixedCopyA"].mesh_resource_id.as_deref().unwrap()
        ),
        4
    );
    assert_eq!(
        res_tris(
            &inst,
            inst.scene_hierarchy.mesh_resource_id.as_deref().unwrap()
        ),
        10
    );

    let (ift8, ibt8, ids8, ifuv8, ibuv8) = instanced_resource_uvs(
        &inst,
        top_inst["PaintedParentInst"]
            .mesh_resource_id
            .as_deref()
            .unwrap(),
    );
    assert_eq!((ift8, ibt8, ids8), (2, 2, 0));
    assert_eq!(
        ifuv8,
        BTreeMap::from([
            ((0, 0), (3000, 4000)),
            ((10, 0), (23000, 4000)),
            ((10, 10), (23000, 19000)),
            ((0, 10), (3000, 19000)),
        ])
    );
    assert_eq!(
        ibuv8,
        BTreeMap::from([
            ((0, 0), (0, 0)),
            ((10, 0), (10000, 0)),
            ((10, 10), (10000, 5000)),
            ((0, 10), (0, 5000)),
        ])
    );

    let inst_all = skp.build_instanced_scene(&all_opts)?;
    let top_inst_all: BTreeMap<&str, &InstancedNode> = inst_all
        .scene_hierarchy
        .children
        .iter()
        .map(|n| (n.name.as_str(), n))
        .collect();
    assert_eq!(
        res_tris(
            &inst_all,
            top_inst_all["MixedCopyA"]
                .mesh_resource_id
                .as_deref()
                .unwrap()
        ),
        8
    );
    assert_eq!(
        res_tris(
            &inst_all,
            inst_all
                .scene_hierarchy
                .mesh_resource_id
                .as_deref()
                .unwrap()
        ),
        14
    );

    Ok(())
}

#[test]
fn sdk_ground_truth_fixtures_match_sketchup() -> Result<(), Box<dyn Error>> {
    for fname in [
        "sdk_scene_hidden_back_uv_2017.skp",
        "sdk_scene_hidden_back_uv_2020.skp",
        "sdk_scene_hidden_back_uv_2021.skp",
    ] {
        let skp = SkpFile::open(common::fixture(fname))?;
        assert_ground_truth(&skp)?;
    }
    Ok(())
}

#[test]
fn classic_writer_roundtrip_matches_ground_truth() -> Result<(), Box<dyn Error>> {
    let skp = build_writer_model()?;
    assert_ground_truth(&skp)?;
    Ok(())
}
