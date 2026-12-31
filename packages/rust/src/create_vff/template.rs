//! Template document model for the VFF writer.
//!
//! The writer never splices at fixed byte offsets. It parses the template's
//! `model.dat` into a record tree, edits the sections it cares about
//! (materials, layers, definitions, the root entity container, the next-id
//! record), and re-encodes the tree, so any SketchUp-written VFF document with
//! the standard section set can serve as the template.

use std::collections::{BTreeMap, BTreeSet};

use super::archive::{build_skp, header_offset, read_zip, ZipEntry};
use super::blank::{
    build_plain_png, shadow_record, BlankDocumentVff, Point3, DEFAULT_CAMERA_EYE,
    DEFAULT_CAMERA_FOV, DEFAULT_CAMERA_ORTHO_HEIGHT, DEFAULT_CAMERA_PERSPECTIVE,
    DEFAULT_CAMERA_TARGET, DEFAULT_CAMERA_UP, DEFAULT_NEW_LAYER_COLOR_RGB,
};
use super::blank::{
    T_ATTR_DICT, T_ATTR_EMPTY, T_ATTR_ENTRIES, T_ATTR_KEY, T_ATTR_LIST, T_ATTR_NAME, T_ATTR_SET,
    T_ATTR_TRAILER,
};
use super::tlv::{
    decode_id_list, f64s, id_list, newell_normal, parse_records, read_varint, u32_bytes, varint,
    Record,
};
use super::uv::{uv_attribute, uv_matrix_from_pins};
use crate::create::{AttributeValue, SkpWriteError};
use crate::model::{OrderedAttributeDict, ShadowInfo};

// ── Tags ─────────────────────────────────────────────────────────────────

pub const T_DOCUMENT: u16 = 0x01F4;
pub const T_NEXT_ID: u16 = 0x01F5;
pub const T_ENTITIES: u16 = 0x01F6;
pub const T_MATERIALS: u16 = 0x01F7;
pub const T_LAYERS: u16 = 0x01F8;
pub const T_DEFINITIONS: u16 = 0x01F9;

pub const T_ENTITY_BASE: u16 = 0x05DC;
pub const T_ENTITY_ID: u16 = 0x05DE;
pub const T_DRAWING: u16 = 0x07D0;
pub const T_FRONT_MATERIAL: u16 = 0x07D1;
pub const T_LAYER_REF: u16 = 0x07D2;
pub const T_FLAGS: u16 = 0x07D3;

pub const T_VERTICES: u16 = 0x1389;
pub const T_EDGES: u16 = 0x138A;
pub const T_FACES: u16 = 0x138B;
pub const T_COMPONENTS: u16 = 0x138C;
pub const T_GROUPS: u16 = 0x138D;
pub const T_CURVES: u16 = 0x1396;
pub const T_ARC_CURVES: u16 = 0x1397;
pub const T_TEXTS: u16 = 0x1398;
pub const T_DIMENSIONS: u16 = 0x1399;
pub const T_SECTION_PLANES: u16 = 0x1393;
pub const T_GUIDE_LINES: u16 = 0x1391;
pub const T_GUIDE_POINTS: u16 = 0x1392;
pub const T_ACTIVE_SECTION: u16 = 0x1394;
pub const T_ORDER: u16 = 0x138E;
pub const T_RELATIONSHIPS: u16 = 0x139B;
pub const T_FLAGS_CONTAINER: u16 = 0x139F;
pub const T_BOUNDS: u16 = 0x13A0;
pub const T_EMPTY: u16 = 0x139E;

pub const T_VERTEX: u16 = 0x09C4;
pub const T_POINT: u16 = 0x09C5;
pub const T_EDGE: u16 = 0x0BB8;
pub const T_EDGE_START: u16 = 0x0BB9;
pub const T_EDGE_END: u16 = 0x0BBA;
pub const T_EDGE_CURVE: u16 = 0x0BBB;
pub const T_FACE: u16 = 0x0DAC;
pub const T_PLANE: u16 = 0x0DAD;
pub const T_LOOPS: u16 = 0x0DAE;
pub const T_BACK_MATERIAL: u16 = 0x0DAF;
pub const T_LOOP: u16 = 0x1194;
pub const T_LOOP_EDGES: u16 = 0x1195;
pub const T_EDGE_USE: u16 = 0x0FA0;
pub const T_EDGE_USE_ID: u16 = 0x0FA1;
pub const T_EDGE_USE_FORWARD: u16 = 0x0FA2;

pub const T_MATERIAL: u16 = 0x32C8;
pub const T_MATERIAL_OWNER: u16 = 0x32CA;
pub const T_MATERIAL_EMPTY: u16 = 0x32CB;
pub const T_MATERIAL_NAME: u16 = 0x32CC;
pub const T_MATERIAL_LIST: u16 = 0x30D5;
pub const T_MATERIAL_SECTION: u16 = 0x30D4;

pub const T_LAYER: u16 = 0x3C8C;
pub const T_LAYER_NAME: u16 = 0x3C8D;
pub const T_LAYER_HIDDEN: u16 = 0x3C8E;
pub const T_LAYER_MATERIAL: u16 = 0x3C8F;
pub const T_LAYER_TAIL: u16 = 0x3C90;
pub const T_LAYER_LIST: u16 = 0x3A99;
pub const T_LAYER_SECTION: u16 = 0x3A98;

pub const T_GROUP: u16 = 0x1D4C;

pub const T_CURVE: u16 = 0x4A38;
pub const T_CURVE_COUNT: u16 = 0x4A39;
pub const T_CURVE_FLAG: u16 = 0x4A3A;
pub const T_CURVE_FIRST: u16 = 0x4A3B;
pub const T_CURVE_LAST: u16 = 0x4A3C;
pub const T_ARC_CURVE: u16 = 0x4C2C;
pub const T_ARC_FRAME: u16 = 0x4C2D;

pub const T_TEXT: u16 = 0x55F0;
pub const T_TEXT_STRING: u16 = 0x55F1;
pub const T_TEXT_EMPTY: u16 = 0x55FF;
pub const T_TEXT_ZERO_A: u16 = 0x55F2;
pub const T_TEXT_ZERO_B: u16 = 0x55F3;
pub const T_TEXT_ANCHOR: u16 = 0x55F4;
pub const T_TEXT_VECTOR: u16 = 0x55F5;
pub const T_TEXT_ONE: u16 = 0x55F6;
pub const T_TEXT_UP: u16 = 0x55F7;
pub const T_TEXT_ZERO: u16 = 0x55F8;
pub const T_TEXT_FONT: u16 = 0x55F9;
pub const T_TEXT_ARROW: u16 = 0x55FA;
pub const T_TEXT_LEADER_FLAG_A: u16 = 0x55FB;
pub const T_TEXT_LEADER_FLAG: u16 = 0x55FC;
pub const T_TEXT_LEADER_TYPE: u16 = 0x55FD;
pub const T_TEXT_SCREEN: u16 = 0x55FE;

pub const T_DIMENSION: u16 = 0x5BCC;
pub const T_DIMENSION_HEAD: u16 = 0x59D8;
pub const T_DIMENSION_HEAD_EMPTY: u16 = 0x59D9;
pub const T_DIMENSION_FONT: u16 = 0x59DA;
pub const T_DIMENSION_HEAD_FLAG: u16 = 0x59DB;
pub const T_DIMENSION_HEAD_ARROW: u16 = 0x59DC;
pub const T_DIM_START: u16 = 0x5BCD;
pub const T_DIM_END: u16 = 0x5BCE;
pub const T_DIM_NORMAL: u16 = 0x5BCF;
pub const T_DIM_XAXIS: u16 = 0x5BD0;
pub const T_DIM_AXIS: u16 = 0x5BD1;
pub const T_DIM_OFFSET: u16 = 0x5BD2;
pub const T_DIM_ZERO: u16 = 0x5BD3;
pub const T_DIM_ARROW: u16 = 0x5BD4;
pub const T_CONNECTION: u16 = 0x5208;
pub const T_CONNECTION_TYPE: u16 = 0x5209;
pub const T_CONNECTION_POINT: u16 = 0x520A;
pub const T_CONNECTION_REF_A: u16 = 0x520B;
pub const T_CONNECTION_REF_B: u16 = 0x520C;
pub const T_CONNECTION_REF: u16 = 0x53FC;
pub const T_CONNECTION_VERTEX: u16 = 0x53FD;
pub const T_CONNECTION_PATH: u16 = 0x53FE;

pub const T_SECTION: u16 = 0x445C;
pub const T_SECTION_PLANE: u16 = 0x445D;
pub const T_SECTION_NAME: u16 = 0x445E;
pub const T_SECTION_SYMBOL: u16 = 0x445F;

pub const T_ANNOTATION_BASE: u16 = 0x4268;
pub const T_GUIDE_LINE: u16 = 0x4269;
pub const T_GUIDE_BODY: u16 = 0x426A;
pub const T_GUIDE_STIPPLE: u16 = 0x426B;
pub const T_GUIDE_POINT: u16 = 0x426C;
pub const T_GUIDE_POSITION: u16 = 0x426D;
pub const T_GUIDE_ANCHOR: u16 = 0x426E;
pub const T_GUIDE_TAIL: u16 = 0x426F;

pub const T_STYLES: u16 = 0x0206;
const DEFAULT_LAYER_COLOR: (u8, u8, u8) = DEFAULT_NEW_LAYER_COLOR_RGB;

pub const T_RENDERING: u16 = 0x01FB;
pub const T_SHADOWS: u16 = 0x0204;
pub const T_AXES: u16 = 0x01FC;
pub const T_CAMERA_EYE: u16 = 0x34BD;
pub const T_CAMERA_TARGET: u16 = 0x34BE;
pub const T_CAMERA_UP: u16 = 0x34BF;
pub const T_CAMERA_CLIP_NEAR: u16 = 0x34C0;
pub const T_CAMERA_CLIP_FAR: u16 = 0x34C1;
pub const T_CAMERA_PERSPECTIVE: u16 = 0x34C2;
pub const T_CAMERA_HEIGHT: u16 = 0x34C3;
pub const T_CAMERA_FOV: u16 = 0x34C4;
pub const T_CAMERA_ASPECT_RATIO: u16 = 0x34C5;
pub const T_CAMERA_FOV_IS_HEIGHT: u16 = 0x34C6;
pub const T_CAMERA_WINDOW_FLAG: u16 = 0x34C7;
pub const T_CAMERA_DESCRIPTION: u16 = 0x34C8;
pub const T_CAMERA_IMAGE_WIDTH: u16 = 0x34C9;
pub const T_CAMERA_IS_2D: u16 = 0x34CA;
pub const T_CAMERA_SCALE_2D: u16 = 0x34CB;
pub const T_CAMERA_CENTER_2D_X: u16 = 0x34CC;
pub const T_CAMERA_CENTER_2D_Y: u16 = 0x34CD;
pub const T_CAMERA_TAIL_FLAG: u16 = 0x34CE;
pub const T_PAGE_SELECTED: u16 = 0x6D62;
pub const T_PAGE_NAME: u16 = 0x6F55;
pub const T_PAGE_PROPERTIES: u16 = 0x7149;
pub const T_PAGE_CAMERA: u16 = 0x714A;
pub const T_PAGE_STYLE: u16 = 0x714C;
pub const T_PAGE_RENDERING: u16 = 0x714D;
pub const T_PAGE_SHADOWS: u16 = 0x714E;
pub const T_PAGE_AXES: u16 = 0x714F;
pub const T_PAGE_HIDDEN_LAYERS: u16 = 0x7150;
pub const T_PAGE_ANIMATION: u16 = 0x7152;
pub const T_PAGE_DISPLAY_NAME: u16 = 0x7153;
pub const T_PAGE_TRANSITION: u16 = 0x7154;
pub const T_PAGE_DELAY: u16 = 0x7155;
pub const T_PAGE_THUMBNAIL_FLAG: u16 = 0x7157;
pub const T_PAGE_FLAGS_EMPTY: u16 = 0x714B;
pub const T_PAGE_STYLE_FLAGS: u16 = 0x715B;
pub const T_PAGE_EMPTY_A: u16 = 0x7159;
pub const T_PAGE_EMPTY_B: u16 = 0x7151;
pub const T_PAGE_ENV_IBL: u16 = 0x7B0F;
pub const T_PAGE_ENV_DRAW: u16 = 0x7B10;
pub const T_PAGE_ENV_ROTATION: u16 = 0x7B11;
pub const T_PAGE_ENV_REFLECTION: u16 = 0x7B12;
pub const T_PAGE_ENV_SKY_EXPOSURE: u16 = 0x7B13;
pub const T_PAGE_ENV_AO_ENABLE: u16 = 0x7B14;
pub const T_PAGE_ENV_AO_DISTANCE: u16 = 0x7B15;
pub const T_PAGE_ENV_AO_INTENSITY: u16 = 0x7B16;

pub const T_VALUE: u16 = 0x38A4;
pub const T_VALUE_INT: u16 = 0x38A7;
pub const T_VALUE_DOUBLE: u16 = 0x38A9;
pub const T_VALUE_BOOL: u16 = 0x38AA;
pub const T_VALUE_TIME: u16 = 0x38AC;
pub const T_VALUE_STRING: u16 = 0x38AD;
pub const T_VALUE_ARRAY: u16 = 0x38AE;
pub const T_VALUE_LENGTH: u16 = 0x38AF;
pub const T_VALUE_POINT3D: u16 = 0x38B4;
pub const T_VALUE_VECTOR3D: u16 = 0x38B5;

pub const T_CAMERA_MODEL: u16 = 0x01FA;
pub const T_PAGES_MODEL: u16 = 0x0207;
pub const T_CAMERA: u16 = 0x34BC;
pub const T_PAGE_LIST: u16 = 0x6D60;
pub const T_PAGE_ITEMS: u16 = 0x6D61;
pub const T_PAGE: u16 = 0x7148;
pub const T_PAGE_BASE: u16 = 0x6F54;

pub const T_DEFINITION: u16 = 0x157C;
pub const T_DEFINITION_CONTAINER: u16 = 0x1388;
pub const T_DEFINITION_GUID: u16 = 0x157D;
pub const T_DEFINITION_NAME: u16 = 0x157E;
pub const T_DEFINITION_DESCRIPTION: u16 = 0x157F;
pub const T_DEFINITION_SOURCE: u16 = 0x1580;
pub const T_DEFINITION_TIMESTAMP: u16 = 0x1581;
pub const T_DEFINITION_FLAG: u16 = 0x1582;
pub const T_DEFINITION_KIND: u16 = 0x1583;
pub const T_DEFINITION_THUMBNAIL: u16 = 0x1585;
pub const T_DEFINITION_BEHAVIOUR: u16 = 0x1B58;
pub const T_DEFINITION_ALWAYS_FACE_CAMERA: u16 = 0x1B5D;
pub const T_DEFINITION_SHADOWS_FACE_SUN: u16 = 0x1B5E;
pub const T_DEFINITION_LIST: u16 = 0x1771;
pub const T_DEFINITION_SECTION: u16 = 0x1770;

pub const T_THUMBNAIL: u16 = 0x251C;
pub const T_THUMBNAIL_CAMERA: u16 = 0x251D;

pub const T_INSTANCE: u16 = 0x1964;
pub const T_INSTANCE_NAME: u16 = 0x1965;
pub const T_INSTANCE_TRANSFORM: u16 = 0x1966;
pub const T_INSTANCE_DEFINITION: u16 = 0x1967;
pub const T_INSTANCE_GUID: u16 = 0x1968;

pub const T_RELATIONSHIP_GROUP: u16 = 0x639F;
pub const T_RELATIONSHIP_LIST: u16 = 0x63A0;

pub const T_META: u16 = 0x0064;
pub const T_META_GUID: u16 = 0x0066;
pub const T_META_HISTORY: u16 = 0x0078;
pub const T_META_HISTORY_INNER: u16 = 0x00C8;
pub const T_META_HISTORY_ENTRY: u16 = 0x00C9;
pub const T_META_HISTORY_ITEM: u16 = 0x00CA;
pub const T_META_HISTORY_TIME: u16 = 0x00CC;

pub const MODEL_CONTAINERS: &[u16] = &[
    T_DOCUMENT,
    T_NEXT_ID,
    0x03E8,
    T_ENTITIES,
    T_MATERIALS,
    T_MATERIAL_SECTION,
    T_MATERIAL_LIST,
    T_MATERIAL,
    T_ENTITY_BASE,
    T_LAYERS,
    T_LAYER_SECTION,
    T_LAYER_LIST,
    T_LAYER,
    T_DEFINITIONS,
    T_DEFINITION_SECTION,
    T_DEFINITION_LIST,
    T_DEFINITION_CONTAINER,
    T_CAMERA_MODEL,
    T_CAMERA,
    T_PAGES_MODEL,
    T_PAGE_LIST,
    T_PAGE_ITEMS,
    T_PAGE,
    T_PAGE_BASE,
    T_VERTICES,
    T_EDGES,
    T_FACES,
    T_COMPONENTS,
    T_GROUPS,
    T_CURVES,
    T_ARC_CURVES,
    T_TEXTS,
    T_DIMENSIONS,
    T_SECTION_PLANES,
    T_GUIDE_LINES,
    T_GUIDE_POINTS,
    T_RELATIONSHIPS,
];

pub const META_CONTAINERS: &[u16] = &[
    T_META,
    T_META_HISTORY,
    T_META_HISTORY_INNER,
    T_META_HISTORY_ENTRY,
    T_META_HISTORY_ITEM,
];

pub const POOL_TAGS: &[u16] = &[
    T_VERTICES,
    T_CURVES,
    T_ARC_CURVES,
    T_EDGES,
    T_FACES,
    T_COMPONENTS,
    T_GROUPS,
    T_GUIDE_LINES,
    T_GUIDE_POINTS,
    T_SECTION_PLANES,
    T_TEXTS,
    T_DIMENSIONS,
];

// ── Small record constructors ────────────────────────────────────────────

fn entity_base(entity_id: Option<u32>, attributes: Option<Record>) -> Record {
    let mut children = Vec::new();
    if let Some(id) = entity_id {
        children.push(Record::leaf(T_ENTITY_ID, varint(u64::from(id))));
    }
    if let Some(attributes) = attributes {
        children.push(attributes);
    }
    Record::container(T_ENTITY_BASE, children)
}

fn drawing(
    entity_id: Option<u32>,
    material: Option<i32>,
    layer: Option<i32>,
    flags: u8,
    attributes: Option<Record>,
) -> Record {
    let mut children = vec![entity_base(entity_id, attributes)];
    if let Some(material) = material.filter(|value| *value != 0) {
        children.push(Record::leaf(T_FRONT_MATERIAL, varint(material as u64)));
    }
    if let Some(layer) = layer.filter(|value| *value != 0) {
        children.push(Record::leaf(T_LAYER_REF, varint(layer as u64)));
    }
    if flags != 0 {
        children.push(Record::leaf(T_FLAGS, vec![flags]));
    }
    Record::container(T_DRAWING, children)
}

fn material_record(entity_id: u32, name: &str, owner: u8, attributes: Option<Record>) -> Record {
    Record::container(
        T_MATERIAL,
        vec![
            entity_base(Some(entity_id), attributes),
            Record::leaf(T_MATERIAL_NAME, name.as_bytes().to_vec()),
            Record::leaf(T_MATERIAL_OWNER, vec![owner]),
            Record::leaf(T_MATERIAL_EMPTY, Vec::new()),
        ],
    )
}

fn definition_thumbnail() -> Record {
    let camera = Record::container(
        T_CAMERA,
        vec![
            Record::leaf(T_CAMERA_EYE, f64s(&[9.0, -12.0, 8.0])),
            Record::leaf(T_CAMERA_TARGET, f64s(&[0.0, 0.0, 0.0])),
            Record::leaf(T_CAMERA_UP, f64s(&[-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0])),
            Record::leaf(T_CAMERA_CLIP_NEAR, f64s(&[0.0])),
            Record::leaf(T_CAMERA_CLIP_FAR, f64s(&[0.0])),
            Record::leaf(T_CAMERA_PERSPECTIVE, vec![1]),
            Record::leaf(T_CAMERA_FOV, f64s(&[35.0])),
            Record::leaf(T_CAMERA_HEIGHT, f64s(&[15.0])),
            Record::leaf(T_CAMERA_ASPECT_RATIO, f64s(&[0.0])),
            Record::leaf(T_CAMERA_FOV_IS_HEIGHT, vec![1]),
            Record::leaf(T_CAMERA_WINDOW_FLAG, vec![0]),
            Record::leaf(T_CAMERA_DESCRIPTION, Vec::new()),
            Record::leaf(T_CAMERA_IMAGE_WIDTH, f64s(&[0.0])),
            Record::leaf(T_CAMERA_IS_2D, vec![0]),
            Record::leaf(T_CAMERA_SCALE_2D, f64s(&[1.0])),
            Record::leaf(T_CAMERA_CENTER_2D_X, f64s(&[0.0])),
            Record::leaf(T_CAMERA_CENTER_2D_Y, f64s(&[0.0])),
            Record::leaf(T_CAMERA_TAIL_FLAG, vec![0]),
        ],
    );
    Record::container(
        T_DEFINITION_THUMBNAIL,
        vec![Record::container(
            T_THUMBNAIL,
            vec![Record::container(T_THUMBNAIL_CAMERA, vec![camera])],
        )],
    )
}

fn definition_record(
    container: Record,
    name: &str,
    guid: &[u8; 16],
    timestamp: u32,
    kind: u32,
    always_faces_camera: bool,
    shadows_face_sun: bool,
) -> Record {
    let behaviour = Record::container(
        T_DEFINITION_BEHAVIOUR,
        vec![
            Record::leaf(0x1B59, u32_bytes(0)),
            Record::leaf(0x1B5A, u32_bytes(0)),
            Record::leaf(0x1B5B, vec![0]),
            Record::leaf(0x1B5C, vec![0]),
            Record::leaf(
                T_DEFINITION_ALWAYS_FACE_CAMERA,
                vec![u8::from(always_faces_camera)],
            ),
            Record::leaf(
                T_DEFINITION_SHADOWS_FACE_SUN,
                vec![u8::from(shadows_face_sun)],
            ),
        ],
    );
    Record::container(
        T_DEFINITION,
        vec![
            container,
            Record::leaf(T_DEFINITION_GUID, guid.to_vec()),
            Record::leaf(T_DEFINITION_NAME, name.as_bytes().to_vec()),
            Record::leaf(T_DEFINITION_DESCRIPTION, Vec::new()),
            Record::leaf(T_DEFINITION_SOURCE, Vec::new()),
            Record::leaf(T_DEFINITION_FLAG, vec![0]),
            Record::leaf(T_DEFINITION_KIND, u32_bytes(kind)),
            Record::leaf(T_DEFINITION_TIMESTAMP, u32_bytes(timestamp)),
            behaviour,
            definition_thumbnail(),
        ],
    )
}

fn empty_relationships() -> Record {
    Record::container(
        T_RELATIONSHIPS,
        vec![Record::container(
            T_RELATIONSHIP_GROUP,
            vec![Record::leaf(T_RELATIONSHIP_LIST, Vec::new())],
        )],
    )
}

fn identity_of(record: &Record) -> Option<u32> {
    if record.tag != T_ENTITY_BASE {
        return None;
    }
    record
        .child(T_ENTITY_ID)
        .map(|node| read_varint(&node.value()) as u32)
}

fn find_entity_id(record: &Record) -> Option<u32> {
    for child in record.children()? {
        if let Some(id) = identity_of(child) {
            return Some(id);
        }
    }
    None
}

// ── Attribute dictionaries ───────────────────────────────────────────────

fn attribute_value(value: &AttributeValue) -> Result<Record, SkpWriteError> {
    let mut children = Vec::new();
    match value {
        AttributeValue::Null => {}
        AttributeValue::Bool(value) => {
            children.push(Record::leaf(T_VALUE_BOOL, vec![u8::from(*value)]))
        }
        AttributeValue::Timestamp(value) => {
            children.push(Record::leaf(T_VALUE_TIME, u32_bytes(*value)))
        }
        AttributeValue::Length(value) => {
            if !value.is_finite() {
                return Err(SkpWriteError::new("attribute Length values must be finite"));
            }
            children.push(Record::leaf(T_VALUE_LENGTH, f64s(&[*value])));
        }
        AttributeValue::Int32(value) => {
            children.push(Record::leaf(T_VALUE_INT, value.to_le_bytes().to_vec()));
        }
        AttributeValue::Double(value) => {
            if !value.is_finite() {
                return Err(SkpWriteError::new("attribute Float values must be finite"));
            }
            children.push(Record::leaf(T_VALUE_DOUBLE, f64s(&[*value])));
        }
        AttributeValue::String(value) => {
            children.push(Record::leaf(T_VALUE_STRING, value.as_bytes().to_vec()));
        }
        AttributeValue::Point3d([x, y, z]) => {
            if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                return Err(SkpWriteError::new(
                    "attribute Point3d values must be finite",
                ));
            }
            children.push(Record::leaf(T_VALUE_POINT3D, f64s(&[*x, *y, *z])));
        }
        AttributeValue::Vector3d([x, y, z]) => {
            if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                return Err(SkpWriteError::new(
                    "attribute Vector3d values must be finite",
                ));
            }
            children.push(Record::leaf(T_VALUE_VECTOR3D, f64s(&[*x, *y, *z])));
        }
        AttributeValue::Array(values) => {
            let mut elements = Vec::with_capacity(values.len());
            for element in values {
                elements.push(attribute_value(element)?);
            }
            children.push(Record::container(T_VALUE_ARRAY, elements));
        }
        AttributeValue::Byte(value) => {
            children.push(Record::leaf(
                T_VALUE_INT,
                i32::from(*value).to_le_bytes().to_vec(),
            ));
        }
        AttributeValue::Short(value) => {
            children.push(Record::leaf(
                T_VALUE_INT,
                i32::from(*value).to_le_bytes().to_vec(),
            ));
        }
        AttributeValue::Float(value) => {
            if !value.is_finite() {
                return Err(SkpWriteError::new("attribute Float values must be finite"));
            }
            children.push(Record::leaf(T_VALUE_DOUBLE, f64s(&[f64::from(*value)])));
        }
        AttributeValue::Color(_) => {
            return Err(SkpWriteError::new(
                "unsupported VFF attribute value type: Color",
            ));
        }
    }
    Ok(Record::container(T_VALUE, children))
}

fn attribute_dictionary(
    name: &str,
    entries: &OrderedAttributeDict,
) -> Result<Record, SkpWriteError> {
    let mut children = vec![
        Record::leaf(T_ATTR_EMPTY, Vec::new()),
        Record::leaf(T_ATTR_NAME, name.as_bytes().to_vec()),
    ];
    let mut pairs = Vec::new();
    for (key, value) in &entries.entries {
        pairs.push(Record::leaf(T_ATTR_KEY, key.as_bytes().to_vec()));
        pairs.push(attribute_value(value)?);
    }
    children.push(Record::container(T_ATTR_ENTRIES, pairs));
    children.push(Record::leaf(T_ATTR_TRAILER, u32_bytes(0)));
    Ok(Record::container(T_ATTR_DICT, children))
}

fn attribute_container(
    attribute_dicts: &[OrderedAttributeDict],
    uv: Option<Record>,
) -> Result<Option<Record>, SkpWriteError> {
    if uv.is_none() && attribute_dicts.is_empty() {
        return Ok(None);
    }
    let mut children = Vec::new();
    for dictionary in attribute_dicts {
        children.push(attribute_dictionary(&dictionary.name, dictionary)?);
    }
    if let Some(uv) = uv {
        children.push(uv);
    }
    Ok(Some(Record::container(
        0x05DD,
        vec![Record::container(
            T_ATTR_LIST,
            vec![Record::container(T_ATTR_SET, children)],
        )],
    )))
}

// ── Material XML ─────────────────────────────────────────────────────────

const MATERIAL_NAMESPACE: &str = "http://sketchup.google.com/schemas/sketchup/1.0/material";

fn xml_number(value: f64) -> String {
    let text = format!("{value:.6}");
    let text = text.trim_end_matches('0').trim_end_matches('.').to_owned();
    if text.is_empty() {
        "0".to_owned()
    } else {
        text
    }
}

fn xml_double(value: f64) -> String {
    if value == 0.0 {
        return "0".to_owned();
    }
    let sign = if value < 0.0 { "-" } else { "" };
    let text = format!("{}", value.abs());
    let (mantissa, mut exp10) = if let Some(pos) = text.find(['e', 'E']) {
        let exp: i32 = text[pos + 1..].parse().unwrap_or(0);
        (text[..pos].to_owned(), exp)
    } else {
        (text, 0)
    };
    let mut digits;
    if let Some(dot) = mantissa.find('.') {
        let int_part = &mantissa[..dot];
        let frac_part = &mantissa[dot + 1..];
        digits = format!("{int_part}{frac_part}");
        exp10 += int_part.len() as i32 - 1;
    } else {
        digits = mantissa;
        exp10 += digits.len() as i32 - 1;
    }
    let leading = digits.bytes().take_while(|byte| *byte == b'0').count();
    digits = digits[leading..].trim_end_matches('0').to_owned();
    exp10 -= leading as i32;
    if digits.is_empty() {
        return "0".to_owned();
    }
    if (-4..16).contains(&exp10) {
        if exp10 < 0 {
            return format!("{sign}0.{}{}", "0".repeat((-exp10 - 1) as usize), digits);
        }
        let pos = (exp10 + 1) as usize;
        if pos >= digits.len() {
            return format!("{sign}{digits}{}", "0".repeat(pos - digits.len()));
        }
        return format!("{sign}{}.{}", &digits[..pos], &digits[pos..]);
    }
    let e_sign = if exp10 >= 0 { "+" } else { "-" };
    let e_abs = exp10.abs();
    if digits.len() == 1 {
        format!("{sign}{digits}e{e_sign}{e_abs}")
    } else {
        format!("{sign}{}.{}e{e_sign}{e_abs}", &digits[..1], &digits[1..])
    }
}

fn xml_attr(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for ch in value.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            other => out.push(other),
        }
    }
    out
}

fn xml_cdata(value: &str) -> String {
    format!("<![CDATA[{}]]>", value.replace("]]>", "]]]]><![CDATA[>"))
}

fn validate_xml_name(name: &str, kind: &str) -> Result<(), SkpWriteError> {
    for ch in name.chars() {
        let code = ch as u32;
        if (code < 0x20 && !"\t\n\r".contains(ch))
            || (0xD800..=0xDFFF).contains(&code)
            || code == 0xFFFE
            || code == 0xFFFF
        {
            return Err(SkpWriteError::new(format!(
                "{kind} name contains a character XML cannot hold: {ch:?}"
            )));
        }
    }
    Ok(())
}

fn xml_attr_value_line(
    value: &AttributeValue,
    tag: &str,
    key_attr: &str,
    indent: &str,
    depth: usize,
) -> Result<String, SkpWriteError> {
    if depth > 64 {
        return Err(SkpWriteError::new(
            "attribute array nesting exceeds maximum depth",
        ));
    }
    Ok(match value {
        AttributeValue::Null => format!("{indent}<{tag}{key_attr} type=\"0\"/>\n"),
        AttributeValue::Bool(value) => format!("{indent}<{tag}{key_attr} type=\"7\">{}</{tag}>\n", u8::from(*value)),
        AttributeValue::Timestamp(value) => format!("{indent}<{tag}{key_attr} type=\"9\">{value}</{tag}>\n"),
        AttributeValue::Length(value) => format!("{indent}<{tag}{key_attr} type=\"12\">{}</{tag}>\n", xml_double(*value)),
        AttributeValue::Int32(value) => format!("{indent}<{tag}{key_attr} type=\"4\">{value}</{tag}>\n"),
        AttributeValue::Double(value) => format!("{indent}<{tag}{key_attr} type=\"6\">{}</{tag}>\n", xml_double(*value)),
        AttributeValue::String(value) => {
            validate_xml_name(value, "attribute string")?;
            format!("{indent}<{tag}{key_attr} type=\"10\">{}</{tag}>\n", xml_cdata(value))
        }
        AttributeValue::Point3d([x, y, z]) => format!(
            "{indent}<{tag}{key_attr} type=\"17\">\n{indent}  <point x=\"{}\" y=\"{}\" z=\"{}\"/>\n{indent}</{tag}>\n",
            xml_double(*x), xml_double(*y), xml_double(*z)
        ),
        AttributeValue::Vector3d([x, y, z]) => format!(
            "{indent}<{tag}{key_attr} type=\"18\">\n{indent}  <vector x=\"{}\" y=\"{}\" z=\"{}\"/>\n{indent}</{tag}>\n",
            xml_double(*x), xml_double(*y), xml_double(*z)
        ),
        AttributeValue::Array(values) => {
            if values.is_empty() {
                format!("{indent}<{tag}{key_attr} type=\"11\" count=\"0\"/>\n")
            } else {
                let mut parts = vec![format!("{indent}<{tag}{key_attr} type=\"11\" count=\"{}\">\n", values.len())];
                for element in values {
                    parts.push(xml_attr_value_line(element, "value", "", &format!("{indent}  "), depth + 1)?);
                }
                parts.push(format!("{indent}</{tag}>\n"));
                parts.concat()
            }
        }
        AttributeValue::Byte(value) => format!("{indent}<{tag}{key_attr} type=\"4\">{value}</{tag}>\n"),
        AttributeValue::Short(value) => format!("{indent}<{tag}{key_attr} type=\"4\">{value}</{tag}>\n"),
        AttributeValue::Float(value) => format!("{indent}<{tag}{key_attr} type=\"6\">{}</{tag}>\n", xml_double(f64::from(*value))),
        AttributeValue::Color(_) => return Err(SkpWriteError::new("unsupported VFF attribute value type: Color")),
    })
}

fn material_attribute_dictionaries_xml(
    attribute_dicts: &[OrderedAttributeDict],
) -> Result<String, SkpWriteError> {
    if attribute_dicts.is_empty() {
        return Ok(String::new());
    }
    let mut parts = vec![format!(
        "    <n0:AttributeDictionaries count=\"{}\">\n",
        attribute_dicts.len()
    )];
    for dictionary in attribute_dicts {
        let dict_name = &dictionary.name;
        let entries = &dictionary.entries;
        validate_xml_name(dict_name, "attribute dictionary")?;
        if entries.is_empty() {
            parts.push(format!(
                "      <n0:AttributeDictionary name=\"{}\" count=\"0\"/>\n",
                xml_attr(dict_name)
            ));
            continue;
        }
        parts.push(format!(
            "      <n0:AttributeDictionary name=\"{}\" count=\"{}\">\n",
            xml_attr(dict_name),
            entries.len()
        ));
        for (key, value) in entries {
            validate_xml_name(key, "attribute key")?;
            parts.push(xml_attr_value_line(
                value,
                "n0:Attribute",
                &format!(" key=\"{}\"", xml_attr(key)),
                "        ",
                0,
            )?);
        }
        parts.push("      </n0:AttributeDictionary>\n".to_owned());
    }
    parts.push("    </n0:AttributeDictionaries>\n".to_owned());
    Ok(parts.concat())
}

fn packed_average(rgb: (u8, u8, u8)) -> u32 {
    (0xFF << 24) | (u32::from(rgb.2) << 16) | (u32::from(rgb.1) << 8) | u32::from(rgb.0)
}

pub fn material_xml(
    name: &str,
    rgb: (u8, u8, u8),
    layer_color: bool,
    opacity: f64,
    texture: Option<(&str, &str, f64, f64)>,
    attribute_dicts: &[OrderedAttributeDict],
) -> Result<Vec<u8>, SkpWriteError> {
    validate_xml_name(name, "material")?;
    let (red, green, blue) = rgb;
    let promo = if layer_color { "0" } else { "2" };
    let opacity = opacity.clamp(0.0, 1.0);
    let (trans_attr, use_trans) = if opacity >= 1.0 {
        ("0.5".to_owned(), "0")
    } else {
        (xml_number(1.0 - opacity), "1")
    };
    let (type_attr, has_texture, block) = match texture {
        None => ("0", "0", pbr_block(1.0, 1.0)),
        Some((filename, basename, width, height)) => {
            validate_xml_name(filename, "texture file")?;
            validate_xml_name(basename, "texture file")?;
            let packed = packed_average(rgb);
            let block = format!(
                "    <mat:texture textureFilename=\"{}\" xScale=\"{}\" yScale=\"{}\" avgColor=\"{packed}\">\n      <mat:images>\n        <mat:image id=\"1\" path=\"./{}\" file_name=\"{}\"/>\n      </mat:images>\n    </mat:texture>\n{}",
                xml_attr(filename),
                xml_number(width),
                xml_number(height),
                xml_attr(basename),
                xml_attr(basename),
                pbr_block(width, height)
            );
            ("1", "1", block)
        }
    };
    let attrs_block = material_attribute_dictionaries_xml(attribute_dicts)?;
    let types_ns = if attrs_block.is_empty() {
        String::new()
    } else {
        " xmlns:n0=\"http://sketchup.google.com/schemas/1.0/types\"".to_owned()
    };
    let text = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"no\" ?>\n<materialDocument xmlns=\"{MATERIAL_NAMESPACE}\" xmlns:mat=\"{MATERIAL_NAMESPACE}\">\n  <mat:material name=\"{}\" type=\"{type_attr}\" workflow=\"0\" colorRed=\"{red}\" colorGreen=\"{green}\" colorBlue=\"{blue}\" colorizeType=\"0\" trans=\"{trans_attr}\" useTrans=\"{use_trans}\" pbrPromoState=\"{promo}\" hasTexture=\"{has_texture}\"{types_ns}>\n{block}{attrs_block}  </mat:material>\n</materialDocument>\n",
        xml_attr(name)
    );
    Ok(text.into_bytes())
}

fn pbr_block(x_scale: f64, y_scale: f64) -> String {
    format!(
        "    <mat:pbrMR xScale=\"{}\" yScale=\"{}\">\n      <mat:enable_metalness>0</mat:enable_metalness>\n      <mat:enable_roughness>0</mat:enable_roughness>\n      <mat:enable_normal>0</mat:enable_normal>\n      <mat:enable_occlusion>0</mat:enable_occlusion>\n      <mat:metallicFactor>1</mat:metallicFactor>\n      <mat:roughnessFactor>1</mat:roughnessFactor>\n      <mat:normalMapStyle>1</mat:normalMapStyle>\n      <mat:normalScale>1</mat:normalScale>\n      <mat:occlusionStrength>1</mat:occlusionStrength>\n      <mat:baseColorFactor>4294967295</mat:baseColorFactor>\n    </mat:pbrMR>\n",
        xml_number(x_scale),
        xml_number(y_scale)
    )
}

const FOLDER_MAX_LENGTH: usize = 80;

pub fn sanitize_folder(name: &str) -> String {
    let folder: String = name
        .chars()
        .map(|ch| {
            if matches!(
                ch,
                '*' | '<' | '>' | ':' | '|' | '?' | '/' | '\\' | '"' | '\t' | '\n' | '\r'
            ) {
                '_'
            } else {
                ch
            }
        })
        .collect();
    if folder.is_empty() {
        "_".to_owned()
    } else {
        folder
    }
}

fn truncate_folder(mut folder: String) -> String {
    while folder.chars().count() > FOLDER_MAX_LENGTH {
        let len = folder.chars().count();
        folder = folder.chars().take((2 * len) / 3).collect();
        let new_len = folder.chars().count();
        if new_len == FOLDER_MAX_LENGTH {
            folder = folder.chars().take((2 * new_len) / 3).collect();
        }
    }
    if folder.is_empty() {
        "_".to_owned()
    } else {
        folder
    }
}

fn material_folder_for(name: &str, taken: &BTreeSet<String>) -> String {
    let base = truncate_folder(sanitize_folder(name));
    if !taken.contains(&base.to_lowercase()) {
        return base;
    }
    let bytes = name.as_bytes();
    let stripped = if bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' {
        &name[2..]
    } else {
        name
    };
    let fallback = truncate_folder(sanitize_folder(stripped));
    let mut counter = 1;
    while taken.contains(&format!("{fallback}_{counter}").to_lowercase()) {
        counter += 1;
    }
    format!("{fallback}_{counter}")
}

// ── Template ─────────────────────────────────────────────────────────────

#[derive(Clone, Debug, Default)]
pub struct TemplateOptions {
    pub guid_seed: Option<u32>,
    pub model_guid: Option<Vec<u8>>,
    pub save_time: Option<u32>,
    pub definition_time: Option<u32>,
}

#[derive(Clone, Debug)]
pub struct Scene {
    pub name: String,
    pub eye: Point3,
    pub target: Point3,
    pub up: Point3,
    pub perspective: bool,
    pub fov: f64,
    pub ortho_height: f64,
    pub hidden_layers: Vec<u32>,
    /// `None` = the model's.
    pub shadow_info: Option<ShadowInfo>,
}

#[derive(Clone, Debug)]
pub struct Camera {
    pub eye: Point3,
    pub target: Point3,
    pub up: Point3,
    pub perspective: bool,
    pub fov: f64,
    pub ortho_height: f64,
}

#[derive(Clone, Debug)]
pub struct DefinitionInfo {
    pub name: String,
}

/// CPython's `math.hypot` scaling algorithm for exactly three values, so the
/// camera vectors it produces are bit-identical to the Python writer.
fn python_hypot3(values: Point3) -> f64 {
    // Double-double accumulation of the exact squares, then one corrected
    // square root: bit-identical to CPython's correctly rounded math.hypot.
    #[derive(Clone, Copy)]
    struct DoubleDouble {
        hi: f64,
        lo: f64,
    }
    fn two_sum(a: f64, b: f64) -> (f64, f64) {
        let sum = a + b;
        let b_virtual = sum - a;
        (sum, (a - (sum - b_virtual)) + (b - b_virtual))
    }
    fn quick_two_sum(a: f64, b: f64) -> (f64, f64) {
        let sum = a + b;
        (sum, b - (sum - a))
    }
    fn two_product(a: f64, b: f64) -> (f64, f64) {
        let product = a * b;
        (product, a.mul_add(b, -product))
    }
    fn add(a: DoubleDouble, b: DoubleDouble) -> DoubleDouble {
        let (sum, error) = two_sum(a.hi, b.hi);
        let (hi, lo) = quick_two_sum(sum, error + a.lo + b.lo);
        DoubleDouble { hi, lo }
    }
    fn multiply(a: DoubleDouble, b: DoubleDouble) -> DoubleDouble {
        let (product, error) = two_product(a.hi, b.hi);
        let (hi, lo) = quick_two_sum(product, error + a.hi * b.lo + a.lo * b.hi);
        DoubleDouble { hi, lo }
    }
    fn square(value: DoubleDouble) -> DoubleDouble {
        multiply(value, value)
    }
    let mut sum = DoubleDouble { hi: 0.0, lo: 0.0 };
    for value in values {
        sum = add(sum, square(DoubleDouble { hi: value, lo: 0.0 }));
    }
    if sum.hi <= 0.0 {
        return 0.0;
    }
    let root = sum.hi.sqrt();
    let root_square = square(DoubleDouble { hi: root, lo: 0.0 });
    let difference = add(
        DoubleDouble {
            hi: sum.hi,
            lo: sum.lo,
        },
        DoubleDouble {
            hi: -root_square.hi,
            lo: -root_square.lo,
        },
    );
    root + (difference.hi + difference.lo) / (2.0 * root)
}

pub struct Template {
    pub options: TemplateOptions,
    guid_counter: u32,
    pub header: Vec<u8>,
    pub entries: Vec<ZipEntry>,
    by_name: BTreeMap<String, usize>,
    pub document: Record,
    pub next_id: u32,
    pub layers: BTreeMap<String, u32>,
    pub layer_ids: BTreeMap<u32, String>,
    layer_names_lower: BTreeMap<String, String>,
    pub materials: BTreeMap<String, u32>,
    pub material_ids: BTreeMap<u32, String>,
    material_names_lower: BTreeMap<String, String>,
    pub texture_sizes: BTreeMap<u32, (f64, f64)>,
    material_folders: Vec<String>,
    material_folder_keys: BTreeSet<String>,
    default_layer_color: (u8, u8, u8),
    thumbnail_png: Option<Vec<u8>>,
    pub font_id: Option<u32>,
    pub style_id: Option<u32>,
    pub scenes: Vec<Scene>,
    pub camera: Option<Camera>,
    pub definitions: Vec<DefinitionInfo>,
    new_entries: Vec<ZipEntry>,
    entry_names: BTreeSet<String>,
}

impl Template {
    pub fn from_blank(
        doc: BlankDocumentVff,
        options: TemplateOptions,
    ) -> Result<Self, SkpWriteError> {
        let top = parse_records(&doc.model_dat, MODEL_CONTAINERS, true)
            .map_err(|error| SkpWriteError::new(format!("cannot use VFF template: {error}")))?;
        let document = top
            .into_iter()
            .next()
            .filter(|record| record.tag == T_DOCUMENT)
            .ok_or_else(|| {
                SkpWriteError::new("template model.dat is not a single 0x01f4 document")
            })?;
        let by_name: BTreeMap<String, usize> = doc
            .entries
            .iter()
            .enumerate()
            .map(|(index, entry)| (entry.name.clone(), index))
            .collect();
        let entry_names = by_name.keys().cloned().collect();
        let mut template = Template {
            options,
            guid_counter: 0,
            header: doc.header.clone(),
            entries: doc.entries.clone(),
            by_name,
            document,
            next_id: doc.initial_next_id,
            layers: BTreeMap::from([(doc.default_layer_name.clone(), doc.default_layer_id)]),
            layer_ids: BTreeMap::from([(doc.default_layer_id, doc.default_layer_name.clone())]),
            layer_names_lower: BTreeMap::from([(
                doc.default_layer_name.to_lowercase(),
                doc.default_layer_name.clone(),
            )]),
            materials: BTreeMap::new(),
            material_ids: BTreeMap::new(),
            material_names_lower: BTreeMap::new(),
            texture_sizes: BTreeMap::new(),
            material_folders: vec![doc.default_layer_material_folder.clone()],
            material_folder_keys: BTreeSet::from([doc
                .default_layer_material_folder
                .to_lowercase()]),
            default_layer_color: doc.default_new_layer_rgb,
            thumbnail_png: Some(doc.thumbnail_png.clone()),
            font_id: Some(doc.default_font_id),
            style_id: Some(doc.default_style_id),
            scenes: Vec::new(),
            camera: None,
            definitions: Vec::new(),
            new_entries: Vec::new(),
            entry_names,
        };
        template.refresh_definition_names();
        Ok(template)
    }

    pub fn from_bytes(data: &[u8], options: TemplateOptions) -> Result<Self, SkpWriteError> {
        let zip_offset = data
            .windows(4)
            .position(|window| window == super::archive::ZIP_LOCAL)
            .ok_or_else(|| SkpWriteError::new("not a VFF file: no embedded ZIP archive"))?;
        header_offset(data)
            .ok_or_else(|| SkpWriteError::new("not a VFF container (no 13-byte header)"))?;
        let entries = read_zip(data, zip_offset).map_err(SkpWriteError::new)?;
        let by_name: BTreeMap<String, usize> = entries
            .iter()
            .enumerate()
            .map(|(index, entry)| (entry.name.clone(), index))
            .collect();
        let entry_names = by_name.keys().cloned().collect();
        let model = by_name
            .get("model.dat")
            .and_then(|index| entries.get(*index))
            .map(|entry| entry.data.clone())
            .ok_or_else(|| SkpWriteError::new("template has no model.dat"))?;
        let top = parse_records(&model, MODEL_CONTAINERS, true)
            .map_err(|error| SkpWriteError::new(format!("cannot use VFF template: {error}")))?;
        let document = top
            .into_iter()
            .next()
            .filter(|record| record.tag == T_DOCUMENT)
            .ok_or_else(|| {
                SkpWriteError::new("template model.dat is not a single 0x01f4 document")
            })?;
        for required in [T_NEXT_ID, T_ENTITIES, T_MATERIALS, T_LAYERS, T_DEFINITIONS] {
            if document.child(required).is_none() {
                return Err(SkpWriteError::new(format!(
                    "template is missing the 0x{required:04x} section this writer edits"
                )));
            }
        }
        let mut template = Template {
            options,
            guid_counter: 0,
            header: data[..zip_offset].to_vec(),
            entries,
            by_name,
            document,
            next_id: 0,
            layers: BTreeMap::new(),
            layer_ids: BTreeMap::new(),
            layer_names_lower: BTreeMap::new(),
            materials: BTreeMap::new(),
            material_ids: BTreeMap::new(),
            material_names_lower: BTreeMap::new(),
            texture_sizes: BTreeMap::new(),
            material_folders: Vec::new(),
            material_folder_keys: BTreeSet::new(),
            default_layer_color: DEFAULT_LAYER_COLOR,
            thumbnail_png: None,
            font_id: None,
            style_id: None,
            scenes: Vec::new(),
            camera: None,
            definitions: Vec::new(),
            new_entries: Vec::new(),
            entry_names,
        };
        template.material_folders = template
            .entries
            .iter()
            .filter_map(|entry| {
                if entry.name.starts_with("materials/") && entry.name.ends_with("/material.xml") {
                    entry.name.split('/').nth(1).map(str::to_owned)
                } else {
                    None
                }
            })
            .collect();
        template.material_folder_keys = template
            .material_folders
            .iter()
            .map(|folder| folder.to_lowercase())
            .collect();
        template.next_id = template.read_next_id()?;
        template.read_layers();
        template.read_materials()?;
        template.font_id = template.read_font_id();
        template.style_id = template.read_style_id();
        template.definitions = template.read_definitions();
        Ok(template)
    }

    fn read_next_id(&self) -> Result<u32, SkpWriteError> {
        let section = self
            .document
            .child(T_NEXT_ID)
            .ok_or_else(|| SkpWriteError::new("template has no next-id record"))?;
        let wrapper = section
            .child(0x03E8)
            .ok_or_else(|| SkpWriteError::new("template has no next-id record"))?;
        let value = wrapper
            .child(0x03E9)
            .ok_or_else(|| SkpWriteError::new("template has an empty next-id record"))?;
        Ok(read_varint(&value.value()) as u32)
    }

    fn read_layers(&mut self) {
        let layers: Vec<(u32, String)> = {
            let Ok(list) = self.layer_list_mut() else {
                return;
            };
            let Some(children) = list.children() else {
                return;
            };
            children
                .iter()
                .filter(|child| child.tag == T_LAYER)
                .filter_map(|layer| {
                    let id = find_entity_id(layer)?;
                    let name_node = layer.child(T_LAYER_NAME)?;
                    Some((id, String::from_utf8_lossy(&name_node.value()).into_owned()))
                })
                .collect()
        };
        for (id, name) in layers {
            self.layers.entry(name.clone()).or_insert(id);
            self.layer_ids.insert(id, name.clone());
            self.layer_names_lower
                .entry(name.to_lowercase())
                .or_insert(name);
        }
    }

    fn material_xml_name(&self, folder: &str) -> String {
        let Some(entry) = self
            .by_name
            .get(&format!("materials/{folder}/material.xml"))
        else {
            return folder.to_owned();
        };
        let data = &self.entries[*entry].data;
        let Ok(text) = std::str::from_utf8(data) else {
            return folder.to_owned();
        };
        // The material element's own `name` attribute is the display name;
        // its pbrMR child has no name attribute, so the first `name="` after
        // `<mat:material ` is the one.
        let Some(pos) = text.find("<mat:material ") else {
            return folder.to_owned();
        };
        let tail = &text[pos..];
        let Some(name_pos) = tail.find("name=\"") else {
            return folder.to_owned();
        };
        let value_start = name_pos + 6;
        let Some(end) = tail[value_start..].find('"') else {
            return folder.to_owned();
        };
        let raw = &tail[value_start..value_start + end];
        raw.replace("&quot;", "\"")
            .replace("&apos;", "'")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&amp;", "&")
    }

    fn read_materials(&mut self) -> Result<(), SkpWriteError> {
        let folders: Vec<(u32, String)> = {
            let list = self.material_list_mut()?;
            let Some(children) = list.children() else {
                return Ok(());
            };
            children
                .iter()
                .filter(|child| child.tag == T_MATERIAL)
                .filter_map(|material| {
                    let id = find_entity_id(material)?;
                    let folder = material.child(T_MATERIAL_NAME)?;
                    Some((id, String::from_utf8_lossy(&folder.value()).into_owned()))
                })
                .collect()
        };
        for (id, folder) in folders {
            let name = self.material_xml_name(&folder);
            self.material_ids.insert(id, name.clone());
            self.materials.insert(name.clone(), id);
            self.material_names_lower
                .entry(name.to_lowercase())
                .or_insert(name);
        }
        Ok(())
    }

    fn read_font_id(&self) -> Option<u32> {
        let section = self.document.child(0x01FD)?;
        let nodes = parse_records(
            &section.value(),
            &[0x4E20, 0x4E21, 0x5014, T_ENTITY_BASE],
            true,
        )
        .ok()?;
        for wrapper in nodes.iter().filter(|node| node.tag == 0x4E20) {
            for pool in wrapper.children_with(0x4E21) {
                for font in pool.children_with(0x5014) {
                    if let Some(id) = find_entity_id(font) {
                        return Some(id);
                    }
                }
            }
        }
        None
    }

    fn read_style_id(&self) -> Option<u32> {
        let section = self.document.child(T_STYLES)?;
        let nodes = parse_records(
            &section.value(),
            &[0x6978, 0x6979, 0x6B6C, T_ENTITY_BASE],
            true,
        )
        .ok()?;
        for wrapper in nodes.iter().filter(|node| node.tag == 0x6978) {
            for pool in wrapper.children_with(0x6979) {
                if let Some(style) = pool.children_with(0x6B6C).into_iter().next() {
                    return find_entity_id(style);
                }
            }
        }
        None
    }

    fn refresh_definition_names(&mut self) {
        self.definitions = self.read_definitions();
    }

    pub fn guid_bytes(&mut self) -> [u8; 16] {
        if let Some(seed) = self.options.guid_seed {
            let mut state = seed ^ self.guid_counter.wrapping_mul(0x9E37_79B9);
            self.guid_counter += 1;
            let mut out = [0u8; 16];
            for chunk in 0..4 {
                state ^= state << 13;
                state ^= state >> 17;
                state ^= state << 5;
                out[chunk * 4..chunk * 4 + 4].copy_from_slice(&state.to_le_bytes());
            }
            out
        } else {
            random_uuid_v4()
        }
    }

    pub fn model_guid_bytes(&mut self) -> [u8; 16] {
        if let Some(supplied) = self.options.model_guid.clone() {
            if supplied.len() == 16 {
                let mut out = [0u8; 16];
                out.copy_from_slice(&supplied);
                return out;
            }
        }
        self.guid_bytes()
    }

    pub fn save_time(&self) -> u32 {
        self.options.save_time.unwrap_or_else(unix_now)
    }

    pub fn definition_time(&self) -> u32 {
        self.options.definition_time.unwrap_or_else(unix_now)
    }

    fn read_definitions(&self) -> Vec<DefinitionInfo> {
        let Some(section) = self.document.child(T_DEFINITIONS) else {
            return Vec::new();
        };
        let Some(wrapper) = section.child(T_DEFINITION_SECTION) else {
            return Vec::new();
        };
        let Some(listing) = wrapper.child(T_DEFINITION_LIST) else {
            return Vec::new();
        };
        let Some(children) = listing.children() else {
            return Vec::new();
        };
        let mut definitions = Vec::new();
        for definition in children.iter().filter(|record| record.tag == T_DEFINITION) {
            let Some(payload) = definition.payload() else {
                continue;
            };
            let Ok(parts) = parse_records(
                payload,
                &[T_DEFINITION_CONTAINER, T_DRAWING, T_ENTITY_BASE],
                true,
            ) else {
                continue;
            };
            let container = parts.iter().find(|part| part.tag == T_DEFINITION_CONTAINER);
            let drawing = container.and_then(|container| container.child(T_DRAWING));
            let id = drawing.and_then(find_entity_id);
            let name = parts
                .iter()
                .find(|part| part.tag == T_DEFINITION_NAME)
                .and_then(|node| std::str::from_utf8(node.payload().unwrap_or(&[])).ok())
                .unwrap_or("")
                .to_owned();
            let is_group = parts
                .iter()
                .find(|part| part.tag == T_DEFINITION_KIND)
                .map(|node| {
                    node.payload()
                        .unwrap_or(&[])
                        .iter()
                        .fold(0u32, |acc, byte| (acc << 8) | u32::from(*byte))
                        == 1
                })
                .unwrap_or(false);
            let bounds = container
                .and_then(|container| container.child(T_BOUNDS))
                .and_then(|node| {
                    let payload = node.value();
                    if payload.len() != 48 {
                        return None;
                    }
                    let mut values = [0.0; 6];
                    for (index, value) in values.iter_mut().enumerate() {
                        let mut bytes = [0u8; 8];
                        bytes.copy_from_slice(&payload[index * 8..index * 8 + 8]);
                        *value = f64::from_le_bytes(bytes);
                    }
                    Some(values)
                });
            let _ = (id, is_group, bounds);
            definitions.push(DefinitionInfo { name });
        }
        definitions
    }

    pub fn alloc_id(&mut self) -> u32 {
        let value = self.next_id;
        self.next_id += 1;
        value
    }

    fn section_mut(&mut self, tag: u16) -> Option<&mut Record> {
        self.document
            .children_mut()?
            .iter_mut()
            .find(|child| child.tag == tag)
    }

    fn material_list_mut(&mut self) -> Result<&mut Record, SkpWriteError> {
        let section = self
            .section_mut(T_MATERIALS)
            .ok_or_else(|| SkpWriteError::new("template materials section is malformed"))?;
        let wrapper = section
            .child_mut(T_MATERIAL_SECTION)
            .ok_or_else(|| SkpWriteError::new("template materials section is malformed"))?;
        let children = wrapper
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template materials section is malformed"))?;
        if !children.iter().any(|child| child.tag == T_MATERIAL_LIST) {
            children.push(Record::container(T_MATERIAL_LIST, Vec::new()));
        }
        let list = children
            .iter_mut()
            .find(|child| child.tag == T_MATERIAL_LIST)
            .ok_or_else(|| SkpWriteError::new("template materials section is malformed"))?;
        if list.children().is_none() {
            list.data = super::tlv::RecordData::Container(Vec::new());
        }
        Ok(list)
    }

    fn layer_list_mut(&mut self) -> Result<&mut Record, SkpWriteError> {
        let section = self
            .section_mut(T_LAYERS)
            .ok_or_else(|| SkpWriteError::new("template layers section is malformed"))?;
        let wrapper = section
            .child_mut(T_LAYER_SECTION)
            .ok_or_else(|| SkpWriteError::new("template layers section is malformed"))?;
        let children = wrapper
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template layers section is malformed"))?;
        if !children.iter().any(|child| child.tag == T_LAYER_LIST) {
            children.push(Record::container(T_LAYER_LIST, Vec::new()));
        }
        let list = children
            .iter_mut()
            .find(|child| child.tag == T_LAYER_LIST)
            .ok_or_else(|| SkpWriteError::new("template layers section is malformed"))?;
        if list.children().is_none() {
            list.data = super::tlv::RecordData::Container(Vec::new());
        }
        Ok(list)
    }

    fn definition_list_mut(&mut self) -> Result<&mut Record, SkpWriteError> {
        let section = self
            .section_mut(T_DEFINITIONS)
            .ok_or_else(|| SkpWriteError::new("template definitions section is malformed"))?;
        let wrapper = section
            .child_mut(T_DEFINITION_SECTION)
            .ok_or_else(|| SkpWriteError::new("template definitions section is malformed"))?;
        let children = wrapper
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template definitions section is malformed"))?;
        if !children.iter().any(|child| child.tag == T_DEFINITION_LIST) {
            children.push(Record::container(T_DEFINITION_LIST, Vec::new()));
        }
        let list = children
            .iter_mut()
            .find(|child| child.tag == T_DEFINITION_LIST)
            .ok_or_else(|| SkpWriteError::new("template definitions section is malformed"))?;
        if list.children().is_none() {
            list.data = super::tlv::RecordData::Container(Vec::new());
        }
        Ok(list)
    }

    fn unique_material_name(&self, name: &str) -> String {
        if self.materials.contains_key(name) {
            return name.to_owned();
        }
        if self.material_names_lower.contains_key(&name.to_lowercase()) {
            let mut counter = 1;
            while self
                .material_names_lower
                .contains_key(&format!("{name}{counter}").to_lowercase())
            {
                counter += 1;
            }
            return format!("{name}{counter}");
        }
        name.to_owned()
    }

    pub fn add_material(
        &mut self,
        name: &str,
        rgb: (u8, u8, u8),
        opacity: f64,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<u32, SkpWriteError> {
        validate_xml_name(name, "material")?;
        if let Some(id) = self.materials.get(name) {
            return Ok(*id);
        }
        let unique_name = self.unique_material_name(name);
        let xml = material_xml(&unique_name, rgb, false, opacity, None, attribute_dicts)?;
        let folder = material_folder_for(&unique_name, &self.material_folder_keys);
        let id = self.alloc_id();
        self.material_list_mut()?
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template materials section is malformed"))?
            .push(material_record(id, &folder, 0, None));
        self.material_ids.insert(id, unique_name.clone());
        self.material_folders.push(folder.clone());
        self.material_folder_keys.insert(folder.to_lowercase());
        self.materials.insert(unique_name.clone(), id);
        self.material_names_lower
            .insert(unique_name.to_lowercase(), unique_name);
        self.add_entry(&format!("materials/{folder}/material.xml"), xml, 0x0006)?;
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_texture_material(
        &mut self,
        name: &str,
        image: &[u8],
        image_name: &str,
        width: f64,
        height: f64,
        opacity: f64,
        average_rgb: (u8, u8, u8),
        texture_filename: &str,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<u32, SkpWriteError> {
        if let Some(id) = self.materials.get(name) {
            return Ok(*id);
        }
        if width <= 0.0 || height <= 0.0 {
            return Err(SkpWriteError::new(
                "a texture's applied size must be positive",
            ));
        }
        let unique_name = self.unique_material_name(name);
        let xml = material_xml(
            &unique_name,
            average_rgb,
            false,
            opacity,
            Some((texture_filename, image_name, width, height)),
            attribute_dicts,
        )?;
        let folder = material_folder_for(&unique_name, &self.material_folder_keys);
        let id = self.alloc_id();
        self.material_list_mut()?
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template materials section is malformed"))?
            .push(material_record(id, &folder, 0, None));
        self.material_ids.insert(id, unique_name.clone());
        self.material_folders.push(folder.clone());
        self.material_folder_keys.insert(folder.to_lowercase());
        self.materials.insert(unique_name.clone(), id);
        self.material_names_lower
            .insert(unique_name.to_lowercase(), unique_name);
        self.texture_sizes.insert(id, (width, height));
        self.add_entry(
            &format!("materials/{folder}/{image_name}"),
            image.to_vec(),
            0x0000,
        )?;
        self.add_entry(&format!("materials/{folder}/material.xml"), xml, 0x0006)?;
        Ok(id)
    }

    pub fn add_layer(
        &mut self,
        name: &str,
        color: Option<(u8, u8, u8)>,
        hidden: bool,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<u32, SkpWriteError> {
        validate_xml_name(name, "tag")?;
        if let Some(id) = self.layers.get(name) {
            return Ok(*id);
        }
        if let Some(existing) = self.layer_names_lower.get(&name.to_lowercase()) {
            return Ok(self.layers[existing]);
        }
        let attr_rec = attribute_container(attribute_dicts, None)?;
        let colour = color.unwrap_or(self.default_layer_color);
        let id = self.alloc_id();
        let material_id = self.alloc_id();
        let folder = material_folder_for(&format!("Layer_{name}"), &self.material_folder_keys);
        self.material_folders.push(folder.clone());
        self.material_folder_keys.insert(folder.to_lowercase());
        let layer = Record::container(
            T_LAYER,
            vec![
                entity_base(Some(id), attr_rec),
                Record::leaf(T_LAYER_NAME, name.as_bytes().to_vec()),
                Record::leaf(T_LAYER_HIDDEN, vec![u8::from(hidden)]),
                Record::container(
                    T_LAYER_MATERIAL,
                    vec![material_record(material_id, &folder, 1, None)],
                ),
                Record::leaf(T_LAYER_TAIL, u32_bytes(0)),
            ],
        );
        self.layer_list_mut()?
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template layers section is malformed"))?
            .push(layer);
        self.layers.insert(name.to_owned(), id);
        self.layer_ids.insert(id, name.to_owned());
        self.layer_names_lower
            .insert(name.to_lowercase(), name.to_owned());
        self.add_entry(
            &format!("materials/{folder}/material.xml"),
            material_xml(&format!("Layer_{name}"), colour, true, 1.0, None, &[])?,
            0x0006,
        )?;
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_definition(
        &mut self,
        container: Record,
        name: &str,
        _container_id: u32,
        kind: u32,
        guid: Option<[u8; 16]>,
        always_faces_camera: bool,
        shadows_face_sun: bool,
    ) -> Result<u32, SkpWriteError> {
        let guid = guid.unwrap_or_else(|| self.guid_bytes());
        let definition = definition_record(
            container,
            name,
            &guid,
            self.definition_time(),
            kind,
            always_faces_camera,
            shadows_face_sun,
        );
        self.definition_list_mut()?
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("template definitions section is malformed"))?
            .push(definition);
        Ok(_container_id)
    }

    fn add_entry(&mut self, name: &str, data: Vec<u8>, flag: u16) -> Result<(), SkpWriteError> {
        if self.entry_names.contains(name) {
            return Err(SkpWriteError::new(format!(
                "archive entry already exists: {name}"
            )));
        }
        self.entry_names.insert(name.to_owned());
        self.new_entries.push(ZipEntry::new(name, data, flag));
        Ok(())
    }

    fn meta_bytes(&mut self) -> Result<Vec<u8>, SkpWriteError> {
        let meta = self
            .by_name
            .get("meta/meta.dat")
            .and_then(|index| self.entries.get(*index))
            .map(|entry| entry.data.clone())
            .ok_or_else(|| SkpWriteError::new("template has no meta/meta.dat"))?;
        let mut records = parse_records(&meta, META_CONTAINERS, true).map_err(|error| {
            SkpWriteError::new(format!("template meta.dat is malformed: {error}"))
        })?;
        if records.len() != 1 || records[0].tag != T_META {
            return Err(SkpWriteError::new(
                "template meta.dat is not a single 0x0064 record",
            ));
        }
        let guid = self.model_guid_bytes();
        {
            let root = &mut records[0];
            let node = root
                .child_mut(T_META_GUID)
                .ok_or_else(|| SkpWriteError::new("template meta.dat has no model GUID"))?;
            node.data = super::tlv::RecordData::Leaf(guid.to_vec());
        }
        let save_time = self.save_time();
        {
            let root = &mut records[0];
            if let Some(history) = root.child_mut(T_META_HISTORY) {
                if let Some(inner) = history.child_mut(T_META_HISTORY_INNER) {
                    if let Some(entry) = inner.child_mut(T_META_HISTORY_ENTRY) {
                        let items: Vec<&mut Record> = entry
                            .children_mut()
                            .map(|children| {
                                children
                                    .iter_mut()
                                    .filter(|child| child.tag == T_META_HISTORY_ITEM)
                                    .collect()
                            })
                            .unwrap_or_default();
                        if let Some(last) = items.into_iter().last() {
                            if let Some(stamp) = last.child_mut(T_META_HISTORY_TIME) {
                                stamp.data = super::tlv::RecordData::Leaf(u32_bytes(save_time));
                            }
                        }
                    }
                }
            }
        }
        Ok(super::tlv::encode_records(&records))
    }

    pub fn root_container(&self) -> Result<&Record, SkpWriteError> {
        let section = self
            .document
            .child(T_ENTITIES)
            .ok_or_else(|| SkpWriteError::new("template model has no root entity container"))?;
        section
            .child(T_DEFINITION_CONTAINER)
            .filter(|container| container.children().is_some())
            .ok_or_else(|| SkpWriteError::new("template model has no root entity container"))
    }

    pub fn root_container_clone(&self) -> Result<Record, SkpWriteError> {
        self.root_container().cloned()
    }

    pub fn add_scene(&mut self, mut scene: Scene) -> Result<(), SkpWriteError> {
        if scene.name.is_empty() {
            return Err(SkpWriteError::new("a scene needs a name"));
        }
        if self
            .scenes
            .iter()
            .any(|existing| existing.name == scene.name)
        {
            return Err(SkpWriteError::new(format!(
                "a scene named {:?} already exists",
                scene.name
            )));
        }
        let direction = [
            scene.target[0] - scene.eye[0],
            scene.target[1] - scene.eye[1],
            scene.target[2] - scene.eye[2],
        ];
        scene.up = Self::orthogonal_up(scene.up, direction)?;
        self.scenes.push(scene);
        Ok(())
    }

    /// Replace the model's shadow settings.
    pub fn set_shadow_info(&mut self, shadow: &ShadowInfo) -> Result<(), SkpWriteError> {
        let record = self
            .document
            .child_mut(T_SHADOWS)
            .ok_or_else(|| SkpWriteError::new("template model has no shadow settings"))?;
        *record = Record::container(T_SHADOWS, vec![shadow_record(shadow)]);
        Ok(())
    }

    pub fn set_camera(&mut self, mut camera: Camera) -> Result<(), SkpWriteError> {
        let direction = [
            camera.target[0] - camera.eye[0],
            camera.target[1] - camera.eye[1],
            camera.target[2] - camera.eye[2],
        ];
        camera.up = Self::orthogonal_up(camera.up, direction)?;
        self.camera = Some(camera);
        Ok(())
    }

    pub fn orthogonal_up(up: Point3, direction: Point3) -> Result<Point3, SkpWriteError> {
        let length = python_hypot3(direction);
        if !length.is_finite() {
            return Err(SkpWriteError::new(
                "scene camera values must be finite numbers",
            ));
        }
        if length == 0.0 {
            return Err(SkpWriteError::new("scene camera eye and target coincide"));
        }
        let d = [
            direction[0] / length,
            direction[1] / length,
            direction[2] / length,
        ];
        let dot = up[0] * d[0] + up[1] * d[1] + up[2] * d[2];
        let projected = [up[0] - dot * d[0], up[1] - dot * d[1], up[2] - dot * d[2]];
        let plen = python_hypot3(projected);
        if !plen.is_finite() {
            return Err(SkpWriteError::new(
                "scene camera values must be finite numbers",
            ));
        }
        if plen < 1e-9 {
            return Err(SkpWriteError::new(
                "scene up vector is zero or parallel to the view direction",
            ));
        }
        Ok([
            projected[0] / plen,
            projected[1] / plen,
            projected[2] / plen,
        ])
    }

    fn camera_template(&self) -> Result<&Record, SkpWriteError> {
        let section = self
            .document
            .child(T_CAMERA_MODEL)
            .ok_or_else(|| SkpWriteError::new("the template has no camera section"))?;
        section
            .child(T_CAMERA)
            .filter(|camera| camera.children().is_some())
            .ok_or_else(|| SkpWriteError::new("the template camera record is malformed"))
    }

    fn camera_record(&self, camera: &Camera) -> Result<Record, SkpWriteError> {
        let template = self.camera_template()?;
        let children = template.children().map(Vec::as_slice).unwrap_or(&[]);
        let mut out = Vec::with_capacity(children.len());
        for child in children {
            let payload = match child.tag {
                T_CAMERA_EYE => Some(f64s(&camera.eye)),
                T_CAMERA_TARGET => Some(f64s(&camera.target)),
                T_CAMERA_UP => Some(f64s(&camera.up)),
                T_CAMERA_PERSPECTIVE => Some(vec![u8::from(camera.perspective)]),
                T_CAMERA_FOV => Some(f64s(&[camera.fov])),
                T_CAMERA_HEIGHT => Some(f64s(&[camera.ortho_height])),
                _ => None,
            };
            match payload {
                Some(payload) => out.push(Record::leaf(child.tag, payload)),
                None => out.push(child.clone()),
            }
        }
        Ok(Record::container(T_CAMERA, out))
    }

    fn build_pages(&mut self) -> Result<(), SkpWriteError> {
        if self.scenes.is_empty() {
            return Ok(());
        }
        let Some(index) = self
            .document
            .children()
            .and_then(|children| children.iter().position(|child| child.tag == T_PAGES_MODEL))
        else {
            return Ok(());
        };
        let mut section = self
            .document
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("the model document is not a container"))?
            .remove(index);
        if section.children().is_none() {
            let parsed = parse_records(
                &section.value(),
                &[T_PAGE_LIST, T_PAGE_ITEMS, T_PAGE, T_PAGE_BASE],
                true,
            )
            .unwrap_or_default();
            section.data = super::tlv::RecordData::Container(parsed);
        }
        {
            let children = section
                .children_mut()
                .ok_or_else(|| SkpWriteError::new("template pages section is malformed"))?;
            if !children.iter().any(|child| child.tag == T_PAGE_LIST) {
                children.push(Record::container(
                    T_PAGE_LIST,
                    vec![Record::container(T_PAGE_ITEMS, Vec::new())],
                ));
            }
            let list = children
                .iter_mut()
                .find(|child| child.tag == T_PAGE_LIST)
                .ok_or_else(|| SkpWriteError::new("template pages section is malformed"))?;
            if list.children().is_none() {
                list.data = super::tlv::RecordData::Container(Vec::new());
            }
            let list_children = list
                .children_mut()
                .ok_or_else(|| SkpWriteError::new("template pages section is malformed"))?;
            if !list_children.iter().any(|child| child.tag == T_PAGE_ITEMS) {
                list_children.push(Record::container(T_PAGE_ITEMS, Vec::new()));
            }
            if let Some(items) = list_children
                .iter_mut()
                .find(|child| child.tag == T_PAGE_ITEMS)
            {
                if items.children().is_none() {
                    items.data = super::tlv::RecordData::Container(Vec::new());
                }
            }
        }
        let style_payload = self
            .style_id
            .map(|id| varint(u64::from(id)))
            .unwrap_or_default();
        let rendering = self
            .document
            .child(T_RENDERING)
            .map(Record::value)
            .unwrap_or_default();
        let shadows = self
            .document
            .child(T_SHADOWS)
            .map(Record::value)
            .unwrap_or_default();
        let axes = self
            .document
            .child(T_AXES)
            .map(Record::value)
            .unwrap_or_default();
        let scenes = self.scenes.clone();
        let mut new_pages = Vec::with_capacity(scenes.len());
        let mut page_ids = Vec::with_capacity(scenes.len());
        for scene in scenes {
            let page_id = self.alloc_id();
            let mut hidden_payload = Vec::new();
            for layer in &scene.hidden_layers {
                let encoded = varint(u64::from(*layer));
                hidden_payload.push(encoded.len() as u8);
                hidden_payload.extend_from_slice(&encoded);
            }
            let camera = self.camera_record(&Camera {
                eye: scene.eye,
                target: scene.target,
                up: scene.up,
                perspective: scene.perspective,
                fov: scene.fov,
                ortho_height: scene.ortho_height,
            })?;
            let page = Record::container(
                T_PAGE,
                vec![
                    Record::container(
                        T_PAGE_BASE,
                        vec![
                            entity_base(Some(page_id), None),
                            Record::leaf(T_PAGE_NAME, scene.name.as_bytes().to_vec()),
                        ],
                    ),
                    Record::leaf(T_PAGE_PROPERTIES, u32_bytes(1 | 2 | 4 | 8 | 32)),
                    Record::container(T_PAGE_CAMERA, vec![camera]),
                    Record::leaf(T_PAGE_FLAGS_EMPTY, Vec::new()),
                    Record::leaf(T_PAGE_STYLE, style_payload.clone()),
                    Record::leaf(T_PAGE_RENDERING, rendering.clone()),
                    match &scene.shadow_info {
                        Some(shadow) => {
                            Record::container(T_PAGE_SHADOWS, vec![shadow_record(shadow)])
                        }
                        None => Record::leaf(T_PAGE_SHADOWS, shadows.clone()),
                    },
                    Record::container(
                        T_PAGE_STYLE_FLAGS,
                        vec![
                            Record::leaf(T_PAGE_ENV_IBL, vec![0]),
                            Record::leaf(T_PAGE_ENV_DRAW, vec![0]),
                            Record::leaf(T_PAGE_ENV_ROTATION, 0.0f32.to_le_bytes().to_vec()),
                            Record::leaf(T_PAGE_ENV_REFLECTION, 1.0f32.to_le_bytes().to_vec()),
                            Record::leaf(T_PAGE_ENV_SKY_EXPOSURE, 1.0f32.to_le_bytes().to_vec()),
                            Record::leaf(T_PAGE_ENV_AO_ENABLE, vec![0]),
                            Record::leaf(T_PAGE_ENV_AO_DISTANCE, 0.0f32.to_le_bytes().to_vec()),
                            Record::leaf(T_PAGE_ENV_AO_INTENSITY, 0.0f32.to_le_bytes().to_vec()),
                        ],
                    ),
                    Record::leaf(T_PAGE_AXES, axes.clone()),
                    Record::leaf(T_PAGE_HIDDEN_LAYERS, hidden_payload),
                    Record::leaf(T_PAGE_EMPTY_A, Vec::new()),
                    Record::leaf(T_PAGE_EMPTY_B, Vec::new()),
                    Record::leaf(T_PAGE_ANIMATION, vec![1]),
                    Record::leaf(T_PAGE_DISPLAY_NAME, scene.name.as_bytes().to_vec()),
                    Record::leaf(T_PAGE_TRANSITION, f64s(&[-1.0])),
                    Record::leaf(T_PAGE_DELAY, f64s(&[-1.0])),
                    Record::leaf(T_PAGE_THUMBNAIL_FLAG, vec![1]),
                ],
            );
            new_pages.push(page);
            page_ids.push(page_id);
        }
        let list_children = section
            .child_mut(T_PAGE_LIST)
            .and_then(|list| list.children_mut())
            .ok_or_else(|| SkpWriteError::new("template pages section is malformed"))?;
        let items = list_children
            .iter_mut()
            .find(|child| child.tag == T_PAGE_ITEMS)
            .and_then(|items| items.children_mut())
            .ok_or_else(|| SkpWriteError::new("template pages section is malformed"))?;
        let first_existing_page = items
            .iter()
            .find_map(|existing| existing.child(T_PAGE_BASE).and_then(find_entity_id));
        items.extend(new_pages);
        if let Some(first) = page_ids.first().or(first_existing_page.as_ref()) {
            if let Some(selected) = list_children
                .iter_mut()
                .find(|child| child.tag == T_PAGE_SELECTED)
            {
                selected.data = super::tlv::RecordData::Leaf(varint(u64::from(*first)));
            } else {
                list_children.push(Record::leaf(T_PAGE_SELECTED, varint(u64::from(*first))));
            }
        }
        self.document
            .children_mut()
            .ok_or_else(|| SkpWriteError::new("the model document is not a container"))?
            .insert(index, section);
        Ok(())
    }

    fn patch_model_camera(&mut self) -> Result<(), SkpWriteError> {
        let camera = self.camera.clone().unwrap_or(Camera {
            eye: DEFAULT_CAMERA_EYE,
            target: DEFAULT_CAMERA_TARGET,
            up: DEFAULT_CAMERA_UP,
            perspective: DEFAULT_CAMERA_PERSPECTIVE,
            fov: DEFAULT_CAMERA_FOV,
            ortho_height: DEFAULT_CAMERA_ORTHO_HEIGHT,
        });
        let record = self.camera_record(&camera)?;
        let Some(section) = self.section_mut(T_CAMERA_MODEL) else {
            return Ok(());
        };
        section.data = super::tlv::RecordData::Container(vec![record]);
        Ok(())
    }

    pub fn build(&mut self) -> Result<Vec<u8>, SkpWriteError> {
        self.build_pages()?;
        if self.camera.is_some() {
            self.patch_model_camera()?;
        }
        {
            let next_id = self.next_id;
            let next_section = self
                .section_mut(T_NEXT_ID)
                .ok_or_else(|| SkpWriteError::new("template has no next-id record"))?;
            next_section.data = super::tlv::RecordData::Container(vec![Record::container(
                0x03E8,
                vec![Record::leaf(0x03E9, varint(u64::from(next_id)))],
            )]);
        }
        let model_dat = self.document.encode();
        if u32::try_from(model_dat.len()).is_err() {
            return Err(SkpWriteError::new("model.dat is too large to write"));
        }
        let meta = self.meta_bytes()?;

        let mut thumbnails: Vec<ZipEntry> = Vec::new();
        let mut materials: Vec<ZipEntry> = Vec::new();
        let mut others: Vec<ZipEntry> = Vec::new();
        for entry in &self.entries {
            if entry.name == "model.dat" || entry.name == "meta/meta.dat" {
                continue;
            }
            if entry.name == "meta/model_thumbnail.png"
                || entry.name == "meta/preview_thumbnail.png"
            {
                thumbnails.push(ZipEntry::new(
                    entry.name.clone(),
                    entry.data.clone(),
                    0x0000,
                ));
            } else if entry.name.starts_with("materials/") {
                materials.push(entry.clone());
            } else {
                others.push(entry.clone());
            }
        }
        if thumbnails.len() < 2 {
            let fallback_png = self
                .thumbnail_png
                .clone()
                .unwrap_or_else(|| build_plain_png(1, 1, (255, 255, 255, 0)));
            let existing: BTreeSet<String> =
                thumbnails.iter().map(|entry| entry.name.clone()).collect();
            for fallback in ["meta/model_thumbnail.png", "meta/preview_thumbnail.png"] {
                if !existing.contains(fallback) {
                    thumbnails.push(ZipEntry::new(fallback, fallback_png.clone(), 0x0000));
                }
            }
        }
        let model_thumb = thumbnails
            .iter()
            .find(|entry| entry.name == "meta/model_thumbnail.png")
            .cloned()
            .ok_or_else(|| SkpWriteError::new("template is missing meta/model_thumbnail.png"))?;
        let preview_thumb = thumbnails
            .iter()
            .find(|entry| entry.name == "meta/preview_thumbnail.png")
            .cloned()
            .ok_or_else(|| SkpWriteError::new("template is missing meta/preview_thumbnail.png"))?;

        let mut entries = Vec::new();
        entries.push(model_thumb);
        entries.push(preview_thumb);
        entries.push(ZipEntry::new("meta/meta.dat", meta, 0x0006));
        entries.extend(materials);
        entries.extend(self.new_entries.clone());
        entries.extend(others);
        entries.push(ZipEntry::new("model.dat", model_dat, 0x0006));
        build_skp(&self.header, &entries).map_err(SkpWriteError::new)
    }
}

fn unix_now() -> u32 {
    use std::time::{SystemTime, UNIX_EPOCH};
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs() as u32)
        .unwrap_or(0)
}

fn random_uuid_v4() -> [u8; 16] {
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};
    static COUNTER: AtomicU64 = AtomicU64::new(0x9E37_79B9_7F4A_7C15);
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_nanos() as u64)
        .unwrap_or(0);
    let mut state = nanos ^ COUNTER.fetch_add(0x9E37_79B9_7F4A_7C15, Ordering::Relaxed);
    let mut out = [0u8; 16];
    for chunk in out.chunks_mut(8) {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        chunk.copy_from_slice(&state.to_le_bytes());
    }
    out[7] = (out[7] & 0x0F) | 0x40;
    out[8] = (out[8] & 0x3F) | 0x80;
    out
}

// ── Entity containers ────────────────────────────────────────────────────

#[derive(Clone, Debug)]
struct EdgeEntry {
    id: u32,
    start: u32,
}

pub struct EntityEditor {
    pub container: Record,
    fresh: bool,
    container_id: Option<u32>,
    vertices: BTreeMap<[u64; 3], u32>,
    edges: BTreeMap<(u32, u32), EdgeEntry>,
    order: Vec<u32>,
    pub bounds: Option<[f64; 6]>,
    active_section: Option<u32>,
    pools: BTreeMap<u16, Record>,
    existing_order_list: Vec<u32>,
    existing_order: BTreeSet<u32>,
}

impl EntityEditor {
    pub fn new(
        template: &Template,
        container: Option<Record>,
        container_id: Option<u32>,
        attributes: &[OrderedAttributeDict],
    ) -> Result<Self, SkpWriteError> {
        let fresh = container.is_none();
        let container = match container {
            Some(container) => container,
            None => blank_container(container_id, attribute_container(attributes, None)?),
        };
        let mut pools = BTreeMap::new();
        if let Some(children) = container.children() {
            for child in children {
                if POOL_TAGS.contains(&child.tag) && child.children().is_some() {
                    pools.insert(child.tag, child.clone());
                }
            }
        }
        let existing_order_list = read_order(&container);
        let existing_order = existing_order_list.iter().copied().collect();
        let _ = template;
        Ok(EntityEditor {
            container,
            fresh,
            container_id,
            vertices: BTreeMap::new(),
            edges: BTreeMap::new(),
            order: Vec::new(),
            bounds: None,
            active_section: None,
            pools,
            existing_order_list,
            existing_order,
        })
    }

    fn pool_children_mut(&mut self, tag: u16) -> Result<&mut Vec<Record>, SkpWriteError> {
        self.pools
            .entry(tag)
            .or_insert_with(|| Record::container(tag, Vec::new()))
            .children_mut()
            .ok_or_else(|| SkpWriteError::new(format!("0x{tag:04x} pool is not a container")))
    }

    fn extend_bounds(&mut self, point: Point3) {
        match &mut self.bounds {
            None => {
                self.bounds = Some([point[0], point[1], point[2], point[0], point[1], point[2]])
            }
            Some(bounds) => {
                bounds[0] = bounds[0].min(point[0]);
                bounds[1] = bounds[1].min(point[1]);
                bounds[2] = bounds[2].min(point[2]);
                bounds[3] = bounds[3].max(point[0]);
                bounds[4] = bounds[4].max(point[1]);
                bounds[5] = bounds[5].max(point[2]);
            }
        }
    }

    pub fn add_vertex(
        &mut self,
        template: &mut Template,
        point: Point3,
    ) -> Result<u32, SkpWriteError> {
        let key = [
            if point[0] == 0.0 { 0.0 } else { point[0] },
            if point[1] == 0.0 { 0.0 } else { point[1] },
            if point[2] == 0.0 { 0.0 } else { point[2] },
        ];
        let lookup = [key[0].to_bits(), key[1].to_bits(), key[2].to_bits()];
        if let Some(existing) = self.vertices.get(&lookup) {
            return Ok(*existing);
        }
        let id = template.alloc_id();
        let vertex = Record::container(
            T_VERTEX,
            vec![
                entity_base(Some(id), None),
                Record::leaf(T_POINT, f64s(&key)),
            ],
        );
        self.pool_children_mut(T_VERTICES)?.push(vertex);
        self.vertices.insert(lookup, id);
        self.extend_bounds(key);
        Ok(id)
    }

    pub fn add_edge(
        &mut self,
        template: &mut Template,
        start: u32,
        end: u32,
        layer: Option<i32>,
        flags: u8,
        curve: Option<u32>,
    ) -> Result<(u32, bool), SkpWriteError> {
        let key = if start <= end {
            (start, end)
        } else {
            (end, start)
        };
        if let Some(existing) = self.edges.get(&key) {
            return Ok((existing.id, existing.start == start));
        }
        let id = template.alloc_id();
        let mut children = vec![
            drawing(Some(id), None, layer, flags, None),
            Record::leaf(T_EDGE_START, varint(u64::from(start))),
            Record::leaf(T_EDGE_END, varint(u64::from(end))),
        ];
        if let Some(curve) = curve {
            children.push(Record::leaf(T_EDGE_CURVE, varint(u64::from(curve))));
        }
        self.pool_children_mut(T_EDGES)?
            .push(Record::container(T_EDGE, children));
        self.edges.insert(key, EdgeEntry { id, start });
        self.order.push(id);
        Ok((id, true))
    }

    fn uv_placement(
        &self,
        template: &Template,
        pins: &[([f64; 3], [f64; 2])],
        material: Option<i32>,
        normal: Point3,
    ) -> Result<[f64; 9], SkpWriteError> {
        let size = material
            .and_then(|id| template.texture_sizes.get(&(id as u32)).copied())
            .unwrap_or((1.0, 1.0));
        uv_matrix_from_pins(pins, normal, size.0, size.1).map_err(SkpWriteError::new)
    }

    #[allow(clippy::too_many_arguments)]
    fn face_attribute_block(
        &self,
        template: &Template,
        attributes: &[OrderedAttributeDict],
        front_uv: Option<&[([f64; 3], [f64; 2])]>,
        back_uv: Option<&[([f64; 3], [f64; 2])]>,
        material: Option<i32>,
        back_material: Option<i32>,
        normal: Point3,
    ) -> Result<Option<Record>, SkpWriteError> {
        let uv = if front_uv.is_some() || back_uv.is_some() {
            let front = match front_uv {
                Some(pins) => Some(self.uv_placement(template, pins, material, normal)?),
                None => None,
            };
            let back = match back_uv {
                Some(pins) => Some(self.uv_placement(template, pins, back_material, normal)?),
                None => None,
            };
            Some(uv_attribute(front.as_ref(), back.as_ref()))
        } else {
            None
        };
        attribute_container(attributes, uv)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_face(
        &mut self,
        template: &mut Template,
        points: &[Point3],
        material: Option<i32>,
        layer: Option<i32>,
        back_material: Option<i32>,
        hidden: bool,
        holes: &[Vec<Point3>],
        edge_flags: u8,
        front_uv: Option<&[([f64; 3], [f64; 2])]>,
        back_uv: Option<&[([f64; 3], [f64; 2])]>,
        attributes: &[OrderedAttributeDict],
    ) -> Result<u32, SkpWriteError> {
        let outer: Vec<Point3> = points.to_vec();
        if outer.len() < 3 {
            return Err(SkpWriteError::new("a face needs at least three points"));
        }
        let normal = {
            let raw = newell_normal(&outer);
            let length = (raw[0] * raw[0] + raw[1] * raw[1] + raw[2] * raw[2]).sqrt();
            if length < 1e-9 {
                return Err(SkpWriteError::new(
                    "face points are collinear or degenerate; cannot compute a plane",
                ));
            }
            [raw[0] / length, raw[1] / length, raw[2] / length]
        };
        let plane_d =
            -(normal[0] * outer[0][0] + normal[1] * outer[0][1] + normal[2] * outer[0][2]);
        let mut rings = vec![outer.clone()];
        for hole in holes {
            let mut ring = hole.clone();
            if ring.len() < 3 {
                return Err(SkpWriteError::new("a hole needs at least three points"));
            }
            for index in 0..ring.len() {
                if ring[index] == ring[(index + 1) % ring.len()] {
                    return Err(SkpWriteError::new(
                        "a face ring has a repeated adjacent point",
                    ));
                }
            }
            let hole_normal = newell_normal(&ring);
            if hole_normal[0] * normal[0] + hole_normal[1] * normal[1] + hole_normal[2] * normal[2]
                > 0.0
            {
                ring.reverse();
            }
            rings.push(ring);
        }
        for index in 0..outer.len() {
            if outer[index] == outer[(index + 1) % outer.len()] {
                return Err(SkpWriteError::new(
                    "a face ring has a repeated adjacent point",
                ));
            }
        }
        let attribute_block = self.face_attribute_block(
            template,
            attributes,
            front_uv,
            back_uv,
            material,
            back_material,
            normal,
        )?;
        let mut loops = Vec::new();
        for ring in &rings {
            let mut uses = Vec::new();
            for index in 0..ring.len() {
                let start_point = ring[index];
                let end_point = ring[(index + 1) % ring.len()];
                let start = self.add_vertex(template, start_point)?;
                let end = self.add_vertex(template, end_point)?;
                let (edge_id, forward) =
                    self.add_edge(template, start, end, layer, edge_flags, None)?;
                uses.push(Record::container(
                    T_EDGE_USE,
                    vec![
                        Record::leaf(T_EDGE_USE_ID, varint(u64::from(edge_id))),
                        Record::leaf(T_EDGE_USE_FORWARD, vec![u8::from(!forward)]),
                    ],
                ));
            }
            loops.push(Record::container(
                T_LOOP,
                vec![Record::container(T_LOOP_EDGES, uses)],
            ));
        }
        let id = template.alloc_id();
        let flags = 0x06 | u8::from(hidden);
        let mut children = vec![
            drawing(Some(id), material, layer, flags, attribute_block),
            Record::leaf(T_PLANE, f64s(&[normal[0], normal[1], normal[2], plane_d])),
            Record::container(T_LOOPS, loops),
        ];
        if let Some(back_material) = back_material.filter(|value| *value != 0) {
            children.push(Record::leaf(T_BACK_MATERIAL, varint(back_material as u64)));
        }
        self.pool_children_mut(T_FACES)?
            .push(Record::container(T_FACE, children));
        self.order.push(id);
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_instance(
        &mut self,
        template: &mut Template,
        definition_container_id: u32,
        matrix13: &[f64; 13],
        definition_bounds: Option<[f64; 6]>,
        name: &str,
        material: Option<i32>,
        layer: Option<i32>,
        hidden: bool,
        attributes: &[OrderedAttributeDict],
        group: bool,
    ) -> Result<u32, SkpWriteError> {
        let id = template.alloc_id();
        let flags = 0x06 | u8::from(hidden);
        let instance = Record::container(
            T_INSTANCE,
            vec![
                drawing(
                    Some(id),
                    material,
                    layer,
                    flags,
                    attribute_container(attributes, None)?,
                ),
                Record::leaf(T_INSTANCE_NAME, name.as_bytes().to_vec()),
                Record::leaf(T_INSTANCE_TRANSFORM, f64s(matrix13)),
                Record::leaf(
                    T_INSTANCE_DEFINITION,
                    varint(u64::from(definition_container_id)),
                ),
                Record::leaf(T_INSTANCE_GUID, template.guid_bytes().to_vec()),
            ],
        );
        if group {
            self.pool_children_mut(T_GROUPS)?
                .push(Record::container(T_GROUP, vec![instance]));
        } else {
            self.pool_children_mut(T_COMPONENTS)?.push(instance);
        }
        self.order.push(id);
        if let Some(bounds) = definition_bounds {
            for corner in box_corners(bounds) {
                self.extend_bounds(transform_point(corner, matrix13));
            }
        }
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_text(
        &mut self,
        template: &mut Template,
        text: &str,
        point: Point3,
        label_point: Point3,
        leader_type: i32,
        arrow_type: i32,
        screen_position: Option<[f64; 2]>,
        display_leader: bool,
        layer: Option<i32>,
        hidden: bool,
    ) -> Result<u32, SkpWriteError> {
        let id = template.alloc_id();
        let anchor = point;
        let label = label_point;
        let [sx, sy] = screen_position.unwrap_or([0.0, 0.0]);
        let font = template
            .font_id
            .ok_or_else(|| SkpWriteError::new("the template has no font record to reference"))?;
        let item = Record::container(
            T_TEXT,
            vec![
                drawing(Some(id), None, layer, 0x06 | u8::from(hidden), None),
                Record::leaf(T_TEXT_STRING, text.as_bytes().to_vec()),
                Record::leaf(T_TEXT_EMPTY, Vec::new()),
                Record::leaf(T_TEXT_ZERO_A, f64s(&[sx])),
                Record::leaf(T_TEXT_ZERO_B, f64s(&[sy])),
                Record::container(T_TEXT_ANCHOR, vec![connection(Some(anchor), None)?]),
                Record::leaf(T_TEXT_VECTOR, f64s(&label)),
                Record::leaf(T_TEXT_ONE, vec![1]),
                Record::leaf(T_TEXT_UP, f64s(&[0.0, 0.0, 1.0])),
                Record::leaf(T_TEXT_ZERO, vec![0]),
                Record::leaf(T_TEXT_FONT, varint(u64::from(font))),
                Record::leaf(T_TEXT_ARROW, u32_bytes(arrow_type as u32)),
                Record::leaf(T_TEXT_LEADER_FLAG_A, u32_bytes(1)),
                Record::leaf(T_TEXT_LEADER_FLAG, vec![u8::from(display_leader)]),
                Record::leaf(T_TEXT_LEADER_TYPE, u32_bytes(leader_type as u32)),
                Record::leaf(
                    T_TEXT_SCREEN,
                    u32_bytes(u32::from(screen_position.is_some())),
                ),
            ],
        );
        self.pool_children_mut(T_TEXTS)?.push(item);
        self.order.push(id);
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_dimension(
        &mut self,
        template: &mut Template,
        p1: Point3,
        p2: Point3,
        normal: Point3,
        xaxis: Point3,
        offset: f64,
        axis: u32,
        layer: Option<i32>,
        hidden: bool,
        text: &str,
    ) -> Result<u32, SkpWriteError> {
        let id = template.alloc_id();
        let font = template
            .font_id
            .ok_or_else(|| SkpWriteError::new("the template has no font record to reference"))?;
        let item = Record::container(
            T_DIMENSION,
            vec![
                Record::container(
                    T_DIMENSION_HEAD,
                    vec![
                        drawing(Some(id), None, layer, 0x06 | u8::from(hidden), None),
                        Record::leaf(T_DIMENSION_HEAD_EMPTY, text.as_bytes().to_vec()),
                        Record::leaf(T_DIMENSION_FONT, varint(u64::from(font))),
                        Record::leaf(T_DIMENSION_HEAD_FLAG, vec![0]),
                        Record::leaf(T_DIMENSION_HEAD_ARROW, u32_bytes(3)),
                    ],
                ),
                Record::container(T_DIM_START, vec![connection(Some(p1), None)?]),
                Record::container(T_DIM_END, vec![connection(Some(p2), None)?]),
                Record::leaf(T_DIM_NORMAL, f64s(&normal)),
                Record::leaf(T_DIM_XAXIS, f64s(&xaxis)),
                Record::leaf(T_DIM_AXIS, u32_bytes(axis)),
                Record::leaf(T_DIM_ZERO, f64s(&[0.0])),
                Record::leaf(T_DIM_OFFSET, f64s(&[offset])),
                Record::leaf(T_DIM_ARROW, u32_bytes(3)),
            ],
        );
        self.pool_children_mut(T_DIMENSIONS)?.push(item);
        self.order.push(id);
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_guide_line(
        &mut self,
        template: &mut Template,
        point: Point3,
        direction: Point3,
        start_param: f64,
        end_param: f64,
        layer: Option<i32>,
        hidden: bool,
        attributes: &[OrderedAttributeDict],
    ) -> Result<u32, SkpWriteError> {
        let attributes = attribute_container(attributes, None)?;
        let id = template.alloc_id();
        let item = Record::container(
            T_GUIDE_LINE,
            vec![
                Record::container(
                    T_ANNOTATION_BASE,
                    vec![drawing(
                        Some(id),
                        None,
                        layer,
                        0x06 | u8::from(hidden),
                        attributes,
                    )],
                ),
                Record::leaf(
                    T_GUIDE_BODY,
                    f64s(&[
                        point[0],
                        point[1],
                        point[2],
                        direction[0],
                        direction[1],
                        direction[2],
                        start_param,
                        end_param,
                    ]),
                ),
                Record::leaf(T_GUIDE_STIPPLE, 0xFFFFu16.to_le_bytes().to_vec()),
            ],
        );
        self.pool_children_mut(T_GUIDE_LINES)?.push(item);
        self.order.push(id);
        Ok(id)
    }

    pub fn add_guide_point(
        &mut self,
        template: &mut Template,
        position: Point3,
        layer: Option<i32>,
        hidden: bool,
        attributes: &[OrderedAttributeDict],
    ) -> Result<u32, SkpWriteError> {
        let attributes = attribute_container(attributes, None)?;
        let id = template.alloc_id();
        let item = Record::container(
            T_GUIDE_POINT,
            vec![
                Record::container(
                    T_ANNOTATION_BASE,
                    vec![drawing(
                        Some(id),
                        None,
                        layer,
                        0x06 | u8::from(hidden),
                        attributes,
                    )],
                ),
                Record::leaf(T_GUIDE_POSITION, f64s(&position)),
                Record::leaf(T_GUIDE_ANCHOR, f64s(&[0.0, 0.0, 0.0])),
                Record::leaf(T_GUIDE_TAIL, vec![0]),
            ],
        );
        self.pool_children_mut(T_GUIDE_POINTS)?.push(item);
        self.order.push(id);
        self.extend_bounds(position);
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_section_plane(
        &mut self,
        template: &mut Template,
        point: Point3,
        normal: Point3,
        name: &str,
        symbol: &str,
        active: bool,
        layer: Option<i32>,
        hidden: bool,
        locked: bool,
    ) -> Result<u32, SkpWriteError> {
        let nlen = (normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]).sqrt();
        if nlen == 0.0 {
            return Err(SkpWriteError::new(
                "add_section_plane: normal must be nonzero",
            ));
        }
        let a = normal[0] / nlen;
        let b = normal[1] / nlen;
        let c = normal[2] / nlen;
        let d = -(a * point[0] + b * point[1] + c * point[2]);
        if !d.is_finite() {
            return Err(SkpWriteError::new(
                "add_section_plane: section plane offset must be finite",
            ));
        }
        let id = template.alloc_id();
        let flags = 0x06 | u8::from(hidden) | if locked { 0x20 } else { 0 };
        let item = Record::container(
            T_SECTION,
            vec![
                drawing(Some(id), None, layer, flags, None),
                Record::leaf(T_SECTION_PLANE, f64s(&[a, b, c, d])),
                Record::leaf(T_SECTION_NAME, name.as_bytes().to_vec()),
                Record::leaf(T_SECTION_SYMBOL, symbol.as_bytes().to_vec()),
            ],
        );
        self.pool_children_mut(T_SECTION_PLANES)?.push(item);
        self.order.push(id);
        if active {
            self.active_section = Some(id);
        }
        Ok(id)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn add_curve_edges(
        &mut self,
        template: &mut Template,
        points: &[Point3],
        closed: bool,
        arc_frame: Option<&[f64; 16]>,
        layer: Option<i32>,
        flags: u8,
    ) -> Result<(u32, Vec<u32>), SkpWriteError> {
        if points.len() < 2 {
            return Err(SkpWriteError::new("a curve needs at least two points"));
        }
        let coordinates = points.to_vec();
        let count = if closed {
            coordinates.len()
        } else {
            coordinates.len() - 1
        };
        if count == 1 {
            let start_pt = coordinates[0];
            let end_pt = coordinates[1];
            if start_pt == end_pt {
                return Err(SkpWriteError::new("a curve has a repeated adjacent point"));
            }
            let start = self.add_vertex(template, start_pt)?;
            let end = self.add_vertex(template, end_pt)?;
            let (edge_id, _) = self.add_edge(template, start, end, layer, flags, None)?;
            return Ok((0, vec![edge_id]));
        }
        let mut temp_ids: BTreeMap<[u64; 3], i64> = BTreeMap::new();
        let mut next_temp: i64 = -1;

        let vertex_key = |point: Point3| -> [u64; 3] {
            [
                if point[0] == 0.0 { 0.0 } else { point[0] }.to_bits(),
                if point[1] == 0.0 { 0.0 } else { point[1] }.to_bits(),
                if point[2] == 0.0 { 0.0 } else { point[2] }.to_bits(),
            ]
        };
        let mut vertex_id = |point: Point3| -> i64 {
            let key = vertex_key(point);
            if let Some(existing) = self.vertices.get(&key) {
                return i64::from(*existing);
            }
            if let Some(existing) = temp_ids.get(&key) {
                return *existing;
            }
            let assigned = next_temp;
            temp_ids.insert(key, assigned);
            next_temp -= 1;
            assigned
        };
        let mut added: BTreeSet<(i64, i64)> = BTreeSet::new();
        let mut seg_new = Vec::with_capacity(count);
        for index in 0..count {
            let start = coordinates[index % coordinates.len()];
            let end = coordinates[(index + 1) % coordinates.len()];
            if start == end {
                return Err(SkpWriteError::new("a curve has a repeated adjacent point"));
            }
            let a = vertex_id(start);
            let b = vertex_id(end);
            let key = if a <= b { (a, b) } else { (b, a) };
            let in_existing =
                a >= 0 && b >= 0 && self.edges.contains_key(&(key.0 as u32, key.1 as u32));
            if in_existing || !added.insert(key) {
                seg_new.push(false);
            } else {
                seg_new.push(true);
            }
        }
        let mut runs: Vec<Vec<usize>> = Vec::new();
        let mut current = Vec::new();
        for (index, is_new) in seg_new.iter().enumerate() {
            if *is_new {
                current.push(index);
            } else if !current.is_empty() {
                runs.push(std::mem::take(&mut current));
            }
        }
        if !current.is_empty() {
            runs.push(current);
        }
        if closed
            && runs.len() >= 2
            && runs[0].first() == Some(&0)
            && runs.last().and_then(|run| run.last()) == Some(&(count - 1))
        {
            if let Some(last) = runs.pop() {
                let first = runs.remove(0);
                runs.insert(0, [last, first].concat());
            }
        }
        runs.retain(|run| run.len() >= 2);
        let mut curve_for_seg: BTreeMap<usize, u32> = BTreeMap::new();
        let mut run_curves: Vec<(u32, Vec<usize>, Option<Vec<f64>>)> = Vec::new();
        for run in runs {
            let curve_id = template.alloc_id();
            let mut frame = arc_frame.map(|frame| frame.to_vec());
            if let Some(current_frame) = frame.as_mut() {
                if !(run.len() == count && run[0] == 0) {
                    let center = &current_frame[0..3];
                    let normal = &current_frame[3..6];
                    let offset = current_frame[6];
                    let x_axis = &current_frame[7..10];
                    let y_axis = &current_frame[10..13];
                    let radius = current_frame[13];
                    let start_angle = current_frame[14];
                    let end_angle = current_frame[15];
                    let sweep = end_angle - start_angle;
                    let first = run[0];
                    let mut a0 = start_angle + sweep * (first as f64 / count as f64);
                    let mut a1 = start_angle + sweep * ((first + run.len()) as f64 / count as f64);
                    if closed && first + run.len() > count {
                        a0 -= 2.0 * std::f64::consts::PI;
                        a1 -= 2.0 * std::f64::consts::PI;
                    }
                    let mut rebuilt = Vec::with_capacity(16);
                    rebuilt.extend_from_slice(center);
                    rebuilt.extend_from_slice(normal);
                    rebuilt.push(offset);
                    rebuilt.extend_from_slice(x_axis);
                    rebuilt.extend_from_slice(y_axis);
                    rebuilt.push(radius);
                    rebuilt.push(a0);
                    rebuilt.push(a1);
                    *current_frame = rebuilt;
                }
            }
            for index in &run {
                curve_for_seg.insert(*index, curve_id);
            }
            run_curves.push((curve_id, run, frame));
        }
        let mut edges = Vec::with_capacity(count);
        let mut run_edges: BTreeMap<u32, Vec<u32>> = run_curves
            .iter()
            .map(|(id, _, _)| (*id, Vec::new()))
            .collect();
        for index in 0..count {
            let start = self.add_vertex(template, coordinates[index % coordinates.len()])?;
            let end = self.add_vertex(template, coordinates[(index + 1) % coordinates.len()])?;
            let curve_id = curve_for_seg.get(&index).copied();
            let (edge_id, _forward) =
                self.add_edge(template, start, end, layer, flags, curve_id)?;
            edges.push(edge_id);
            if let Some(curve_id) = curve_id {
                run_edges.entry(curve_id).or_default().push(edge_id);
            }
        }
        let first_curve = run_curves.first().map(|(id, _, _)| *id).unwrap_or(0);
        for (curve_id, _run, frame) in run_curves {
            let curve_edges = run_edges.get(&curve_id).cloned().unwrap_or_default();
            let (Some(&first_edge), Some(&last_edge)) = (curve_edges.first(), curve_edges.last())
            else {
                continue;
            };
            let curve_record = Record::container(
                T_CURVE,
                vec![
                    entity_base(Some(curve_id), None),
                    Record::leaf(T_CURVE_COUNT, u32_bytes(curve_edges.len() as u32)),
                    Record::leaf(T_CURVE_FLAG, vec![0]),
                    Record::leaf(T_CURVE_FIRST, varint(u64::from(first_edge))),
                    Record::leaf(T_CURVE_LAST, varint(u64::from(last_edge))),
                ],
            );
            if let Some(frame) = frame {
                self.pool_children_mut(T_ARC_CURVES)?
                    .push(Record::container(
                        T_ARC_CURVE,
                        vec![curve_record, Record::leaf(T_ARC_FRAME, f64s(&frame))],
                    ));
            } else {
                self.pool_children_mut(T_CURVES)?.push(curve_record);
            }
        }
        Ok((first_curve, edges))
    }

    pub fn add_model_attributes(
        &mut self,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<(), SkpWriteError> {
        if attribute_dicts.is_empty() {
            return Ok(());
        }
        let drawing_index = self
            .container
            .children()
            .and_then(|children| children.iter().position(|child| child.tag == T_DRAWING))
            .ok_or_else(|| SkpWriteError::new("the model container has no drawing element"))?;
        let drawing_value = self
            .container
            .children()
            .and_then(|children| children.get(drawing_index))
            .map(Record::value)
            .ok_or_else(|| SkpWriteError::new("the model container has no drawing element"))?;
        let mut entity_records = parse_records(
            &drawing_value,
            &[T_ENTITY_BASE, 0x05DD, T_ATTR_LIST, T_ATTR_SET, T_ATTR_DICT],
            true,
        )
        .map_err(SkpWriteError::new)?;
        {
            let entity = entity_records
                .iter_mut()
                .find(|candidate| candidate.tag == T_ENTITY_BASE)
                .ok_or_else(|| SkpWriteError::new("the model drawing element is malformed"))?;
            if entity.children().is_none() {
                entity.data = super::tlv::RecordData::Container(Vec::new());
            }
            let entity_children = entity
                .children_mut()
                .ok_or_else(|| SkpWriteError::new("the model drawing element is malformed"))?;
            if !entity_children.iter().any(|child| child.tag == 0x05DD) {
                if let Some(attributes) = attribute_container(attribute_dicts, None)? {
                    entity_children.push(attributes);
                }
            } else {
                let existing = entity_children
                    .iter_mut()
                    .find(|child| child.tag == 0x05DD)
                    .ok_or_else(|| SkpWriteError::new("the model attribute block is malformed"))?;
                let has_set = existing
                    .child(T_ATTR_LIST)
                    .and_then(|list| list.child(T_ATTR_SET))
                    .is_some();
                if !has_set {
                    existing.data = super::tlv::RecordData::Container(vec![Record::container(
                        T_ATTR_LIST,
                        vec![Record::container(T_ATTR_SET, Vec::new())],
                    )]);
                }
                let attribute_set = existing
                    .child_mut(T_ATTR_LIST)
                    .and_then(|list| list.child_mut(T_ATTR_SET))
                    .ok_or_else(|| SkpWriteError::new("the model attribute block is malformed"))?;
                let set_children = attribute_set
                    .children_mut()
                    .ok_or_else(|| SkpWriteError::new("the model attribute block is malformed"))?;
                for dictionary in attribute_dicts {
                    let replacement = attribute_dictionary(&dictionary.name, dictionary)?;
                    let mut replaced = false;
                    for current in set_children.iter_mut() {
                        if current.tag != T_ATTR_DICT {
                            continue;
                        }
                        if let Some(name_node) = current.child(T_ATTR_NAME) {
                            if name_node.value() == dictionary.name.as_bytes() {
                                *current = replacement.clone();
                                replaced = true;
                                break;
                            }
                        }
                    }
                    if !replaced {
                        set_children.push(replacement);
                    }
                }
            }
        }
        let encoded = super::tlv::encode_records(&entity_records);
        if let Some(drawing) = self
            .container
            .children_mut()
            .and_then(|children| children.get_mut(drawing_index))
        {
            drawing.data = super::tlv::RecordData::Leaf(encoded);
        }
        Ok(())
    }

    pub fn finalize(mut self) -> Record {
        let existing = self
            .container
            .children()
            .map(Vec::as_slice)
            .unwrap_or(&[])
            .to_vec();
        let mut children = Vec::new();
        let mut drawing_record = existing
            .iter()
            .find(|child| child.tag == T_DRAWING)
            .cloned();
        if drawing_record.is_none() {
            drawing_record = Some(drawing(self.container_id, None, None, 0x06, None));
        }
        if let Some(drawing_record) = drawing_record {
            children.push(drawing_record);
        }
        for tag in POOL_TAGS {
            if let Some(pool) = self.pools.get(tag) {
                children.push(pool.clone());
            }
        }
        let mut ahead = Vec::new();
        let mut trailing = Vec::new();
        let mut existing_active = None;
        for child in &existing {
            if POOL_TAGS.contains(&child.tag)
                || matches!(
                    child.tag,
                    T_DRAWING | T_ORDER | T_FLAGS_CONTAINER | T_BOUNDS | T_ACTIVE_SECTION
                )
            {
                if child.tag == T_ACTIVE_SECTION {
                    existing_active = Some(child.clone());
                }
                continue;
            }
            if child.tag == T_RELATIONSHIPS {
                trailing.push(child.clone());
            } else {
                ahead.push(child.clone());
            }
        }
        children.extend(ahead);
        let merged_order: Vec<u32> = self
            .existing_order_list
            .iter()
            .copied()
            .chain(
                self.order
                    .iter()
                    .copied()
                    .filter(|id| !self.existing_order.contains(id)),
            )
            .collect();
        if !merged_order.is_empty() {
            children.push(Record::leaf(
                T_ORDER,
                id_list(
                    &merged_order
                        .iter()
                        .map(|id| u64::from(*id))
                        .collect::<Vec<_>>(),
                ),
            ));
        }
        if let Some(active) = self.active_section {
            children.push(Record::leaf(T_ACTIVE_SECTION, varint(u64::from(active))));
        } else if let Some(active) = existing_active {
            children.push(active);
        }
        children.extend(trailing);
        let flags_record = self.container.child(T_FLAGS_CONTAINER).cloned();
        if self.fresh {
            children.push(Record::leaf(T_FLAGS_CONTAINER, vec![1]));
        } else if let Some(flags_record) = flags_record {
            children.push(flags_record);
        }
        let old_bounds = self.container.child(T_BOUNDS).and_then(|node| {
            let payload = node.value();
            if payload.len() != 48 {
                return None;
            }
            let mut values = [0.0; 6];
            for (index, value) in values.iter_mut().enumerate() {
                let mut bytes = [0u8; 8];
                bytes.copy_from_slice(&payload[index * 8..index * 8 + 8]);
                *value = f64::from_le_bytes(bytes);
            }
            Some(values)
        });
        if self.fresh || old_bounds.is_some() {
            let bounds = match (old_bounds, self.bounds) {
                (Some(old), Some(new)) => Some([
                    old[0].min(new[0]),
                    old[1].min(new[1]),
                    old[2].min(new[2]),
                    old[3].max(new[3]),
                    old[4].max(new[4]),
                    old[5].max(new[5]),
                ]),
                (Some(old), None) => Some(old),
                (None, Some(new)) => Some(new),
                (None, None) => Some([0.0; 6]),
            };
            if let Some(bounds) = bounds {
                children.push(Record::leaf(T_BOUNDS, f64s(&bounds)));
            }
        }
        self.container.data = super::tlv::RecordData::Container(children);
        self.container
    }
}

fn blank_container(container_id: Option<u32>, attributes: Option<Record>) -> Record {
    Record::container(
        T_DEFINITION_CONTAINER,
        vec![
            drawing(container_id, None, None, 0x06, attributes),
            Record::container(T_EMPTY, Vec::new()),
            empty_relationships(),
            Record::leaf(T_FLAGS_CONTAINER, vec![0]),
        ],
    )
}

fn read_order(container: &Record) -> Vec<u32> {
    let Some(order) = container.child(T_ORDER) else {
        return Vec::new();
    };
    if order.children().is_some() {
        return Vec::new();
    }
    decode_id_list(&order.value())
        .into_iter()
        .map(|id| id as u32)
        .collect()
}

fn connection(point: Option<Point3>, vertex_id: Option<u32>) -> Result<Record, SkpWriteError> {
    if let Some(vertex_id) = vertex_id {
        let reference = Record::container(
            T_CONNECTION_REF,
            vec![
                Record::leaf(T_CONNECTION_VERTEX, varint(u64::from(vertex_id))),
                Record::leaf(T_CONNECTION_PATH, Vec::new()),
            ],
        );
        Ok(Record::container(
            T_CONNECTION,
            vec![
                Record::leaf(T_CONNECTION_TYPE, u32_bytes(2)),
                Record::leaf(T_CONNECTION_POINT, f64s(&[0.0, 0.0, 0.0])),
                Record::container(T_CONNECTION_REF_A, vec![reference]),
                Record::container(
                    T_CONNECTION_REF_B,
                    vec![Record::container(
                        T_CONNECTION_REF,
                        vec![Record::leaf(T_CONNECTION_PATH, Vec::new())],
                    )],
                ),
            ],
        ))
    } else {
        let point = point.ok_or_else(|| SkpWriteError::new("a free connection needs a point"))?;
        Ok(Record::container(
            T_CONNECTION,
            vec![
                Record::leaf(T_CONNECTION_TYPE, u32_bytes(1)),
                Record::leaf(T_CONNECTION_POINT, f64s(&point)),
                Record::container(
                    T_CONNECTION_REF_A,
                    vec![Record::container(
                        T_CONNECTION_REF,
                        vec![Record::leaf(T_CONNECTION_PATH, Vec::new())],
                    )],
                ),
                Record::container(
                    T_CONNECTION_REF_B,
                    vec![Record::container(
                        T_CONNECTION_REF,
                        vec![Record::leaf(T_CONNECTION_PATH, Vec::new())],
                    )],
                ),
            ],
        ))
    }
}

fn box_corners(bounds: [f64; 6]) -> Vec<Point3> {
    let [min_x, min_y, min_z, max_x, max_y, max_z] = bounds;
    let mut corners = Vec::with_capacity(8);
    for x in [min_x, max_x] {
        for y in [min_y, max_y] {
            for z in [min_z, max_z] {
                corners.push([x, y, z]);
            }
        }
    }
    corners
}

fn transform_point(point: Point3, matrix13: &[f64; 13]) -> Point3 {
    let [x, y, z] = point;
    [
        matrix13[0] * x + matrix13[1] * y + matrix13[2] * z + matrix13[9],
        matrix13[3] * x + matrix13[4] * y + matrix13[5] * z + matrix13[10],
        matrix13[6] * x + matrix13[7] * y + matrix13[8] * z + matrix13[11],
    ]
}
