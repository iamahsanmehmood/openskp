#!/usr/bin/env python3
"""Write a CSV provenance report for a folder of .skp files.

Needs openskp 1.8.0 or newer (pip install "openskp>=1.8.0").

Usage:
    python provenance_folder.py INPUT_DIR OUTPUT_CSV [--recursive]

One row is written per .skp file, with these columns:

    file                 path relative to INPUT_DIR
    sketchup_version     version string stored in the file
    save_time            latest stored save time (UTC), empty if none is stored
    user_folders         number of distinct user folders in stored paths
    contributor_record   yes or no
    geolocation          stored location, empty if none is stored
    georeferenced        yes if the file says the model is geo-referenced
    plugin_dictionaries  plugin attribute dictionary names, separated by ";"
    error                why the file could not be read, empty otherwise

A stored location alone does not mean the author set it: many files carry a
default one, so check the georeferenced column too. These are the facts that
"openskp info --provenance FILE" prints for one file; see docs/PROVENANCE.md.
A file that fails to read gets a row with the error, and the exit code is 1.
An OUTPUT_CSV that is one of the scanned files is refused with exit code 2.
Locations stored on components are ignored; only the model's own count.
"""

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
import sys

import openskp

COLUMNS = (
    "file",
    "sketchup_version",
    "save_time",
    "user_folders",
    "contributor_record",
    "geolocation",
    "georeferenced",
    "plugin_dictionaries",
    "error",
)


def describe_location(items):
    """Return (location text, geo-referenced flag) for the model's geolocation items."""
    values = [item.value for item in items if item.source.entity_type == "model"]
    georeferenced = any(
        v.get("is_georeferenced") or v.get("entries", {}).get("UsesGeoReferencing") for v in values
    )
    for v in values:
        if v["kind"] == "ShadowInfo":
            place = ", ".join(part for part in (v["city"], v["country"]) if part)
            return f"{place} ({v['latitude']}, {v['longitude']})".strip(), georeferenced
    for v in values:
        entries = v.get("entries", {})
        if "Latitude" in entries and "Longitude" in entries:
            return f"({entries['Latitude']}, {entries['Longitude']})", georeferenced
    return "", georeferenced


def report_row(path):
    """Return the CSV columns read from one file. Raises if it cannot be read."""
    report = openskp.provenance_report(path)
    times = [item.value for item in report.items_of_kind("save_time") if item.value]
    save_time = ""
    if times:
        latest = datetime.fromtimestamp(max(times), tz=timezone.utc)
        save_time = latest.strftime("%Y-%m-%dT%H:%M:%SZ")
    location, georeferenced = describe_location(report.geolocation)
    plugins = sorted({item.value["name"] for item in report.plugin_dictionaries})
    return {
        "sketchup_version": report.sketchup_version,
        "save_time": save_time,
        "user_folders": report.derived.distinct_user_folder_count,
        "contributor_record": "yes" if report.contributor_records else "no",
        "geolocation": location,
        "georeferenced": "yes" if georeferenced else "no",
        "plugin_dictionaries": ";".join(plugins),
    }


def write_report(input_dir, output_csv, recursive=False):
    """Write one row per .skp under input_dir. Returns (succeeded, failed)."""
    pattern = "**/*" if recursive else "*"
    sources = sorted(
        p for p in input_dir.glob(pattern) if p.is_file() and p.suffix.lower() == ".skp"
    )
    for source in sources:
        if output_csv.resolve() == source.resolve() or (
            output_csv.exists() and output_csv.samefile(source)
        ):
            raise ValueError(f"output would overwrite an input model: {source}")
    succeeded = failed = 0
    # backslashreplace: a file name that is not valid UTF-8 must still get a row
    with output_csv.open("w", newline="", encoding="utf-8", errors="backslashreplace") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        for source in sources:
            name = source.relative_to(input_dir).as_posix()
            try:
                row = report_row(source)
            except Exception as error:  # one damaged file must not stop the run
                failed += 1
                row = {"error": f"{type(error).__name__}: {error}"}
                print(f"FAILED  {name}: {error}", file=sys.stderr)
            else:
                succeeded += 1
            writer.writerow({"file": name, **row})
    return succeeded, failed


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Write a CSV provenance report for a folder of .skp files"
    )
    parser.add_argument("input_dir", type=Path, help="folder containing .skp files")
    parser.add_argument("output_csv", type=Path, help="CSV file to write")
    parser.add_argument(
        "-r", "--recursive", action="store_true", help="also read files in subfolders"
    )
    args = parser.parse_args(argv)

    if not args.input_dir.is_dir():
        parser.error(f"not a folder: {args.input_dir}")

    try:
        succeeded, failed = write_report(args.input_dir, args.output_csv, args.recursive)
    except ValueError as error:
        parser.error(str(error))
    print(f"Wrote {args.output_csv}: {succeeded} read, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
