# Roadmap

What's shipped, what's next, and what's known-broken — kept current, not a
snapshot. If you're looking for something to contribute, this is where to
start: everything below either has an open issue to pick up or a clear
"why this hasn't happened yet."

For the day-to-day engineering log this page is distilled from, see the
project's [CHANGELOG.md](CHANGELOG.md) (what shipped, per version) and
[`docs/LANGUAGE_PARITY.md`](docs/LANGUAGE_PARITY.md) (what each language
currently supports).

---

## Where each language stands

All 5 published languages ship **1.10.0**, and a sixth package, Rust
(`packages/rust`), carries **1.10.0** in the repository (not on crates.io yet).
See [CHANGELOG.md](CHANGELOG.md) for what shipped and
[`docs/LANGUAGE_PARITY.md`](docs/LANGUAGE_PARITY.md) for the full six-language
matrix.

| Language | Latest release | Status |
|:---|:---|:---|
| Python | [1.10.0 on PyPI](https://pypi.org/project/openskp/) | Reference implementation — ahead on OpenUSD export, the health report, `diff`, `quantities`, `evaluate`, face graphs and point clouds, the dataset builder, the provenance report and `openskp scrub`, `IFCELEMENTASSEMBLY` / 3-arg IFC classifier, and GLB sidecar metadata |
| TypeScript | [1.10.0 on npm](https://www.npmjs.com/package/openskp) | Full 1.10.0 reader, scene, writer, and exporter parity, plus the 2021+ VFF writer (`createVff`), `purge` / `repair`, and the `npx openskp` CLI, except the items in [Cross-language porting backlog](#cross-language-porting-backlog) |
| .NET | [1.10.0 on NuGet](https://www.nuget.org/packages/OpenSkp) | Full 1.10.0 reader, scene, writer, and exporter parity plus the 2021+ VFF writer (`SkpCreate.NewVffFile()`), except the items in [Cross-language porting backlog](#cross-language-porting-backlog) |
| Dart | [1.10.0 on pub.dev](https://pub.dev/packages/openskp) | Full 1.10.0 reader, scene, writer, and exporter parity (`openskp_fragments` remains git/path-only) — see [Cross-language porting backlog](#cross-language-porting-backlog) |
| C++ | [1.10.0 on GitHub releases](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | Full 1.10.0 reader, scene, writer, and exporter parity plus `Definition::no_scale_mask` and classic scene writing (`set_camera`, `add_scene`); missing the items in [Cross-language porting backlog](#cross-language-porting-backlog) |
| Rust | `1.10.0` in `packages/rust` *(not on crates.io)* | Full 1.10.0 reader, scene, writer, and exporter parity plus the 2021+ VFF writer (`create_vff()`) and `Definition::no_scale_mask`; missing the items in [Cross-language porting backlog](#cross-language-porting-backlog) |

Each published language is released independently — see
[CONTRIBUTING.md § Releasing](CONTRIBUTING.md#releasing-maintainers) for
the tag format per language.

---

## Cross-language porting backlog

Tracked in full, with checkboxes, in
[issue #285](https://github.com/iamahsanmehmood/openskp/issues/285) — one
line per feature, not one issue per language per feature. What remains open
across languages after **1.10.0** (see
[`docs/LANGUAGE_PARITY.md`](docs/LANGUAGE_PARITY.md) for the full matrix):

- **Writer for 2021+ VFF files** — Python (`create_vff`), TypeScript
  (`createVff`), .NET (`SkpCreate.NewVffFile()`) and Rust (`create_vff()`) write
  modern SketchUp 2021+ VFF files (faces, holes, solid and textured materials,
  UVs, tags, component definitions/instances, nested groups, curves, attribute
  dictionaries, texts, dimensions, guides, section planes, scenes and the start
  camera) from an empty SketchUp 2025 document built in code; porting it to Dart
  and C++ — and adding VFF `add_image`, dimensions attached to existing
  vertices, and `open_existing()` for VFF files — remains open.
- **Writer scenes (`add_scene`)** — camera + hidden-layer `CViewPage` scenes in
  new classic files are in Python (`create.py`) and C++ only. *(Reading scenes — including
  cameras, `hidden_layers`, `hidden_entity_ids`, and `capture_flags` — works in
  all six languages across VFF 2021+ and classic pre-2021 files.)*
- **Command-line tool (`openskp info` / `openskp convert`)** — Python
  ([#570](https://github.com/iamahsanmehmood/openskp/issues/570)) and TypeScript
  (`npx openskp`, [#571](https://github.com/iamahsanmehmood/openskp/issues/571))
  ship an `openskp` CLI for model inspection and format conversion; .NET,
  Dart, C++, and Rust are library-only.
- **IFC `IFCELEMENTASSEMBLY` wrapper grouping and 3-arg custom `classifier`** —
  Python-only; TypeScript, .NET, Dart, C++, and Rust accept a 2-arg custom
  `classifier` and do not emit `IFCELEMENTASSEMBLY`.
- **File tools** — `purge` and `repair` are in Python and TypeScript; the health
  report, `diff`, `quantities`, `evaluate`, face graphs and point clouds, the
  dataset builder, the provenance report and `scrub` are Python-only, and so is
  OpenUSD (`.usda`) export ([#731](https://github.com/iamahsanmehmood/openskp/issues/731)).
- **Smaller cross-port items** — `Definition.no_scale_mask` in Python, TypeScript,
  .NET, and Dart (present in C++ and Rust); reading 2021+ section planes in Dart;
  which section plane cuts ([#920](https://github.com/iamahsanmehmood/openskp/issues/920))
  in TypeScript, .NET, Dart and C++.

**Good first contribution?** Most of these have a real, SDK-verified Python or
C++ implementation to port from — the hard research is already done. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the workflow.

---

## Known bugs

### Classic (pre-2021 MFC) parser: remaining version gaps

Tracked in [issue #284](https://github.com/iamahsanmehmood/openskp/issues/284).
Classic files from SketchUp 3 through 2020 parse across all six readers on
synthetic, SDK-written, and real multi-version project saves. The real SketchUp 3
project save reads in all six readers since 1.8.0 (#705);
the remaining known gap is a real SketchUp 5 file in the wild (fails in TypeScript) — see
[docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)
for the version-by-version table and evidence.

### Fragments export: no native visibility field

The public ThatOpen Fragments schema has no field for per-layer visibility at
all. OpenSKP carries it via a `Model.metadata` JSON sidecar — a convention
this project defined, not part of the public schema. Any other tool reading
the same `.frag` file needs to know to look there. Not really "fixable" (it's
a property of the format), but worth knowing before building against it.

---

## Future ideas (not scheduled)

Bigger, not-yet-committed ideas worth remembering. Nothing here has an owner or a
timeline — they're parked, not planned.

- **Semantic diff beyond Python, and merging.** `openskp diff` (Python, 1.9.0)
  compares two files by content rather than internal IDs, since SketchUp's entity
  numbering isn't stable across saves. Ports to the other languages are open; a true
  3-way merge of concurrent geometric edits is a much harder, different problem this
  project isn't taking on.

---

## Reporting something

Bug reports and feature requests both go through
[GitHub Issues](https://github.com/iamahsanmehmood/openskp/issues/new/choose).
If you hit a language-parity gap not listed above, please file it — this page
and `docs/LANGUAGE_PARITY.md` are only as accurate as what's been reported.
