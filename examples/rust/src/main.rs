use std::error::Error;
use std::path::PathBuf;

use openskp::{export_glb, GlbOptions, ParseOptions, SkpFile};

fn main() -> Result<(), Box<dyn Error>> {
    // Pass a different .skp path as the first argument to inspect another model.
    let input = std::env::args_os().nth(1).map_or_else(
        || PathBuf::from("../web-viewer/samples/chair_and_table.skp"),
        PathBuf::from,
    );
    let output = input.with_extension("glb");

    let file = SkpFile::open(&input)?;
    let model = file.parse(&ParseOptions::default())?;

    println!("SketchUp version: {}", model.version);
    println!("Component definitions: {}", model.definitions.len());
    println!("Tags (layers): {}", model.layers.len());
    println!("Materials: {}", model.materials.len());

    // The root definition's instances are what is placed directly in the model.
    println!("Top-level components:");
    for instance in &model.root().instances {
        let mut name = instance.name.as_str();
        if name.is_empty() {
            if let Some(definition) = instance.ref_idx.and_then(|id| model.definitions.get(&id)) {
                name = &definition.name;
            }
        }
        println!(" - {}", if name.is_empty() { "(unnamed)" } else { name });
    }

    let scene = file.build_scene(&ParseOptions::default())?;
    export_glb(&scene, &output, &GlbOptions::new().with_textures(true))?;
    println!(
        "Wrote {}",
        output.file_name().unwrap_or_default().to_string_lossy()
    );
    Ok(())
}
