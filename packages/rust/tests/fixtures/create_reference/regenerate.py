#!/usr/bin/env python3
"""Regenerate every *.skp file in this directory from the C++ writer, in one command.

    python packages/rust/tests/fixtures/create_reference/regenerate.py
    cd packages/rust && cargo test --release --test create_reference_test

The files are what the reference C++ writer (packages/cpp/src/create.cpp, as it is in this
checkout) produces for the scenarios in oracle_driver.cpp. tests/create_reference_test.rs replays
the same scenarios through the Rust port and asserts byte equality, so after a C++ writer change
you run this, then the test, and port whatever the test shows differs.

What it does:
  1. Copies create.cpp to a temporary directory and makes it reproducible, the same way
     `SkpBuilder::use_deterministic_ids(1700000000)` does on the Rust side: GUID n (a global
     counter `oracle_guid_counter`, reset per scenario by the driver) is bytes (n*16 + i) & 0xFF
     with the v4 version/variant bits applied, and `std::time(nullptr)` becomes 1700000000.
     Each patch must match exactly once, so if create.cpp changes shape the script stops instead
     of writing non-reproducible files.
  2. Builds OpenSkp via CMake with `src/create.cpp` swapped for the patched copy, and links it
     into `oracle_driver`. `--cxx` picks a C++ compiler explicitly.
  3. Runs the driver from packages/rust (texture paths are relative; the files store only the
     image's file name) and writes the files here. Any scenario that fails makes the script fail.

Only the standard library is used. Pass `--out DIR` to write somewhere else and compare.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CRATE = HERE.parents[2]  # packages/rust
REPO = CRATE.parents[1]
CPP = REPO / "packages" / "cpp"
TIMESTAMP = 1700000000

# (description, pattern, replacement): each pattern must match exactly once in create.cpp.
PATCHES = [
    (
        "define the GUID counter the driver resets per scenario",
        r'(#include "blank_document\.hpp"\n)',
        r"\1\nstd::uint32_t oracle_guid_counter = 0;\n",
    ),
    (
        "make random_uuid_bytes() deterministic",
        r"(std::array<std::uint8_t, 16> random_uuid_bytes\(\) \{\n)"
        r"  static thread_local std::mt19937_64 rng\{std::random_device\{\}\(\)\};\n"
        r"  std::uniform_int_distribution<int> dist\(0, 255\);\n"
        r"  std::array<std::uint8_t, 16> b\{\};\n"
        r"  for \(auto& x : b\) x = static_cast<std::uint8_t>\(dist\(rng\)\);\n",
        r"\1"
        r"  const std::uint32_t n = ::oracle_guid_counter++;\n"
        r"  std::array<std::uint8_t, 16> b{};\n"
        r"  for (std::uint32_t i = 0; i < 16; ++i) b[i] = static_cast<std::uint8_t>((n * 16 + i) & 0xFF);\n",
    ),
    (
        "fix the definition timestamp",
        r"std::time\(nullptr\)",
        str(TIMESTAMP),
    ),
]


def patch_create_cpp(source: str) -> str:
    for what, pattern, replacement in PATCHES:
        source, count = re.subn(pattern, replacement, source)
        if count != 1:
            sys.exit(
                f"regenerate.py: cannot {what}: the pattern matched {count} times in "
                f"packages/cpp/src/create.cpp (expected 1). The C++ writer changed shape; "
                f"update PATCHES in this script."
            )
    return source


def build(work: Path, create_cpp: Path, cxx: str | None) -> Path:
    driver = HERE / "oracle_driver.cpp"
    (work / "CMakeLists.txt").write_text(
        f"""cmake_minimum_required(VERSION 3.21)
project(openskp_oracle LANGUAGES C CXX)
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-ffp-contract=off)
endif()
add_subdirectory("{CPP.as_posix()}" openskp_build)
get_target_property(_srcs OpenSkp SOURCES)
list(TRANSFORM _srcs REPLACE "(^|/)src/create\\\\.cpp$" "{create_cpp.as_posix()}")
set_target_properties(OpenSkp PROPERTIES SOURCES "${{_srcs}}")
add_executable(oracle_driver "{driver.as_posix()}")
target_link_libraries(oracle_driver PRIVATE OpenSkp::OpenSkp)
""",
        encoding="utf-8",
    )
    build_dir = work / "build"
    cfg_cmd = [
        "cmake",
        "-S",
        str(work),
        "-B",
        str(build_dir),
        "-DOPENSKP_BUILD_TESTS=OFF",
        "-DCMAKE_BUILD_TYPE=Release",
    ]
    if cxx is not None:
        cfg_cmd.append(f"-DCMAKE_CXX_COMPILER={cxx}")
    if subprocess.run(cfg_cmd).returncode != 0:
        sys.exit("regenerate.py: CMake configure failed")
    build_cmd = [
        "cmake",
        "--build",
        str(build_dir),
        "--config",
        "Release",
        "--target",
        "oracle_driver",
        "--parallel",
        "2",
    ]
    if subprocess.run(build_cmd).returncode != 0:
        sys.exit("regenerate.py: building the oracle driver failed")
    for candidate in (
        build_dir / "oracle_driver",
        build_dir / "oracle_driver.exe",
        build_dir / "Release" / "oracle_driver.exe",
    ):
        if candidate.is_file():
            return candidate
    sys.exit("regenerate.py: oracle_driver binary not found after build")


def digests(folder: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.glob("*.skp")}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cxx", help="C++ compiler: cl, g++, clang++, ... (default: cl on Windows, "
                                  "c++ elsewhere)")
    ap.add_argument("--out", type=Path, default=HERE,
                    help="where to write the .skp files (default: this directory)")
    args = ap.parse_args()

    if not (CPP / "src" / "create.cpp").is_file():
        sys.exit(f"regenerate.py: {CPP / 'src' / 'create.cpp'} not found")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = digests(out)

    with tempfile.TemporaryDirectory(prefix="openskp-oracle-") as tmp:
        work = Path(tmp)
        create_cpp = work / "create.cpp"
        source = (CPP / "src" / "create.cpp").read_text(encoding="utf-8")
        create_cpp.write_text(patch_create_cpp(source), encoding="utf-8", newline="\n")

        exe = build(work, create_cpp, args.cxx)
        run = subprocess.run([str(exe), str(out)], cwd=CRATE, capture_output=True, text=True)

    sys.stdout.write(run.stdout)
    sys.stderr.write(run.stderr)
    failed = [line for line in run.stdout.splitlines() if " ERROR " in line]
    if run.returncode != 0 or failed:
        sys.exit(f"regenerate.py: the driver failed ({len(failed)} scenario(s) reported ERROR)")

    after = digests(out)
    changed = sorted(n for n in after if n in before and before[n] != after[n])
    new = sorted(set(after) - set(before))
    stale = sorted(set(before) - set(after))
    print(f"\n{len(after)} files written to {out}: {len(changed)} changed, {len(new)} new")
    for label, names in (("Changed", changed), ("New", new)):
        if names:
            print(f"{label}: {', '.join(names)}")
    if stale:
        print(f"Not produced by the driver any more (delete them if intended): {', '.join(stale)}")


if __name__ == "__main__":
    main()
