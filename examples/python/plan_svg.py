#!/usr/bin/env python3
"""Write a top-down SVG plan of a SketchUp model, one colour per tag (layer).

Usage: python examples/python/plan_svg.py model.skp plan.svg

Faces are drawn from the lowest to the highest, so the top surfaces show.
Tags that are hidden in the model are left out.
"""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from openskp import SkpFile
from openskp.scene import world_positions


PAGE_WIDTH, PAGE_HEIGHT, MARGIN, LEGEND_ROW = 800, 600, 20, 20
COLOURS = ("#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#b07aa1",
           "#76b7b2", "#edc948", "#9c755f", "#ff9da7", "#bab0ac")


def plane_key(tag, corners):
    """Group triangles that share a tag and a plane; None if seen edge-on."""
    normal = np.cross(corners[1] - corners[0], corners[2] - corners[0])
    length = np.linalg.norm(normal)
    # Y is up, so a vertical face has no area seen from above.
    if length == 0 or abs(normal[1]) / length < 1e-6:
        return None
    normal /= length if normal[1] > 0 else -length
    return (tag, *np.round(normal, 3), round(float(normal @ corners[0]), 3))


def plan_svg(scene):
    """Return the SVG text of a Scene seen from above."""
    faces = defaultdict(dict)  # plane -> {corner set: triangle}
    for primitive in scene.glb_primitives:
        tag = scene.mesh_index[primitive.geom_name].layer
        if scene.layer_hidden.get(tag):
            continue
        points = np.reshape(world_positions(primitive), (-1, 3))
        for triangle in np.reshape(primitive.indices, (-1, 3)):
            corners = points[triangle]
            key = plane_key(tag, corners)
            if key is not None:
                # The front and back of a face can be two copies: keep one.
                faces[key][frozenset(map(tuple, corners.round(4)))] = corners
    if not faces:
        raise ValueError("Nothing to draw: no visible faces seen from above")

    # Positions are metres with Y up. The page's x is the model's X, and the
    # page's y (downwards) is glTF's Z, so SketchUp's +Y points up the page.
    every = np.concatenate([c for f in faces.values() for c in f.values()])[:, [0, 2]]
    low, high = every.min(axis=0), every.max(axis=0)
    room = np.array([PAGE_WIDTH, PAGE_HEIGHT]) - 2 * MARGIN
    # One scale for both axes keeps the proportions.
    scale = min(room / np.maximum(high - low, 1e-9))
    offset = MARGIN + (room - (high - low) * scale) / 2

    tags = sorted({key[0] for key in faces})
    colours = {tag: COLOURS[i % len(COLOURS)] for i, tag in enumerate(tags)}
    height = PAGE_HEIGHT + LEGEND_ROW * len(tags) + MARGIN
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_WIDTH}" '
        f'height="{height}" viewBox="0 0 {PAGE_WIDTH} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
    ]

    def mean_height(item):
        return np.mean([c[:, 1].mean() for c in item[1].values()])

    for key, triangles in sorted(faces.items(), key=mean_height):
        fill, outline = [], Counter()
        for corners in triangles.values():
            page = (corners[:, [0, 2]] - low) * scale + offset
            a, b, c = (f"{x:.1f},{y:.1f}" for x, y in page)
            fill.append(f"M{a} {b} {c}Z")
            outline.update(tuple(sorted(edge)) for edge in ((a, b), (b, c), (c, a)))
        colour = colours[key[0]]
        # The thin stroke in the fill colour hides seams between triangles.
        lines.append(f'<path d="{"".join(fill)}" fill="{colour}" '
                     f'stroke="{colour}" stroke-width="0.5"/>')
        # An edge used by only one triangle is on the border of the surface.
        border = "".join(f"M{a} {b}" for (a, b), used in outline.items() if used == 1)
        lines.append(f'<path d="{border}" fill="none" stroke="#222" '
                     'stroke-width="1" stroke-linecap="round"/>')

    for row, tag in enumerate(tags):
        y = PAGE_HEIGHT + LEGEND_ROW * row
        lines.append(f'<rect x="{MARGIN}" y="{y}" width="12" height="12" '
                     f'fill="{colours[tag]}"/>')
        lines.append(f'<text x="{MARGIN + 18}" y="{y + 11}" font-family="sans-serif" '
                     f'font-size="13">{escape(tag)}</text>')
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="path to a SketchUp .skp file")
    parser.add_argument("output", type=Path, help="path of the SVG to write")
    args = parser.parse_args()

    svg = plan_svg(SkpFile.open(args.model).build_scene())
    args.output.write_text(svg, encoding="utf-8")
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
