use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;

use openskp::zip::ZipArchive;
use openskp::{
    dae_ncname, dae_xml_attr, default_kmz_include, export_dae, export_kmz,
    location_from_attributes, location_from_model, to_dae, to_kml, to_kmz_bytes, DaeOptions,
    GeoLocation, GlbPrimitive, KmlOptions, KmzOptions, MeshMetadata, ParseOptions,
    ParsedAttrDictionaries, ParsedAttribute, Scene, SkpFile,
};

fn fixture_path(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join(name)
}

fn scene_triangles(scene: &Scene) -> usize {
    scene
        .glb_primitives
        .iter()
        .map(|p| p.indices.len())
        .sum::<usize>()
        / 3
}

#[test]
fn dae_is_well_formed_and_complete() {
    let scene = SkpFile::open(fixture_path("instance_textured_paint_2021.skp"))
        .unwrap()
        .build_scene(&ParseOptions::default())
        .unwrap();
    let doc = to_dae(&scene, &DaeOptions::default());

    assert!(doc.xml.contains("version=\"1.4.1\""));
    assert!(doc.xml.contains("<up_axis>Z_UP</up_axis>"));
    assert!(doc.xml.contains("<unit name=\"meter\" meter=\"1\"/>"));

    let mut written = 0usize;
    let mut rest = doc.xml.as_str();
    while let Some(pos) = rest.find("<triangles ") {
        rest = &rest[pos + 11..];
        let count_pos = rest.find("count=\"").unwrap() + 7;
        let count_end = rest[count_pos..].find('"').unwrap();
        written += rest[count_pos..count_pos + count_end]
            .parse::<usize>()
            .unwrap();
    }
    assert_eq!(written, doc.triangle_count);
    assert_eq!(doc.triangle_count, scene_triangles(&scene));

    // Every <p> index points inside its own vertex arrays.
    let mut geom_rest = doc.xml.as_str();
    while let Some(g_start) = geom_rest.find("<geometry ") {
        let g_end = geom_rest[g_start..].find("</geometry>").unwrap() + g_start + 11;
        let block = &geom_rest[g_start..g_end];
        geom_rest = &geom_rest[g_end..];

        let acc_pos = block.find("<accessor ").unwrap();
        let cnt_pos = block[acc_pos..].find("count=\"").unwrap() + acc_pos + 7;
        let cnt_end = block[cnt_pos..].find('"').unwrap() + cnt_pos;
        let vert_count: u64 = block[cnt_pos..cnt_end].parse().unwrap();

        let p_pos = block.find("<p>").unwrap() + 3;
        let p_end = block[p_pos..].find("</p>").unwrap() + p_pos;
        let indices: Vec<u64> = block[p_pos..p_end]
            .split_whitespace()
            .map(|s| s.parse::<u64>().unwrap())
            .collect();
        assert!(!indices.is_empty());
        assert!(*indices.iter().max().unwrap() < vert_count);
    }

    // Every image is shipped, and only those.
    let mut referenced = BTreeSet::new();
    let mut img_rest = doc.xml.as_str();
    while let Some(i_start) = img_rest.find("<image ") {
        let init_pos = img_rest[i_start..].find("<init_from>").unwrap() + i_start + 11;
        let init_end = img_rest[init_pos..].find("</init_from>").unwrap() + init_pos;
        referenced.insert(img_rest[init_pos..init_end].to_string());
        img_rest = &img_rest[init_end..];
    }
    let shipped: BTreeSet<String> = doc.textures.keys().cloned().collect();
    assert_eq!(referenced, shipped);
    assert!(!referenced.is_empty());
    for data in doc.textures.values() {
        let is_png = data.starts_with(b"\x89PNG");
        let is_jpeg = data.starts_with(b"\xff\xd8\xff");
        assert!(is_png || is_jpeg);
    }
}

#[test]
fn dae_converts_y_up_to_z_up() {
    let scene = SkpFile::open(fixture_path("instance_textured_paint_2021.skp"))
        .unwrap()
        .build_scene(&ParseOptions::default())
        .unwrap();
    let doc = to_dae(&scene, &DaeOptions::default());

    let mut min_y = f64::INFINITY;
    let mut max_y = f64::NEG_INFINITY;
    let mut min_z = f64::INFINITY;
    let mut max_z = f64::NEG_INFINITY;
    for p in &scene.glb_primitives {
        for v in p.positions.as_chunks::<3>().0 {
            min_y = min_y.min(f64::from(v[1]));
            max_y = max_y.max(f64::from(v[1]));
            min_z = min_z.min(f64::from(v[2]));
            max_z = max_z.max(f64::from(v[2]));
        }
    }
    let (lo, hi) = doc.bounds.expect("non-empty bounds");
    assert!((lo[2] - min_y).abs() < 1e-5);
    assert!((hi[2] - max_y).abs() < 1e-5);
    assert!((lo[1] - (-max_z)).abs() < 1e-5);
    assert!((hi[1] - (-min_z)).abs() < 1e-5);
}

#[test]
fn dae_include_filter_and_export_writes_textures() {
    let scene = SkpFile::open(fixture_path("instance_textured_paint_2021.skp"))
        .unwrap()
        .build_scene(&ParseOptions::default())
        .unwrap();
    let first = scene.glb_primitives[0].geom_name.clone();
    let tmp = std::env::temp_dir().join(format!("openskp_rust_dae_{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&tmp);

    let filter = |prim: &GlbPrimitive, _meta: Option<&MeshMetadata>| prim.geom_name != first;
    let opts = DaeOptions {
        include: Some(&filter),
        ..DaeOptions::default()
    };
    let out_path = tmp.join("out").join("model.dae");
    let doc = export_dae(&scene, &out_path, &opts).unwrap();
    assert_eq!(
        doc.triangle_count,
        scene_triangles(&scene) - scene.glb_primitives[0].indices.len() / 3
    );
    assert_eq!(std::fs::read_to_string(&out_path).unwrap(), doc.xml);
    for rel in doc.textures.keys() {
        assert!(tmp.join("out").join(rel).is_file());
    }
    let _ = std::fs::remove_dir_all(&tmp);
}

#[test]
fn dae_escapes_names_and_omits_empty_libraries() {
    assert_eq!(
        dae_xml_attr("a<b>&\"c\"\n\x01"),
        "a&lt;b&gt;&amp;&quot;c&quot;&#10;"
    );
    assert_eq!(dae_ncname("[0037_SandyBrown]", "_"), "_0037_SandyBrown_");
    assert_eq!(dae_ncname("01 Wall\x01", "_"), "_01_Wall");
    assert_eq!(dae_ncname("SketchUp model", "_"), "SketchUp_model");

    let untextured = SkpFile::open(fixture_path("SU_File.skp"))
        .unwrap()
        .build_scene(&ParseOptions::default())
        .unwrap();
    let u_doc = to_dae(&untextured, &DaeOptions::default());
    assert!(u_doc
        .xml
        .contains("<created>1970-01-01T00:00:00Z</created>"));
    assert!(u_doc
        .xml
        .contains("<modified>1970-01-01T00:00:00Z</modified>"));
    assert!(!u_doc.xml.contains("<library_images>"));

    let empty_doc = to_dae(&Scene::default(), &DaeOptions::default());
    assert_eq!(empty_doc.triangle_count, 0);
    assert!(empty_doc.bounds.is_none());
    assert!(!empty_doc.xml.contains("<library_geometries>"));
    assert!(!empty_doc.xml.contains("<scene>"));
}

#[test]
fn location_requires_uses_georeferencing() {
    let model = SkpFile::open(fixture_path("SU_File.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    assert!(model.attribute_dictionaries["GeoReference"].contains_key("Latitude"));
    assert!(location_from_model(&model).is_none());
}

#[test]
fn location_heading_from_north_angle() {
    for flag in [
        ParsedAttribute::Boolean(true),
        ParsedAttribute::Integer(1),
        ParsedAttribute::String("true".to_string()),
        ParsedAttribute::String("1".to_string()),
    ] {
        let mut geo = BTreeMap::new();
        geo.insert("UsesGeoReferencing".to_string(), flag);
        geo.insert("Latitude".to_string(), ParsedAttribute::Float(39.62));
        geo.insert("Longitude".to_string(), ParsedAttribute::Float(118.17));
        geo.insert(
            "GeoReferenceNorthAngle".to_string(),
            ParsedAttribute::Float(359.25),
        );
        let mut dicts: ParsedAttrDictionaries = BTreeMap::new();
        dicts.insert("GeoReference".to_string(), geo);

        let loc = location_from_attributes(&dicts).expect("geo-location");
        assert!((loc.latitude - 39.62).abs() < 1e-6);
        assert!((loc.longitude - 118.17).abs() < 1e-6);
        assert!((loc.heading - 0.75).abs() < 1e-6);
    }
}

#[test]
fn geolocation_validates_range() {
    assert!(GeoLocation::new(91.0, 0.0, 0.0).is_err());
    assert!(GeoLocation::new(0.0, 181.0, 0.0).is_err());
}

#[test]
fn default_include_skips_location_ground_and_hidden_tags() {
    let mut scene = Scene::default();
    scene.layer_hidden.insert("Layer0".to_string(), false);
    scene.layer_hidden.insert("Hidden tag".to_string(), true);
    let include = default_kmz_include(&scene);
    let dummy = GlbPrimitive::default();
    let layer0 = MeshMetadata {
        layer: "Layer0".to_string(),
        ..MeshMetadata::default()
    };
    assert!(include(&dummy, Some(&layer0)));
    assert!(include(&dummy, None));
    for tag in [
        "Location Terrain",
        "Location Snapshot",
        "Google Earth Terrain",
        "Google Earth Snapshot",
        "Hidden tag",
    ] {
        let meta = MeshMetadata {
            layer: tag.to_string(),
            ..MeshMetadata::default()
        };
        assert!(!include(&dummy, Some(&meta)));
    }
}

#[test]
fn kmz_needs_a_location() {
    let skp = SkpFile::open(fixture_path("SU_File.skp")).unwrap();
    let err = to_kmz_bytes(&skp, &KmzOptions::default()).unwrap_err();
    assert!(err.to_string().contains("not geo-located"));
}

#[test]
fn kmz_archive_places_the_model() {
    let tmp = std::env::temp_dir().join(format!("openskp_rust_kmz_{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&tmp);
    let out_path = tmp.join("model.kmz");

    let opts = KmzOptions {
        location: Some(GeoLocation::new(39.6243, 118.1117, 0.75).unwrap()),
        ..KmzOptions::default()
    };
    let skp = SkpFile::open(fixture_path("instance_textured_paint_2021.skp")).unwrap();
    export_kmz(&skp, &out_path, &opts).unwrap();

    let raw = std::fs::read(&out_path).unwrap();
    let archive = ZipArchive::new(&raw).unwrap();
    assert_eq!(archive.stat(0).unwrap().filename, b"doc.kml");

    let mut names = BTreeSet::new();
    for i in 0..archive.len() {
        names.insert(String::from_utf8(archive.stat(i as u32).unwrap().filename).unwrap());
    }

    let kml_idx = archive.locate(b"doc.kml").unwrap();
    let kml = String::from_utf8(archive.extract(kml_idx).unwrap()).unwrap();
    assert!(kml.contains("<href>models/model.dae</href>"));
    assert!(kml.contains("<altitudeMode>relativeToGround</altitudeMode>"));
    assert!(kml.contains("<latitude>39.62430000</latitude>"));
    assert!(kml.contains("<longitude>118.11170000</longitude>"));
    assert!(kml.contains("<heading>0.750000</heading>"));

    let dae_idx = archive.locate(b"models/model.dae").unwrap();
    let collada = String::from_utf8(archive.extract(dae_idx).unwrap()).unwrap();
    let mut img_rest = collada.as_str();
    while let Some(i_start) = img_rest.find("<image ") {
        let init_pos = img_rest[i_start..].find("<init_from>").unwrap() + i_start + 11;
        let init_end = img_rest[init_pos..].find("</init_from>").unwrap() + init_pos;
        let expected = format!("models/{}", &img_rest[init_pos..init_end]);
        assert!(names.contains(&expected));
        img_rest = &img_rest[init_end..];
    }

    let _ = std::fs::remove_dir_all(&tmp);
}

#[test]
fn kmz_rejects_unknown_altitude_mode() {
    let opts = KmlOptions {
        altitude_mode: "onTheMoon".to_string(),
        ..KmlOptions::default()
    };
    assert!(to_kml(
        "x",
        GeoLocation::new(0.0, 0.0, 0.0).unwrap(),
        "models/model.dae",
        &opts
    )
    .is_err());
}
