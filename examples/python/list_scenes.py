#!/usr/bin/env python3
"""List saved SketchUp scenes and their camera settings."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from openskp import Page, SkpFile


def _scene_data(page: Page) -> dict[str, Any]:
    camera: dict[str, Any] | None = None
    if page.eye is not None:
        camera = {
            "eye": page.eye,
            "target": page.target,
            "up": page.up,
            "projection": "parallel" if page.parallel else "perspective",
        }
        if page.parallel:
            camera["ortho_height"] = page.ortho_height
        else:
            camera["fov"] = page.fov

    return {
        "name": page.name,
        "camera": camera,
        "hidden_tags": page.hidden_layers,
    }


def _format_vector(value: tuple[float, float, float] | None) -> str:
    return str(value) if value is not None else "not saved"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="path to a SketchUp .skp file")
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the scene information as JSON",
    )
    args = parser.parse_args()

    model = SkpFile.open(args.file).parse()
    scenes = [_scene_data(page) for page in model.pages]

    if args.json:
        print(json.dumps(scenes, indent=2))
        return 0

    if not scenes:
        print("No saved scenes.")
        return 0

    for index, scene in enumerate(scenes):
        if index:
            print()
        print(f"Scene: {scene['name']}")
        camera = scene["camera"]
        if camera is None:
            print("  Camera: not saved")
        else:
            print(f"  Eye: {_format_vector(camera['eye'])}")
            print(f"  Target: {_format_vector(camera['target'])}")
            print(f"  Up: {_format_vector(camera['up'])}")
            if camera["projection"] == "parallel":
                print("  Projection: parallel (orthographic)")
                print(f"  Orthographic height: {camera['ortho_height']:g} inches")
            else:
                print("  Projection: perspective")
                print(f"  Field of view: {camera['fov']:g} degrees")
        hidden_tags = scene["hidden_tags"]
        print(f"  Hidden tags: {', '.join(hidden_tags) if hidden_tags else '(none)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
