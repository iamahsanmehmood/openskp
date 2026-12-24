//! A classic text label anchored to an entity nothing has referenced yet carries
//! that entity inside its own record.

use openskp::create::create;
use openskp::{ParseOptions, SkpFile};

fn find(data: &[u8], needle: &[u8]) -> usize {
    data.windows(needle.len())
        .position(|w| w == needle)
        .expect("record not found")
}

#[test]
fn text_reads_an_anchor_face_written_inside_the_label() {
    let mut builder = create();
    builder
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &Default::default(),
        )
        .unwrap();
    builder
        .add_text("Anchored", [7.0, 8.0, 9.0], [1.0, 2.0, 3.0])
        .unwrap();
    let raw = builder.to_bytes().unwrap();

    let parse = |data: Vec<u8>| {
        SkpFile::from_buffer(data)
            .parse(&ParseOptions::default())
            .unwrap()
    };
    let face_slot = *parse(raw.clone()).root().faces.keys().next().unwrap() as u16;

    // The face's record, from its class declaration to the label's.
    let start = find(&raw, b"\x05\x00CFace") - 4;
    let mut face = raw[start..find(&raw, b"\x05\x00CText") - 4].to_vec();
    // Each edge use names its loop, two slots after the face. In the copy the
    // loop is 13 slots later: the first face's three class declarations, face,
    // loop and four edge uses, then the text's and font's declarations and
    // objects. Every edge use has a zero sense byte before the loop.
    let old = (face_slot + 2).to_le_bytes();
    let new = (face_slot + 2 + 13).to_le_bytes();
    let uses: Vec<usize> = (0..face.len() - 2)
        .filter(|&i| face[i..i + 3] == [0, old[0], old[1]])
        .collect();
    assert_eq!(uses.len(), 4);
    for i in uses {
        face[i + 1..i + 3].copy_from_slice(&new);
    }

    // The writer's free connection block: kind 1, 4, the point, then a null
    // entity ref and two empty paths. Make it a face anchor (kind 7) at the
    // middle of the face, with the face written in place of the null ref.
    let mut block = Vec::new();
    block.extend_from_slice(&1u32.to_le_bytes());
    block.extend_from_slice(&4u32.to_le_bytes());
    for v in [7.0f64, 8.0, 9.0] {
        block.extend_from_slice(&v.to_le_bytes());
    }
    let at = find(&raw, &block);
    let connect = at + block.len();

    let mut data = raw[..at].to_vec();
    data.extend_from_slice(&7u32.to_le_bytes());
    data.extend_from_slice(&4u32.to_le_bytes());
    for v in [0.5f64, 0.5, 0.0] {
        data.extend_from_slice(&v.to_le_bytes());
    }
    data.extend_from_slice(&face);
    data.extend_from_slice(&raw[connect + 2..]);

    let model = parse(data);
    assert_eq!(model.unread_root_entities, 0);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().texts.len(), 1);
    assert_eq!(model.root().texts[0].text, "Anchored");
    assert_eq!(model.root().texts[0].point, Some([5.0, 5.0, 0.0]));
}
