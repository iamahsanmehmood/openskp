//! OpenSKP — pure Rust port of the OpenSKP SketchUp (.skp) toolkit.
//!
//! No external dependencies. The package began as a port of the C++ one; its
//! reference is now the Python package, except for the classic writer, which is
//! checked byte for byte against C++.
//!
//! ```no_run
//! use openskp::{ParseOptions, SkpFile};
//!
//! let model = SkpFile::open("building.skp")?.parse(&ParseOptions::default())?;
//! println!("{} {} definitions", model.version, model.definitions.len());
//! # Ok::<(), Box<dyn std::error::Error>>(())
//! ```

pub mod codegen;
pub mod create;
pub mod create_vff;
pub mod dae_export;
pub mod dxf_export;
pub mod edit;
pub mod errors;
pub mod fragments;
pub mod glb;
pub mod ifc_export;
pub mod instanced_glb;
pub mod instanced_scene;
pub mod json_export;
pub mod kmz_export;
pub mod model;
pub mod obj_export;
pub mod observability;
pub mod parser;
pub mod ply_export;
pub mod scene;
pub mod stl_export;
pub mod transforms;

mod json_writer;
pub mod triangulator;
pub mod usd_export;

/// Raw DEFLATE / zlib compressor (no external crates).
pub mod deflate;
/// Raw DEFLATE / zlib decompressor (miniz `tinfl` / `mz_uncompress` replacement).
pub mod inflate;
/// In-memory ZIP reader (miniz `mz_zip_reader_*` replacement).
pub mod zip;
// Minimal FlatBuffers builder/reader (flatbuffers library replacement);
// documented by its own inner docs.
pub mod flatbuffers;

pub(crate) mod curves;
pub(crate) mod earcut;
pub(crate) mod face_groups;
pub(crate) mod glb_textures;
pub(crate) mod instanced_scene_build;
pub(crate) mod internal;
pub(crate) mod legacy;
pub(crate) mod purge;
pub(crate) mod scene_build;

#[cfg(test)]
extern crate self as openskp;
#[cfg(test)]
mod unit_tests;

pub use codegen::to_rust_code;
pub use dae_export::{
    dae_ncname, dae_xml_attr, dae_xml_text, export_dae, to_dae, BoxedPrimitiveFilter, DaeDocument,
    DaeOptions, PrimitiveFilter,
};
pub use dxf_export::{export_dxf, to_dxf, DxfError};
pub use edit::{open_existing, OpenExistingError, OpenExistingResult};
pub use errors::SkpParseError;
pub use fragments::{
    export_fragments, export_fragments_with_options, from_fragments, from_fragments_with_options,
    read_fragments, read_fragments_with_options, to_fragments, to_fragments_with_options,
    FragmentsError, FragmentsExportOptions,
};
pub use glb::{export_glb, to_glb, DecodedRgbaImage, GlbError, GlbOptions, GlbResult, ImageCodec};
pub use ifc_export::{
    classify_element, export_ifc, generate_ifc_guid, to_ifc, to_ifc_with_path_classifier,
    IfcClassifier, IfcError, IfcPathClassifier, METRES_TO_MM,
};
pub use instanced_glb::{export_instanced_glb, to_instanced_glb, InstancedGlbOptions};
pub use instanced_scene::{
    InstancedCurveResource, InstancedMeshResource, InstancedNode, InstancedScene, LocalCurve,
    LocalPrimitive, SceneBounds,
};
pub use json_export::{export_json, to_json, to_json_string, JsonKind, JsonValue};
pub use kmz_export::{
    default_kmz_include, export_kmz, is_kmz_location_tag, location_from_attributes,
    location_from_model, to_kml, to_kmz_bytes, GeoLocation, KmlOptions, KmzError, KmzOptions,
    ALTITUDE_MODES,
};
pub use model::{
    loose_edge_runs, stringify_attr_dict, stringify_attr_dictionaries, ArcCurve, AttributeKind,
    ByteBuffer, CoEdge, Color3, Color4, ConstructionLine, ConstructionPoint, Definition, Dimension,
    Edge, EntityId, Face, Instance, Layer, LooseEdgeRun, Material, OrderedAttributeDict,
    OrderedAttributeDictList, Page, ParsedAttrDict, ParsedAttrDictionaries, ParsedAttribute,
    SectionPlane, SkpModel, StringDictionaries, Style, StyleItem, StyleWatermark, TextEntity,
    Texture, Vec3, Vertex, ViewCamera, METRES_TO_INCHES, PAGE_USE_AXES, PAGE_USE_CAMERA,
    PAGE_USE_HIDDEN, PAGE_USE_HIDDEN_GEOMETRY, PAGE_USE_HIDDEN_LAYERS, PAGE_USE_HIDDEN_OBJECTS,
    PAGE_USE_RENDERING_OPTIONS, PAGE_USE_SECTION_PLANES, PAGE_USE_SHADOW_INFO,
};
pub use obj_export::{export_obj, to_mtl, to_obj};
pub use observability::{
    stage_name, LogLevel, ParseOptions, ParseProgress, ParseStage, PROGRESS_INTERVAL,
};
pub use parser::{
    build_instanced_scene, build_scene, parse_skp, parse_skp_streaming, ModelHeader, SkpFile,
    SkpVisitor,
};
pub use ply_export::{export_ply, to_ply_ascii, to_ply_binary};
pub use purge::{
    purge, purge_check, purge_check_file, purge_file, PurgeCheck, PurgeError, PurgeOptions,
    PurgeResult,
};
pub use scene::{
    world_positions, CurveArc, CurveSetMetadata, GlbPrimitive, GltfMaterial, InstanceNode,
    MeshMetadata, PbrMetallicRoughness, Scene, SceneTexture, MESH_ORIGIN_THRESHOLD_M,
};
pub use stl_export::{export_stl, to_stl_ascii, to_stl_binary};
pub use transforms::{compute_face_uv, face_uv_basis, instance_matrix_to_4x4};
pub use triangulator::{compute_face_normal, triangulate_face_3d};

pub use create::{
    create, create_with_model_attributes, ArcOptions, AttributeDict, AttributeValue, CircleOptions,
    ComponentDefinitionBuilder, DefinitionHandle, DefinitionOptions, DimensionOptions,
    DocumentOptions, FaceOptions, GroupInstanceOptions, GroupOptions, GuideOptions, ImageOptions,
    InstanceOptions, LayerOptions, MaterialOptions, PolylineOptions, SceneOptions,
    SectionPlaneOptions, SkpBuilder, SkpWriteError, TextOptions, TextureMaterialOptions,
};
pub use usd_export::{
    export_usd, export_usd_instanced, to_usda, to_usda_instanced, UsdDocument, UsdError, UsdOptions,
};
