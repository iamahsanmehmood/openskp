//! `purge` and `purge_check`; mirrors `packages/python/tests/test_purge.py` and
//! `packages/typescript/tests/purge.test.ts`.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

use openskp::{
    create, parse_skp, purge, purge_check, purge_check_file, purge_file, to_json_string,
    DefinitionOptions, FaceOptions, GroupOptions, InstanceOptions, ParseOptions, PurgeError,
    PurgeOptions, PurgeResult, SkpFile, SkpModel,
};

use crate::create_vff::archive::{build_skp, read_zip, ZipEntry, ZIP_LOCAL};
use crate::create_vff::{
    check_integrity, create_vff, VffBuilder, VffCreateOptions, VffSceneOptions, VffTextureOptions,
};

const SQUARE: [[f64; 3]; 4] = [
    [0.0, 0.0, 0.0],
    [10.0, 0.0, 0.0],
    [10.0, 10.0, 0.0],
    [0.0, 10.0, 0.0],
];
const DRY: PurgeOptions = PurgeOptions { dry_run: true };
const WRITE: PurgeOptions = PurgeOptions { dry_run: false };
/// A 1x1 PNG.
const PNG: &[u8] = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82";

fn vff() -> VffBuilder {
    create_vff(VffCreateOptions::default()).unwrap()
}

fn painted(material: i32) -> FaceOptions {
    FaceOptions {
        material: Some(material),
        ..Default::default()
    }
}

fn tagged(layer: i32) -> FaceOptions {
    FaceOptions {
        layer: Some(layer),
        ..Default::default()
    }
}

/// A small model; when `bloated`, with unused nested definitions and materials.
fn build(bloated: bool) -> Vec<u8> {
    let mut b = vff();
    let texture = VffTextureOptions::default();
    let root = b
        .add_material("On a root face", &[200, 30, 30], None, &[])
        .unwrap();
    let in_placed = b
        .add_material("In a placed definition", &[30, 200, 30], None, &[])
        .unwrap();
    let on_instance = b
        .add_material("On an instance", &[30, 30, 200], None, &[])
        .unwrap();
    let back = b
        .add_material("On a back face", &[200, 200, 30], None, &[])
        .unwrap();
    let used = b
        .add_texture_material_bytes("Used texture", PNG, &texture)
        .unwrap();
    let mut orphan_material = 0;
    if bloated {
        orphan_material = b
            .add_material("Only in an unused definition", &[90, 90, 90], None, &[])
            .unwrap();
        b.add_material("Never used", &[1, 2, 3], None, &[]).unwrap();
        b.add_texture_material_bytes("Unused texture", PNG, &texture)
            .unwrap();
    }
    let options = DefinitionOptions::default();
    let mut nested = b.add_component_definition("Nested", &options).unwrap();
    nested.add_face(&SQUARE, &painted(in_placed)).unwrap();
    let nested = nested.close().unwrap();
    let mut placed = b.add_component_definition("Placed", &options).unwrap();
    let both_sides = FaceOptions {
        back_material: Some(back),
        ..painted(used)
    };
    placed.add_face(&SQUARE, &both_sides).unwrap();
    placed
        .add_instance(&nested, &InstanceOptions::default())
        .unwrap();
    let placed = placed.close().unwrap();
    if bloated {
        // "Orphan child" is placed, but only inside a definition nothing places.
        let mut child = b
            .add_component_definition("Orphan child", &options)
            .unwrap();
        child.add_face(&SQUARE, &painted(orphan_material)).unwrap();
        let child = child.close().unwrap();
        let mut orphan = b.add_component_definition("Orphan", &options).unwrap();
        orphan.add_face(&SQUARE, &FaceOptions::default()).unwrap();
        orphan
            .add_instance(&child, &InstanceOptions::default())
            .unwrap();
        orphan.close().unwrap();
    }
    let instance = InstanceOptions {
        material: Some(on_instance),
        ..Default::default()
    };
    b.add_instance(&placed, &instance).unwrap();
    let mut group = b.add_group(&GroupOptions::default()).unwrap();
    group.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    group.close().unwrap();
    b.add_face(&SQUARE, &painted(root)).unwrap();
    b.to_bytes().unwrap()
}

fn parse(raw: &[u8]) -> SkpModel {
    parse_skp(raw, &ParseOptions::default()).unwrap()
}

fn definition_names(raw: &[u8]) -> BTreeSet<String> {
    let model = parse(raw);
    model.definitions.values().map(|d| d.name.clone()).collect()
}

/// Triangles and positions of the scene.
fn drawn(raw: &[u8]) -> (usize, Vec<Vec<f32>>) {
    let file = SkpFile::from_buffer(raw.to_vec());
    let scene = file.build_scene(&ParseOptions::default()).unwrap();
    let positions = scene.glb_primitives.iter().map(|p| p.positions.to_vec());
    let triangles = scene.glb_primitives.iter().map(|p| p.indices.len() / 3);
    (triangles.sum(), positions.collect())
}

fn written(raw: &[u8]) -> (Vec<u8>, PurgeResult) {
    let before = raw.to_vec();
    let (out, result) = purge(raw, &WRITE).unwrap();
    let out = out.unwrap();
    assert_eq!(raw, before, "the input changed");
    assert!(result.written);
    assert_eq!(result.output_bytes, Some(out.len() as u64));
    assert!(check_integrity(&out).unwrap());
    // A dry run reports the same, and writes nothing.
    let (none, mut dry) = purge(raw, &DRY).unwrap();
    assert!(none.is_none() && !dry.written && dry.output_bytes.is_none());
    dry.written = true;
    dry.output_bytes = result.output_bytes;
    assert_eq!(dry, result);
    // Purging again finds nothing and keeps every entry.
    let (again, second) = purge(&out, &WRITE).unwrap();
    assert_eq!(
        (
            second.definitions_removed,
            second.materials_removed,
            second.tags_removed,
            second.tag_folders_removed,
            second.styles_removed,
            second.archive_entries_removed,
        ),
        (0, 0, 0, 0, 0, 0)
    );
    assert_eq!(entries(&again.unwrap()).1, entries(&out).1);
    (out, result)
}

// ── Changing a file ──────────────────────────────────────────────────────

fn entries(raw: &[u8]) -> (&[u8], Vec<ZipEntry>) {
    let start = raw.windows(4).position(|w| w == ZIP_LOCAL).unwrap();
    (&raw[..start], read_zip(raw, start).unwrap())
}

fn names(raw: &[u8]) -> BTreeSet<String> {
    entries(raw).1.into_iter().map(|e| e.name).collect()
}

fn change_entries(raw: &[u8], change: impl FnOnce(&mut Vec<ZipEntry>)) -> Vec<u8> {
    let (header, mut list) = entries(raw);
    change(&mut list);
    build_skp(header, &list).unwrap()
}

fn model_data(raw: &[u8]) -> Vec<u8> {
    let list = entries(raw).1;
    list.into_iter()
        .find(|e| e.name == "model.dat")
        .unwrap()
        .data
}

fn change_model(raw: &[u8], change: impl FnOnce(&[u8]) -> Vec<u8>) -> Vec<u8> {
    change_entries(raw, |list| {
        let model = list.iter_mut().find(|e| e.name == "model.dat").unwrap();
        model.data = change(&model.data);
    })
}

type Records = Vec<(u16, Vec<u8>)>;

fn split(buf: &[u8]) -> Records {
    let mut out = Vec::new();
    let mut pos = 0;
    while pos < buf.len() {
        let tag = u16::from_le_bytes([buf[pos], buf[pos + 1]]);
        let size = u32::from_le_bytes(buf[pos + 2..pos + 6].try_into().unwrap()) as usize;
        out.push((tag, buf[pos + 6..pos + 6 + size].to_vec()));
        pos += 6 + size;
    }
    out
}

fn pack(tag: u16, body: &[u8]) -> Vec<u8> {
    let mut out = tag.to_le_bytes().to_vec();
    out.extend((body.len() as u32).to_le_bytes());
    out.extend(body);
    out
}

fn join(records: &Records) -> Vec<u8> {
    records.iter().flat_map(|(t, b)| pack(*t, b)).collect()
}

/// `buf` with the records inside every record at `path` changed.
fn at(buf: &[u8], path: &[u16], change: &dyn Fn(&mut Records)) -> Vec<u8> {
    let mut records = split(buf);
    match path.split_first() {
        None => change(&mut records),
        Some((tag, rest)) => {
            for (_, body) in records.iter_mut().filter(|(t, _)| t == tag) {
                *body = at(body, rest, change);
            }
        }
    }
    join(&records)
}

/// The payload of the first record at `path`.
fn read(buf: &[u8], path: &[u16]) -> Option<Vec<u8>> {
    let (tag, rest) = path.split_first().unwrap();
    let (_, body) = split(buf).into_iter().find(|(t, _)| t == tag)?;
    if rest.is_empty() {
        return Some(body);
    }
    read(&body, rest)
}

fn set(records: &mut Records, tag: u16, body: Vec<u8>) {
    records.retain(|(t, _)| *t != tag);
    records.push((tag, body));
}

fn id_bytes(id: i64) -> Vec<u8> {
    let bytes = id.to_le_bytes();
    let used = bytes.iter().rposition(|b| *b != 0).unwrap_or(0) + 1;
    bytes[..used].to_vec()
}

fn id_runs(ids: &[i64]) -> Vec<u8> {
    let run = |id: &i64| {
        let bytes = id_bytes(*id);
        [vec![bytes.len() as u8], bytes].concat()
    };
    ids.iter().flat_map(run).collect()
}

const SCENE: [u16; 5] = [0x01F4, 0x0207, 0x6D60, 0x6D61, 0x7148];

fn layer_id(model: &SkpModel, name: &str) -> i64 {
    let layer = model.layers.iter().find(|l| l.name == name).unwrap();
    layer.id.unwrap()
}

// ── purge ────────────────────────────────────────────────────────────────

#[test]
fn removes_what_nothing_uses() {
    let raw = build(true);
    let (out, result) = written(&raw);
    assert_eq!(
        (result.definitions_before, result.definitions_removed),
        (5, 2)
    );
    assert_eq!(result.materials_removed, 3);
    assert_eq!(result.notes, Vec::<String>::new());
    let model = parse(&out);
    assert_eq!(model.definitions.len(), 3);
    let kept: BTreeSet<&str> = model.materials.iter().map(|m| m.name.as_str()).collect();
    for name in [
        "Only in an unused definition",
        "Never used",
        "Unused texture",
    ] {
        assert!(!kept.contains(name), "{name}");
        assert!(!names(&out).contains(&format!("materials/{name}/material.xml")));
    }
    for name in [
        "In a placed definition",
        "On a back face",
        "On a root face",
        "On an instance",
        "Used texture",
    ] {
        assert!(kept.contains(name), "{name}");
        assert!(names(&out).contains(&format!("materials/{name}/material.xml")));
    }
    assert_eq!(drawn(&out), drawn(&raw));
}

#[test]
fn every_kept_record_and_entry_is_copied_as_it_is() {
    let raw = build(true);
    let (out, _) = written(&raw);
    let before = entries(&raw).1;
    for entry in entries(&out).1 {
        if entry.name != "model.dat" {
            assert!(before.contains(&entry), "{}", entry.name);
        }
    }
    let list = [0x01F4, 0x01F9, 0x1770, 0x1771];
    let old = split(&read(&model_data(&raw), &list).unwrap());
    let new = split(&read(&model_data(&out), &list).unwrap());
    assert!(new.iter().skip(1).all(|record| old.contains(record)));
}

#[test]
fn a_model_with_nothing_unused_keeps_its_model_data() {
    let raw = build(false);
    let (out, result) = written(&raw);
    assert_eq!(result.definitions_removed, 0);
    assert_eq!(model_data(&out), model_data(&raw));
}

#[test]
fn keeps_the_selected_material_and_drops_a_dangling_selection() {
    let raw = build(true);
    let never = parse(&raw)
        .materials
        .iter()
        .find(|m| m.name == "Never used")
        .and_then(|m| m.id)
        .unwrap();
    let manager = [0x01F4, 0x01F7, 0x30D4];
    let selected = |id: i64| {
        change_model(&raw, |md| {
            at(md, &manager, &|r| set(r, 0x30D6, id_bytes(id)))
        })
    };
    let selection = [&manager[..], &[0x30D6]].concat();

    let (out, result) = written(&selected(never));
    assert_eq!(result.materials_removed, 2);
    assert_eq!(read(&model_data(&out), &selection), Some(id_bytes(never)));
    assert!(names(&out).contains("materials/Never used/material.xml"));

    let (out, result) = written(&selected(999_999));
    assert_eq!(result.materials_removed, 3);
    assert_eq!(read(&model_data(&out), &selection), None);
}

#[test]
fn keeps_a_texture_folder_a_kept_material_shares() {
    let raw = change_entries(&build(true), |list| {
        let name = "materials/Used texture/material.xml";
        let entry = list.iter_mut().find(|e| e.name == name).unwrap();
        let xml = String::from_utf8(entry.data.clone()).unwrap();
        let shared = xml.replace(
            "</materialDocument>",
            "<!-- materials/Unused%20texture/x.png --></materialDocument>",
        );
        assert_ne!(shared, xml);
        entry.data = shared.into_bytes();
    });
    let (out, result) = written(&raw);
    assert_eq!(result.materials_removed, 3);
    assert!(names(&out).contains("materials/Unused texture/material.xml"));
    assert!(!names(&out).contains("materials/Never used/material.xml"));
}

#[test]
fn removes_only_the_thumbnails_of_unused_definitions() {
    let thumbs = ["orphan", "kept", "shared"].map(|n| format!("thumbnails/{n}.png"));
    let raw = change_entries(&build(true), |list| {
        for name in &thumbs {
            list.insert(list.len() - 1, ZipEntry::new(name.as_str(), PNG, 0));
        }
        let model = list.last_mut().unwrap();
        model.data = at(&model.data, &[0x01F4, 0x01F9, 0x1770, 0x1771], &|r| {
            for (_, body) in r.iter_mut().filter(|(tag, _)| *tag == 0x157C) {
                let named = |name: &[u8]| body.windows(name.len()).any(|w| w == name);
                let own = match (named(b"Orphan child"), named(b"Placed")) {
                    (true, _) => 0,
                    (_, true) => 1,
                    _ => continue,
                };
                body.extend(pack(0x232A, thumbs[own].as_bytes()));
                body.extend(pack(0x232A, format!("./{}", thumbs[2]).as_bytes()));
            }
        });
    });
    let (out, _) = written(&raw);
    let after = names(&out);
    assert!(!after.contains(&thumbs[0]));
    assert!(after.contains(&thumbs[1]) && after.contains(&thumbs[2]));
}

#[test]
fn removes_unused_tags_and_resets_the_active_one() {
    let mut b = vff();
    let mut layer = |name: &str| b.add_layer(name, Some(&[9, 9, 9]), false, &[]).unwrap();
    let (on_face, on_instance, orphan) = (layer("Face"), layer("Instance"), layer("Orphan"));
    let (_, in_scene) = (layer("Active"), layer("In scene"));
    b.add_face(&SQUARE, &tagged(on_face)).unwrap();
    let options = DefinitionOptions::default();
    let mut placed = b.add_component_definition("Placed", &options).unwrap();
    placed.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    let placed = placed.close().unwrap();
    let instance = InstanceOptions {
        layer: Some(on_instance),
        ..Default::default()
    };
    b.add_instance(&placed, &instance).unwrap();
    let mut unused = b.add_component_definition("Unused", &options).unwrap();
    unused.add_face(&SQUARE, &tagged(orphan)).unwrap();
    unused.close().unwrap();
    let scene = VffSceneOptions {
        hidden_layers: vec![on_face, in_scene],
        ..Default::default()
    };
    b.add_scene("Scene", [50.0, -50.0, 50.0], [0.0; 3], &scene)
        .unwrap();
    let raw = b.to_bytes().unwrap();
    let model = parse(&raw);
    let active = [0x01F4, 0x01F8, 0x3A98, 0x3A9A];
    let raw = change_model(&raw, |md| {
        at(md, &active[..3], &|r| {
            for (_, body) in r.iter_mut().filter(|(tag, _)| *tag == 0x3A9A) {
                *body = id_bytes(layer_id(&model, "Active"));
            }
        })
    });

    let (out, result) = written(&raw);
    assert_eq!((result.tags_before, result.tags_removed), (6, 3));
    let text = result.format_text();
    assert!(text.contains("Tags:         6 -> 3 (3 unused)"), "{text}");
    let after = parse(&out);
    let left: Vec<&str> = after.layers.iter().map(|l| l.name.as_str()).collect();
    assert_eq!(left, ["Layer0", "Face", "Instance"]);
    assert_eq!(after.pages[0].hidden_layers, ["Face"]);
    assert_eq!(
        read(&model_data(&out), &active),
        Some(id_bytes(layer_id(&model, "Layer0")))
    );
    assert!(!names(&out).contains("materials/Layer_Orphan/material.xml"));
    assert!(names(&out).contains("materials/Layer_Face/material.xml"));
}

#[test]
fn removes_empty_tag_folders_and_their_ids_in_scenes() {
    let mut b = vff();
    let mut layer = |name: &str| b.add_layer(name, None, false, &[]).unwrap();
    let (used, deep) = (layer("Used"), layer("Deep"));
    layer("Unused");
    b.add_face(&SQUARE, &tagged(used)).unwrap();
    b.add_face(&SQUARE.map(|p| [p[0] + 20.0, p[1], p[2]]), &tagged(deep))
        .unwrap();
    let scene = VffSceneOptions::default();
    b.add_scene("Scene", [50.0, -50.0, 50.0], [0.0; 3], &scene)
        .unwrap();
    let raw = b.to_bytes().unwrap();
    let model = parse(&raw);
    let folder = |id: i64, tags: &[&str], folders: &[Vec<u8>]| {
        let tags: Vec<i64> = tags.iter().map(|t| layer_id(&model, t)).collect();
        let fields = vec![
            (0x05DC, pack(0x05DE, &id_bytes(id))),
            (0x3E81, format!("Folder {id}").into_bytes()),
            (0x3E83, folders.concat()),
            (0x3E84, id_runs(&tags)),
        ];
        pack(0x3E80, &join(&fields))
    };
    let empty_child = [folder(5005, &[], &[]), folder(5006, &["Deep"], &[])];
    let folders = [
        folder(5001, &[], &[]),
        folder(5002, &["Unused"], &[]),
        folder(5003, &["Used"], &[]),
        folder(5004, &[], &empty_child),
        folder(5007, &[], &[folder(5008, &["Unused"], &[])]),
    ];
    let root = pack(0x3E80, &pack(0x3E83, &folders.concat()));
    let raw = change_model(&raw, |md| {
        let md = at(md, &[0x01F4, 0x01F8, 0x3A98], &|r| {
            set(r, 0x3A9B, root.clone())
        });
        at(&md, &SCENE, &|r| set(r, 0x7159, id_runs(&[5001, 5003])))
    });

    let (out, result) = written(&raw);
    assert_eq!(
        (result.tag_folders_before, result.tag_folders_removed),
        (8, 5)
    );
    let hidden = [&SCENE[..], &[0x7159]].concat();
    assert_eq!(read(&model_data(&out), &hidden), Some(id_runs(&[5003])));
    let kept = [folder(5003, &["Used"], &[]), {
        folder(5004, &[], &[folder(5006, &["Deep"], &[])])
    }];
    let tree = read(&model_data(&out), &[0x01F4, 0x01F8, 0x3A98, 0x3A9B]);
    assert_eq!(tree, Some(pack(0x3E80, &pack(0x3E83, &kept.concat()))));
}

#[test]
fn removes_unused_styles_but_not_what_kept_ones_share() {
    let mut b = vff();
    b.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    let scene = VffSceneOptions::default();
    b.add_scene("Scene", [50.0, -50.0, 50.0], [0.0; 3], &scene)
        .unwrap();
    let style = |id: u8, folder: &str| {
        let fields = vec![
            (0x05DC, pack(0x05DE, &[id])),
            (0x6B6F, folder.as_bytes().to_vec()),
        ];
        pack(0x6B6C, &join(&fields))
    };
    let catalog = [
        style(101, "Active"),
        style(102, "Scene"),
        style(103, "Unused"),
        style(104, "Shared"),
    ]
    .concat();
    let working = pack(0x6B6C, &pack(0x6B6F, b"Active_1"));
    let manager = vec![(0x6979, catalog), (0x697A, vec![101]), (0x697B, working)];
    let raw = change_entries(&b.to_bytes().unwrap(), |list| {
        list.retain(|e| !e.name.starts_with("styles/"));
        for folder in ["Active", "Active_1", "Scene", "Unused", "Shared"] {
            let xml = if folder == "Active" {
                "<styleDocument>styles/Shared/a.png</styleDocument>"
            } else {
                "<styleDocument/>"
            };
            list.insert(
                list.len() - 1,
                ZipEntry::new(format!("styles/{folder}/style.xml"), xml, 6),
            );
        }
        let model = list.last_mut().unwrap();
        let md = at(&model.data, &[0x01F4, 0x0206], &|r| {
            *r = vec![(0x6978, join(&manager))]
        });
        model.data = at(&md, &SCENE, &|r| set(r, 0x714C, vec![102]));
    });
    let (out, result) = written(&raw);
    assert_eq!((result.styles_before, result.styles_removed), (4, 2));
    assert_eq!(result.notes, Vec::<String>::new());
    let after = names(&out);
    for folder in ["Active", "Active_1", "Scene", "Shared"] {
        assert!(after.contains(&format!("styles/{folder}/style.xml")));
    }
    assert!(!after.contains("styles/Unused/style.xml"));
}

#[test]
fn scenes_forget_hidden_entities_of_removed_definitions() {
    let mut b = vff();
    let options = DefinitionOptions::default();
    let mut handles = Vec::new();
    for name in ["Kept", "Unused"] {
        let mut definition = b.add_component_definition(name, &options).unwrap();
        definition
            .add_face(&SQUARE, &FaceOptions::default())
            .unwrap();
        handles.push(definition.close().unwrap());
    }
    b.add_instance(&handles[0], &InstanceOptions::default())
        .unwrap();
    let scene = VffSceneOptions::default();
    b.add_scene("Scene", [0.0, -30.0, 20.0], [0.0; 3], &scene)
        .unwrap();
    let raw = b.to_bytes().unwrap();
    let model = parse(&raw);
    let face = |name: &str| {
        let definition = model.definitions.values().find(|d| d.name == name);
        definition.unwrap().faces.values().next().unwrap().id
    };
    let (kept, unused) = (face("Kept"), face("Unused"));
    let raw = change_model(&raw, |md| {
        at(md, &SCENE, &|r| set(r, 0x714B, id_runs(&[kept, unused])))
    });
    assert_eq!(parse(&raw).pages[0].hidden_entity_ids, [kept, unused]);
    let (out, _) = written(&raw);
    assert_eq!(parse(&out).pages[0].hidden_entity_ids, [kept]);
}

/// SketchUp 2021.0 and 2021.1 wrote containers without the `0063` size word.
fn without_size_words(raw: &[u8]) -> Vec<u8> {
    fn strip(buf: &[u8], path: &[u16]) -> Vec<u8> {
        let mut records = split(buf);
        if let Some((tag, rest)) = path.split_first() {
            for (_, body) in records.iter_mut().filter(|(t, _)| t == tag) {
                assert_eq!(&body[..2], [0x63, 0]);
                *body = strip(&body[10..], rest);
            }
        }
        join(&records)
    }
    change_model(raw, |md| strip(md, &[0x01F4, 0x01F9, 0x1770, 0x1771]))
}

#[test]
fn files_without_size_words_stay_without_them() {
    let raw = build(true);
    let bare = without_size_words(&raw);
    let (expected, with_words) = written(&raw);
    let (out, result) = written(&bare);
    assert_eq!(result.definitions_removed, with_words.definitions_removed);
    assert_eq!(
        result.model_data_bytes_after,
        with_words.model_data_bytes_after - 40
    );
    assert_eq!(model_data(&out), model_data(&without_size_words(&expected)));
}

#[test]
fn repository_files_draw_the_same() {
    for name in ["Untitled.skp", "vff_writer/material_folder_names_2025.skp"] {
        let raw = std::fs::read(fixtures().join(name)).unwrap();
        let (out, _) = written(&raw);
        assert_eq!(drawn(&out), drawn(&raw), "{name}");
    }
}

#[test]
fn records_of_an_unknown_layout_stay() {
    let raw = change_model(&build(true), |md| {
        at(md, &[0x01F4], &|r| {
            for (_, body) in r
                .iter_mut()
                .filter(|(tag, _)| matches!(tag, 0x01F7 | 0x01F8 | 0x0206))
            {
                body.extend(pack(0x7777, b"?"));
            }
        })
    });
    let (_, result) = purge(&raw, &DRY).unwrap();
    assert_eq!(result.definitions_removed, 2);
    assert_eq!((result.materials_removed, result.tags_removed), (0, 0));
    assert_eq!(result.archive_entries_removed, 0);
    assert_eq!(result.notes.len(), 3);
}

#[test]
fn older_and_damaged_files_are_refused() {
    let mut classic = create();
    classic.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    let classic = classic.to_bytes().unwrap();
    for error in [
        purge(&classic, &DRY).unwrap_err(),
        purge_check(&classic).unwrap_err(),
    ] {
        assert!(matches!(error, PurgeError::NotSupported(_)));
        assert!(error
            .to_string()
            .ends_with("purge does not support older files yet"));
    }

    let raw = build(true);
    let cut = &raw[..raw.len() - 200];
    assert!(matches!(purge(cut, &DRY), Err(PurgeError::Damaged(_))));

    // The checksum of model.dat in the central directory, wrong by a bit.
    let name = raw.windows(9).rposition(|w| w == b"model.dat").unwrap();
    let mut wrong = raw.clone();
    wrong[name - 46 + 16] ^= 1;
    for error in [
        purge(&wrong, &DRY).unwrap_err(),
        purge_check(&wrong).unwrap_err(),
    ] {
        assert!(error.to_string().contains("CRC mismatch"), "{error}");
    }

    let short = change_model(&raw, |md| md[..md.len() / 2].to_vec());
    let error = purge(&short, &DRY).unwrap_err().to_string();
    assert!(error.contains("but its top record says"), "{error}");
}

#[test]
fn damaged_records_never_panic() {
    let raw = build(true);
    let (header, list) = entries(&raw);
    let model = &list.last().unwrap().data;
    let mut state = 1u32;
    let mut next = |below: usize| {
        state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        (state >> 8) as usize % below
    };
    for _ in 0..400 {
        let mut list = list.clone();
        let damaged = &mut list.last_mut().unwrap().data;
        for _ in 0..1 + next(3) {
            damaged[next(model.len())] = next(256) as u8;
        }
        let file = build_skp(header, &list).unwrap();
        let _ = purge(&file, &WRITE);
        let mut file = raw.clone();
        file[next(raw.len())] = next(256) as u8;
        let _ = purge(&file, &WRITE);
    }
    for end in (0..raw.len()).step_by(97) {
        let _ = purge(&raw[..end], &WRITE);
    }
}

#[test]
fn the_report_and_the_json_match_pythons() {
    let (_, mut result) = purge(&build(true), &DRY).unwrap();
    result.input_path = Some("a.skp".into());
    let text = result.format_text();
    assert!(text.starts_with("Input:        a.skp ("), "{text}");
    assert!(
        text.contains("\nDefinitions:  5 -> 3 (2 unused, "),
        "{text}"
    );
    assert!(
        text.ends_with("\nOutput:       not written (dry run)"),
        "{text}"
    );
    let json = to_json_string(&result.to_json(), 0);
    assert!(json.contains("\"definitions_removed\""), "{json}");
}

// ── Files ────────────────────────────────────────────────────────────────

struct TempDir(PathBuf);

impl TempDir {
    fn new(name: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("openskp_purge_{name}_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        TempDir(dir)
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn fixtures() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../python/tests/fixtures")
}

#[test]
fn purge_file_writes_a_copy_and_refuses_the_input_as_output() {
    let dir = TempDir::new("file");
    let (src, dst) = (dir.0.join("in.skp"), dir.0.join("out.skp"));
    let raw = build(true);
    std::fs::write(&src, &raw).unwrap();
    let listed = || std::fs::read_dir(&dir.0).unwrap().count();

    let same = purge_file(&src, Some(&dir.0.join(".").join("in.skp")), &WRITE);
    assert!(matches!(same, Err(PurgeError::SameFile(_))));
    let dry = purge_file(&src, None, &WRITE).unwrap();
    assert!(!dry.written);
    let dry = purge_file(&src, Some(&dst), &DRY).unwrap();
    assert!(!dry.written);
    assert_eq!(listed(), 1);

    let result = purge_file(&src, Some(&dst), &WRITE).unwrap();
    assert_eq!(result.output_path.as_deref(), Some(dst.as_path()));
    assert_eq!(std::fs::read(&src).unwrap(), raw);
    let out = std::fs::read(&dst).unwrap();
    assert_eq!(Some(out), purge(&raw, &WRITE).unwrap().0);
    assert_eq!(listed(), 2);

    // A damaged input leaves the output as it was.
    std::fs::write(&src, &raw[..raw.len() - 200]).unwrap();
    std::fs::write(&dst, "old").unwrap();
    assert!(purge_file(&src, Some(&dst), &WRITE).is_err());
    assert_eq!(std::fs::read(&dst).unwrap(), b"old");
    assert_eq!(listed(), 2);
}

// ── purge_check ──────────────────────────────────────────────────────────

#[test]
fn check_finds_the_same_unused_definitions_as_a_dry_run() {
    let mut files = vec![build(true), build(false), without_size_words(&build(true))];
    let (mut vff, mut older) = (0, 0);
    for entry in std::fs::read_dir(fixtures()).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().is_some_and(|e| e == "skp") {
            files.push(std::fs::read(path).unwrap());
        }
    }
    for raw in files {
        let Ok((_, dry)) = purge(&raw, &DRY) else {
            assert!(purge_check(&raw).is_err());
            older += 1;
            continue;
        };
        let check = purge_check(&raw).unwrap();
        assert_eq!(
            (
                check.definitions,
                check.unused_definitions,
                check.unused_definition_bytes,
                check.model_data_bytes,
            ),
            (
                dry.definitions_before,
                dry.definitions_removed,
                dry.definition_bytes_removed,
                dry.model_data_bytes_before,
            )
        );
        vff += 1;
    }
    assert!(vff > 10 && older > 10, "{vff} {older}");
}

#[test]
fn check_tells_whether_purging_is_worth_it() {
    let check = purge_check(&build(true)).unwrap();
    assert_eq!((check.definitions, check.unused_definitions), (5, 2));
    let share = check.unused_share();
    assert_eq!(
        share,
        check.unused_definition_bytes as f64 / check.model_data_bytes as f64
    );
    assert!(check.worth_purging(share / 2.0) && !check.worth_purging(share));
    let clean = purge_check(&build(false)).unwrap();
    assert!(clean.unused_share() == 0.0 && !clean.worth_purging(0.0));

    let dir = TempDir::new("check");
    let src = dir.0.join("in.skp");
    std::fs::write(&src, build(true)).unwrap();
    let from_file = purge_check_file(&src).unwrap();
    assert_eq!(from_file.input_path.as_deref(), Some(src.as_path()));
    assert_eq!(from_file.unused_definitions, 2);
    assert_eq!(std::fs::read_dir(&dir.0).unwrap().count(), 1);
}

#[test]
fn definition_names_survive() {
    let (out, _) = written(&build(true));
    let left = definition_names(&out);
    assert!(left.contains("Nested") && left.contains("Placed"));
    assert!(!left.contains("Orphan") && !left.contains("Orphan child"));
}
