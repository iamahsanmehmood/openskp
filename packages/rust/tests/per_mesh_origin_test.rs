mod common;
mod gltf_helper;

use std::collections::BTreeMap;

use gltf_helper::{int, load_glb, numbers, Glb};
use openskp::{
    create, from_fragments, to_dae, to_dxf, to_fragments, to_glb, to_ifc, to_instanced_glb, to_obj,
    to_ply_ascii, to_stl_ascii, world_positions, DaeOptions, DefinitionOptions, FaceOptions,
    GlbOptions, InstanceOptions, InstancedGlbOptions, InstancedMeshResource, InstancedNode,
    InstancedScene, ParseOptions, SkpFile,
};

const INCHES_PER_METRE: f64 = 1.0 / 0.0254;
const BOX_W_IN: f64 = 10.0; // 254 mm
const BOX_D_IN: f64 = 20.0; // 508 mm
const BOX_H_IN: f64 = 10.0; // 254 mm
const FAR_M: f64 = 3_000_000.0; // 3,000 km

const IDENTITY_MAT: [f64; 16] = [
    1.0, 0.0, 0.0, 0.0, //
    0.0, 1.0, 0.0, 0.0, //
    0.0, 0.0, 1.0, 0.0, //
    0.0, 0.0, 0.0, 1.0,
];

fn add_box_faces<F>(mut add_face: F, x0: f64, y0: f64, z0: f64, dx: f64, dy: f64, dz: f64)
where
    F: FnMut(&[[f64; 3]]),
{
    let (x1, y1, z1) = (x0 + dx, y0 + dy, z0 + dz);
    add_face(&[[x0, y0, z0], [x0, y1, z0], [x1, y1, z0], [x1, y0, z0]]);
    add_face(&[[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]);
    add_face(&[[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]]);
    add_face(&[[x0, y1, z0], [x0, y1, z1], [x1, y1, z1], [x1, y1, z0]]);
    add_face(&[[x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [x0, y1, z0]]);
    add_face(&[[x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1]]);
}

fn make_box_skp(offset_x_m: f64) -> Vec<u8> {
    let mut b = create();
    let off_in = offset_x_m * INCHES_PER_METRE;
    let mut def = b
        .add_component_definition("Box", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            def.add_face(pts, &FaceOptions::default()).unwrap();
        },
        0.0,
        0.0,
        0.0,
        BOX_W_IN,
        BOX_D_IN,
        BOX_H_IN,
    );
    let def_h = def.close().unwrap();
    let opts = InstanceOptions {
        name: Some("Box1".into()),
        translation: [off_in, 0.0, 0.0],
        ..Default::default()
    };
    b.add_instance(def_h, &opts).unwrap();
    b.to_bytes().unwrap()
}

fn mul4(a: &[f64; 16], b: &[f64; 16]) -> [f64; 16] {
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

fn transform_pt(m: &[f64; 16], x: f64, y: f64, z: f64) -> [f64; 3] {
    [
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    ]
}

fn node_matrix(node: &openskp::JsonValue) -> [f64; 16] {
    if node.find("matrix").is_some() {
        let vals = numbers(node, "matrix");
        let mut m = [0.0; 16];
        m.copy_from_slice(&vals[..16]);
        return m;
    }
    let mut m = IDENTITY_MAT;
    if node.find("translation").is_some() {
        let tr = numbers(node, "translation");
        m[12] = tr[0];
        m[13] = tr[1];
        m[14] = tr[2];
    }
    m
}

fn glb_world_bounds(glb: &Glb) -> ([f64; 3], [f64; 3]) {
    let nodes = glb.list("nodes");
    let meshes = glb.list("meshes");
    let scene_nodes = glb.list("scenes")[0]
        .find("nodes")
        .and_then(|v| v.as_array())
        .unwrap();

    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];

    fn walk(
        glb: &Glb,
        nodes: &[openskp::JsonValue],
        meshes: &[openskp::JsonValue],
        idx: usize,
        parent: &[f64; 16],
        lo: &mut [f64; 3],
        hi: &mut [f64; 3],
    ) {
        let node = &nodes[idx];
        let world = mul4(parent, &node_matrix(node));
        if let Some(m_idx) = node.find("mesh").and_then(|v| v.as_int()) {
            let mesh = &meshes[m_idx as usize];
            for prim in mesh.find("primitives").and_then(|v| v.as_array()).unwrap() {
                let attrs = prim.find("attributes").unwrap();
                let pos_idx = int(attrs, "POSITION");
                let acc = glb.accessor(pos_idx);
                let count = int(acc, "count") as usize;
                for i in 0..count {
                    let x = f64::from(glb.f32_at(acc, i * 3));
                    let y = f64::from(glb.f32_at(acc, i * 3 + 1));
                    let z = f64::from(glb.f32_at(acc, i * 3 + 2));
                    let pt = transform_pt(&world, x, y, z);
                    for k in 0..3 {
                        lo[k] = lo[k].min(pt[k]);
                        hi[k] = hi[k].max(pt[k]);
                    }
                }
            }
        }
        if let Some(children) = node.find("children").and_then(|v| v.as_array()) {
            for ch in children {
                walk(
                    glb,
                    nodes,
                    meshes,
                    ch.as_int().unwrap() as usize,
                    &world,
                    lo,
                    hi,
                );
            }
        }
    }

    for n in scene_nodes {
        walk(
            glb,
            nodes,
            meshes,
            n.as_int().unwrap() as usize,
            &IDENTITY_MAT,
            &mut lo,
            &mut hi,
        );
    }
    (lo, hi)
}

fn glb_bounds_by_name(glb: &Glb) -> BTreeMap<String, ([f64; 3], [f64; 3])> {
    let nodes = glb.list("nodes");
    let meshes = glb.list("meshes");
    let scene_nodes = glb.list("scenes")[0]
        .find("nodes")
        .and_then(|v| v.as_array())
        .unwrap();
    let mut out = BTreeMap::new();

    fn walk(
        glb: &Glb,
        nodes: &[openskp::JsonValue],
        meshes: &[openskp::JsonValue],
        idx: usize,
        parent: &[f64; 16],
        out: &mut BTreeMap<String, ([f64; 3], [f64; 3])>,
    ) {
        let node = &nodes[idx];
        let world = mul4(parent, &node_matrix(node));
        if let Some(m_idx) = node.find("mesh").and_then(|v| v.as_int()) {
            let mut lo = [f64::INFINITY; 3];
            let mut hi = [f64::NEG_INFINITY; 3];
            let mesh = &meshes[m_idx as usize];
            for prim in mesh.find("primitives").and_then(|v| v.as_array()).unwrap() {
                let attrs = prim.find("attributes").unwrap();
                let pos_idx = int(attrs, "POSITION");
                let acc = glb.accessor(pos_idx);
                let count = int(acc, "count") as usize;
                for i in 0..count {
                    let x = f64::from(glb.f32_at(acc, i * 3));
                    let y = f64::from(glb.f32_at(acc, i * 3 + 1));
                    let z = f64::from(glb.f32_at(acc, i * 3 + 2));
                    let pt = transform_pt(&world, x, y, z);
                    for k in 0..3 {
                        lo[k] = lo[k].min(pt[k]);
                        hi[k] = hi[k].max(pt[k]);
                    }
                }
            }
            let name = node
                .find("name")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_owned();
            out.insert(name, (lo, hi));
        }
        if let Some(children) = node.find("children").and_then(|v| v.as_array()) {
            for ch in children {
                walk(
                    glb,
                    nodes,
                    meshes,
                    ch.as_int().unwrap() as usize,
                    &world,
                    out,
                );
            }
        }
    }

    for n in scene_nodes {
        walk(
            glb,
            nodes,
            meshes,
            n.as_int().unwrap() as usize,
            &IDENTITY_MAT,
            &mut out,
        );
    }
    out
}

fn instanced_world_bounds_by_name(
    scene: &InstancedScene,
) -> BTreeMap<String, ([f64; 3], [f64; 3])> {
    let res_by_id: BTreeMap<&str, &InstancedMeshResource> = scene
        .mesh_resources
        .iter()
        .map(|r| (r.id.as_str(), r))
        .collect();
    let mut out = BTreeMap::new();

    fn walk(
        node: &InstancedNode,
        parent: &[f64; 16],
        res_by_id: &BTreeMap<&str, &InstancedMeshResource>,
        out: &mut BTreeMap<String, ([f64; 3], [f64; 3])>,
    ) {
        let world = mul4(parent, &node.matrix);
        if let Some(rid) = &node.mesh_resource_id {
            if let Some(res) = res_by_id.get(rid.as_str()) {
                let mut lo = [f64::INFINITY; 3];
                let mut hi = [f64::NEG_INFINITY; 3];
                for p in &res.primitives {
                    for chunk in p.positions.as_chunks::<3>().0 {
                        let pt = transform_pt(
                            &world,
                            f64::from(chunk[0]),
                            f64::from(chunk[1]),
                            f64::from(chunk[2]),
                        );
                        for k in 0..3 {
                            lo[k] = lo[k].min(pt[k]);
                            hi[k] = hi[k].max(pt[k]);
                        }
                    }
                }
                out.insert(node.name.clone(), (lo, hi));
            }
        }
        for ch in &node.children {
            walk(ch, &world, res_by_id, out);
        }
    }

    walk(&scene.scene_hierarchy, &IDENTITY_MAT, &res_by_id, &mut out);
    out
}

fn fragments_world_bounds_by_name(
    scene: &InstancedScene,
) -> BTreeMap<String, ([f64; 3], [f64; 3])> {
    let res_by_id: BTreeMap<&str, &InstancedMeshResource> = scene
        .mesh_resources
        .iter()
        .map(|r| (r.id.as_str(), r))
        .collect();
    let mut out = BTreeMap::new();

    fn walk(
        node: &InstancedNode,
        res_by_id: &BTreeMap<&str, &InstancedMeshResource>,
        out: &mut BTreeMap<String, ([f64; 3], [f64; 3])>,
    ) {
        if let Some(rid) = &node.mesh_resource_id {
            if let Some(res) = res_by_id.get(rid.as_str()) {
                let mut lo = [f64::INFINITY; 3];
                let mut hi = [f64::NEG_INFINITY; 3];
                for p in &res.primitives {
                    for chunk in p.positions.as_chunks::<3>().0 {
                        let pt = transform_pt(
                            &node.matrix,
                            f64::from(chunk[0]),
                            f64::from(chunk[1]),
                            f64::from(chunk[2]),
                        );
                        for k in 0..3 {
                            lo[k] = lo[k].min(pt[k]);
                            hi[k] = hi[k].max(pt[k]);
                        }
                    }
                }
                out.insert(node.name.clone(), (lo, hi));
            }
        }
        for ch in &node.children {
            walk(ch, res_by_id, out);
        }
    }

    walk(&scene.scene_hierarchy, &res_by_id, &mut out);
    out
}

fn assert_near(actual: f64, expected: f64, tol: f64) {
    assert!(
        (actual - expected).abs() <= tol,
        "expected {expected} ± {tol}, got {actual}"
    );
}

#[test]
fn near_origin_keeps_zero_origin_and_untranslated_glb() {
    let scene = SkpFile::from_buffer(make_box_skp(0.0))
        .build_scene(&ParseOptions::default())
        .unwrap();
    assert!(!scene.surface_primitives().is_empty());
    for prim in &scene.glb_primitives {
        assert_eq!(prim.origin, [0.0, 0.0, 0.0]);
        assert_eq!(scene.mesh_index[&prim.geom_name].origin, [0.0, 0.0, 0.0]);
    }
    let glb = load_glb(&to_glb(&scene, &GlbOptions::default()).unwrap());
    let nodes = glb.list("nodes");
    assert_eq!(nodes.len(), 1);
    assert!(nodes[0].find("translation").is_none());
}

#[test]
fn far_baked_box_preserves_millimetre_dimensions() {
    let scene = SkpFile::from_buffer(make_box_skp(FAR_M))
        .build_scene(&ParseOptions::default())
        .unwrap();
    let prims = scene.surface_primitives();
    assert!(!prims.is_empty());

    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for prim in prims {
        assert_eq!(prim.origin, [FAR_M, 0.0, 0.0]);
        assert_eq!(scene.mesh_index[&prim.geom_name].origin, prim.origin);
        let wp = world_positions(prim);
        for chunk in wp.as_chunks::<3>().0 {
            for k in 0..3 {
                lo[k] = lo[k].min(chunk[k]);
                hi[k] = hi[k].max(chunk[k]);
            }
        }
    }
    assert_near(lo[0], FAR_M, 1e-5);
    assert_near(hi[0] - lo[0], 0.254, 1e-5);
    assert_near(hi[1] - lo[1], 0.254, 1e-5);
    assert_near(hi[2] - lo[2], 0.508, 1e-5);

    let glb = load_glb(&to_glb(&scene, &GlbOptions::default()).unwrap());
    let tr = numbers(&glb.list("nodes")[0], "translation");
    assert_near(tr[0], FAR_M, 1e-6);
    assert_near(tr[1], 0.0, 1e-6);
    assert_near(tr[2], 0.0, 1e-6);

    let (glo, ghi) = glb_world_bounds(&glb);
    assert_near(glo[0], FAR_M, 1e-5);
    assert_near(ghi[0] - glo[0], 0.254, 1e-5);
    assert_near(ghi[1] - glo[1], 0.254, 1e-5);
    assert_near(ghi[2] - glo[2], 0.508, 1e-5);
}

#[test]
fn all_baked_exporters_add_origin_back_at_3000km() {
    let scene = SkpFile::from_buffer(make_box_skp(FAR_M))
        .build_scene(&ParseOptions::default())
        .unwrap();

    let check_span = |xs: &[f64]| {
        assert!(!xs.is_empty());
        let lo = xs.iter().copied().fold(f64::INFINITY, f64::min);
        let hi = xs.iter().copied().fold(f64::NEG_INFINITY, f64::max);
        assert_near(lo, FAR_M, 1e-4);
        assert_near(hi - lo, 0.254, 1e-4);
    };

    // OBJ
    let obj = to_obj(&scene, "");
    let obj_xs: Vec<f64> = obj
        .lines()
        .filter(|l| l.starts_with("v "))
        .map(|l| l.split_whitespace().nth(1).unwrap().parse::<f64>().unwrap())
        .collect();
    check_span(&obj_xs);

    // ASCII STL
    let stl = to_stl_ascii(&scene, 1.0);
    let stl_xs: Vec<f64> = stl
        .lines()
        .map(str::trim)
        .filter(|l| l.starts_with("vertex "))
        .map(|l| l.split_whitespace().nth(1).unwrap().parse::<f64>().unwrap())
        .collect();
    check_span(&stl_xs);

    // ASCII PLY
    let ply = to_ply_ascii(&scene);
    let mut in_body = false;
    let mut ply_xs = Vec::new();
    for line in ply.lines() {
        if !in_body {
            if line == "end_header" {
                in_body = true;
            }
            continue;
        }
        if line.starts_with("3 ") {
            break;
        }
        if let Some(tok) = line.split_whitespace().next() {
            ply_xs.push(tok.parse::<f64>().unwrap());
        }
    }
    check_span(&ply_xs);

    // DAE
    let dae = to_dae(&scene, &DaeOptions::default()).xml;
    let pos_marker = "-position-array\"";
    let start_tag = dae.find(pos_marker).expect("position array in DAE");
    let gt = dae[start_tag..].find('>').unwrap() + start_tag + 1;
    let end = dae[gt..].find("</float_array>").unwrap() + gt;
    let dae_nums: Vec<f64> = dae[gt..end]
        .split_whitespace()
        .map(|s| s.parse::<f64>().unwrap())
        .collect();
    let dae_xs: Vec<f64> = dae_nums.iter().step_by(3).copied().collect();
    check_span(&dae_xs);

    // DXF (metres)
    let dxf = to_dxf(&scene, 1.0, "polyface").unwrap();
    let dxf_lines: Vec<&str> = dxf.lines().map(str::trim).collect();
    let ent = dxf_lines.iter().position(|&l| l == "ENTITIES").unwrap();
    let mut dxf_xs = Vec::new();
    for i in ent..dxf_lines.len().saturating_sub(1) {
        if dxf_lines[i] == "10" {
            if let Ok(v) = dxf_lines[i + 1].parse::<f64>() {
                if v.abs() > 1000.0 {
                    dxf_xs.push(v);
                }
            }
        }
    }
    check_span(&dxf_xs);

    // IFC4
    let ifc = to_ifc(&scene, 1.0, "IFC4", None, false).unwrap();
    let marker = "IFCCARTESIANPOINTLIST3D((";
    let s = ifc.find(marker).expect("IFC point list") + marker.len();
    let e = ifc[s..].find("));").unwrap() + s;
    let mut ifc_xs = Vec::new();
    for tuple in ifc[s..e].split("),(") {
        let cleaned = tuple.trim_matches(|c| c == '(' || c == ')');
        let first = cleaned.split(',').next().unwrap();
        ifc_xs.push(first.parse::<f64>().unwrap());
    }
    check_span(&ifc_xs);
}

#[test]
fn instanced_far_definition_preserves_millimetres_and_bounds() {
    let mut b = create();
    let off_in = FAR_M * INCHES_PER_METRE;
    let mut def = b
        .add_component_definition("FarBox", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            def.add_face(pts, &FaceOptions::default()).unwrap();
        },
        off_in,
        0.0,
        0.0,
        BOX_W_IN,
        BOX_D_IN,
        BOX_H_IN,
    );
    let def_h = def.close().unwrap();
    b.add_instance(
        def_h,
        &InstanceOptions {
            name: Some("FarBox1".into()),
            ..Default::default()
        },
    )
    .unwrap();

    let inst = SkpFile::from_buffer(b.to_bytes().unwrap())
        .build_instanced_scene(&ParseOptions::default())
        .unwrap();
    assert_eq!(inst.mesh_resources.len(), 1);
    assert_eq!(inst.mesh_resources[0].origin, [FAR_M, 0.0, 0.0]);
    assert_eq!(
        inst.scene_hierarchy.children[0].mesh_origin,
        [FAR_M, 0.0, 0.0]
    );
    let bounds = inst.bounds.unwrap();
    assert_near(bounds.min[0], FAR_M, 1e-4);
    assert_near(bounds.size[0], 0.254, 1e-4);
    assert_near(bounds.size[1], 0.254, 1e-4);
    assert_near(bounds.size[2], 0.508, 1e-4);
}

#[test]
fn issue_903_nested_inner_stays_in_place_under_far_outer() {
    let mut b = create();
    let box_in = 1.0 * INCHES_PER_METRE;

    let mut inner = b
        .add_component_definition("Inner", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            inner.add_face(pts, &FaceOptions::default()).unwrap();
        },
        0.0,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    let inner_h = inner.close().unwrap();

    let mut outer = b
        .add_component_definition("Outer", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            outer.add_face(pts, &FaceOptions::default()).unwrap();
        },
        1000.0 * INCHES_PER_METRE,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    outer
        .add_instance(
            inner_h,
            &InstanceOptions {
                name: Some("InnerInst".into()),
                translation: [5.0 * INCHES_PER_METRE, 0.0, 0.0],
                ..Default::default()
            },
        )
        .unwrap();
    let outer_h = outer.close().unwrap();

    b.add_instance(
        outer_h,
        &InstanceOptions {
            name: Some("OuterInst".into()),
            ..Default::default()
        },
    )
    .unwrap();

    let inst = SkpFile::from_buffer(b.to_bytes().unwrap())
        .build_instanced_scene(&ParseOptions::default())
        .unwrap();
    let by_name = instanced_world_bounds_by_name(&inst);
    assert_near(by_name["OuterInst"].0[0], 1000.0, 1e-4);
    assert_near(by_name["OuterInst"].1[0], 1001.0, 1e-4);
    assert_near(by_name["InnerInst"].0[0], 5.0, 1e-4);
    assert_near(by_name["InnerInst"].1[0], 6.0, 1e-4);
    let bounds = inst.bounds.unwrap();
    assert_near(bounds.min[0], 5.0, 1e-4);
    assert_near(bounds.max[0], 1001.0, 1e-4);

    let glb = load_glb(&to_instanced_glb(&inst, &InstancedGlbOptions::default()).unwrap());
    let glb_by_name = glb_bounds_by_name(&glb);
    assert_near(glb_by_name["OuterInst"].0[0], 1000.0, 1e-4);
    assert_near(glb_by_name["InnerInst"].0[0], 5.0, 1e-4);
    assert_near(glb_by_name["InnerInst"].1[0], 6.0, 1e-4);

    let frag = to_fragments(&inst, false);
    let rt = from_fragments(&frag).unwrap();
    let frag_by_name = fragments_world_bounds_by_name(&rt);
    assert_near(frag_by_name["OuterInst"].0[0], 1000.0, 1e-3);
    assert_near(frag_by_name["OuterInst"].1[0], 1001.0, 1e-3);
    assert_near(frag_by_name["InnerInst"].0[0], 5.0, 1e-3);
    assert_near(frag_by_name["InnerInst"].1[0], 6.0, 1e-3);
}

#[test]
fn root_far_loose_geometry_does_not_shift_child_instances() {
    let mut b = create();
    let box_in = 1.0 * INCHES_PER_METRE;

    let mut child = b
        .add_component_definition("NearChild", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            child.add_face(pts, &FaceOptions::default()).unwrap();
        },
        0.0,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    let child_h = child.close().unwrap();

    add_box_faces(
        |pts| {
            b.add_face(pts, &FaceOptions::default()).unwrap();
        },
        1000.0 * INCHES_PER_METRE,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    b.add_instance(
        child_h,
        &InstanceOptions {
            name: Some("NearChildInst".into()),
            translation: [5.0 * INCHES_PER_METRE, 0.0, 0.0],
            ..Default::default()
        },
    )
    .unwrap();

    let inst = SkpFile::from_buffer(b.to_bytes().unwrap())
        .build_instanced_scene(&ParseOptions::default())
        .unwrap();
    assert_eq!(inst.scene_hierarchy.mesh_origin, [1000.0, 0.0, 0.0]);
    let by_name = instanced_world_bounds_by_name(&inst);
    assert_near(by_name["ROOT"].0[0], 1000.0, 1e-4);
    assert_near(by_name["NearChildInst"].0[0], 5.0, 1e-4);
    assert_near(by_name["NearChildInst"].1[0], 6.0, 1e-4);

    let glb = load_glb(&to_instanced_glb(&inst, &InstancedGlbOptions::default()).unwrap());
    let glb_by_name = glb_bounds_by_name(&glb);
    assert_near(glb_by_name["ROOT"].0[0], 1000.0, 1e-4);
    assert_near(glb_by_name["NearChildInst"].0[0], 5.0, 1e-4);
}

#[test]
fn two_level_nested_far_definitions_stay_in_place() {
    let mut b = create();
    let box_in = 1.0 * INCHES_PER_METRE;

    let mut inner = b
        .add_component_definition("InnerFar", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            inner.add_face(pts, &FaceOptions::default()).unwrap();
        },
        200.0 * INCHES_PER_METRE,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    let inner_h = inner.close().unwrap();

    let mut outer = b
        .add_component_definition("OuterFar", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            outer.add_face(pts, &FaceOptions::default()).unwrap();
        },
        1000.0 * INCHES_PER_METRE,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    outer
        .add_instance(
            inner_h,
            &InstanceOptions {
                name: Some("InnerFarInst".into()),
                translation: [5.0 * INCHES_PER_METRE, 0.0, 0.0],
                ..Default::default()
            },
        )
        .unwrap();
    let outer_h = outer.close().unwrap();

    b.add_instance(
        outer_h,
        &InstanceOptions {
            name: Some("OuterFarInst".into()),
            translation: [10.0 * INCHES_PER_METRE, 0.0, 0.0],
            ..Default::default()
        },
    )
    .unwrap();

    let inst = SkpFile::from_buffer(b.to_bytes().unwrap())
        .build_instanced_scene(&ParseOptions::default())
        .unwrap();
    let by_name = instanced_world_bounds_by_name(&inst);
    assert_near(by_name["OuterFarInst"].0[0], 1010.0, 1e-4);
    assert_near(by_name["InnerFarInst"].0[0], 215.0, 1e-4);
    assert_near(by_name["InnerFarInst"].1[0], 216.0, 1e-4);
}

#[test]
fn rotated_and_scaled_far_definition_matches_baked_bounds() {
    let mut b = create();
    let box_in = 1.0 * INCHES_PER_METRE;

    let mut inner = b
        .add_component_definition("Inner", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            inner.add_face(pts, &FaceOptions::default()).unwrap();
        },
        0.0,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    let inner_h = inner.close().unwrap();

    let mut outer = b
        .add_component_definition("Outer", &DefinitionOptions::default())
        .unwrap();
    add_box_faces(
        |pts| {
            outer.add_face(pts, &FaceOptions::default()).unwrap();
        },
        1000.0 * INCHES_PER_METRE,
        0.0,
        0.0,
        box_in,
        box_in,
        box_in,
    );
    outer
        .add_instance(
            inner_h,
            &InstanceOptions {
                name: Some("InnerInst".into()),
                translation: [5.0 * INCHES_PER_METRE, 0.0, 0.0],
                ..Default::default()
            },
        )
        .unwrap();
    let outer_h = outer.close().unwrap();

    b.add_instance(
        outer_h,
        &InstanceOptions {
            name: Some("OuterInst".into()),
            translation: [10.0 * INCHES_PER_METRE, 0.0, 0.0],
            matrix3x3: Some([0.0, -2.0, 0.0, 2.0, 0.0, 0.0, 0.0, 0.0, 2.0]),
            ..Default::default()
        },
    )
    .unwrap();

    let bytes = b.to_bytes().unwrap();
    let baked = SkpFile::from_buffer(bytes.clone())
        .build_scene(&ParseOptions::default())
        .unwrap();
    let inst = SkpFile::from_buffer(bytes)
        .build_instanced_scene(&ParseOptions::default())
        .unwrap();

    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];
    for p in baked.surface_primitives() {
        let wp = world_positions(p);
        for chunk in wp.as_chunks::<3>().0 {
            for k in 0..3 {
                lo[k] = lo[k].min(chunk[k]);
                hi[k] = hi[k].max(chunk[k]);
            }
        }
    }
    let bounds = inst.bounds.unwrap();
    for k in 0..3 {
        assert_near(bounds.min[k], lo[k], 1e-3);
        assert_near(bounds.max[k], hi[k], 1e-3);
    }
}

type Points = Vec<[f64; 3]>;

fn assert_same_runs(mut got: Vec<Points>, mut want: Vec<Points>) {
    let by_first = |a: &Points, b: &Points| {
        if (a[0][0] - b[0][0]).abs() > 1e-4 {
            a[0][0].total_cmp(&b[0][0])
        } else {
            a[0][1].total_cmp(&b[0][1])
        }
    };
    got.sort_by(by_first);
    want.sort_by(by_first);
    assert_eq!(got.len(), want.len());
    for (g, w) in got.iter().zip(&want) {
        assert_eq!(g.len(), w.len());
        for (p, q) in g.iter().zip(w) {
            for k in 0..3 {
                assert_near(p[k], q[k], 2e-6);
            }
        }
    }
}

#[test]
fn loose_edges_of_far_definitions_are_where_the_baked_scene_puts_them() {
    // The same face, polyline and arc 1 km from the origin of a turned component
    // and 2 km out in the model itself, plus a component with loose edges only.
    let file = SkpFile::open(common::fixture("far_loose_edges_2017.skp")).unwrap();
    let options = ParseOptions::default();
    let baked = file.build_scene(&options).unwrap();
    let scene = file.build_instanced_scene(&options).unwrap();

    fn walk(
        scene: &InstancedScene,
        node: &InstancedNode,
        parent: &[f64; 16],
        runs: &mut Vec<Points>,
        arcs: &mut Vec<Points>,
    ) {
        let world = mul4(parent, &node.matrix);
        let place = |points: &[[f64; 3]]| -> Points {
            points
                .iter()
                .map(|p| transform_pt(&world, p[0], p[1], p[2]))
                .collect()
        };
        if let Some(id) = &node.curve_resource_id {
            let resource = scene.curve_resources.iter().find(|r| &r.id == id).unwrap();
            assert_eq!(resource.origin, node.mesh_origin);
            for curve in &resource.curves {
                runs.push(place(&curve.points_m));
                if let Some(arc) = &curve.arc {
                    arcs.push(place(&arc.points));
                }
            }
        }
        for child in &node.children {
            walk(scene, child, &world, runs, arcs);
        }
    }
    let (mut runs, mut arcs) = (Vec::new(), Vec::new());
    walk(
        &scene,
        &scene.scene_hierarchy,
        &IDENTITY_MAT,
        &mut runs,
        &mut arcs,
    );

    assert_eq!((runs.len(), arcs.len()), (5, 2));
    assert_same_runs(
        runs,
        baked
            .curve_sets
            .iter()
            .map(|c| c.points_m.clone())
            .collect(),
    );
    assert_same_runs(
        arcs,
        baked
            .curve_sets
            .iter()
            .filter_map(|c| c.arc.as_ref().map(|a| a.points.clone()))
            .collect(),
    );

    let origin_x = |name: &str| {
        scene
            .curve_resources
            .iter()
            .find(|r| r.definition_name == name)
            .unwrap()
            .origin[0]
    };
    assert_eq!(origin_x("Lines only"), 0.0);
    assert_near(origin_x("Far part"), 1000.0, 1.0);
    assert_near(origin_x("ROOT_MODEL"), 2000.0, 1.0);
}
