import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { main, SUPPORTED_FORMATS } from '../src/cli';

/**
 * The `openskp` command (#571). The expected counts are the ones the Python
 * command prints for the same sample (packages/python/tests/test_cli.py).
 */
const CHAIR_AND_TABLE = path.join(__dirname, '..', '..', '..', 'examples', 'web-viewer', 'samples', 'chair_and_table.skp');
const VERSION = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8')).version;

let out: string[];
let err: string[];
let tmp: string;

beforeEach(() => {
  out = [];
  err = [];
  vi.spyOn(console, 'log').mockImplementation((...args: unknown[]) => void out.push(args.join(' ')));
  vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => void err.push(args.join(' ')));
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-cli-'));
});

afterEach(() => {
  vi.restoreAllMocks();
  fs.rmSync(tmp, { recursive: true, force: true });
});

describe('openskp info', () => {
  it('prints the version, counts, tags and materials of the sample', () => {
    expect(main(['info', CHAIR_AND_TABLE])).toBe(0);
    expect(err).toEqual([]);
    expect(out).toEqual([
      `File:           ${CHAIR_AND_TABLE}`,
      'Version:        17.0.1',
      'Units:          unknown',
      'Definitions:    9',
      'Instances:      15',
      'Faces:          86',
      'Tags:           3',
      'Materials:      4',
      expect.stringMatching(/^Tag list: {7}/),
      expect.stringMatching(/^Material list: {2}/),
    ]);
    for (const tag of ['Layer0', 'Chair', 'Table']) expect(out[8]).toContain(tag);
    for (const material of ['Walnut', 'Oak', 'Charcoal Linen', 'Brass']) expect(out[9]).toContain(material);
  });

  it('runs info for a lone file argument', () => {
    expect(main([CHAIR_AND_TABLE])).toBe(0);
    expect(out[1]).toBe('Version:        17.0.1');
  });

  it('reports a missing file on stderr with exit code 1', () => {
    expect(main(['info', path.join(tmp, 'missing.skp')])).toBe(1);
    expect(out).toEqual([]);
    expect(err[0]).toMatch(/^Error: File not found/);
  });

  it('reports a file that is not a SketchUp file with exit code 1', () => {
    const bad = path.join(tmp, 'bad.skp');
    fs.writeFileSync(bad, 'not a sketchup file');
    expect(main(['info', bad])).toBe(1);
    expect(err[0]).toMatch(/^Error: Not a valid SketchUp file/);
  });
});

describe('openskp convert', () => {
  it.each(SUPPORTED_FORMATS)('writes %s', (ext) => {
    const dst = path.join(tmp, `chair_and_table${ext}`);
    const placement = ext === '.kmz' ? ['--latitude', '40.0', '--longitude', '-105.2'] : [];
    expect(main(['convert', CHAIR_AND_TABLE, dst, ...placement])).toBe(0);
    expect(err).toEqual([]);
    expect(out).toEqual([`Converted ${CHAIR_AND_TABLE} -> ${dst}`]);
    expect(fs.statSync(dst).size).toBeGreaterThan(0);
    if (ext === '.glb') {
      expect(fs.readFileSync(dst).subarray(0, 4).toString('latin1')).toBe('glTF');
    } else if (ext === '.json') {
      const payload = JSON.parse(fs.readFileSync(dst, 'utf8'));
      expect(payload.sketchup_version).toBe('{17.0.1}');
      expect(payload.total_definitions).toBe(9);
      expect(payload.scene_hierarchy).not.toBeNull();
    } else if (ext === '.obj') {
      expect(fs.existsSync(path.join(tmp, 'chair_and_table.mtl'))).toBe(true);
    } else if (ext === '.dae') {
      expect(fs.readFileSync(dst).subarray(0, 200).toString('utf8')).toContain('<COLLADA');
    } else if (ext === '.kmz') {
      expect(fs.readFileSync(dst).subarray(0, 2).toString('latin1')).toBe('PK');
    }
  });

  it('embeds textures and keeps components shared when asked (.glb only)', () => {
    const readJson = (file: string) => {
      const data = fs.readFileSync(file);
      return JSON.parse(data.subarray(20, 20 + data.readUInt32LE(12)).toString('utf8'));
    };
    const meshesPerNode = (gltf: any) => {
      const meshNodes = gltf.nodes.filter((n: any) => n.mesh !== undefined);
      return new Set(meshNodes.map((n: any) => n.mesh)).size / meshNodes.length;
    };
    // A model with textures: images only with --textures.
    const textured = path.join(__dirname, 'fixtures', 'capilla_quiroz_v17.skp');
    const plain = path.join(tmp, 'plain.glb');
    const withTextures = path.join(tmp, 'textures.glb');
    expect(main(['convert', textured, plain])).toBe(0);
    expect(main(['convert', textured, withTextures, '--textures'])).toBe(0);
    expect(readJson(plain).images ?? []).toHaveLength(0);
    expect(readJson(withTextures).images.length).toBeGreaterThan(0);

    // Repeated chairs: one mesh per placement when baked, shared with --instanced.
    const baked = path.join(tmp, 'baked.glb');
    const instanced = path.join(tmp, 'instanced.glb');
    expect(main(['convert', CHAIR_AND_TABLE, baked])).toBe(0);
    expect(main(['convert', CHAIR_AND_TABLE, instanced, '--instanced'])).toBe(0);
    expect(meshesPerNode(readJson(baked))).toBe(1);
    expect(meshesPerNode(readJson(instanced))).toBeLessThan(1);
    expect(err).toEqual([]);

    expect(main(['convert', CHAIR_AND_TABLE, path.join(tmp, 'model.stl'), '--textures'])).toBe(1);
    expect(err).toEqual(['Error: --textures/--instanced only apply to .glb output']);
  });

  it('accepts an upper-case extension', () => {
    const dst = path.join(tmp, 'model.STL');
    expect(main(['convert', CHAIR_AND_TABLE, dst])).toBe(0);
    expect(fs.statSync(dst).size).toBeGreaterThan(0);
  });

  it('rejects an unsupported or missing extension', () => {
    expect(main(['convert', CHAIR_AND_TABLE, path.join(tmp, 'model.3ds')])).toBe(1);
    expect(main(['convert', CHAIR_AND_TABLE, path.join(tmp, 'model')])).toBe(1);
    expect(err[0]).toMatch(/^Error: Unsupported output format '\.3ds'\. Supported formats: \.glb, /);
    expect(err[1]).toMatch(/has no file extension/);
    expect(fs.readdirSync(tmp)).toEqual([]);
  });
});

describe('openskp options and usage', () => {
  it('prints the package version', () => {
    expect(main(['--version'])).toBe(0);
    expect(out).toEqual([`openskp ${VERSION}`]);
  });

  it.each([[[]], [['-h']], [['--help']]])('prints the usage for %j', (argv) => {
    expect(main(argv)).toBe(0);
    expect(out[0]).toMatch(/^usage: openskp/);
    expect(out[0]).toContain('info FILE');
    expect(out[0]).toContain('convert FILE OUTPUT');
  });

  it.each([[['--nope']], [['frobnicate', 'a.skp']], [['info']], [['convert', 'a.skp']]])(
    'exits with 2 on a usage error: %j',
    (argv) => {
      expect(main(argv)).toBe(2);
      expect(out).toEqual([]);
      expect(err[0]).toMatch(/^usage: openskp/);
    }
  );
});
