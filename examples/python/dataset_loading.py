#!/usr/bin/env python3
"""Load the output of OpenSKP's dataset builder in pandas and PyTorch.

Usage: python examples/python/dataset_loading.py [out_dir]

Builds a small dataset from four .skp files in this repository, prints faces per
tag and materials per model with pandas, then wraps the records in a PyTorch
Dataset and shows one item. With no out_dir, the dataset is written to a
temporary folder and deleted at the end. out_dir must not exist yet or must be
empty, because the builder overwrites files there and removes unmatched
arrays/*.npz.

Needs: pip install "openskp>=1.8.0" pandas pyarrow torch
Fields and arrays are described in docs/DATASET.md.
"""

import argparse
import shutil
import tempfile
from pathlib import Path

import numpy as np
import openskp
import pandas as pd
import torch
from torch.utils.data import Dataset


REPO = Path(__file__).resolve().parents[2]
MODELS = (
    "examples/web-viewer/samples/chair_and_table.skp",
    "examples/web-viewer/samples/modern_house.skp",
    "packages/python/tests/fixtures/Untitled.skp",
    "packages/python/tests/fixtures/instance_textured_paint_2021.skp",
)


def build_dataset(out_dir):
    """Copy the chosen models into one folder and run the dataset builder."""
    with tempfile.TemporaryDirectory() as source:
        for model in MODELS:
            shutil.copy(REPO / model, source)
        summary = openskp.dataset.build(source, out_dir, workers=1, parquet=True)
    if summary.failed_count:
        raise RuntimeError(summary.format_text())


def faces_per_tag(records, out_dir):
    """One row per SketchUp face, counted by model and tag."""
    rows = []
    for record in records.itertuples():
        with np.load(out_dir / record.arrays_path, allow_pickle=False) as arrays:
            # face_tag holds indices into this model's own labels.tags.
            tags = np.asarray(record.labels["tags"])[arrays["face_tag"]]
        rows.append(pd.DataFrame({"source_file": record.source_file, "tag": tags}))
    return pd.concat(rows).value_counts().sort_index()


def materials_per_model(records, out_dir):
    """Count each model's materials, and those used on the front of a face."""
    rows = []
    for record in records.itertuples():
        with np.load(out_dir / record.arrays_path, allow_pickle=False) as arrays:
            used = np.unique(arrays["face_material"])
        rows.append({
            "source_file": record.source_file,
            "materials": len(record.labels["materials"]),
            "used_on_faces": int((used >= 0).sum()),  # -1 means unpainted
            "faces": record.mesh["face_count"],
            "painted_faces": record.mesh["painted_face_count"],
        })
    return pd.DataFrame(rows).set_index("source_file")


class SkpMeshDataset(Dataset):
    """One model per item: its triangle mesh with tag and material labels.

    "faces" are triangles. The labels are stored per SketchUp face, so they are
    spread over the triangles with triangle_face_index. Label values index the
    model's own "tag_names" and "material_names" (material -1 is unpainted):
    map them to a shared vocabulary before training across models.
    """

    def __init__(self, out_dir):
        self.out_dir = Path(out_dir)
        self.records = pd.read_parquet(self.out_dir / "models.parquet")

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        record = self.records.iloc[index]
        path = self.out_dir / record["arrays_path"]
        with np.load(path, allow_pickle=False) as arrays:
            face_of_triangle = arrays["triangle_face_index"]
            return {
                "source_file": record["source_file"],
                "vertices": torch.from_numpy(arrays["vertices"]),
                "faces": torch.from_numpy(arrays["triangles"]).long(),
                "face_tag": torch.from_numpy(
                    arrays["face_tag"][face_of_triangle]).long(),
                "face_material": torch.from_numpy(
                    arrays["face_material"][face_of_triangle]).long(),
                "tag_names": list(record["labels"]["tags"]),
                "material_names": list(record["labels"]["materials"]),
            }


def report(out_dir):
    build_dataset(out_dir)
    records = pd.read_parquet(out_dir / "models.parquet")
    print(f"{len(records)} models\n")
    print("Faces per tag:")
    print(faces_per_tag(records, out_dir).to_string())
    print("\nMaterials per model:")
    print(materials_per_model(records, out_dir).T.to_string())

    dataset = SkpMeshDataset(out_dir)
    index = records["source_file"].tolist().index("chair_and_table.skp")
    item = dataset[index]
    print(f"\nPyTorch dataset: {len(dataset)} items. Item {index}:")
    for name, value in item.items():
        if isinstance(value, torch.Tensor):
            print(f"  {name}: shape {tuple(value.shape)}, {value.dtype}")
        else:
            print(f"  {name}: {value}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out_dir", nargs="?", type=Path,
                        help="keep the dataset here (new or empty folder)")
    args = parser.parse_args()
    if args.out_dir and args.out_dir.exists() and (
            not args.out_dir.is_dir() or any(args.out_dir.iterdir())):
        parser.error(f"{args.out_dir} is not an empty directory; "
                     "pass a new or empty folder")
    if args.out_dir:
        report(args.out_dir)
    else:
        with tempfile.TemporaryDirectory() as out_dir:
            report(Path(out_dir))


if __name__ == "__main__":
    main()
