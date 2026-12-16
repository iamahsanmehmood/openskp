"""Command-line interface for OpenSKP (``openskp info``, ``openskp convert``, ``openskp diff``, ``openskp quantities``, ``openskp evaluate``, ``openskp scrub``, ``openskp purge``, ``openskp repair``, and ``openskp dataset``)."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections.abc import Sequence

from . import (
    SkpFile,
    SkpParseError,
    __version__,
    dataset,
    diff,
    evaluate_model,
    health_report,
    provenance_report,
    purge,
    quantities,
    repair,
    scrub,
)
from .diff import _fmt_name
from .face_graph import UNIT_CHOICES
from .quantities import GROUP_BY_CHOICES
from .scrub import ALL_SCRUB_CATEGORIES, DEFAULT_SCRUB_CATEGORIES, OPTIONAL_SCRUB_CATEGORIES

SUPPORTED_FORMATS: tuple[str, ...] = (
    ".glb",
    ".obj",
    ".stl",
    ".ply",
    ".dxf",
    ".ifc",
    ".json",
    ".dae",
    ".kmz",
    ".usda",
)


def _cmd_info(args: argparse.Namespace) -> int:
    """Inspect a ``.skp`` file and print summary, provenance, or health information."""
    src = pathlib.Path(args.file)
    if getattr(args, "provenance", False):
        try:
            report = provenance_report(src)
        except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(report.format_text())
        return 0

    if getattr(args, "health", False):
        try:
            hreport = health_report(src)
        except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(json.dumps(hreport.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(hreport.format_text())
        return 0

    try:
        model = SkpFile.open(src).parse()
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    all_defs = (model.root, *model.definitions.values())
    definitions_count = len(model.definitions)
    instances_count = sum(len(d.instances) for d in all_defs)
    faces_count = sum(len(d.faces) for d in all_defs)
    tags_count = len(model.layers)
    materials_count = len(model.materials)

    tag_names = [layer.name for layer in model.layers]
    material_names = [mat.name for mat in model.materials]

    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "file": str(src),
                    "version": model.version.strip("{}"),
                    "units": model.units or "unknown",
                    "definitions": definitions_count,
                    "instances": instances_count,
                    "faces": faces_count,
                    "tags": tags_count,
                    "materials": materials_count,
                    "tag_list": tag_names,
                    "material_list": material_names,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    # Names come from the file, so they are escaped before they reach the
    # terminal: one holding a newline would forge an extra row in this table,
    # and one holding an ANSI escape would drive the terminal. `diff` escapes
    # the names it prints the same way.
    tag_list = ", ".join(_fmt_name(name) for name in tag_names) if tag_names else "(none)"
    material_list = (
        ", ".join(_fmt_name(name) for name in material_names) if material_names else "(none)"
    )

    rows = [
        ("File:", str(src)),
        ("Version:", model.version.strip("{}")),
        ("Units:", model.units or "unknown"),
        ("Definitions:", str(definitions_count)),
        ("Instances:", str(instances_count)),
        ("Faces:", str(faces_count)),
        ("Tags:", str(tags_count)),
        ("Materials:", str(materials_count)),
        ("Tag list:", tag_list),
        ("Material list:", material_list),
    ]
    for label, value in rows:
        print(f"{label:<15} {value}")
    return 0


def _cmd_convert(args: argparse.Namespace) -> int:
    """Convert a ``.skp`` file to one of the supported output formats."""
    src = pathlib.Path(args.file)
    dst = pathlib.Path(args.output)
    ext = dst.suffix.lower()

    if not ext or ext not in SUPPORTED_FORMATS:
        supported = ", ".join(SUPPORTED_FORMATS)
        if not ext:
            print(
                f"Error: Output path '{dst}' has no file extension. "
                f"Supported formats: {supported}",
                file=sys.stderr,
            )
        else:
            print(
                f"Error: Unsupported output format '{ext}'. "
                f"Supported formats: {supported}",
                file=sys.stderr,
            )
        return 1

    geo_args = (args.latitude, args.longitude)
    if ext != ".kmz" and (any(v is not None for v in geo_args) or args.heading is not None):
        print("Error: --latitude/--longitude/--heading only apply to .kmz output", file=sys.stderr)
        return 1
    if ext != ".glb" and (args.textures or args.instanced or args.single_surface):
        print(
            "Error: --textures/--instanced/--single-surface only apply to .glb output",
            file=sys.stderr,
        )
        return 1
    if (args.latitude is None) != (args.longitude is None):
        print("Error: pass both --latitude and --longitude", file=sys.stderr)
        return 1

    try:
        if ext == ".kmz":
            from .export import kmz

            location = None
            if args.latitude is not None:
                location = kmz.GeoLocation(args.latitude, args.longitude, args.heading or 0.0)
            elif args.heading is not None:
                print("Error: --heading needs --latitude and --longitude", file=sys.stderr)
                return 1
            kmz.export(SkpFile.open(src), dst, location=location)
        elif ext == ".dae":
            from .export import dae

            dae.export(SkpFile.open(src).build_scene(), dst)
        elif ext == ".usda":
            from .export import usd

            usd.export(SkpFile.open(src), dst)
        elif ext == ".glb":
            from .export import glb, instanced_glb

            skp = SkpFile.open(src)
            skp.parse()
            # Metres, glTF's own unit, so any glTF reader opens the model at
            # the right size (openskp#817). The API default is still "mm".
            exporter = instanced_glb if args.instanced else glb
            exporter.export(
                skp,
                str(dst),
                units="m",
                textures=args.textures,
                single_surface=args.single_surface,
            )
        elif ext == ".json":
            from .export import json_export

            skp = SkpFile.open(src)
            model = skp.parse()
            scene = skp.build_scene()
            json_export.export(model, dst, scene=scene)
        else:
            from .export import dxf, ifc, obj, ply, stl

            scene = SkpFile.open(src).build_scene()
            if ext == ".obj":
                obj.export(scene, dst)
            elif ext == ".stl":
                stl.export(scene, dst)
            elif ext == ".ply":
                ply.export(scene, dst)
            elif ext == ".dxf":
                dxf.export(scene, dst)
            elif ext == ".ifc":
                ifc.export(scene, dst)
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Converted {src} -> {dst}")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    """Report semantic differences between two ``.skp`` files matched by content."""
    try:
        report = diff(
            args.before,
            args.after,
            tolerance=float(getattr(args, "tolerance", 1e-6)),
        )
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(report.format_text())
    return 0


def _cmd_quantities(args: argparse.Namespace) -> int:
    """Report face areas, solid volumes, instance counts, and edge lengths as CSV or JSON."""
    try:
        report = quantities(
            args.file,
            by=args.by,
            include_hidden=bool(getattr(args, "include_hidden", False)),
        )
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        text = json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"
    else:
        text = report.to_csv()

    output = getattr(args, "output", None)
    if output:
        try:
            pathlib.Path(output).write_text(text, encoding="utf-8", newline="")
        except OSError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    else:
        sys.stdout.write(text)
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    """Evaluate a generated ``.skp`` model against quality checks and an optional reference."""
    try:
        report = evaluate_model(
            args.file,
            reference=getattr(args, "reference", None),
            num_points=int(getattr(args, "points", 2048)),
            seed=int(getattr(args, "seed", 0)),
            include_hidden=bool(getattr(args, "include_hidden", False)),
            units=str(getattr(args, "units", "m")),
            f_score_threshold=getattr(args, "f_threshold", None),
        )
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(report.format_text())
    return 0


def _cmd_purge(args: argparse.Namespace) -> int:
    """Write a copy of a ``.skp`` file without unused definitions, materials, tags, styles, or thumbnails."""
    dry_run = bool(getattr(args, "dry_run", False))
    if args.output is None and not dry_run:
        print("Error: give an output path, or --dry-run to only report", file=sys.stderr)
        return 1
    try:
        result = purge(args.input, args.output, dry_run=dry_run)
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(result.format_text())
    return 0


def _cmd_repair(args: argparse.Namespace) -> int:
    """Write a repaired copy of a damaged SketchUp 2021+ ``.skp`` file."""
    dry_run = bool(getattr(args, "dry_run", False))
    if not dry_run and not getattr(args, "output", None):
        print(
            "Error: an output path is required unless --dry-run is given",
            file=sys.stderr,
        )
        return 1
    try:
        result = repair(args.input, args.output, dry_run=dry_run)
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(result.format_text())
    if not dry_run and not result.written:
        return 1
    return 0


def _cmd_scrub(args: argparse.Namespace) -> int:
    """Write a copy of a ``.skp`` file with selected provenance traces removed."""
    remove_tokens: list[str] = []
    for grp in getattr(args, "remove", None) or ():
        remove_tokens.extend(grp)
    keep_tokens: list[str] = []
    for grp in getattr(args, "keep", None) or ():
        keep_tokens.extend(grp)

    try:
        result = scrub(
            args.input,
            args.output,
            remove=remove_tokens or None,
            keep=keep_tokens or None,
            dry_run=bool(getattr(args, "dry_run", False)),
        )
    except (FileNotFoundError, PermissionError, ValueError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(result.format_text())
    return 0


def _cmd_dataset_build(args: argparse.Namespace) -> int:
    """Build a deterministic JSONL + ``.npz`` (and optional Parquet) dataset from a ``.skp`` folder."""
    try:
        summary = dataset.build(
            args.folder,
            args.output,
            workers=getattr(args, "workers", None),
            timeout=getattr(args, "timeout", 120.0),
            parquet=getattr(args, "parquet", None),
            include_hidden=bool(getattr(args, "include_hidden", False)),
            recursive=not bool(getattr(args, "no_recursive", False)),
        )
    except (FileNotFoundError, PermissionError, ValueError, ImportError, SkpParseError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(summary.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(summary.format_text())
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create and configure the top-level ``openskp`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="openskp",
        description="Inspect and convert SketchUp (.skp) files.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"openskp {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    info_parser = subparsers.add_parser(
        "info",
        help="Show metadata, entity counts, provenance, or model health for a .skp file",
    )
    info_parser.add_argument("file", help="Path to the input .skp file")
    info_mode = info_parser.add_mutually_exclusive_group()
    info_mode.add_argument(
        "--provenance",
        action="store_true",
        help="Report stored provenance records and derived path summary",
    )
    info_mode.add_argument(
        "--health",
        action="store_true",
        help="Report per-definition and whole-model geometry, definition, material, and tag health",
    )
    info_parser.add_argument(
        "--json",
        action="store_true",
        help="Format output as JSON",
    )
    info_parser.set_defaults(func=_cmd_info)

    convert_parser = subparsers.add_parser(
        "convert",
        help=(
            "Convert a .skp file to a target format "
            f"({', '.join(SUPPORTED_FORMATS)})"
        ),
    )
    convert_parser.add_argument("file", help="Path to the input .skp file")
    convert_parser.add_argument(
        "output",
        help=(
            "Path to the output file (format inferred from extension: "
            f"{', '.join(SUPPORTED_FORMATS)})"
        ),
    )
    geo = convert_parser.add_argument_group(
        ".kmz placement",
        "Where to place a model that is not geo-located in SketchUp "
        "(a geo-located model is placed from its own location).",
    )
    geo.add_argument("--latitude", type=float, help="Latitude of the model origin, degrees")
    geo.add_argument("--longitude", type=float, help="Longitude of the model origin, degrees")
    geo.add_argument(
        "--heading", type=float,
        help="Degrees clockwise from true north that the model's green (+Y) axis points to (default 0)",
    )
    gltf = convert_parser.add_argument_group(
        ".glb options",
        "A .glb file is written in metres, glTF's own unit.",
    )
    gltf.add_argument(
        "--textures", action="store_true",
        help="Embed the texture images (off by default: they can make the file much larger)",
    )
    gltf.add_argument(
        "--instanced", action="store_true",
        help="Store each component's mesh once and place it with transforms, "
        "instead of a copy for every placement",
    )
    gltf.add_argument(
        "--single-surface", action="store_true",
        help="Write each face once with the front's paint, double-sided "
        "(front wins where front and back differ; avoids overlapping back faces in path tracers such as Blender Cycles)",
    )
    convert_parser.set_defaults(func=_cmd_convert)

    diff_parser = subparsers.add_parser(
        "diff",
        help=(
            "Show semantic differences between two .skp files matched by content "
            "(definitions, instances, materials, and tags)"
        ),
    )
    diff_parser.add_argument("before", help="Path to the baseline .skp file")
    diff_parser.add_argument("after", help="Path to the updated .skp file")
    diff_parser.add_argument(
        "--tolerance",
        type=float,
        default=1e-6,
        help="Numeric tolerance in inches for geometry, bounds, and transforms (default: 1e-6)",
    )
    diff_parser.add_argument(
        "--json",
        action="store_true",
        help="Format output as JSON",
    )
    diff_parser.set_defaults(func=_cmd_diff)

    qty_parser = subparsers.add_parser(
        "quantities",
        help=(
            "Compute face area, solid volume for closed groups/components, "
            "instance counts, and edge length as CSV or JSON"
        ),
    )
    qty_parser.add_argument("file", help="Path to the input .skp file")
    qty_parser.add_argument(
        "--by",
        choices=GROUP_BY_CHOICES,
        default="component",
        help="Group quantities by tag, component, or material (default: component)",
    )
    qty_parser.add_argument(
        "--json",
        action="store_true",
        help="Format output as JSON (default output is CSV)",
    )
    qty_parser.add_argument(
        "-o",
        "--output",
        help="Optional output file path (prints to stdout when omitted)",
    )
    qty_parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden faces, edges, and placements",
    )
    qty_parser.set_defaults(func=_cmd_quantities)

    scrub_parser = subparsers.add_parser(
        "scrub",
        help=(
            "Write a copy of a .skp file without selected provenance traces "
            f"(default: {', '.join(DEFAULT_SCRUB_CATEGORIES)})"
        ),
    )
    scrub_parser.add_argument("input", help="Path to the input .skp file")
    scrub_parser.add_argument("output", help="Path to write the scrubbed .skp copy")
    scrub_parser.add_argument(
        "--remove",
        action="append",
        nargs="+",
        metavar="CATEGORY",
        help=(
            "Additional provenance categories to remove: "
            f"{', '.join(OPTIONAL_SCRUB_CATEGORIES)}, or all "
            f"(also accepts {', '.join(DEFAULT_SCRUB_CATEGORIES)})"
        ),
    )
    scrub_parser.add_argument(
        "--keep",
        action="append",
        nargs="+",
        metavar="CATEGORY",
        help=(
            "Categories to keep untouched: "
            f"{', '.join(ALL_SCRUB_CATEGORIES)}, or all"
        ),
    )
    scrub_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect and report what would be removed and kept without writing the output file",
    )
    scrub_parser.add_argument(
        "--json",
        action="store_true",
        help="Format output as JSON",
    )
    scrub_parser.set_defaults(func=_cmd_scrub)

    purge_parser = subparsers.add_parser(
        "purge",
        help=(
            "Write a copy of a SketchUp 2021+ .skp file without unused component "
            "definitions, materials, tags, empty tag folders, styles, and thumbnails "
            "(the input is never modified)"
        ),
    )
    purge_parser.add_argument("input", help="Path to the input .skp file (SketchUp 2021 or later)")
    purge_parser.add_argument("output", nargs="?", help="Path to write the purged .skp copy")
    purge_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be removed without writing a file",
    )
    purge_parser.add_argument("--json", action="store_true", help="Format output as JSON")
    purge_parser.set_defaults(func=_cmd_purge)

    repair_parser = subparsers.add_parser(
        "repair",
        help=(
            "Write a repaired copy of a damaged SketchUp 2021+ .skp file "
            "(the input is never modified)"
        ),
    )
    repair_parser.add_argument("input", help="Path to the damaged input .skp file (SketchUp 2021 or later)")
    repair_parser.add_argument("output", nargs="?", help="Path to write the repaired .skp copy")
    repair_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be repaired and what could not be repaired without writing a file",
    )
    repair_parser.add_argument("--json", action="store_true", help="Format output as JSON")
    repair_parser.set_defaults(func=_cmd_repair)

    dataset_parser = subparsers.add_parser(
        "dataset",
        help="Build machine-learning datasets from SketchUp (.skp) folders",
    )
    dataset_subparsers = dataset_parser.add_subparsers(
        dest="dataset_command",
        metavar="SUBCOMMAND",
    )
    dataset_parser.set_defaults(
        func=lambda _args: (dataset_parser.print_help(), 0)[1]
    )

    ds_build_parser = dataset_subparsers.add_parser(
        "build",
        help="Build deterministic JSONL + NumPy .npz arrays (and optional Parquet) from .skp files",
    )
    ds_build_parser.add_argument(
        "folder",
        help="Input folder of .skp files (or path to a single .skp file)",
    )
    ds_build_parser.add_argument(
        "output",
        help="Output directory for models.jsonl, arrays/*.npz, summary.json, and optional models.parquet",
    )
    ds_build_parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Maximum parallel worker processes (default: min(cpu_count, 4))",
    )
    ds_build_parser.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="Per-file timeout in seconds; <= 0 disables timeout (default: 120)",
    )
    pq_group = ds_build_parser.add_mutually_exclusive_group()
    pq_group.add_argument(
        "--parquet",
        dest="parquet",
        action="store_true",
        default=None,
        help="Require writing models.parquet (fails if pyarrow is not installed)",
    )
    pq_group.add_argument(
        "--no-parquet",
        dest="parquet",
        action="store_false",
        help="Skip writing models.parquet even if pyarrow is installed",
    )
    ds_build_parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include faces and component/group placements marked hidden",
    )
    ds_build_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only read .skp files directly inside the input folder (do not recurse)",
    )
    ds_build_parser.add_argument(
        "--json",
        action="store_true",
        help="Print deterministic summary JSON instead of human-readable summary",
    )
    ds_build_parser.set_defaults(func=_cmd_dataset_build)

    eval_parser = subparsers.add_parser(
        "evaluate",
        help=(
            "Evaluate a generated .skp model (openability, solid counts, "
            "component reuse, and optional reference geometry/point-cloud closeness)"
        ),
    )
    eval_parser.add_argument("file", help="Path to the candidate .skp file to evaluate")
    eval_parser.add_argument(
        "--reference",
        "-r",
        default=None,
        help="Optional path to a reference .skp file for geometry and point-cloud comparison",
    )
    eval_parser.add_argument(
        "--units",
        choices=UNIT_CHOICES,
        default="m",
        help="Output length unit: m (default) or in",
    )
    eval_parser.add_argument(
        "--points",
        type=int,
        default=2048,
        help="Point-cloud samples per model when --reference is given (default: 2048; 0 disables)",
    )
    eval_parser.add_argument(
        "--seed",
        type=int,
        default=0,
        help="Deterministic random seed for point-cloud sampling (default: 0)",
    )
    eval_parser.add_argument(
        "--f-threshold",
        type=float,
        default=None,
        help="Point-cloud F-score distance threshold in --units (default: 2%% of reference diagonal)",
    )
    eval_parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include faces and component/group placements marked hidden",
    )
    eval_parser.add_argument(
        "--json",
        action="store_true",
        help="Format output as JSON",
    )
    eval_parser.set_defaults(func=_cmd_evaluate)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the OpenSKP command-line interface."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    args_list = list(sys.argv[1:] if argv is None else argv)
    if (
        len(args_list) == 1
        and not args_list[0].startswith("-")
        and args_list[0]
        not in ("info", "convert", "diff", "quantities", "evaluate", "scrub", "purge", "repair", "dataset")
    ):
        args_list = ["info", args_list[0]]

    parser = build_parser()
    args = parser.parse_args(args_list)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
