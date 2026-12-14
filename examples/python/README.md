# Python examples

## Load a dataset in pandas and PyTorch

`dataset_loading.py` runs the [dataset builder](../../docs/DATASET.md) on four
`.skp` files from this repository, counts faces per tag and materials per model
with pandas, and wraps the records in a PyTorch `Dataset` that returns one
model's vertices, triangles and per-triangle tag and material labels.

Requirements: openskp 1.8.0 or newer, `pandas`, `pyarrow` (for
`models.parquet`) and `torch`.

```bash
pip install "openskp>=1.8.0" pandas pyarrow torch
python examples/python/dataset_loading.py             # temporary dataset
python examples/python/dataset_loading.py ./dataset   # keep the dataset
```

The folder you pass must not exist yet or must be empty: the builder overwrites
files there and deletes `arrays/*.npz` files it did not write, so the example
refuses a non-empty folder.

On Linux, `pip install torch` can pull in large GPU packages. For the CPU-only
build, install it first with
`pip install torch --index-url https://download.pytorch.org/whl/cpu`.

Run it from a clone of the repository, since it reads the sample files there.

## Generate and explore a synthetic dataset

`synthetic_dataset.py` writes varied parametric `.skp` models across four
categories (`box`, `stairs`, `frame`, and `room`) in classic and 2021+ VFF
formats using OpenSKP's writer, along with `labels.csv` and `manifest.jsonl`
containing categories, deterministic train/val/test splits, generative
parameters, and analytical closed-solid volumes. The
`expected_solid_volume_cu_in` label is the sum of each solid instance's volume
(matching `openskp.quantities()`), not the volume of their geometric union: in
`frame` models the diagonal braces end inside the columns and beams, so that
overlap is counted twice.

```bash
python examples/python/synthetic_dataset.py --out /tmp/openskp-synthetic --count 200 --seed 42
```

Generated `.skp` files should stay out of git (pass a temporary or ignored
folder). `synthetic_dataset.ipynb` generates the dataset into a temporary
directory by default and loads it with `openskp.quantities`,
`openskp.build_face_graph`, and `openskp.sample_point_cloud`.

`build_face_graph` and `sample_point_cloud` require the release after `1.9.0`.
Until that release is published, install from a clone of this repository by
running the following from the repository root:

```bash
pip install ./packages/python jupyter
cd examples/python
jupyter notebook synthetic_dataset.ipynb
```
