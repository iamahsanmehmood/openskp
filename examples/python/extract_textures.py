#!/usr/bin/env python3
"""
OpenSKP — Extract Textures Example

Extracts every embedded texture image from a SketchUp (.skp) file into an
output directory and prints a summary table with material name, output file
name, pixel dimensions, and real-world tile size in inches.
"""

import argparse
import io
from pathlib import Path

from openskp import SkpFile

try:
    from PIL import Image
except ImportError:
    Image = None


def _get_pixel_size(data: bytes) -> str:
    if Image is None:
        return "unknown"
    try:
        with Image.open(io.BytesIO(data)) as img:
            return f"{img.width}x{img.height}"
    except Exception:
        return "unknown"


def _unique_path(output_dir: Path, filename: str, used: set[str]) -> Path:
    base = Path(filename).name or "texture.png"
    stem = Path(base).stem
    suffix = Path(base).suffix or ".png"
    candidate = base
    counter = 1
    while candidate in used:
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    used.add(candidate)
    return output_dir / candidate


def extract_textures(skp_path: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    skp = SkpFile.open(str(skp_path))
    model = skp.parse()

    used_names: set[str] = set()
    rows: list[tuple[str, str, str, str]] = []

    for mat in model.materials:
        tex = mat.texture
        if tex is None or not tex.data:
            continue

        out_path = _unique_path(output_dir, tex.filename or f"{mat.name}.png", used_names)
        out_path.write_bytes(tex.data)

        pixels = _get_pixel_size(tex.data)
        tile = f"{tex.width:.2f} x {tex.height:.2f} in"
        rows.append((mat.name, out_path.name, pixels, tile))

    if not rows:
        print("No textures found.")
        return

    headers = ("Material", "File", "Pixels", "Tile Size")
    widths = [
        max(len(headers[i]), *(len(r[i]) for r in rows))
        for i in range(4)
    ]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    print(fmt.format(*("-" * w for w in widths)))
    for row in rows:
        print(fmt.format(*row))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract all texture images from a .skp file to a folder."
    )
    parser.add_argument("skp_file", type=Path, help="Path to the input .skp file")
    parser.add_argument("output_dir", type=Path, help="Directory to write textures into")
    args = parser.parse_args()
    extract_textures(args.skp_file, args.output_dir)


if __name__ == "__main__":
    main()
