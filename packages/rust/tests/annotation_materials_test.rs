// The material painted on a text label or a dimension, which gives it its color in SketchUp.
//
// Fixtures annotation_colors_2018.skp and annotation_colors_2027.skp: one model built in SketchUp
// 2027 through its Ruby API and saved in the SketchUp 2018 (classic) and the current format. At
// the root: a rectangle, the labels "red label" (material "Label Red", 218, 0, 0) and "plain
// label", and two dimensions, the first with the material "Dimension Green" (14, 137, 30).
// SketchUp gives the label and the dimension that were not painted a material of their own,
// named "*", with its default annotation color (63, 63, 63). No private content.
mod common;

use common::fixture;
use openskp::create::create;
use openskp::{EntityId, Material, ParseOptions, SkpFile, SkpModel};

fn material(model: &SkpModel, id: Option<EntityId>) -> Option<&Material> {
    let id = id?;
    model
        .materials
        .iter()
        .find(|candidate| candidate.id == Some(id))
}

#[test]
fn reads_the_material_of_labels_and_dimensions_in_both_formats() {
    for name in ["annotation_colors_2018.skp", "annotation_colors_2027.skp"] {
        let model = SkpFile::open(fixture(name))
            .unwrap()
            .parse(&ParseOptions::default())
            .unwrap();
        let root = model.root();

        assert_eq!(root.texts.len(), 2, "{name}");
        assert_eq!(root.texts[0].text, "red label", "{name}");
        let red = material(&model, root.texts[0].material_id).expect(name);
        assert_eq!(
            model.material_by_id(root.texts[0].material_id.unwrap()),
            Some(red),
            "{name}"
        );
        assert_eq!(red.name, "Label Red", "{name}");
        assert_eq!(red.color, [218, 0, 0, 255], "{name}");
        assert_eq!(root.texts[1].text, "plain label", "{name}");
        let plain = material(&model, root.texts[1].material_id).expect(name);
        assert_eq!(
            model.material_by_id(root.texts[1].material_id.unwrap()),
            Some(plain),
            "{name}"
        );
        assert_eq!(plain.name, "*", "{name}");
        assert_eq!(plain.color, [63, 63, 63, 255], "{name}");

        assert_eq!(root.dimensions.len(), 2, "{name}");
        let green = material(&model, root.dimensions[0].material_id).expect(name);
        assert_eq!(
            model.material_by_id(root.dimensions[0].material_id.unwrap()),
            Some(green),
            "{name}"
        );
        assert_eq!(green.name, "Dimension Green", "{name}");
        assert_eq!(green.color, [14, 137, 30, 255], "{name}");
        let unpainted = material(&model, root.dimensions[1].material_id).expect(name);
        assert_eq!(
            model.material_by_id(root.dimensions[1].material_id.unwrap()),
            Some(unpainted),
            "{name}"
        );
        assert_eq!(unpainted.name, "*", "{name}");
        assert_eq!(unpainted.color, [63, 63, 63, 255], "{name}");

        if !model.dimensions.is_empty() {
            assert_eq!(model.dimensions.len(), 2, "{name}");
            assert_eq!(
                model.dimensions[0].material_id, root.dimensions[0].material_id,
                "{name}"
            );
            assert_eq!(
                model.dimensions[1].material_id, root.dimensions[1].material_id,
                "{name}"
            );
        }
    }
}

#[test]
fn leaves_material_id_unset_when_unpainted() {
    let mut builder = create();
    builder
        .add_text("Note", [0.0, 0.0, 0.0], [5.0, 5.0, 0.0])
        .unwrap();
    builder
        .add_dimension_with_offset_vector([0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 3.0, 0.0])
        .unwrap();
    let model = SkpFile::from_buffer(builder.to_bytes().unwrap())
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(model.root().texts.len(), 1);
    assert_eq!(model.root().texts[0].material_id, None);
    assert_eq!(model.root().dimensions.len(), 1);
    assert_eq!(model.root().dimensions[0].material_id, None);
}
