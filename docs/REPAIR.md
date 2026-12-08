# Repairing Damaged Files (`openskp repair`)

`openskp.repair(src, dst=None, *, dry_run=False)` and `openskp repair` write a repaired copy of a damaged SketchUp 2021+ (VFF) `.skp` file without modifying the input file, and report both what was repaired and any damage that could not be repaired safely.

## Command-Line Interface

```bash
# Inspect damage and preview what would be repaired without writing a file
openskp repair broken.skp --dry-run

# Write a repaired copy (the input file is never modified)
openskp repair broken.skp fixed.skp

# Machine-readable JSON report
openskp repair broken.skp fixed.skp --json
openskp repair broken.skp --dry-run --json
```

If no output path is given without `--dry-run`, if the output path resolves to the input file, or if essential entries (`model.dat` or `meta/meta.dat`) or unrepairable damage prevent writing a repaired file, `openskp repair` exits with status `1` and writes nothing.

## Python API

```python
import openskp

# Preview without writing
preview = openskp.repair("broken.skp", dry_run=True)
print(preview.format_text())

# Write a repaired copy
result = openskp.repair("broken.skp", "fixed.skp")
print(result.written, result.repaired, result.fixes, result.unrepaired)
```

`RepairResult` fields:

| Field | Type | Meaning |
|:---|:---|:---|
| `input_path`, `output_path` | `str`, `str \| None` | Input and output file paths |
| `written` | `bool` | `True` when a repaired copy was written; `False` on `--dry-run`, `dst=None`, or when damage cannot be repaired safely |
| `repaired` | `bool` | `True` when at least one repair was applied (or would be applied on a dry run) |
| `input_bytes`, `output_bytes` | `int`, `int \| None` | Compressed `.skp` file size on disk before and after |
| `entries_recovered`, `entries_lost` | `int` | Count of intact archive entries kept and damaged/truncated entries lost |
| `fixes` | `list[str]` | Plain-language descriptions of every repair applied (or planned on dry run) |
| `unrepaired` | `list[str]` | Damage that could not be repaired safely (never guessed over) |
| `notes` | `list[str]` | Non-fatal notes (such as header integrity-word updates or why no file was written) |

`result.to_dict()` returns a JSON-serializable `dict`, and `result.format_text()` returns the plain-ASCII report printed by the CLI.

## TypeScript / Browser API

TypeScript exports `repair(input, { dryRun })` (browser and Node.js, operating on `Uint8Array` / `ArrayBuffer` without mutating the input), `repairFile(srcPath, dstPath, { dryRun })` (Node.js, atomic `.repair-tmp` write, refuses same-file overwrite), `formatRepairResult(result)`, and `npx openskp repair INPUT [OUTPUT] [--dry-run] [--json]`:

```typescript
import { repair } from 'openskp';

const preview = repair(damagedBytes, { dryRun: true });
console.log(preview.fixes, preview.unrepaired);

const { data, written } = repair(damagedBytes);
```

Because JavaScript operates on an in-memory buffer, archives with `model.dat` entries of 4 GiB or larger are directed to the streaming Python CLI (`openskp repair`).

## What Is Repaired Today

Each supported repair is verified against SketchUp 2025's C API (`SketchUpAPI.dll`, `SUModelCreateFromFileWithStatus == 0` and `SUModelFixErrors == 0`):

- **Missing, cut, or damaged ZIP archive directory**: walks intact local `PK\x03\x04` headers from the start of the embedded VFF ZIP archive, verifies every entry's DEFLATE stream, CRC-32, and uncompressed length (including ZIP64 local headers), and writes a clean Central Directory and End of Central Directory record (with ZIP64 records when needed). Damaged non-essential archive entries (such as a corrupted texture image) are omitted and reported in `unrepaired` while all intact entries are preserved.
- **Wrong outer container sizes in `model.dat`**: walks the actual top-level TLV records inside `F401` and the `7C15` definition records inside `F901 > 7017 > 7117` from offset 0 to end-of-stream, verifying exact record boundaries without trusting stored container sizes, and recomputes both the 32-bit length words and optional `0063` upper-32-bit size words on `F401`, `F901`, `7017`, and `7117` (preserving SketchUp 2021.0/2021.1 files that omit `0063` without inventing `0063` records).
- **Wrong VFF header integrity word**: recomputes the 4-byte SketchUp 2021–2026 header integrity word from the output archive's entry CRC-32s.

## What Is Reported Instead of Guessed

When damage lies outside the supported repairs, `openskp repair` reports it in `unrepaired` rather than guessing:

- Missing, truncated, or CRC-corrupted `model.dat` or `meta/meta.dat` (essential entries)
- A child TLV record inside a `7C15` definition claiming more bytes than remain in its definition
- Missing styles (`styles/*/style.xml`)
- Dangling definition references, dangling material references, or missing `materials/<folder>/material.xml` entries
- Files older than SketchUp 2021 (classic MFC format) raise `ValueError`

When `unrepaired` damage is detected and no supported repairs apply, `openskp repair` refuses to write an unfixed output copy.

## Safety Guarantees

- **Input is never modified**: writes to a temporary sibling file (`<output>.repair-tmp`) and atomically replaces `<output>` on completion; removes the temporary file if an error occurs.
- **Same-file protection**: refuses to run if `<output>` resolves to `<input>` (including symlinks and hardlinks).
