//! The `openskp` command; mirrors `packages/python/tests/test_cli.py`.

use std::path::{Path, PathBuf};
use std::process::Command;

use openskp::create;

fn manifest(path: &str) -> String {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(path);
    path.to_str().unwrap().to_string()
}

fn chair() -> String {
    manifest("../../examples/web-viewer/samples/chair_and_table.skp")
}

/// Exit code, stdout and stderr.
fn openskp(args: &[&str]) -> (i32, String, String) {
    let out = Command::new(env!("CARGO_BIN_EXE_openskp"))
        .args(args)
        .output()
        .unwrap();
    (
        out.status.code().unwrap(),
        String::from_utf8(out.stdout).unwrap(),
        String::from_utf8(out.stderr).unwrap(),
    )
}

struct TempDir(PathBuf);

impl TempDir {
    fn new(name: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("openskp_cli_{name}_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        TempDir(dir)
    }

    fn path(&self, name: &str) -> String {
        self.0.join(name).to_str().unwrap().to_string()
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn help_and_version() {
    for args in [&[][..], &["-h"], &["--help"]] {
        let (code, out, err) = openskp(args);
        assert_eq!((code, err.as_str()), (0, ""));
        assert!(out.starts_with("usage: openskp"));
        assert!(out.contains("info") && out.contains("convert"));
    }
    for command in ["info", "convert", "purge"] {
        let (code, out, _) = openskp(&[command, "--help"]);
        assert_eq!(code, 0);
        assert!(out.starts_with(&format!("usage: openskp {command}")));
    }
    let (code, out, _) = openskp(&["--version"]);
    assert_eq!(code, 0);
    assert_eq!(out, format!("openskp {}\n", env!("CARGO_PKG_VERSION")));
}

#[test]
fn info_prints_the_summary_table() {
    let chair = chair();
    // `openskp FILE` is `openskp info FILE`.
    for args in [&["info", &chair][..], &[&chair]] {
        let (code, out, err) = openskp(args);
        assert_eq!((code, err.as_str()), (0, ""));
        for row in [
            "Version:        17.0.1\n",
            "Units:          unknown\n",
            "Definitions:    9\n",
            "Instances:      15\n",
            "Faces:          86\n",
            "Tags:           3\n",
            "Materials:      4\n",
            "Tag list:       Layer0, Chair, Table\n",
            // In file order, not sorted.
            "Material list:  Walnut, Oak, Charcoal Linen, Brass\n",
        ] {
            assert!(out.contains(row), "{row}{out}");
        }
    }
}

#[test]
fn info_json() {
    let (code, out, _) = openskp(&["info", "--json", &manifest("tests/fixtures/SU_File.skp")]);
    assert_eq!(code, 0);
    for part in [
        "\"version\": \"25.0.575\"",
        "\"units\": \"Millimeter\"",
        "\"faces\": 32",
        "\"material_list\": []",
    ] {
        assert!(out.contains(part), "{part}\n{out}");
    }
}

#[test]
fn info_escapes_control_characters_in_names() {
    let dir = TempDir::new("escape");
    let mut doc = create();
    doc.add_layer("evil\nTag list: forged", &Default::default())
        .unwrap();
    doc.add_layer("Red\u{1b}[31m", &Default::default()).unwrap();
    doc.add_layer(" edge", &Default::default()).unwrap();
    let square = [[0.0, 0.0, 0.0], [9.0, 0.0, 0.0], [9.0, 9.0, 0.0]];
    doc.add_face(&square, &Default::default()).unwrap();
    let path = dir.path("names.skp");
    std::fs::write(&path, doc.to_bytes().unwrap()).unwrap();
    let (code, out, _) = openskp(&["info", &path]);
    assert_eq!(code, 0);
    assert!(!out.contains('\u{1b}'));
    assert!(
        out.contains("evil\\nTag list: forged, Red\\x1b[31m, ' edge'"),
        "{out}"
    );
}

#[test]
fn converts_to_every_format() {
    let dir = TempDir::new("formats");
    for ext in [
        "glb", "obj", "STL", "ply", "dxf", "ifc", "json", "dae", "kmz", "usda",
    ] {
        // The directory does not exist yet.
        let out_file = dir.path(&format!("{ext}/chair.{ext}"));
        let chair = chair();
        let mut args = vec!["convert", &chair, &out_file];
        if ext == "kmz" {
            args.extend(["--latitude", "40.0", "--longitude=-105.2"]);
        }
        let (code, out, err) = openskp(&args);
        assert_eq!((code, err.as_str()), (0, ""), "{ext}");
        assert!(out.contains(&out_file));
        let data = std::fs::read(&out_file).unwrap();
        let start: &[u8] = match ext {
            "glb" => b"glTF",
            "kmz" => b"PK",
            "usda" => b"#usda 1.0",
            "STL" => b"solid",
            "ply" => b"ply",
            "json" => b"{",
            _ => b"",
        };
        assert!(!data.is_empty() && data.starts_with(start), "{ext}");
    }
    assert!(Path::new(&dir.path("obj/chair.mtl")).is_file());
}

#[test]
fn glb_options() {
    let dir = TempDir::new("glb");
    let size = |name: &str, extra: &[&str]| {
        let (chair, out_file) = (chair(), dir.path(name));
        let mut args = vec!["convert", &chair, &out_file];
        args.extend(extra);
        let (code, _, err) = openskp(&args);
        assert_eq!((code, err.as_str()), (0, ""));
        std::fs::metadata(&out_file).unwrap().len()
    };
    let plain = size("plain.glb", &[]);
    assert!(size("single.glb", &["--single-surface"]) < plain);
    assert!(size("instanced.glb", &["--instanced"]) < plain);
}

#[test]
fn errors_go_to_stderr_with_a_failing_exit_code() {
    let dir = TempDir::new("errors");
    let chair = chair();
    let broken = dir.path("broken.skp");
    std::fs::write(&broken, b"not a valid sketchup file").unwrap();
    let missing = dir.path("missing.skp");
    let glb = dir.path("out.glb");
    let (stl, kmz) = (dir.path("out.stl"), dir.path("out.kmz"));
    let (fbx, bare) = (dir.path("out.fbx"), dir.path("bare"));
    for args in [
        &["info", missing.as_str()][..],
        &["info", &broken],
        &["convert", &missing, &glb],
        &["convert", &chair, &fbx],
        &["convert", &chair, &bare],
        &["convert", &chair, &stl, "--textures"],
        &["convert", &chair, &glb, "--latitude", "1"],
        &["convert", &chair, &kmz],
        &["convert", &chair, &kmz, "--latitude", "1"],
        &["convert", &chair, &kmz, "--heading", "1"],
        &[
            "convert",
            &chair,
            &kmz,
            "--latitude",
            "91",
            "--longitude",
            "0",
        ],
    ] {
        let (code, out, err) = openskp(args);
        assert_eq!((code, out.as_str()), (1, ""), "{args:?}");
        assert!(err.starts_with("Error: "), "{args:?}: {err}");
    }
    for args in [
        &["frobnicate", "x"][..],
        &["info"],
        &["info", "--nope", &chair],
        &["convert", &chair],
        &["convert", &chair, &glb, "extra"],
        &["convert", &chair, &kmz, "--latitude", "north"],
        &["convert", &chair, &kmz, "--latitude"],
    ] {
        let (code, out, err) = openskp(args);
        assert_eq!((code, out.as_str()), (2, ""), "{args:?}");
        assert!(err.starts_with("usage: openskp"), "{args:?}: {err}");
    }
    assert!(!Path::new(&glb).exists());
}

#[test]
fn purge_writes_a_copy_or_only_reports() {
    let dir = TempDir::new("purge");
    let mut b = openskp::create_vff::create_vff(Default::default()).unwrap();
    let options = openskp::DefinitionOptions::default();
    let mut unused = b.add_component_definition("Unused", &options).unwrap();
    let square = [[0.0; 3], [9.0, 0.0, 0.0], [9.0, 9.0, 0.0]];
    unused
        .add_face(&square, &openskp::FaceOptions::default())
        .unwrap();
    unused.close().unwrap();
    let (src, dst) = (dir.path("in.skp"), dir.path("out.skp"));
    std::fs::write(&src, b.to_bytes().unwrap()).unwrap();

    let (code, _, err) = openskp(&["purge", &src]);
    assert_eq!(code, 1);
    assert_eq!(
        err.trim_end(),
        "Error: give an output path, or --dry-run to only report"
    );
    let (code, out, _) = openskp(&["purge", "--dry-run", "--json", &src]);
    assert_eq!(code, 0);
    assert!(out.contains("\"definitions_removed\": 1"), "{out}");
    assert!(out.contains("\"output_path\": null"), "{out}");
    assert!(!Path::new(&dst).exists());

    let (code, out, _) = openskp(&["purge", &src, &dst]);
    assert_eq!(code, 0);
    assert!(out.contains("Definitions:  1 -> 0 (1 unused, "), "{out}");
    assert!(Path::new(&dst).exists());

    let (code, _, err) = openskp(&["purge", &src, &src]);
    assert_eq!(code, 1);
    assert!(err.contains("Refusing to overwrite input file"), "{err}");
}
