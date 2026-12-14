#!/usr/bin/env python3
"""Generate a small synthetic SketchUp (.skp) dataset with OpenSKP's writer.

Writes varied parametric models across four categories — boxes, stairs, frames,
and rooms — together with ``labels.csv`` and ``manifest.jsonl`` describing each
model's category, split, format, generative parameters, and analytical solid
volume. The ``expected_solid_volume_cu_in`` label is the sum of each closed
solid instance's volume (matching ``openskp.quantities()``), not the volume of
the geometric union; in ``frame`` models the diagonal braces end inside the
columns and beams, so that overlap is counted twice.

Usage:
    python examples/python/synthetic_dataset.py --out ./synthetic_data
    python examples/python/synthetic_dataset.py --out ./synthetic_data --count 200 --seed 42
    python examples/python/synthetic_dataset.py --out ./synthetic_data --format mixed

Keep generated files out of git: pass an output folder outside the repository
or a git-ignored path. The directory must not exist yet or must be empty unless
``--overwrite`` is passed.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openskp

CATEGORIES: tuple[str, ...] = ("box", "stairs", "frame", "room")
FORMATS: tuple[str, ...] = ("classic", "vff", "mixed")

_MATERIAL_PALETTE: dict[str, tuple[int, int, int, float]] = {
    "Oak": (168, 121, 74, 1.0),
    "Pine": (209, 174, 122, 1.0),
    "Walnut": (104, 71, 49, 1.0),
    "Concrete": (158, 160, 158, 1.0),
    "Steel": (92, 102, 114, 1.0),
    "PaintedSteel": (58, 92, 126, 1.0),
    "Brick": (162, 82, 62, 1.0),
    "Plaster": (232, 228, 218, 1.0),
    "Aluminum": (196, 202, 208, 1.0),
    "Glass": (160, 210, 232, 0.35),
}

LABEL_COLUMNS: tuple[str, ...] = (
    "model_id",
    "path",
    "category",
    "split",
    "format",
    "seed",
    "expected_solid_volume_cu_in",
    "expected_solid_instances",
    "expected_non_solid_instances",
    "materials",
    "tags",
    "parameters_json",
)


@dataclass(frozen=True)
class ModelRecord:
    """Metadata and ground-truth labels for one generated synthetic model."""

    model_id: str
    path: str
    category: str
    split: str
    format: str
    seed: int
    expected_solid_volume_cu_in: float
    expected_solid_instances: int
    expected_non_solid_instances: int
    materials: tuple[str, ...]
    tags: tuple[str, ...]
    parameters: dict[str, Any]

    def to_csv_row(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "path": self.path,
            "category": self.category,
            "split": self.split,
            "format": self.format,
            "seed": self.seed,
            "expected_solid_volume_cu_in": f"{self.expected_solid_volume_cu_in:.6f}",
            "expected_solid_instances": self.expected_solid_instances,
            "expected_non_solid_instances": self.expected_non_solid_instances,
            "materials": ";".join(self.materials),
            "tags": ";".join(self.tags),
            "parameters_json": json.dumps(self.parameters, sort_keys=True),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "path": self.path,
            "category": self.category,
            "split": self.split,
            "format": self.format,
            "seed": self.seed,
            "expected_solid_volume_cu_in": round(self.expected_solid_volume_cu_in, 6),
            "expected_solid_instances": self.expected_solid_instances,
            "expected_non_solid_instances": self.expected_non_solid_instances,
            "materials": list(self.materials),
            "tags": list(self.tags),
            "parameters": self.parameters,
        }


# ── Closed solid geometry helpers (inches, Z-up, outward normals) ─────────


def _new_builder(fmt: str):
    if fmt == "classic":
        return openskp.create()
    if fmt == "vff":
        return openskp.create_vff()
    raise ValueError(f"unsupported model format {fmt!r}; expected 'classic' or 'vff'")


def _add_named_material(builder, name: str):
    r, g, b, opacity = _MATERIAL_PALETTE[name]
    if opacity < 1.0:
        return builder.add_material(name, (r, g, b), opacity=opacity)
    return builder.add_material(name, (r, g, b))


def _add_cuboid(
    target,
    dx: float,
    dy: float,
    dz: float,
    material,
    *,
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> float:
    """Add an outward-oriented closed rectangular box and return its volume."""
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + dx, y0 + dy, z0 + dz
    corners = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = (
        (3, 2, 1, 0),  # Bottom (-Z)
        (4, 5, 6, 7),  # Top (+Z)
        (0, 1, 5, 4),  # Front (-Y)
        (1, 2, 6, 5),  # Right (+X)
        (2, 3, 7, 6),  # Back (+Y)
        (3, 0, 4, 7),  # Left (-X)
    )
    for idxs in faces:
        target.add_face(
            [corners[i] for i in idxs], material=material, back_material=material
        )
    return dx * dy * dz


def _polygon_area_2d(pts: list[tuple[float, float]]) -> float:
    area2 = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area2 += x1 * y2 - x2 * y1
    return 0.5 * area2


def _add_prism_x(
    target,
    profile_yz: list[tuple[float, float]],
    thickness_x: float,
    material,
    *,
    soft_side_edges: bool = False,
) -> float:
    """Extrude a CCW (y, z) polygon along +X and return its exact volume."""
    inner = [(0.0, y, z) for y, z in profile_yz]
    outer = [(thickness_x, y, z) for y, z in profile_yz]
    target.add_face(list(reversed(inner)), material=material, back_material=material)
    target.add_face(outer, material=material, back_material=material)
    n = len(profile_yz)
    for i in range(n):
        j = (i + 1) % n
        target.add_face(
            [inner[i], inner[j], outer[j], outer[i]],
            material=material,
            back_material=material,
            soft_edges=soft_side_edges,
            smooth_edges=soft_side_edges,
        )
    return abs(_polygon_area_2d(profile_yz)) * thickness_x


def _add_skew_bar_xz(
    target,
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    width_y: float,
    thickness_xz: float,
    material,
) -> float:
    """Add a closed 6-face rectangular brace between two points in an XZ plane."""
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    dz = p1[2] - p0[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    ux, uy, uz = dx / length, dy / length, dz / length
    # Right-handed frame (u, v, w) with v = +Y and w = u x v = (-uz, 0, ux)
    vx, vy, vz = 0.0, 1.0, 0.0
    wx, wy, wz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    hw = 0.5 * width_y
    ht = 0.5 * thickness_xz

    def pt(
        base: tuple[float, float, float], sv: float, sw: float
    ) -> tuple[float, float, float]:
        return (
            base[0] + sv * hw * vx + sw * ht * wx,
            base[1] + sv * hw * vy + sw * ht * wy,
            base[2] + sv * hw * vz + sw * ht * wz,
        )

    c = [
        pt(p0, -1.0, -1.0),  # 0
        pt(p0, +1.0, -1.0),  # 1
        pt(p0, +1.0, +1.0),  # 2
        pt(p0, -1.0, +1.0),  # 3
        pt(p1, -1.0, -1.0),  # 4
        pt(p1, +1.0, -1.0),  # 5
        pt(p1, +1.0, +1.0),  # 6
        pt(p1, -1.0, +1.0),  # 7
    ]
    # Outward normals verified against right-handed (u, v, w):
    # c0..3 at p0 (-u), c4..7 at p1 (+u)
    faces = (
        (0, 3, 2, 1),  # Start cap (-u)
        (4, 5, 6, 7),  # End cap (+u)
        (0, 1, 5, 4),  # -w face
        (1, 2, 6, 5),  # +v face
        (2, 3, 7, 6),  # +w face
        (3, 0, 4, 7),  # -v face
    )
    for idxs in faces:
        target.add_face([c[i] for i in idxs], material=material, back_material=material)
    return length * width_y * thickness_xz


# ── Four parametric category builders ─────────────────────────────────────


def build_box_model(
    rng: random.Random, *, fmt: str = "classic"
) -> tuple[Any, dict[str, Any]]:
    """Build a varied solid box/crate/pedestal model with optional plinth and lid."""
    width = round(rng.uniform(18.0, 72.0), 2)
    depth = round(rng.uniform(16.0, 48.0), 2)
    height = round(rng.uniform(14.0, 60.0), 2)
    has_plinth = rng.random() < 0.65
    plinth_h = round(rng.uniform(3.0, 6.0), 2) if has_plinth else 0.0
    plinth_inset = round(rng.uniform(1.0, 2.5), 2) if has_plinth else 0.0
    lid_style = rng.choice(("none", "flat", "beveled"))
    lid_h = round(rng.uniform(2.0, 5.0), 2) if lid_style != "none" else 0.0
    bevel = (
        round(min(depth * 0.2, rng.uniform(1.5, 4.0)), 2)
        if lid_style == "beveled"
        else 0.0
    )

    body_mat_name = rng.choice(
        ("Oak", "Pine", "Walnut", "Concrete", "PaintedSteel", "Brick")
    )
    trim_mat_name = rng.choice(("Steel", "Aluminum", "Walnut", "Oak"))

    builder = _new_builder(fmt)
    body_mat = _add_named_material(builder, body_mat_name)
    mats = [body_mat_name]
    if trim_mat_name != body_mat_name:
        trim_mat = _add_named_material(builder, trim_mat_name)
        mats.append(trim_mat_name)
    else:
        trim_mat = body_mat

    tag_structure = builder.add_layer("Structure")
    tags = ["Structure"]
    tag_base = builder.add_layer("Base") if has_plinth else None
    if has_plinth:
        tags.append("Base")
    tag_trim = builder.add_layer("Trim") if lid_style != "none" else None
    if lid_style != "none":
        tags.append("Trim")

    solid_vol = 0.0
    solid_instances = 0

    with builder.add_component_definition("Box Body") as body:
        body_vol = _add_cuboid(body, width, depth, height, body_mat)

    plinth = None
    plinth_vol = 0.0
    if has_plinth:
        pw = width - 2.0 * plinth_inset
        pd = depth - 2.0 * plinth_inset
        with builder.add_component_definition("Plinth") as plinth:
            plinth_vol = _add_cuboid(plinth, pw, pd, plinth_h, trim_mat)

    lid = None
    lid_vol = 0.0
    overhang = 1.0
    if lid_style != "none":
        lid_w = width + 2.0 * overhang
        lid_d = depth + 2.0 * overhang
        with builder.add_component_definition("Lid") as lid:
            if lid_style == "flat":
                lid_vol = _add_cuboid(lid, lid_w, lid_d, lid_h, trim_mat)
            else:
                profile = [
                    (0.0, 0.0),
                    (lid_d, 0.0),
                    (lid_d - bevel, lid_h),
                    (bevel, lid_h),
                ]
                lid_vol = _add_prism_x(lid, profile, lid_w, trim_mat)

    builder.add_instance(
        body,
        name="Box Body",
        translation=(0.0, 0.0, plinth_h),
        layer=tag_structure,
    )
    solid_vol += body_vol
    solid_instances += 1

    if plinth is not None:
        builder.add_instance(
            plinth,
            name="Plinth",
            translation=(plinth_inset, plinth_inset, 0.0),
            layer=tag_base,
        )
        solid_vol += plinth_vol
        solid_instances += 1

    if lid is not None:
        builder.add_instance(
            lid,
            name="Lid",
            translation=(-overhang, -overhang, plinth_h + height),
            layer=tag_trim,
        )
        solid_vol += lid_vol
        solid_instances += 1

    meta = {
        "expected_solid_volume_cu_in": solid_vol,
        "expected_solid_instances": solid_instances,
        "expected_non_solid_instances": 0,
        "materials": tuple(sorted(set(mats))),
        "tags": tuple(sorted(set(tags))),
        "parameters": {
            "width_in": width,
            "depth_in": depth,
            "height_in": height,
            "has_plinth": has_plinth,
            "plinth_height_in": plinth_h,
            "lid_style": lid_style,
            "lid_height_in": lid_h,
        },
    }
    return builder, meta


def build_stairs_model(
    rng: random.Random, *, fmt: str = "classic"
) -> tuple[Any, dict[str, Any]]:
    """Build a varied parametric straight staircase with optional top landing."""
    steps = rng.randint(4, 12)
    riser = round(rng.uniform(6.5, 8.2), 2)
    rise = round(riser * steps, 2)
    run = round(rng.uniform(9.5, 12.0), 2)
    width = round(rng.uniform(30.0, 48.0), 2)
    thickness = round(rng.uniform(1.25, 2.25), 2)
    has_landing = rng.random() < 0.5
    landing_depth = round(rng.uniform(24.0, 42.0), 2) if has_landing else 0.0
    length = steps * run

    tread_mat_name = rng.choice(("Oak", "Pine", "Walnut", "Concrete"))
    stringer_mat_name = rng.choice(("Steel", "PaintedSteel", "Oak", "Walnut"))

    builder = _new_builder(fmt)
    tread_mat = _add_named_material(builder, tread_mat_name)
    mats = [tread_mat_name]
    if stringer_mat_name != tread_mat_name:
        stringer_mat = _add_named_material(builder, stringer_mat_name)
        mats.append(stringer_mat_name)
    else:
        stringer_mat = tread_mat

    tag_steps = builder.add_layer("Steps")
    tag_stringers = builder.add_layer("Stringers")
    tags = ["Steps", "Stringers"]
    tag_landing = builder.add_layer("Landing") if has_landing else None
    if has_landing:
        tags.append("Landing")

    tread_width = width - 2.0 * thickness
    with builder.add_component_definition("Step") as step_def:
        step_vol = _add_cuboid(step_def, tread_width, run, thickness, tread_mat)

    profile = [
        (0.0, 0.0),
        (thickness * run / riser, 0.0),
        (length, rise - thickness),
        (length, rise),
        (length - run, rise),
        (0.0, riser),
    ]
    with builder.add_component_definition("Stringer") as stringer_def:
        stringer_vol = _add_prism_x(stringer_def, profile, thickness, stringer_mat)

    landing_def = None
    landing_vol = 0.0
    if has_landing:
        with builder.add_component_definition("Landing") as landing_def:
            landing_vol = _add_cuboid(
                landing_def, width, landing_depth, thickness * 1.5, tread_mat
            )

    builder.add_instance(stringer_def, name="Left Stringer", layer=tag_stringers)
    builder.add_instance(
        stringer_def,
        name="Right Stringer",
        translation=(width - thickness, 0.0, 0.0),
        layer=tag_stringers,
    )
    for idx in range(steps):
        builder.add_instance(
            step_def,
            name=f"Step {idx + 1}",
            translation=(thickness, idx * run, (idx + 1) * riser - thickness),
            layer=tag_steps,
        )

    solid_vol = 2.0 * stringer_vol + steps * step_vol
    solid_instances = 2 + steps

    if landing_def is not None:
        builder.add_instance(
            landing_def,
            name="Top Landing",
            translation=(0.0, length, rise - thickness * 1.5),
            layer=tag_landing,
        )
        solid_vol += landing_vol
        solid_instances += 1

    meta = {
        "expected_solid_volume_cu_in": solid_vol,
        "expected_solid_instances": solid_instances,
        "expected_non_solid_instances": 0,
        "materials": tuple(sorted(set(mats))),
        "tags": tuple(sorted(set(tags))),
        "parameters": {
            "steps": steps,
            "rise_in": rise,
            "run_in": run,
            "width_in": width,
            "thickness_in": thickness,
            "has_landing": has_landing,
            "landing_depth_in": landing_depth,
        },
    }
    return builder, meta


def build_frame_model(
    rng: random.Random, *, fmt: str = "classic"
) -> tuple[Any, dict[str, Any]]:
    """Build a varied multi-bay structural portal frame with optional bracing."""
    bays = rng.randint(1, 3)
    bay_width = round(rng.uniform(54.0, 108.0), 2)
    depth = round(rng.uniform(48.0, 96.0), 2)
    height = round(rng.uniform(84.0, 138.0), 2)
    section = round(rng.uniform(4.0, 7.5), 2)
    has_bracing = rng.random() < 0.65

    frame_mat_name = rng.choice(
        ("Steel", "PaintedSteel", "Oak", "Concrete", "Aluminum")
    )
    brace_mat_name = rng.choice(("Steel", "PaintedSteel", "Aluminum"))

    builder = _new_builder(fmt)
    frame_mat = _add_named_material(builder, frame_mat_name)
    mats = [frame_mat_name]
    if has_bracing and brace_mat_name != frame_mat_name:
        brace_mat = _add_named_material(builder, brace_mat_name)
        mats.append(brace_mat_name)
    else:
        brace_mat = frame_mat

    tag_cols = builder.add_layer("Columns")
    tag_beams = builder.add_layer("Beams")
    tags = ["Columns", "Beams"]
    tag_bracing = builder.add_layer("Bracing") if has_bracing else None
    if has_bracing:
        tags.append("Bracing")

    with builder.add_component_definition("Column") as col_def:
        col_vol = _add_cuboid(col_def, section, section, height, frame_mat)

    clear_x = bay_width - section
    with builder.add_component_definition("Longitudinal Beam") as lbeam_def:
        lbeam_vol = _add_cuboid(lbeam_def, clear_x, section, section, frame_mat)

    clear_y = depth - section
    with builder.add_component_definition("Transverse Beam") as tbeam_def:
        tbeam_vol = _add_cuboid(tbeam_def, section, clear_y, section, frame_mat)

    brace_def = None
    brace_vol = 0.0
    if has_bracing:
        brace_t = round(section * 0.45, 2)
        p0 = (section, 0.5 * section, section)
        p1 = (bay_width, 0.5 * section, height - section)
        with builder.add_component_definition("Diagonal Brace") as brace_def:
            brace_vol = _add_skew_bar_xz(brace_def, p0, p1, brace_t, brace_t, brace_mat)

    solid_vol = 0.0
    solid_instances = 0

    for i in range(bays + 1):
        x = i * bay_width
        for j, y in enumerate((0.0, depth)):
            builder.add_instance(
                col_def,
                name=f"Column {i + 1}-{j + 1}",
                translation=(x, y, 0.0),
                layer=tag_cols,
            )
            solid_vol += col_vol
            solid_instances += 1
        builder.add_instance(
            tbeam_def,
            name=f"Transverse Beam {i + 1}",
            translation=(x, section, height - section),
            layer=tag_beams,
        )
        solid_vol += tbeam_vol
        solid_instances += 1

    for i in range(bays):
        x = i * bay_width + section
        for j, y in enumerate((0.0, depth)):
            builder.add_instance(
                lbeam_def,
                name=f"Longitudinal Beam {i + 1}-{j + 1}",
                translation=(x, y, height - section),
                layer=tag_beams,
            )
            solid_vol += lbeam_vol
            solid_instances += 1

    if brace_def is not None:
        for j, y in enumerate((0.0, depth)):
            builder.add_instance(
                brace_def,
                name=f"Diagonal Brace {j + 1}",
                translation=(0.0, y, 0.0),
                layer=tag_bracing,
            )
            solid_vol += brace_vol
            solid_instances += 1

    meta = {
        "expected_solid_volume_cu_in": solid_vol,
        "expected_solid_instances": solid_instances,
        "expected_non_solid_instances": 0,
        "materials": tuple(sorted(set(mats))),
        "tags": tuple(sorted(set(tags))),
        "parameters": {
            "bays": bays,
            "bay_width_in": bay_width,
            "depth_in": depth,
            "height_in": height,
            "section_in": section,
            "has_bracing": has_bracing,
        },
    }
    return builder, meta


def build_room_model(
    rng: random.Random, *, fmt: str = "classic"
) -> tuple[Any, dict[str, Any]]:
    """Build a varied single-room enclosure with door opening, glazed window, and optional ceiling."""
    width = round(rng.uniform(108.0, 204.0), 2)
    depth = round(rng.uniform(102.0, 180.0), 2)
    height = round(rng.uniform(96.0, 120.0), 2)
    wall_t = round(rng.uniform(4.5, 7.5), 2)
    slab_t = round(rng.uniform(4.0, 7.0), 2)
    door_w = round(rng.uniform(32.0, 38.0), 2)
    door_h = round(rng.uniform(78.0, 84.0), 2)
    win_w = round(rng.uniform(36.0, 54.0), 2)
    win_h = round(rng.uniform(36.0, 48.0), 2)
    sill_h = round(rng.uniform(30.0, 38.0), 2)
    has_ceiling = rng.random() < 0.5

    wall_mat_name = rng.choice(("Plaster", "Brick", "Concrete"))
    floor_mat_name = rng.choice(("Oak", "Pine", "Concrete", "Walnut"))

    builder = _new_builder(fmt)
    wall_mat = _add_named_material(builder, wall_mat_name)
    mats = [wall_mat_name]
    if floor_mat_name != wall_mat_name:
        floor_mat = _add_named_material(builder, floor_mat_name)
        mats.append(floor_mat_name)
    else:
        floor_mat = wall_mat
    glass_mat = _add_named_material(builder, "Glass")
    mats.append("Glass")

    tag_floor = builder.add_layer("Floor")
    tag_walls = builder.add_layer("Walls")
    tag_glazing = builder.add_layer("Glazing")
    tags = ["Floor", "Walls", "Glazing"]
    tag_ceiling = builder.add_layer("Ceiling") if has_ceiling else None
    if has_ceiling:
        tags.append("Ceiling")

    solid_vol = 0.0
    solid_instances = 0

    inner_depth = depth - 2.0 * wall_t
    door_left_w = round((width - door_w) * 0.5, 2)
    door_right_w = round(width - door_left_w - door_w, 2)
    header_h = round(height - door_h, 2)
    win_front_y = round((inner_depth - win_w) * 0.5, 2)
    win_back_y = round(inner_depth - win_front_y - win_w, 2)
    win_head_h = round(height - sill_h - win_h, 2)

    # Define all components before placing any instances
    with builder.add_component_definition("Floor Slab") as floor_def:
        floor_vol = _add_cuboid(floor_def, width, depth, slab_t, floor_mat)
    with builder.add_component_definition("Back Wall") as back_def:
        back_vol = _add_cuboid(back_def, width, wall_t, height, wall_mat)
    with builder.add_component_definition("Left Wall") as left_def:
        left_vol = _add_cuboid(left_def, wall_t, inner_depth, height, wall_mat)
    with builder.add_component_definition("Door Jamb Left") as djl_def:
        djl_vol = _add_cuboid(djl_def, door_left_w, wall_t, height, wall_mat)
    with builder.add_component_definition("Door Jamb Right") as djr_def:
        djr_vol = _add_cuboid(djr_def, door_right_w, wall_t, height, wall_mat)
    with builder.add_component_definition("Door Header") as dh_def:
        dh_vol = _add_cuboid(dh_def, door_w, wall_t, header_h, wall_mat)
    with builder.add_component_definition("Window Pier Front") as wpf_def:
        wpf_vol = _add_cuboid(wpf_def, wall_t, win_front_y, height, wall_mat)
    with builder.add_component_definition("Window Pier Back") as wpb_def:
        wpb_vol = _add_cuboid(wpb_def, wall_t, win_back_y, height, wall_mat)
    with builder.add_component_definition("Window Sill") as ws_def:
        ws_vol = _add_cuboid(ws_def, wall_t, win_w, sill_h, wall_mat)
    with builder.add_component_definition("Window Header") as wh_def:
        wh_vol = _add_cuboid(wh_def, wall_t, win_w, win_head_h, wall_mat)

    # Single-face translucent window glazing pane (non-solid component by design,
    # so quantity takeoffs also exercise skipped_non_solids alongside solid walls).
    with builder.add_component_definition("Window Glazing") as glaze_def:
        glaze_def.add_face(
            [
                (0.0, 0.0, 0.0),
                (0.0, win_w, 0.0),
                (0.0, win_w, win_h),
                (0.0, 0.0, win_h),
            ],
            material=glass_mat,
            back_material=glass_mat,
        )

    ceil_def = None
    ceil_vol = 0.0
    if has_ceiling:
        with builder.add_component_definition("Ceiling Slab") as ceil_def:
            ceil_vol = _add_cuboid(ceil_def, width, depth, slab_t, wall_mat)

    # Place instances
    builder.add_instance(floor_def, name="Floor Slab", layer=tag_floor)
    builder.add_instance(
        back_def,
        name="Back Wall",
        translation=(0.0, depth - wall_t, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        left_def,
        name="Left Wall",
        translation=(0.0, wall_t, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        djl_def,
        name="Door Jamb Left",
        translation=(0.0, 0.0, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        djr_def,
        name="Door Jamb Right",
        translation=(door_left_w + door_w, 0.0, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        dh_def,
        name="Door Header",
        translation=(door_left_w, 0.0, slab_t + door_h),
        layer=tag_walls,
    )
    builder.add_instance(
        wpf_def,
        name="Window Pier Front",
        translation=(width - wall_t, wall_t, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        wpb_def,
        name="Window Pier Back",
        translation=(width - wall_t, wall_t + win_front_y + win_w, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        ws_def,
        name="Window Sill",
        translation=(width - wall_t, wall_t + win_front_y, slab_t),
        layer=tag_walls,
    )
    builder.add_instance(
        wh_def,
        name="Window Header",
        translation=(width - wall_t, wall_t + win_front_y, slab_t + sill_h + win_h),
        layer=tag_walls,
    )
    builder.add_instance(
        glaze_def,
        name="Window Glazing",
        translation=(width - 0.5 * wall_t, wall_t + win_front_y, slab_t + sill_h),
        layer=tag_glazing,
    )

    solid_vol = (
        floor_vol
        + back_vol
        + left_vol
        + djl_vol
        + djr_vol
        + dh_vol
        + wpf_vol
        + wpb_vol
        + ws_vol
        + wh_vol
    )
    solid_instances = 10
    non_solid_instances = 1

    if ceil_def is not None:
        builder.add_instance(
            ceil_def,
            name="Ceiling Slab",
            translation=(0.0, 0.0, slab_t + height),
            layer=tag_ceiling,
        )
        solid_vol += ceil_vol
        solid_instances += 1

    meta = {
        "expected_solid_volume_cu_in": solid_vol,
        "expected_solid_instances": solid_instances,
        "expected_non_solid_instances": non_solid_instances,
        "materials": tuple(sorted(set(mats))),
        "tags": tuple(sorted(set(tags))),
        "parameters": {
            "width_in": width,
            "depth_in": depth,
            "height_in": height,
            "wall_thickness_in": wall_t,
            "slab_thickness_in": slab_t,
            "door_width_in": door_w,
            "door_height_in": door_h,
            "window_width_in": win_w,
            "window_height_in": win_h,
            "sill_height_in": sill_h,
            "has_ceiling": has_ceiling,
        },
    }
    return builder, meta


_BUILDERS = {
    "box": build_box_model,
    "stairs": build_stairs_model,
    "frame": build_frame_model,
    "room": build_room_model,
}


def _assign_split(index_in_category: int, total_in_category: int) -> str:
    """Deterministic stratified 70 / 15 / 15 train / val / test split."""
    if total_in_category <= 1:
        return "train"
    if total_in_category == 2:
        return "train" if index_in_category == 0 else "test"
    if total_in_category == 3:
        return ("train", "val", "test")[index_in_category]
    n_test = max(1, round(total_in_category * 0.15))
    n_val = max(1, round(total_in_category * 0.15))
    n_train = total_in_category - n_val - n_test
    if index_in_category < n_train:
        return "train"
    if index_in_category < n_train + n_val:
        return "val"
    return "test"


def generate_dataset(
    out_dir: str | Path,
    *,
    count: int = 200,
    seed: int = 42,
    fmt: str = "mixed",
    overwrite: bool = False,
) -> list[ModelRecord]:
    """Generate ``count`` varied synthetic ``.skp`` models and their label files.

    Models are distributed as evenly as possible across ``box``, ``stairs``,
    ``frame``, and ``room`` and written to ``<out_dir>/models/<category>/``
    along with ``labels.csv`` and ``manifest.jsonl``.
    """
    if count < 1:
        raise ValueError(f"count must be >= 1 (got {count})")
    if fmt not in FORMATS:
        raise ValueError(
            f"unsupported format {fmt!r}; expected one of {', '.join(FORMATS)}"
        )

    root = Path(out_dir)
    if root.exists():
        if not root.is_dir():
            raise ValueError(f"{root} exists and is not a directory")
        if any(root.iterdir()):
            if not overwrite:
                raise ValueError(
                    f"{root} is not empty; pass an empty/new directory or overwrite=True"
                )
            shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    # Even distribution across the four categories (remainder goes in category order)
    base, rem = divmod(count, len(CATEGORIES))
    per_category = {
        cat: base + (1 if idx < rem else 0) for idx, cat in enumerate(CATEGORIES)
    }

    records: list[ModelRecord] = []
    global_idx = 0
    for cat in CATEGORIES:
        cat_count = per_category[cat]
        if cat_count == 0:
            continue
        cat_dir = root / "models" / cat
        cat_dir.mkdir(parents=True, exist_ok=True)
        builder_fn = _BUILDERS[cat]
        for local_idx in range(cat_count):
            model_seed = seed * 100_003 + global_idx * 997 + 17
            model_rng = random.Random(model_seed)
            if fmt == "mixed":
                model_fmt = "classic" if (local_idx % 2 == 0) else "vff"
            else:
                model_fmt = fmt

            model_id = f"{cat}_{local_idx:04d}"
            rel_path = f"models/{cat}/{model_id}.skp"
            builder, meta = builder_fn(model_rng, fmt=model_fmt)
            builder.save(str(root / rel_path))

            records.append(
                ModelRecord(
                    model_id=model_id,
                    path=rel_path,
                    category=cat,
                    split=_assign_split(local_idx, cat_count),
                    format=model_fmt,
                    seed=model_seed,
                    expected_solid_volume_cu_in=meta["expected_solid_volume_cu_in"],
                    expected_solid_instances=meta["expected_solid_instances"],
                    expected_non_solid_instances=meta["expected_non_solid_instances"],
                    materials=meta["materials"],
                    tags=meta["tags"],
                    parameters=meta["parameters"],
                )
            )
            global_idx += 1

    with (root / "labels.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LABEL_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for rec in records:
            writer.writerow(rec.to_csv_row())

    with (root / "manifest.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for rec in records:
            f.write(json.dumps(rec.to_dict(), sort_keys=True) + "\n")

    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="output folder for generated .skp models, labels.csv, and manifest.jsonl",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=200,
        help="total number of synthetic models to generate across all 4 categories (default: 200)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="deterministic random seed (default: 42)",
    )
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=FORMATS,
        default="mixed",
        help="SKP format to write: classic, vff, or mixed (default: mixed)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing non-empty output directory",
    )
    args = parser.parse_args(argv)

    try:
        records = generate_dataset(
            args.out,
            count=args.count,
            seed=args.seed,
            fmt=args.fmt,
            overwrite=args.overwrite,
        )
    except ValueError as exc:
        parser.error(str(exc))

    counts: dict[str, int] = {}
    for rec in records:
        counts[rec.category] = counts.get(rec.category, 0) + 1
    summary = ", ".join(f"{cat}={counts.get(cat, 0)}" for cat in CATEGORIES)
    print(f"Wrote {len(records)} models ({summary}) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
