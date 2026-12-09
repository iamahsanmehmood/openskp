//! Native VFF (SketchUp 2021+) `.skp` writer.
//!
//! The empty VFF document (69-byte file header, `meta/meta.dat`,
//! `material.xml`, `style.xml`, OpenSKP's own minimal placeholder PNG,
//! `model.dat`'s top-level TLV sections, and the deterministic ZIP archive) is
//! constructed in code field by field - no bundled `.skp`, rendered SketchUp
//! thumbnail, or byte blob is shipped or read at run time.
//!
//! ```no_run
//! use openskp::create::FaceOptions;
//! use openskp::create_vff::{create_vff, VffCreateOptions};
//!
//! let mut builder = create_vff(VffCreateOptions::default())?;
//! let red = builder.add_material("Red", &[255, 0, 0], None, &[])?;
//! builder.add_face(
//!     &[[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [100.0, 100.0, 0.0], [0.0, 100.0, 0.0]],
//!     &FaceOptions {
//!         material: Some(red),
//!         ..Default::default()
//!     },
//! )?;
//! builder.save("model.skp")?;
//! # Ok::<(), openskp::create::SkpWriteError>(())
//! ```

pub(crate) mod archive;
pub(crate) mod blank;
pub(crate) mod builder;
pub(crate) mod jpeg;
pub(crate) mod template;
pub(crate) mod tlv;
pub(crate) mod uv;

use crate::create::SkpWriteError;

/// The 32-bit integrity word implied by the embedded ZIP archive in `data`.
pub fn compute_integrity_word(data: &[u8]) -> Result<u32, SkpWriteError> {
    let offset = data
        .windows(4)
        .position(|window| window == archive::ZIP_LOCAL)
        .ok_or_else(|| SkpWriteError::new("not a VFF file: no embedded ZIP archive"))?;
    let entries = archive::read_zip(data, offset).map_err(SkpWriteError::new)?;
    archive::integrity_word(&entries).map_err(SkpWriteError::new)
}

/// The integrity word stored in `data`'s 13-byte VFF header block.
pub fn read_stored_integrity_word(data: &[u8]) -> Result<u32, SkpWriteError> {
    archive::stored_integrity_word(data).map_err(SkpWriteError::new)
}

/// Whether `data`'s stored header word matches the archive it describes.
pub fn check_integrity(data: &[u8]) -> Result<bool, SkpWriteError> {
    archive::verify_integrity(data).map_err(SkpWriteError::new)
}

pub use blank::{build_blank_vff, BlankDocumentVff};
pub use builder::{
    create_vff, create_vff_with_template, ComponentDefinitionBuilder, CurveHandle,
    DefinitionHandle, NestedGroupBuilder, VffArcOptions, VffBuilder, VffCameraOptions,
    VffCircleOptions, VffComponentDefinitionBuilder, VffCreateOptions, VffCurveOptions,
    VffDimensionOptions, VffSceneOptions, VffSectionPlaneOptions, VffTemplate, VffTextureOptions,
};
