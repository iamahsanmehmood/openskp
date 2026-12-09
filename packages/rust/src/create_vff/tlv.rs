//! Minimal record-tree primitives for the SketchUp VFF `model.dat` format.
//!
//! A VFF `model.dat` is a single record tree: every record is a 16-bit tag, a
//! 32-bit payload length, and the payload; a container's payload is exactly a
//! sequence of child records. Tags are stored little-endian, so the two bytes
//! `f4 01` are the tag written here as `0x01f4`.
//!
//! Nothing here is specific to one template: a record keeps opaque bytes
//! unless its tag is one of the container tags the caller asks to walk into,
//! so an existing tree re-encodes byte-for-byte when it is not edited.

/// One TLV record: either a leaf with `payload`, or a container with `children`.
#[derive(Clone, Debug, PartialEq)]
pub enum RecordData {
    Leaf(Vec<u8>),
    Container(Vec<Record>),
}

/// One TLV record.
#[derive(Clone, Debug, PartialEq)]
pub struct Record {
    pub tag: u16,
    pub data: RecordData,
}

impl Record {
    /// A leaf record with an opaque payload.
    pub fn leaf(tag: u16, payload: impl Into<Vec<u8>>) -> Self {
        Record {
            tag,
            data: RecordData::Leaf(payload.into()),
        }
    }

    /// A container record whose payload is the encoded children.
    pub fn container(tag: u16, children: Vec<Record>) -> Self {
        Record {
            tag,
            data: RecordData::Container(children),
        }
    }

    /// The encoded payload (children encoded first, when any).
    pub fn value(&self) -> Vec<u8> {
        match &self.data {
            RecordData::Leaf(payload) => payload.clone(),
            RecordData::Container(children) => encode_records(children),
        }
    }

    /// Encode this record (tag, payload length, payload).
    pub fn encode(&self) -> Vec<u8> {
        let body = self.value();
        let mut out = Vec::with_capacity(6 + body.len());
        out.extend_from_slice(&self.tag.to_le_bytes());
        out.extend_from_slice(&(body.len() as u32).to_le_bytes());
        out.extend_from_slice(&body);
        out
    }

    /// First direct child with `tag`.
    pub fn child(&self, tag: u16) -> Option<&Record> {
        match &self.data {
            RecordData::Container(children) => children.iter().find(|c| c.tag == tag),
            RecordData::Leaf(_) => None,
        }
    }

    /// First direct child with `tag`, mutably.
    pub fn child_mut(&mut self, tag: u16) -> Option<&mut Record> {
        match &mut self.data {
            RecordData::Container(children) => children.iter_mut().find(|c| c.tag == tag),
            RecordData::Leaf(_) => None,
        }
    }

    /// Mutable access to the child vector, when this is a container.
    pub fn children_mut(&mut self) -> Option<&mut Vec<Record>> {
        match &mut self.data {
            RecordData::Container(children) => Some(children),
            RecordData::Leaf(_) => None,
        }
    }

    /// Read-only access to the child vector, when this is a container.
    pub fn children(&self) -> Option<&Vec<Record>> {
        match &self.data {
            RecordData::Container(children) => Some(children),
            RecordData::Leaf(_) => None,
        }
    }

    /// Every direct child with `tag`.
    pub fn children_with(&self, tag: u16) -> Vec<&Record> {
        match &self.data {
            RecordData::Container(children) => {
                children.iter().filter(|child| child.tag == tag).collect()
            }
            RecordData::Leaf(_) => Vec::new(),
        }
    }

    /// The leaf payload, if this is a leaf.
    pub fn payload(&self) -> Option<&[u8]> {
        match &self.data {
            RecordData::Leaf(payload) => Some(payload),
            RecordData::Container(_) => None,
        }
    }
}

const RECORD_HEADER: usize = 6;
const MAX_PARSE_DEPTH: usize = 64;

fn try_parse(
    data: &[u8],
    start: usize,
    end: usize,
    containers: &[u16],
    depth: usize,
) -> Option<Vec<Record>> {
    if depth > MAX_PARSE_DEPTH {
        return None;
    }
    let mut records = Vec::new();
    let mut pos = start;
    while pos < end {
        if end - pos < RECORD_HEADER {
            return None;
        }
        let tag = u16::from_le_bytes([data[pos], data[pos + 1]]);
        let size = u32::from_le_bytes([data[pos + 2], data[pos + 3], data[pos + 4], data[pos + 5]])
            as usize;
        let body_start = pos + RECORD_HEADER;
        let body_end = body_start.checked_add(size)?;
        if body_end > end {
            return None;
        }
        let children = if size != 0 && containers.contains(&tag) {
            try_parse(data, body_start, body_end, containers, depth + 1)
        } else {
            None
        };
        match children {
            Some(children) => records.push(Record::container(tag, children)),
            None => records.push(Record::leaf(tag, data[body_start..body_end].to_vec())),
        }
        pos = body_end;
    }
    Some(records)
}

/// Parse `data` as a sequence of VFF records.
///
/// `containers` names the tags whose payload should be walked into; every
/// other tag is kept as opaque bytes. With `strict` the whole buffer has to
/// decode as records; a container whose payload does not decode exactly is
/// kept as a leaf instead of failing, which lets an unknown newer layout
/// survive a round trip.
pub fn parse_records(data: &[u8], containers: &[u16], strict: bool) -> Result<Vec<Record>, String> {
    match try_parse(data, 0, data.len(), containers, 0) {
        Some(records) => Ok(records),
        None if strict => Err("data does not decode as VFF records".to_owned()),
        None => Ok(vec![Record::leaf(0, data.to_vec())]),
    }
}

/// Encode a record sequence.
pub fn encode_records(records: &[Record]) -> Vec<u8> {
    let mut out = Vec::new();
    for record in records {
        out.extend_from_slice(&record.encode());
    }
    out
}

/// A little-endian 32-bit unsigned integer.
pub fn u32_bytes(value: u32) -> Vec<u8> {
    value.to_le_bytes().to_vec()
}

/// A little-endian sequence of `f64`s.
pub fn f64s(values: &[f64]) -> Vec<u8> {
    let mut out = Vec::with_capacity(values.len() * 8);
    for value in values {
        out.extend_from_slice(&value.to_le_bytes());
    }
    out
}

/// Little-endian integer, exactly as wide as the value needs (1-8 bytes).
pub fn varint(value: u64) -> Vec<u8> {
    let bytes = value.to_le_bytes();
    let width = if value == 0 {
        1
    } else {
        (64 - value.leading_zeros() as usize).div_ceil(8)
    };
    bytes[..width].to_vec()
}

/// Decode a little-endian variable-width integer.
pub fn read_varint(payload: &[u8]) -> u64 {
    let mut value = 0u64;
    for (index, byte) in payload.iter().take(8).enumerate() {
        value |= u64::from(*byte) << (index * 8);
    }
    value
}

/// Encode the `<width: u8> <id>` list layout of a `0x138e` record.
pub fn id_list(ids: &[u64]) -> Vec<u8> {
    let mut out = Vec::new();
    for &id in ids {
        let encoded = varint(id);
        out.push(encoded.len() as u8);
        out.extend_from_slice(&encoded);
    }
    out
}

/// Decode the `<width: u8> <id>` list layout.
pub fn decode_id_list(payload: &[u8]) -> Vec<u64> {
    let mut ids = Vec::new();
    let mut pos = 0;
    while pos < payload.len() {
        let width = payload[pos] as usize;
        pos += 1;
        if width == 0 || pos + width > payload.len() {
            break;
        }
        ids.push(read_varint(&payload[pos..pos + width]));
        pos += width;
    }
    ids
}

/// Polygon normal from the vertex order (Newell's method).
pub fn newell_normal(points: &[[f64; 3]]) -> [f64; 3] {
    let mut normal = [0.0, 0.0, 0.0];
    let count = points.len();
    if count == 0 {
        return normal;
    }
    for index in 0..count {
        let [x1, y1, z1] = points[index];
        let [x2, y2, z2] = points[(index + 1) % count];
        normal[0] += (y1 - y2) * (z1 + z2);
        normal[1] += (z1 - z2) * (x1 + x2);
        normal[2] += (x1 - x2) * (y1 + y2);
    }
    normal
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn records_round_trip() {
        let tree = vec![
            Record::container(0x01f4, vec![Record::leaf(0x0100, [1u8, 2, 3])]),
            Record::leaf(0x0101, b"abc".to_vec()),
        ];
        let encoded = encode_records(&tree);
        let Ok(decoded) = parse_records(&encoded, &[0x01f4], true) else {
            panic!("encoded records should parse");
        };
        assert_eq!(decoded, tree);
        assert_eq!(encode_records(&decoded), encoded);
    }

    #[test]
    fn unknown_layout_stays_opaque() {
        let data = [0xffu8, 0xff, 0xff];
        let Ok(records) = parse_records(&data, &[], false) else {
            panic!("opaque record should parse");
        };
        assert_eq!(records.len(), 1);
        assert_eq!(records[0].tag, 0);
        assert_eq!(records[0].payload(), Some(&data[..]));
    }

    #[test]
    fn varint_matches_python_width_rule() {
        assert_eq!(varint(0), vec![0]);
        assert_eq!(varint(255), vec![255]);
        assert_eq!(varint(256), vec![0, 1]);
        assert_eq!(read_varint(&varint(70_006)), 70_006);
    }
}
