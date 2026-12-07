mod common;

use std::collections::BTreeMap;

use common::{build_zip, bytes, wrap_vff, ZipEntry};
use openskp::{parse_skp, Material, ParseOptions, SkpModel};

/// A VFF buffer: 32-byte header, then a stored ZIP with an empty model.dat and
/// `entries` in name order (as the C++ test's std::map iteration adds them).
fn synthetic_skp(entries: &[(&str, Vec<u8>)]) -> Vec<u8> {
    let sorted: BTreeMap<&str, &Vec<u8>> = entries.iter().map(|(n, d)| (*n, d)).collect();
    let mut zip_entries = vec![ZipEntry {
        name: "model.dat",
        data: &[],
        level: 0,
    }];
    for (name, data) in &sorted {
        zip_entries.push(ZipEntry {
            name,
            data,
            level: 0,
        });
    }
    wrap_vff(&build_zip(&zip_entries), 32)
}

fn textured_xml(name: &str, filename: &str) -> Vec<u8> {
    bytes(&format!(
        "<?xml version=\"1.0\"?><materialDocument \
         xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"{name}\" type=\"1\" colorRed=\"10\" colorGreen=\"20\" \
         colorBlue=\"30\" trans=\"1\" hasTexture=\"1\">\
         <mat:texture textureFilename=\"{filename}\" xScale=\"24\" yScale=\"12\"/>\
         </mat:material></materialDocument>"
    ))
}

fn material<'a>(model: &'a SkpModel, name: &str) -> &'a Material {
    model
        .materials
        .iter()
        .find(|m| m.name == name)
        .expect("test material not found")
}

fn parse(buf: &[u8]) -> SkpModel {
    parse_skp(buf, &ParseOptions::default()).unwrap()
}

#[test]
fn extracts_image_filename_and_tile_size() {
    let jpeg = vec![
        0xff, 0xd8, b's', b'y', b'n', b't', b'h', b'e', b't', b'i', b'c',
    ];
    let plain = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"Plain\" type=\"0\" colorRed=\"1\" colorGreen=\"2\" \
         colorBlue=\"3\"/></materialDocument>",
    );
    let model = parse(&synthetic_skp(&[
        (
            "materials/Wood/material.xml",
            textured_xml("Wood", "wood.jpg"),
        ),
        ("materials/Wood/wood.jpg", jpeg.clone()),
        ("materials/Plain/material.xml", plain),
    ]));

    let wood = material(&model, "Wood");
    let t = wood.texture.as_ref().unwrap();
    assert_eq!(t.filename, "wood.jpg");
    assert_eq!(t.width, 24.0);
    assert_eq!(t.height, 12.0);
    assert_eq!(t.data.as_ref(), Some(&jpeg));
    assert!(material(&model, "Plain").texture.is_none());
    assert_eq!(material(&model, "Plain").color, [1, 2, 3, 255]);
}

#[test]
fn falls_back_to_folder_sibling_for_mismatched_filename() {
    let jpeg = vec![0xff, 0xd8, b's', b'i', b'b', b'l', b'i', b'n', b'g'];
    let model = parse(&synthetic_skp(&[
        (
            "materials/Glass/material.xml",
            textured_xml("Glass", "glass_safety.jpg"),
        ),
        ("materials/Glass/glass_saftey.jpg", jpeg.clone()),
    ]));
    let glass = material(&model, "Glass");
    assert_eq!(glass.texture.as_ref().unwrap().data.as_ref(), Some(&jpeg));
}

#[test]
fn resolves_colorized_copy_sharing_source_image() {
    let png = vec![0x89, b'P', b'N', b'G', b's', b'h', b'a', b'r', b'e', b'd'];
    let colorized = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"[Fence]1\" type=\"2\" colorRed=\"27\" colorGreen=\"135\" \
         colorBlue=\"59\" colorizeType=\"0\">\
         <mat:texture textureFilename=\"fence.png\" xScale=\"2.75\" yScale=\"2.75\">\
         <mat:images><mat:image path=\"materials/Fence/fence.png\"/></mat:images>\
         </mat:texture></mat:material></materialDocument>",
    );
    let model = parse(&synthetic_skp(&[
        (
            "materials/Fence/material.xml",
            textured_xml("Fence", "fence.png"),
        ),
        ("materials/Fence/fence.png", png.clone()),
        ("materials/[Fence]1/material.xml", colorized),
    ]));
    let copy = material(&model, "[Fence]1");
    assert_eq!(copy.texture.as_ref().unwrap().data.as_ref(), Some(&png));
    assert!(copy.colorized);
    assert_eq!(copy.colorize_type, 0);
    assert_eq!(copy.color, [27, 135, 59, 255]);
    assert!(!material(&model, "Fence").colorized);
}

#[test]
fn material_applies_transparency_only_when_enabled() {
    let enabled = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"Enabled\" trans=\"0.27\" useTrans=\"1\"/></materialDocument>",
    );
    let disabled = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"Disabled\" trans=\"0.27\" useTrans=\"0\"/></materialDocument>",
    );
    let model = parse(&synthetic_skp(&[
        ("materials/Enabled/material.xml", enabled),
        ("materials/Disabled/material.xml", disabled),
    ]));
    common::assert_near(material(&model, "Enabled").transparency, 0.73, 1e-9);
    assert_eq!(material(&model, "Disabled").transparency, 1.0);
}

// Entity-encoded names decode (SketchUp's own "<auto>" default material).
#[test]
fn material_names_are_entity_decoded() {
    let xml = bytes(
        "<materialDocument><mat:material name=\"&lt;auto&gt; &amp; co\" colorRed=\"300\"/></materialDocument>",
    );
    let model = parse(&synthetic_skp(&[("materials/auto/material.xml", xml)]));
    let m = material(&model, "<auto> & co");
    assert_eq!(m.color[0], 300u32 as u8);
}

#[test]
fn writer_pbr_shared_image_fixture_resolves_colour_texture_instead_of_pbr_maps() {
    let expected_albedo: Vec<u8> = vec![
        137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 4, 0, 0, 0, 2, 8, 6,
        0, 0, 0, 127, 168, 125, 99, 0, 0, 0, 43, 73, 68, 65, 84, 120, 156, 99, 188, 20, 239, 248,
        255, 227, 183, 223, 12, 31, 127, 254, 102, 208, 144, 22, 100, 96, 186, 251, 242, 51, 3, 23,
        59, 11, 131, 178, 24, 47, 195, 131, 151, 159, 24, 0, 29, 184, 14, 95, 70, 184, 40, 1, 0, 0,
        0, 0, 73, 69, 78, 68, 174, 66, 96, 130,
    ];

    let skp = openskp::SkpFile::open(common::fixture("writer_pbr_shared_image_2025.skp")).unwrap();
    let model = skp.parse(&ParseOptions::default()).unwrap();
    assert_eq!(
        material(&model, "StoneBase")
            .texture
            .as_ref()
            .unwrap()
            .data
            .as_ref(),
        Some(&expected_albedo)
    );
    assert_eq!(
        material(&model, "StonePolishedPbr")
            .texture
            .as_ref()
            .unwrap()
            .data
            .as_ref(),
        Some(&expected_albedo)
    );

    let scene = skp.build_scene(&ParseOptions::default()).unwrap();
    let mut scene_tex = BTreeMap::new();
    for gmat in &scene.gltf_materials {
        if let Some(t_idx) = gmat.pbr_metallic_roughness.base_color_texture {
            scene_tex.insert(gmat.name.clone(), scene.textures[t_idx].data.clone());
        }
    }
    assert_eq!(scene_tex.get("StoneBase"), Some(&expected_albedo));
    assert_eq!(scene_tex.get("StonePolishedPbr"), Some(&expected_albedo));
}

#[test]
fn mat_image_path_beats_sibling_and_fallback_excludes_pbr_maps_and_thumbnails() {
    let same_color = bytes("same_folder_color");
    let shared_color = bytes("other_folder_color");
    let typo_color = bytes("typo_sibling_color");
    let wrong_bytes = bytes("wrong_pbr_or_thumb");

    let same_xml = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"SameDotSlash\" type=\"1\" hasTexture=\"1\">\
         <mat:texture textureFilename=\"orig.png\" xScale=\"10\" yScale=\"10\">\
         <mat:images><mat:image id=\"1\" path=\"./actual.png\" file_name=\"actual.png\"/></mat:images>\
         </mat:texture></mat:material></materialDocument>",
    );
    let other_xml = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"OtherShared\" type=\"1\" hasTexture=\"1\">\
         <mat:texture textureFilename=\"shared.png\" xScale=\"12\" yScale=\"12\">\
         <mat:images><mat:image id=\"1\" path=\"materials/SourceMat/SourceMat.png\" \
         file_name=\"SourceMat.png\"/></mat:images>\
         </mat:texture></mat:material></materialDocument>",
    );
    let fallback_xml = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"FallbackSkipsPbr\" type=\"1\" hasTexture=\"1\">\
         <mat:texture textureFilename=\"brick_safety.jpg\" xScale=\"20\" yScale=\"10\"/>\
         <mat:pbrMR xScale=\"20\" yScale=\"10\">\
         <mat:metallic_texture id=\"2\" path=\"./01_metallic.png\" file_name=\"01_metallic.png\"/>\
         <mat:roughness_texture id=\"3\" path=\"./02_roughness.png\" file_name=\"02_roughness.png\"/>\
         <mat:normal_texture id=\"4\" path=\"./.png\" file_name=\".png\"/>\
         <mat:occlusion_texture id=\"5\" path=\"./04_occlusion.png\" file_name=\"04_occlusion.png\"/>\
         </mat:pbrMR></mat:material></materialDocument>",
    );
    let only_pbr_xml = bytes(
        "<materialDocument xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\
         <mat:material name=\"OnlyPbrAndThumb\" type=\"1\" hasTexture=\"1\">\
         <mat:texture textureFilename=\"missing.png\" xScale=\"8\" yScale=\"8\"/>\
         <mat:pbrMR xScale=\"8\" yScale=\"8\">\
         <mat:normal_texture id=\"2\" path=\"./normal.png\" file_name=\"normal.png\"/>\
         </mat:pbrMR></mat:material></materialDocument>",
    );

    let model = parse(&synthetic_skp(&[
        ("materials/SameDotSlash/00_wrong.png", wrong_bytes.clone()),
        ("materials/SameDotSlash/actual.png", same_color.clone()),
        ("materials/SameDotSlash/material.xml", same_xml),
        ("materials/SourceMat/SourceMat.png", shared_color.clone()),
        ("materials/OtherShared/00_wrong.png", wrong_bytes.clone()),
        ("materials/OtherShared/material.xml", other_xml),
        (
            "materials/FallbackSkipsPbr/Thumbnail.JPG",
            wrong_bytes.clone(),
        ),
        (
            "materials/FallbackSkipsPbr/01_metallic.png",
            wrong_bytes.clone(),
        ),
        (
            "materials/FallbackSkipsPbr/02_roughness.png",
            wrong_bytes.clone(),
        ),
        ("materials/FallbackSkipsPbr/.png", wrong_bytes.clone()),
        (
            "materials/FallbackSkipsPbr/04_occlusion.png",
            wrong_bytes.clone(),
        ),
        (
            "materials/FallbackSkipsPbr/zz_brick_saftey.jpg",
            typo_color.clone(),
        ),
        ("materials/FallbackSkipsPbr/material.xml", fallback_xml),
        (
            "materials/OnlyPbrAndThumb/thumbnail.png",
            wrong_bytes.clone(),
        ),
        ("materials/OnlyPbrAndThumb/normal.png", wrong_bytes),
        ("materials/OnlyPbrAndThumb/material.xml", only_pbr_xml),
    ]));

    assert_eq!(
        material(&model, "SameDotSlash")
            .texture
            .as_ref()
            .unwrap()
            .data
            .as_ref(),
        Some(&same_color)
    );
    assert_eq!(
        material(&model, "OtherShared")
            .texture
            .as_ref()
            .unwrap()
            .data
            .as_ref(),
        Some(&shared_color)
    );
    assert_eq!(
        material(&model, "FallbackSkipsPbr")
            .texture
            .as_ref()
            .unwrap()
            .data
            .as_ref(),
        Some(&typo_color)
    );
    assert!(material(&model, "OnlyPbrAndThumb")
        .texture
        .as_ref()
        .unwrap()
        .data
        .is_none());
}
