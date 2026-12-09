//! Package guard for the code-built VFF writer.
//!
//! The blank VFF document must be assembled field by field, not injected as a
//! bundled `.skp` or an opaque byte blob. This mirrors the .NET package guard
//! added with the .NET writer (#858).

use std::path::Path;

use openskp::create_vff::build_blank_vff;

fn sha256_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];
    let bit_len = (data.len() as u64) * 8;
    let mut message = data.to_vec();
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    message.extend_from_slice(&bit_len.to_be_bytes());

    for start in (0..message.len()).step_by(64) {
        let chunk = &message[start..start + 64];
        let mut w = [0u32; 64];
        for index in 0..16 {
            let word = &chunk[index * 4..index * 4 + 4];
            w[index] = u32::from_be_bytes([word[0], word[1], word[2], word[3]]);
        }
        for index in 16..64 {
            let s0 = w[index - 15].rotate_right(7)
                ^ w[index - 15].rotate_right(18)
                ^ (w[index - 15] >> 3);
            let s1 = w[index - 2].rotate_right(17)
                ^ w[index - 2].rotate_right(19)
                ^ (w[index - 2] >> 10);
            w[index] = w[index - 16]
                .wrapping_add(s0)
                .wrapping_add(w[index - 7])
                .wrapping_add(s1);
        }
        let mut a = h[0];
        let mut b = h[1];
        let mut c = h[2];
        let mut d = h[3];
        let mut e = h[4];
        let mut f = h[5];
        let mut g = h[6];
        let mut hh = h[7];
        for index in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let choose = (e & f) ^ (!e & g);
            let temp1 = hh
                .wrapping_add(s1)
                .wrapping_add(choose)
                .wrapping_add(K[index])
                .wrapping_add(w[index]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let majority = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(majority);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    h.iter().map(|word| format!("{word:08x}")).collect()
}

fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xffff_ffffu32;
    for &byte in data {
        crc ^= u32::from(byte);
        for _ in 0..8 {
            let mask = (crc & 1).wrapping_neg();
            crc = (crc >> 1) ^ (0xedb8_8320 & mask);
        }
    }
    !crc
}

fn looks_like_long_blob(text: &str) -> bool {
    let mut hex_run = 0;
    let mut base64_run = 0;
    for ch in text.chars() {
        hex_run = if ch.is_ascii_hexdigit() {
            hex_run + 1
        } else {
            0
        };
        base64_run = if ch.is_ascii_alphanumeric() || matches!(ch, '+' | '/' | '=') {
            base64_run + 1
        } else {
            0
        };
        if hex_run >= 128 || base64_run >= 128 {
            return true;
        }
    }
    false
}

/// Every forbidden pattern the guard has to reject: a `.skp` payload, a
/// SketchUp-authored asset string, or source that embeds bytes at compile time.
fn source_tree_violations(root: &Path) -> Vec<String> {
    const FORBIDDEN: [&str; 6] = [
        "Boulder",
        "[Simple Style]",
        "C:/Temp/vff",
        "SketchUp Client",
        "include_bytes!",
        "include_str!",
    ];
    let mut violations = Vec::new();
    for entry in walk(root) {
        let display = entry.display().to_string();
        if entry
            .extension()
            .and_then(|value| value.to_str())
            .is_some_and(|extension| extension.eq_ignore_ascii_case("skp"))
        {
            violations.push(format!("{display}: bundled .skp file"));
            continue;
        }
        let Ok(text) = std::fs::read_to_string(&entry) else {
            violations.push(format!("{display}: not UTF-8 text (binary payload)"));
            continue;
        };
        if looks_like_long_blob(&text) {
            violations.push(format!("{display}: long hex/base64 byte blob"));
        }
        for needle in FORBIDDEN {
            if text.contains(needle) {
                violations.push(format!("{display}: contains {needle:?}"));
            }
        }
    }
    violations
}

#[test]
fn blank_vff_is_code_built_and_has_no_skp_template() {
    let source_root = Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
    let violations = source_tree_violations(&source_root);
    assert!(
        violations.is_empty(),
        "the VFF writer source tree must not carry binary templates:\n{}",
        violations.join("\n")
    );

    assert_packaged_files_have_no_skp();

    let document = build_blank_vff().expect("blank VFF document");
    assert_eq!(document.header.len(), 69);
    assert_eq!(document.header_vff_offset, 56);
    assert_eq!(document.integrity_word_offset, 65);
    assert_eq!(document.zip_offset, 69);
    assert_eq!(&document.header[56..59], b"VFF");
    assert_eq!(
        &document.data[..document.header.len()],
        document.header.as_slice()
    );
    assert_eq!(
        &document.data[document.zip_offset..document.zip_offset + 4],
        b"PK\x03\x04"
    );

    assert_eq!(
        sha256_hex(&document.header),
        "87cc740c7e54bb4991a97bb89c61d8454c158c5991e2e3a8e45d70cf868bcf10"
    );
    assert_eq!(
        sha256_hex(&document.meta_dat),
        "b3a7e8753545c35eaa53fd7d62f1272b41f78345bb1dcdec7eb97d6261dcb1c4"
    );
    assert_eq!(
        sha256_hex(&document.layer0_material_xml),
        "cf284f189af03d937ac35d845c4e9560ccdb8417845ef70ac76f379026ad9a14"
    );
    assert_eq!(
        sha256_hex(&document.style_xml),
        "c296a302f6875fcbeb360511df1e7e89ae808af7401d83c5392cc123a281ab08"
    );
    assert_eq!(
        sha256_hex(&document.thumbnail_png),
        "482a18eb975091b28cb560e4db17862c876cc7234ae8b67d1600799b00277d97"
    );
    assert_eq!(
        sha256_hex(&document.model_dat),
        "d19d8734da4f9b8d2b40689aa1ad00b6b4d03b742926d931103628aefb291e56"
    );
    let names: Vec<&str> = document
        .entries
        .iter()
        .map(|entry| entry.name.as_str())
        .collect();
    assert_eq!(
        names,
        [
            "meta/model_thumbnail.png",
            "meta/preview_thumbnail.png",
            "meta/meta.dat",
            "materials/Layer_Layer0/material.xml",
            "styles/OpenSKP Default/style.xml",
            "styles/OpenSKP Default_1/style.xml",
            "model.dat",
        ]
    );
}

#[test]
fn blank_thumbnail_is_a_valid_one_pixel_png() {
    let document = build_blank_vff().expect("blank VFF document");
    let png = &document.thumbnail_png;
    assert_eq!(png.len(), 70);
    assert_eq!(&png[..8], b"\x89PNG\r\n\x1a\n");

    let mut offset = 8;
    let mut chunks = Vec::new();
    while offset < png.len() {
        assert!(png.len() - offset >= 12, "truncated PNG chunk");
        let length = u32::from_be_bytes(png[offset..offset + 4].try_into().unwrap()) as usize;
        let kind = &png[offset + 4..offset + 8];
        let body_end = offset + 8 + length;
        assert!(body_end + 4 <= png.len(), "PNG chunk overruns the file");
        let stored = u32::from_be_bytes(png[body_end..body_end + 4].try_into().unwrap());
        assert_eq!(
            stored,
            crc32(&png[offset + 4..body_end]),
            "bad CRC on {} chunk",
            String::from_utf8_lossy(kind)
        );
        chunks.push(kind.to_vec());
        offset = body_end + 4;
    }
    assert_eq!(offset, png.len());
    assert_eq!(
        chunks,
        [b"IHDR".to_vec(), b"IDAT".to_vec(), b"IEND".to_vec()]
    );

    // IHDR: 1x1, 8-bit RGBA, no interlacing.
    let ihdr = &png[16..29];
    assert_eq!(u32::from_be_bytes(ihdr[..4].try_into().unwrap()), 1);
    assert_eq!(u32::from_be_bytes(ihdr[4..8].try_into().unwrap()), 1);
    assert_eq!(&ihdr[8..13], &[8, 6, 0, 0, 0]);
}

#[test]
fn blank_meta_dat_has_the_canonical_model_guid() {
    let document = build_blank_vff().expect("blank VFF document");
    let root = parse_tlv(&document.meta_dat);
    assert_eq!(root.len(), 1);
    assert_eq!(root[0].tag, 0x0064);
    let children = parse_tlv(root[0].body);
    let guid = children
        .iter()
        .find(|record| record.tag == 0x0066)
        .map(|record| record.body)
        .expect("meta.dat has no model GUID");
    assert_eq!(guid.len(), 16);
    // 47a410a7-cea2-539e-8be9-a61d34f0bda9 in Windows-order bytes.
    assert_eq!(
        guid,
        [
            0xa7, 0x10, 0xa4, 0x47, 0xa2, 0xce, 0x9e, 0x53, 0x8b, 0xe9, 0xa6, 0x1d, 0x34, 0xf0,
            0xbd, 0xa9,
        ]
    );
    assert_eq!(guid[7] >> 4, 5, "blank GUID is the static v5 default");
    assert_eq!(guid[8] & 0xc0, 0x80, "RFC 4122 variant");
}

#[test]
fn blank_model_dat_is_a_single_0x01f4_document() {
    let document = build_blank_vff().expect("blank VFF document");
    let root = parse_tlv(&document.model_dat);
    assert_eq!(root.len(), 1);
    assert_eq!(root[0].tag, 0x01f4);
    let sections = parse_tlv(root[0].body);
    assert!(
        sections.len() > 10,
        "blank model.dat should hold the full top-level section set"
    );
    for required in [0x0063u16, 0x01f9, 0x01fb, 0x0208] {
        assert!(
            sections.iter().any(|record| record.tag == required),
            "blank model.dat is missing top-level section 0x{required:04x}"
        );
    }
}

#[test]
fn guard_flags_every_embedded_blob_class() {
    assert!(looks_like_long_blob(&"a1".repeat(64)), "hex blob");
    assert!(looks_like_long_blob(&"QUJD".repeat(32)), "base64 blob");
    assert!(!looks_like_long_blob("fn main() { let x = 0xdead_beef; }"));
    assert!(!looks_like_long_blob(&"a".repeat(127)));

    let scratch = std::env::temp_dir().join(format!(
        "openskp-vff-guard-{}-{:?}",
        std::process::id(),
        std::thread::current().id()
    ));
    std::fs::create_dir_all(&scratch).expect("create scratch directory");
    std::fs::write(scratch.join("clean.rs"), "fn main() {}\n").expect("write clean file");
    assert!(source_tree_violations(&scratch).is_empty());

    std::fs::write(scratch.join("stray.skp"), b"not really a model").expect("write stray file");
    std::fs::write(scratch.join("blob.rs"), "a1".repeat(64)).expect("write blob file");
    std::fs::write(scratch.join("boulder.rs"), "// Boulder").expect("write forbidden file");
    std::fs::write(scratch.join("binary.bin"), [0u8, 159, 146, 150]).expect("write binary file");
    let violations = source_tree_violations(&scratch);
    std::fs::remove_dir_all(&scratch).expect("remove scratch directory");
    assert_eq!(violations.len(), 4, "{violations:#?}");
    assert!(violations.iter().any(|line| line.contains("stray.skp")));
    assert!(violations
        .iter()
        .any(|line| line.contains("long hex/base64")));
    assert!(violations.iter().any(|line| line.contains("Boulder")));
    assert!(violations
        .iter()
        .any(|line| line.contains("binary payload")));
}

struct TlvRecord<'a> {
    tag: u16,
    body: &'a [u8],
}

fn parse_tlv(data: &[u8]) -> Vec<TlvRecord<'_>> {
    let mut records = Vec::new();
    let mut offset = 0;
    while offset < data.len() {
        assert!(data.len() - offset >= 6, "truncated TLV record header");
        let tag = u16::from_le_bytes([data[offset], data[offset + 1]]);
        let size = u32::from_le_bytes(data[offset + 2..offset + 6].try_into().unwrap()) as usize;
        let body_start = offset + 6;
        let body_end = body_start + size;
        assert!(body_end <= data.len(), "TLV record overruns its container");
        records.push(TlvRecord {
            tag,
            body: &data[body_start..body_end],
        });
        offset = body_end;
    }
    records
}

fn assert_packaged_files_have_no_skp() {
    let cargo = std::env::var("CARGO").unwrap_or_else(|_| "cargo".to_owned());
    let output = std::process::Command::new(cargo)
        .args(["package", "--list", "--allow-dirty", "--quiet"])
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .output()
        .expect("run cargo package --list");
    assert!(
        output.status.success(),
        "cargo package --list failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let listed = String::from_utf8(output.stdout).expect("cargo package --list is UTF-8");
    for line in listed.lines() {
        assert!(
            !line.trim_end().to_ascii_lowercase().ends_with(".skp"),
            "the published crate would contain a .skp file: {line}"
        );
    }
}

fn walk(root: &Path) -> Vec<std::path::PathBuf> {
    let mut files = Vec::new();
    let mut stack = vec![root.to_path_buf()];
    while let Some(directory) = stack.pop() {
        let Ok(entries) = std::fs::read_dir(&directory) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                stack.push(path);
            } else {
                files.push(path);
            }
        }
    }
    files
}
