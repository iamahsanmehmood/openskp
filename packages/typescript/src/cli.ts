#!/usr/bin/env node
/**
 * The `openskp` command (`npx openskp info|convert`), the same commands and
 * output as the Python package's `openskp` command.
 *
 * Node.js only. Arguments are parsed with Node's own `util.parseArgs`; the
 * package gains no dependency for it.
 */

// Everything from './index' (the build keeps it as require('./index'), so
// dist/cli.js loads dist/index.js instead of carrying a second copy).
import { SkpFile, toGLB, toInstancedGLB, toJSON, exportOBJ, exportSTL, exportPLY, exportDXF, exportIFC } from './index';
import { nodeFs, nodePath } from './node-builtins';

declare const process: any;
declare const require: any;
declare const module: any;
declare const __dirname: string | undefined;

/** Output extensions `openskp convert` understands, matching Python's. */
export const SUPPORTED_FORMATS: readonly string[] = ['.glb', '.obj', '.stl', '.ply', '.dxf', '.ifc', '.json'];

const USAGE = `usage: openskp [-h] [--version] COMMAND ...

Inspect and convert SketchUp (.skp) files.

commands:
  info FILE            Show metadata, entity counts, tags, and materials for a .skp file
  convert FILE OUTPUT  Convert a .skp file to a target format (${SUPPORTED_FORMATS.join(', ')})

.glb options (a .glb file is written in metres, glTF's own unit):
  --textures           Embed the texture images (off by default: they can make the file much larger)
  --instanced          Store each component's mesh once and place it with transforms,
                       instead of a copy for every placement

options:
  -h, --help           show this help message and exit
  --version            show program's version number and exit

"openskp FILE" is short for "openskp info FILE".`;

/** The version in this package's package.json (one level above `src/` and `dist/`). */
function packageVersion(): string {
  try {
    const path = nodePath();
    const dir = typeof __dirname === 'string' ? __dirname : '.';
    const pkg = JSON.parse(nodeFs().readFileSync(path.join(dir, '..', 'package.json'), 'utf8'));
    return String(pkg.version);
  } catch {
    return 'unknown';
  }
}

function cmdInfo(file: string): number {
  const model = SkpFile.open(file).parse();
  const allDefs = [model.root, ...model.definitions.values()];
  const tagNames = model.layers.map((layer) => layer.name);
  const materialNames = model.materials.map((material) => material.name);

  const rows: Array<[string, string]> = [
    ['File:', file],
    ['Version:', model.version.replace(/^\{|\}$/g, '')],
    ['Units:', model.units || 'unknown'],
    ['Definitions:', String(model.definitions.size)],
    ['Instances:', String(allDefs.reduce((n, d) => n + d.instances.length, 0))],
    ['Faces:', String(allDefs.reduce((n, d) => n + d.faces.length, 0))],
    ['Tags:', String(model.layers.length)],
    ['Materials:', String(model.materials.length)],
    ['Tag list:', tagNames.length ? tagNames.join(', ') : '(none)'],
    ['Material list:', materialNames.length ? materialNames.join(', ') : '(none)'],
  ];
  for (const [label, value] of rows) {
    console.log(`${label.padEnd(15)} ${value}`);
  }
  return 0;
}

function writeFile(outputPath: string, data: Uint8Array | string): void {
  const fs = nodeFs();
  const dir = nodePath().dirname(outputPath);
  if (dir && !fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }
  fs.writeFileSync(outputPath, data);
}

interface GlbFlags {
  textures?: boolean;
  instanced?: boolean;
}

function cmdConvert(file: string, output: string, flags: GlbFlags = {}): number {
  const ext = nodePath().extname(output).toLowerCase();
  const supported = SUPPORTED_FORMATS.join(', ');
  if (!ext) {
    console.error(`Error: Output path '${output}' has no file extension. Supported formats: ${supported}`);
    return 1;
  }
  if (!SUPPORTED_FORMATS.includes(ext)) {
    console.error(`Error: Unsupported output format '${ext}'. Supported formats: ${supported}`);
    return 1;
  }
  if (ext !== '.glb' && (flags.textures || flags.instanced)) {
    console.error('Error: --textures/--instanced only apply to .glb output');
    return 1;
  }

  const skp = SkpFile.open(file);
  if (ext === '.json') {
    writeFile(output, JSON.stringify(toJSON(skp.parse(), skp.buildScene()), null, 2));
  } else if (ext === '.glb') {
    const textures = Boolean(flags.textures);
    writeFile(
      output,
      flags.instanced
        ? toInstancedGLB(skp.buildInstancedScene(), { textures })
        : toGLB(skp.buildScene(), { textures })
    );
  } else {
    const scene = skp.buildScene();
    if (ext === '.obj') exportOBJ(scene, output);
    else if (ext === '.stl') exportSTL(scene, output);
    else if (ext === '.ply') exportPLY(scene, output);
    else if (ext === '.dxf') exportDXF(scene, output);
    else exportIFC(scene, output);
  }
  console.log(`Converted ${file} -> ${output}`);
  return 0;
}

/**
 * Run the `openskp` command with `argv` (the arguments after the program
 * name) and return its exit code: 0 on success, 1 when the file could not be
 * read or written, 2 for a usage error.
 */
export function main(argv: readonly string[] = process.argv.slice(2)): number {
  const { parseArgs } = process.getBuiltinModule('node:util');
  let values: { help?: boolean; version?: boolean; textures?: boolean; instanced?: boolean };
  let positionals: string[];
  try {
    ({ values, positionals } = parseArgs({
      args: [...argv],
      options: {
        help: { type: 'boolean', short: 'h' },
        version: { type: 'boolean' },
        textures: { type: 'boolean' },
        instanced: { type: 'boolean' },
      },
      allowPositionals: true,
    }));
  } catch (err) {
    console.error(`${USAGE}\n\nError: ${(err as Error).message}`);
    return 2;
  }

  if (values.help) {
    console.log(USAGE);
    return 0;
  }
  if (values.version) {
    console.log(`openskp ${packageVersion()}`);
    return 0;
  }
  if (positionals.length === 0) {
    console.log(USAGE);
    return 0;
  }

  let [command, ...rest] = positionals;
  if (rest.length === 0 && command !== 'info' && command !== 'convert') {
    rest = [command];
    command = 'info';
  }

  const expected = command === 'info' ? 1 : command === 'convert' ? 2 : -1;
  if (expected === -1) {
    console.error(`${USAGE}\n\nError: unknown command '${command}'`);
    return 2;
  }
  if (rest.length !== expected) {
    const args = command === 'info' ? 'FILE' : 'FILE OUTPUT';
    console.error(`usage: openskp ${command} ${args}\n\nError: '${command}' takes ${expected} argument(s), got ${rest.length}`);
    return 2;
  }

  try {
    if (command === 'info') {
      if (values.textures || values.instanced) {
        console.error('Error: --textures/--instanced only apply to convert');
        return 2;
      }
      return cmdInfo(rest[0]);
    }
    return cmdConvert(rest[0], rest[1], { textures: values.textures, instanced: values.instanced });
  } catch (err) {
    console.error(`Error: ${err instanceof Error ? err.message : String(err)}`);
    return 1;
  }
}

if (typeof require !== 'undefined' && typeof module !== 'undefined' && require.main === module) {
  process.exitCode = main();
}
