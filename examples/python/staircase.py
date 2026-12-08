"""Write a parametric straight staircase with OpenSKP's SketchUp writer.

Install with `pip install openskp`, then run `python staircase.py` to write
staircase.skp in the current directory. All dimensions are in inches.

The riser height is the total rise divided by the number of steps. For
example, to climb 108 inches in 15 steps:

    python staircase.py --rise 108 --steps 15 --output stairs.skp
"""

import argparse
import math

import openskp


def add_board(component, width, depth, height, material):
    """Add a rectangular board with outward-facing faces at the origin."""
    corners = [
        (0, 0, 0),
        (width, 0, 0),
        (width, depth, 0),
        (0, depth, 0),
        (0, 0, height),
        (width, 0, height),
        (width, depth, height),
        (0, depth, height),
    ]
    faces = [
        (3, 2, 1, 0),  # Bottom
        (4, 5, 6, 7),  # Top
        (0, 1, 5, 4),  # Front
        (1, 2, 6, 5),  # Right
        (2, 3, 7, 6),  # Back
        (3, 0, 4, 7),  # Left
    ]
    for face in faces:
        component.add_face(
            [corners[index] for index in face],
            material=material,
            back_material=material,
        )


def add_stringer(component, profile, thickness, material):
    """Add a board cut to a side profile of (y, z) points, `thickness` wide in X.

    The profile must be convex and run counterclockwise when seen from +X.
    """
    inner = [(0, y, z) for y, z in profile]
    outer = [(thickness, y, z) for y, z in profile]
    faces = [list(reversed(inner)), outer]
    for index in range(len(profile)):
        following = (index + 1) % len(profile)
        faces.append([inner[index], inner[following], outer[following], outer[index]])
    for face in faces:
        component.add_face(face, material=material, back_material=material)


def build_staircase(rise, steps, run, width, thickness):
    """Build a straight staircase that climbs along +Y between two stringers."""
    if any(not math.isfinite(value) or value <= 0 for value in (rise, run, width, thickness)):
        raise ValueError("rise, run, width and thickness must be positive and finite")
    if steps < 1:
        raise ValueError("steps must be at least 1")
    if width <= 2 * thickness:
        raise ValueError("width must be greater than twice the board thickness")
    riser = rise / steps
    if riser <= thickness:
        raise ValueError("rise must leave a gap between the steps")
    length = steps * run

    builder = openskp.create()
    wood = builder.add_material("Wood", (163, 110, 69))
    stringer_tag = builder.add_layer("Stringers")

    # Define the step once; every tread in the model is an instance of it.
    with builder.add_component_definition("Step") as step:
        add_board(step, width - 2 * thickness, run, thickness, wood)

    # The stringer's top edge passes through the front of every step and its
    # bottom edge through the back, with level cuts at the two floors.
    profile = [
        (0, 0),
        (thickness * run / riser, 0),
        (length, rise - thickness),
        (length, rise),
        (length - run, rise),
        (0, riser),
    ]
    if steps == 1:
        # The two cuts meet, so the profile is the outline of the single step.
        profile = [(0, 0), (length, 0), (length, rise), (0, rise)]
    with builder.add_component_definition("Stringer") as stringer:
        add_stringer(stringer, profile, thickness, wood)

    # Tag instances to toggle the stringers together and leave their faces untagged.
    builder.add_instance(stringer, name="Left Stringer", layer=stringer_tag)
    builder.add_instance(
        stringer,
        name="Right Stringer",
        translation=(width - thickness, 0, 0),
        layer=stringer_tag,
    )
    for index in range(steps):
        # The top of step N sits N risers above the lower floor.
        builder.add_instance(
            step,
            name=f"Step {index + 1}",
            translation=(thickness, index * run, (index + 1) * riser - thickness),
        )
    return builder


def main():
    parser = argparse.ArgumentParser(description="Write a staircase SKP model. Dimensions are in inches.")
    parser.add_argument("--rise", type=float, default=108.0, help="total rise, floor to floor (default: 108)")
    parser.add_argument("--steps", type=int, default=15, help="number of steps (default: 15)")
    parser.add_argument("--run", type=float, default=10.0, help="depth of one step (default: 10)")
    parser.add_argument("--width", type=float, default=36.0, help="outside width (default: 36)")
    parser.add_argument("--thickness", type=float, default=1.5, help="board thickness (default: 1.5)")
    parser.add_argument("--output", default="staircase.skp", help="output file (default: staircase.skp)")
    args = parser.parse_args()

    try:
        builder = build_staircase(args.rise, args.steps, args.run, args.width, args.thickness)
    except ValueError as error:
        parser.error(str(error))
    builder.save(args.output)
    print(f"Wrote {args.output} ({args.steps} steps, {args.rise / args.steps:g} in. risers)")


if __name__ == "__main__":
    main()
