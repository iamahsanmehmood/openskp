//! The length of a classic construction line's trailer is found from what
//! follows it, which can be a back-reference to an entity already written.

use openskp::create::create;
use openskp::{ParseOptions, SkpFile, SkpModel};

fn find(data: &[u8], needle: &[u8]) -> usize {
    data.windows(needle.len())
        .position(|w| w == needle)
        .expect("record not found")
}

fn parse(data: Vec<u8>) -> SkpModel {
    SkpFile::from_buffer(data)
        .parse(&ParseOptions::default())
        .unwrap()
}

fn square(x: f64) -> [[f64; 3]; 4] {
    [
        [x, 0.0, 0.0],
        [x + 10.0, 0.0, 0.0],
        [x + 10.0, 10.0, 0.0],
        [x, 10.0, 0.0],
    ]
}

#[test]
fn guide_line_followed_by_a_back_reference_keeps_the_rest_of_the_list() {
    let mut builder = create();
    builder.add_face(&square(0.0), &Default::default()).unwrap();
    builder
        .add_construction_line(
            [0.0, 0.0, 0.0],
            Some([12.0, 0.0, 0.0]),
            None,
            &Default::default(),
        )
        .unwrap();
    builder
        .add_face(&square(20.0), &Default::default())
        .unwrap();
    let raw = builder.to_bytes().unwrap();

    let base = parse(raw.clone());
    let edge = *base.root().edges.keys().next().unwrap() as u16;

    // Point, direction, start and end: the writer's trailer follows.
    let mut doubles = Vec::new();
    for v in [0.0f64, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 12.0] {
        doubles.extend_from_slice(&v.to_le_bytes());
    }
    let end = find(&raw, &doubles) + doubles.len();
    assert_eq!(raw[end..end + 4], [0; 4]);
    // The root entity count sits just before the first edge's class record.
    let count_at = find(&raw, b"\x05\x00CEdge") - 8;
    let count = u32::from_le_bytes(raw[count_at..count_at + 4].try_into().unwrap());
    // Two faces, their eight edges and the guide line.
    assert_eq!(count, 11);

    for trailer in [[0, 0, 0, 0], [0xff, 0xff, 0, 0]] {
        // List the first edge again, right after the guide line.
        let mut data = raw[..end].to_vec();
        data.extend_from_slice(&trailer);
        data.extend_from_slice(&edge.to_le_bytes());
        data.extend_from_slice(&raw[end + 4..]);
        data[count_at..count_at + 4].copy_from_slice(&(count + 1).to_le_bytes());

        let model = parse(data);
        assert_eq!(model.unread_root_entities, 0);
        assert_eq!(model.root().construction_lines.len(), 1);
        assert_eq!(model.root().faces.len(), 2);
        assert_eq!(model.root().edges.len(), 8);
    }
}
