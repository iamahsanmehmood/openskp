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
