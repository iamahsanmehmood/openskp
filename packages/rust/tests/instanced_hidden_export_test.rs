//! Tests for hiding hidden InstancedNodes in instanced GLB, Fragments, OpenUSD,
//! and the Rust CLI.

mod common;
mod gltf_helper;

use std::collections::HashMap;
use std::process::Command;

use gltf_helper::{int, load_glb, numbers, string};
use openskp::create::{
    create, DefinitionOptions, FaceOptions, InstanceOptions, LayerOptions, TextureMaterialOptions,
};
use openskp::instanced_scene::IDENTITY_GLTF;
use openskp::{
    export_fragments_with_options, from_fragments, to_fragments, to_fragments_with_options, to_glb,
    to_instanced_glb, to_usda_instanced, FragmentsExportOptions, GlbOptions, InstancedGlbOptions,
    InstancedNode, JsonValue, ParseOptions, SkpFile, UsdOptions,
};

fn make_solid_png_1x1(r: u8, g: u8, b: u8) -> Vec<u8> {
    fn crc32(data: &[u8]) -> u32 {
        let mut c = 0xffff_ffffu32;
        for &byte in data {
            c ^= u32::from(byte);
            for _ in 0..8 {
                c = if c & 1 != 0 {
                    0xedb8_8320u32 ^ (c >> 1)
                } else {
                    c >> 1
                };
            }
        }
        c ^ 0xffff_ffffu32
    }
    fn append_chunk(out: &mut Vec<u8>, tag: &[u8; 4], payload: &[u8]) {
        out.extend_from_slice(&(payload.len() as u32).to_be_bytes());
        let start = out.len();
        out.extend_from_slice(tag);
        out.extend_from_slice(payload);
        let crc = crc32(&out[start..]);
        out.extend_from_slice(&crc.to_be_bytes());
    }

    let raw = [0u8, r, g, b];
    let mut s1 = 1u32;
    let mut s2 = 0u32;
    for &v in &raw {
        s1 = (s1 + u32::from(v)) % 65521;
        s2 = (s2 + s1) % 65521;
    }
    let adler = (s2 << 16) | s1;
    let mut idat = vec![
        0x78, 0x01, 0x01, 0x04, 0x00, 0xfb, 0xff, raw[0], raw[1], raw[2], raw[3],
    ];
    idat.extend_from_slice(&adler.to_be_bytes());

    let ihdr = [0, 0, 0, 1, 0, 0, 0, 1, 8, 2, 0, 0, 0];
    let mut png = vec![0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
    append_chunk(&mut png, b"IHDR", &ihdr);
    append_chunk(&mut png, b"IDAT", &idat);
    append_chunk(&mut png, b"IEND", &[]);
    png
}

fn mat4_mul(a: &[f64; 16], b: &[f64; 16]) -> [f64; 16] {
    let mut out = [0.0; 16];
    for col in 0..4 {
        for row in 0..4 {
            let mut s = 0.0;
            for k in 0..4 {
                s += a[k * 4 + row] * b[col * 4 + k];
            }
            out[col * 4 + row] = s;
        }
    }
    out
}

fn node_local_matrix(node: &JsonValue) -> [f64; 16] {
    if node.find("matrix").is_some() {
        let vals = numbers(node, "matrix");
        let mut m = [0.0; 16];
        m.copy_from_slice(&vals[..16]);
        return m;
    }
    let mut m = IDENTITY_GLTF;
    if node.find("translation").is_some() {
        let t = numbers(node, "translation");
        m[12] = t[0];
        m[13] = t[1];
        m[14] = t[2];
    }
    m
}

fn extract_world_triangles(glb_bytes: &[u8]) -> Vec<String> {
    let glb = load_glb(glb_bytes);
    let scenes = glb.list("scenes");
    if scenes.is_empty() {
        return Vec::new();
    }
    let scene_idx = glb
        .json
        .find("scene")
        .and_then(JsonValue::as_int)
        .unwrap_or(0) as usize;
    let nodes = glb.list("nodes");
    let meshes = glb.list("meshes");

    let fmt = |v: f64| -> String {
        let mut r = (v * 10000.0).round() / 10000.0;
        if r == 0.0 {
            r = 0.0;
        }
        format!("{r:.4}")
    };

    fn walk(
        glb: &gltf_helper::Glb,
        nodes: &[JsonValue],
        meshes: &[JsonValue],
        node_idx: usize,
        parent: &[f64; 16],
        fmt: &impl Fn(f64) -> String,
        tris: &mut Vec<String>,
    ) {
        let node = &nodes[node_idx];
        let world = mat4_mul(parent, &node_local_matrix(node));
        if let Some(mesh_idx) = node.find("mesh").and_then(JsonValue::as_int) {
            let mesh = &meshes[mesh_idx as usize];
            if let Some(prims) = mesh.find("primitives").and_then(JsonValue::as_array) {
                for prim in prims {
                    let pos_acc_idx = int(prim.find("attributes").unwrap(), "POSITION");
                    let pos_acc = glb.accessor(pos_acc_idx);
                    let pos_count = int(pos_acc, "count") as usize;
                    let mut wpts = Vec::with_capacity(pos_count);
                    for i in 0..pos_count {
                        let x = f64::from(glb.f32_at(pos_acc, i * 3));
                        let y = f64::from(glb.f32_at(pos_acc, i * 3 + 1));
                        let z = f64::from(glb.f32_at(pos_acc, i * 3 + 2));
                        let wx = world[0] * x + world[4] * y + world[8] * z + world[12];
                        let wy = world[1] * x + world[5] * y + world[9] * z + world[13];
                        let wz = world[2] * x + world[6] * y + world[10] * z + world[14];
                        wpts.push(format!("{},{},{}", fmt(wx), fmt(wy), fmt(wz)));
                    }

                    let indices: Vec<usize> = if let Some(idx_acc_idx) =
                        prim.find("indices").and_then(JsonValue::as_int)
                    {
                        let idx_acc = glb.accessor(idx_acc_idx);
                        let idx_count = int(idx_acc, "count") as usize;
                        (0..idx_count)
                            .map(|i| glb.u32_at(idx_acc, i) as usize)
                            .collect()
                    } else {
                        (0..pos_count).collect()
                    };

                    for tri in indices.as_chunks::<3>().0 {
                        let (a, b, c) = (&wpts[tri[0]], &wpts[tri[1]], &wpts[tri[2]]);
                        let mut rots = [
                            format!("{a}|{b}|{c}"),
                            format!("{b}|{c}|{a}"),
                            format!("{c}|{a}|{b}"),
                        ];
                        rots.sort();
                        tris.push(rots[0].clone());
                    }
                }
            }
        }
        if let Some(children) = node.find("children").and_then(JsonValue::as_array) {
            for child in children {
                let ci = child.as_int().unwrap() as usize;
                walk(glb, nodes, meshes, ci, &world, fmt, tris);
            }
        }
    }

    let mut tris = Vec::new();
    if let Some(root_nodes) = scenes[scene_idx]
        .find("nodes")
        .and_then(JsonValue::as_array)
    {
        for rn in root_nodes {
            let ri = rn.as_int().unwrap() as usize;
            walk(&glb, nodes, meshes, ri, &IDENTITY_GLTF, &fmt, &mut tris);
        }
    }
    tris.sort();
    tris
}

fn collect_names(node: &InstancedNode, out: &mut Vec<String>) {
    out.push(node.name.clone());
    for child in &node.children {
        collect_names(child, out);
    }
}

#[test]
fn instanced_glb_matches_flat_glb_and_omits_hidden_meshes_and_nodes() {
    let parse_opts = ParseOptions::default();
    for fixture in ["instanced_hidden_vff.skp", "instanced_hidden_classic.skp"] {
        let skp = SkpFile::open(common::fixture(fixture)).unwrap();
        let flat_glb = to_glb(&skp.build_scene(&parse_opts).unwrap(), &GlbOptions::new()).unwrap();
        let inst_scene = skp.build_instanced_scene(&parse_opts).unwrap();

        // build_instanced_scene() itself keeps hidden nodes intact.
        let mut scene_names = Vec::new();
        collect_names(&inst_scene.scene_hierarchy, &mut scene_names);
        assert!(scene_names.iter().any(|n| n == "HiddenComp"), "{fixture}");
        assert!(scene_names.iter().any(|n| n == "HiddenGroup"), "{fixture}");
        assert!(scene_names.iter().any(|n| n == "NestedHidden"), "{fixture}");
        assert!(
            scene_names.iter().any(|n| n == "NestedHiddenGroup"),
            "{fixture}"
        );

        let inst_glb = to_instanced_glb(&inst_scene, &InstancedGlbOptions::new()).unwrap();
        let inst_all_glb = to_instanced_glb(
            &inst_scene,
            &InstancedGlbOptions::new().with_include_hidden(true),
        )
        .unwrap();

        let flat_tris = extract_world_triangles(&flat_glb);
        let inst_tris = extract_world_triangles(&inst_glb);
        let inst_all_tris = extract_world_triangles(&inst_all_glb);

        assert_eq!(flat_tris.len(), 12, "{fixture}");
        assert_eq!(inst_tris, flat_tris, "{fixture}");
        assert_eq!(inst_all_tris.len(), 28, "{fixture}");

        let vis_doc = load_glb(&inst_glb);
        let all_doc = load_glb(&inst_all_glb);
        assert_eq!(vis_doc.list("meshes").len(), 2, "{fixture}");
        assert_eq!(all_doc.list("meshes").len(), 4, "{fixture}");

        for node in vis_doc.list("nodes") {
            if let Some(name) = node.find("name").and_then(JsonValue::as_str) {
                assert_ne!(name, "HiddenComp");
                assert_ne!(name, "HiddenGroup");
                assert_ne!(name, "NestedHidden");
                assert_ne!(name, "NestedHiddenGroup");
            }
            if let Some(children) = node.find("children").and_then(JsonValue::as_array) {
                assert!(!children.is_empty(), "glTF 2.0 forbids empty children[]");
            }
        }

        // Fragments omits hidden nodes by default and restores them with include_hidden.
        let frag_vis = from_fragments(&to_fragments(&inst_scene, true)).unwrap();
        let frag_all = from_fragments(&to_fragments_with_options(
            &inst_scene,
            &FragmentsExportOptions::new()
                .with_raw(true)
                .with_include_hidden(true),
        ))
        .unwrap();
        let mut frag_vis_names = Vec::new();
        let mut frag_all_names = Vec::new();
        collect_names(&frag_vis.scene_hierarchy, &mut frag_vis_names);
        collect_names(&frag_all.scene_hierarchy, &mut frag_all_names);

        assert!(frag_vis_names.iter().any(|n| n == "VisibleComp"));
        assert!(frag_vis_names.iter().any(|n| n == "NestedVisible"));
        assert!(!frag_vis_names.iter().any(|n| n == "HiddenComp"));
        assert!(!frag_vis_names.iter().any(|n| n == "HiddenGroup"));
        assert!(!frag_vis_names.iter().any(|n| n == "NestedHidden"));
        assert!(!frag_vis_names.iter().any(|n| n == "NestedHiddenGroup"));
        assert!(frag_all_names.iter().any(|n| n == "HiddenComp"));
        assert!(frag_all_names.iter().any(|n| n == "HiddenGroup"));

        // USD omits hidden nodes and hidden-only prototypes by default.
        let usd_vis = to_usda_instanced(&inst_scene, &UsdOptions::default()).unwrap();
        let usd_all = to_usda_instanced(
            &inst_scene,
            &UsdOptions {
                include_hidden: true,
                ..UsdOptions::default()
            },
        )
        .unwrap();
        assert!(!usd_vis.usda.contains("HiddenComp"));
        assert!(!usd_vis.usda.contains("HiddenGroup"));
        assert!(!usd_vis.usda.contains("NestedHidden"));
        assert!(usd_all.usda.contains("HiddenComp"));
        assert!(usd_all.usda.contains("HiddenGroup"));
    }
}

#[test]
fn hidden_only_meshes_materials_and_textures_omitted_across_exporters() {
    let mut b = create();
    let vis_png = make_solid_png_1x1(30, 180, 60);
    let hid_png = make_solid_png_1x1(220, 40, 40);
    let vis_mat = b
        .add_texture_material_bytes(
            "VisibleTex",
            &vis_png,
            &TextureMaterialOptions {
                filename: Some("visible.png".to_string()),
                ..Default::default()
            },
        )
        .unwrap();
    let hid_mat = b
        .add_texture_material_bytes(
            "HiddenTex",
            &hid_png,
            &TextureMaterialOptions {
                filename: Some("hidden.png".to_string()),
                ..Default::default()
            },
        )
        .unwrap();

    let quad = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, 10.0, 0.0],
        [0.0, 10.0, 0.0],
    ];
    let mut vis_def_b = b
        .add_component_definition("VisBox", &DefinitionOptions::default())
        .unwrap();
    vis_def_b
        .add_face(
            &quad,
            &FaceOptions {
                material: Some(vis_mat),
                back_material: Some(vis_mat),
                ..Default::default()
            },
        )
        .unwrap();
    let vis_def = vis_def_b.close().unwrap();

    let mut hid_def_b = b
        .add_component_definition("HidBox", &DefinitionOptions::default())
        .unwrap();
    hid_def_b
        .add_face(
            &quad,
            &FaceOptions {
                material: Some(hid_mat),
                back_material: Some(hid_mat),
                ..Default::default()
            },
        )
        .unwrap();
    let hid_def = hid_def_b.close().unwrap();

    b.add_instance(
        vis_def,
        &InstanceOptions {
            name: Some("VisInst".to_string()),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        hid_def,
        &InstanceOptions {
            name: Some("HidInst".to_string()),
            translation: [30.0, 0.0, 0.0],
            hidden: true,
            ..Default::default()
        },
    )
    .unwrap();

    let skp_bytes = b.to_bytes().unwrap();
    let parse_opts = ParseOptions::default();
    let inst_scene = openskp::build_instanced_scene(&skp_bytes, &parse_opts).unwrap();
    let flat_scene = openskp::build_scene(&skp_bytes, &parse_opts).unwrap();

    // 1. Instanced GLB
    let glb_vis =
        to_instanced_glb(&inst_scene, &InstancedGlbOptions::new().with_textures(true)).unwrap();
    let glb_all = to_instanced_glb(
        &inst_scene,
        &InstancedGlbOptions::new()
            .with_textures(true)
            .with_include_hidden(true),
    )
    .unwrap();
    let glb_flat = to_glb(&flat_scene, &GlbOptions::new().with_textures(true)).unwrap();

    let d_vis = load_glb(&glb_vis);
    let d_all = load_glb(&glb_all);
    assert_eq!(d_vis.list("meshes").len(), 1);
    assert_eq!(d_all.list("meshes").len(), 2);
    assert_eq!(d_vis.list("materials").len(), 1);
    assert_eq!(d_all.list("materials").len(), 2);
    assert_eq!(string(&d_vis.list("materials")[0], "name"), "VisibleTex");
    assert_eq!(d_vis.list("images").len(), 1);
    assert_eq!(d_all.list("images").len(), 2);
    assert_eq!(
        extract_world_triangles(&glb_vis),
        extract_world_triangles(&glb_flat)
    );

    // 2. USD
    let usd_vis = to_usda_instanced(&inst_scene, &UsdOptions::default()).unwrap();
    let usd_all = to_usda_instanced(
        &inst_scene,
        &UsdOptions {
            include_hidden: true,
            ..UsdOptions::default()
        },
    )
    .unwrap();
    assert!(!usd_vis.usda.contains("HidBox"));
    assert!(!usd_vis.usda.contains("HidInst"));
    assert!(!usd_vis.usda.contains("HiddenTex"));
    assert_eq!(usd_vis.textures.len(), 1);
    assert!(usd_all.usda.contains("HidBox"));
    assert!(usd_all.usda.contains("HidInst"));
    assert!(usd_all.usda.contains("HiddenTex"));
    assert_eq!(usd_all.textures.len(), 2);

    // 3. Fragments
    let frag_vis = from_fragments(&to_fragments(&inst_scene, true)).unwrap();
    let frag_all = from_fragments(&to_fragments_with_options(
        &inst_scene,
        &FragmentsExportOptions::new()
            .with_raw(true)
            .with_include_hidden(true),
    ))
    .unwrap();
    assert_eq!(frag_vis.mesh_resources.len(), 1);
    assert_eq!(frag_vis.gltf_materials.len(), 1);
    assert_eq!(frag_all.mesh_resources.len(), 2);
    assert_eq!(frag_all.gltf_materials.len(), 2);

    // Also verify export_fragments_with_options writes the exact bytes.
    let tmp = std::env::temp_dir().join(format!("openskp_rs_frag_hid_{}.frag", std::process::id()));
    export_fragments_with_options(
        &inst_scene,
        &tmp,
        &FragmentsExportOptions::new()
            .with_raw(true)
            .with_include_hidden(true),
    )
    .unwrap();
    let written = std::fs::read(&tmp).unwrap();
    let _ = std::fs::remove_file(&tmp);
    assert_eq!(
        written,
        to_fragments_with_options(
            &inst_scene,
            &FragmentsExportOptions::new()
                .with_raw(true)
                .with_include_hidden(true),
        )
    );
}

#[test]
fn switched_off_tag_stays_visible_like_flat_glb() {
    let mut b = create();
    let off_tag = b
        .add_layer(
            "OffTag",
            &LayerOptions {
                hidden: true,
                ..Default::default()
            },
        )
        .unwrap();
    let mut tile_b = b
        .add_component_definition("Tile", &DefinitionOptions::default())
        .unwrap();
    tile_b
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    let tile = tile_b.close().unwrap();
    b.add_instance(
        tile,
        &InstanceOptions {
            name: Some("OnOffTag".to_string()),
            layer: Some(off_tag),
            ..Default::default()
        },
    )
    .unwrap();

    let bytes = b.to_bytes().unwrap();
    let opts = ParseOptions::default();
    let flat_tris = extract_world_triangles(
        &to_glb(
            &openskp::build_scene(&bytes, &opts).unwrap(),
            &GlbOptions::new(),
        )
        .unwrap(),
    );
    let inst_tris = extract_world_triangles(
        &to_instanced_glb(
            &openskp::build_instanced_scene(&bytes, &opts).unwrap(),
            &InstancedGlbOptions::new(),
        )
        .unwrap(),
    );
    assert!(!flat_tris.is_empty());
    assert_eq!(inst_tris, flat_tris);
}

#[test]
fn far_loose_edges_without_hidden_is_byte_for_byte_identical() {
    let skp = SkpFile::open(common::fixture("far_loose_edges_2017.skp")).unwrap();
    let parse_opts = ParseOptions::default();
    let inst_scene = skp.build_instanced_scene(&parse_opts).unwrap();
    let flat_scene = skp.build_scene(&parse_opts).unwrap();

    let mut mesh_origin_by_def = HashMap::new();
    for r in &inst_scene.mesh_resources {
        if let Some(def_id) = r.definition_id {
            mesh_origin_by_def.insert(def_id, r.origin);
        }
    }
    for c in &inst_scene.curve_resources {
        if let Some(def_id) = c.definition_id {
            if let Some(&expected) = mesh_origin_by_def.get(&def_id) {
                assert_eq!(c.origin, expected);
            }
        }
    }

    let glb_default = to_instanced_glb(&inst_scene, &InstancedGlbOptions::new()).unwrap();
    let glb_include = to_instanced_glb(
        &inst_scene,
        &InstancedGlbOptions::new().with_include_hidden(true),
    )
    .unwrap();
    let glb_flat = to_glb(&flat_scene, &GlbOptions::new()).unwrap();
    assert_eq!(glb_default, glb_include);
    assert_eq!(
        extract_world_triangles(&glb_default),
        extract_world_triangles(&glb_flat)
    );

    assert_eq!(
        to_fragments(&inst_scene, true),
        to_fragments_with_options(
            &inst_scene,
            &FragmentsExportOptions::new()
                .with_raw(true)
                .with_include_hidden(true),
        )
    );

    assert_eq!(
        to_usda_instanced(&inst_scene, &UsdOptions::default()).unwrap(),
        to_usda_instanced(
            &inst_scene,
            &UsdOptions {
                include_hidden: true,
                ..UsdOptions::default()
            },
        )
        .unwrap()
    );
}

#[test]
fn cli_instanced_glb_matches_flat_glb_on_hidden_fixture() {
    let dir = std::env::temp_dir().join(format!("openskp_cli_hidden_{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let src = common::fixture("instanced_hidden_vff.skp");
    let flat_out = dir.join("flat.glb");
    let inst_out = dir.join("inst.glb");

    let run = |args: &[&str]| {
        let out = Command::new(env!("CARGO_BIN_EXE_openskp"))
            .args(args)
            .output()
            .unwrap();
        assert!(
            out.status.success(),
            "stderr: {}",
            String::from_utf8_lossy(&out.stderr)
        );
    };

    run(&["convert", src.to_str().unwrap(), flat_out.to_str().unwrap()]);
    run(&[
        "convert",
        src.to_str().unwrap(),
        inst_out.to_str().unwrap(),
        "--instanced",
    ]);

    let flat_tris = extract_world_triangles(&std::fs::read(&flat_out).unwrap());
    let inst_tris = extract_world_triangles(&std::fs::read(&inst_out).unwrap());
    let _ = std::fs::remove_dir_all(&dir);
    assert_eq!(inst_tris, flat_tris);
}
