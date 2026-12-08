import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { unzipSync } from 'fflate';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import {
  GeoLocation,
  MeshMetadata,
  SkpFile,
  SkpScene,
  _ncname,
  _xmlAttr,
  defaultInclude,
  exportDAE,
  exportKMZ,
  locationFromAttributes,
  locationFromModel,
  toDAE,
  toKML,
  toKMZBytes,
} from '../src/index';
import { main } from '../src/cli';

const FIXTURES = path.join(__dirname, 'fixtures');
const TEXTURED = path.join(FIXTURES, 'instance_textured_paint_2021.skp');
const NOT_GEOLOCATED = path.join(FIXTURES, 'SU_File.skp');

function sceneTriangles(scene: SkpScene): number {
  let sum = 0;
  for (const prim of scene.glbPrimitives) {
    sum += prim.indices.length;
  }
  return Math.floor(sum / 3);
}

function emptyScene(layerHidden: Record<string, boolean> = {}): SkpScene {
  return {
    sceneHierarchy: {
      name: 'ROOT_MODEL',
      nameIsGenerated: false,
      definitionName: 'ROOT_MODEL',
      layer: 'Layer0',
      positionMm: [0, 0, 0],
      properties: {},
      attributeDictionaries: {},
      definitionAttributeDictionaries: {},
      guid: '',
      children: [],
    },
    meshIndex: {},
    glbPrimitives: [],
    gltfMaterials: [],
    bounds: null,
    textures: [],
    layerHidden,
  };
}

/** Read local file headers in archive order to verify entry ordering (`doc.kml` first). */
function zipEntryOrder(zipBytes: Uint8Array): string[] {
  const names: string[] = [];
  const view = new DataView(zipBytes.buffer, zipBytes.byteOffset, zipBytes.byteLength);
  const decoder = new TextDecoder('utf-8');
  let offset = 0;
  while (offset + 30 <= zipBytes.length) {
    const sig = view.getUint32(offset, true);
    if (sig !== 0x04034b50) break;
    const compSize = view.getUint32(offset + 18, true);
    const nameLen = view.getUint16(offset + 26, true);
    const extraLen = view.getUint16(offset + 28, true);
    names.push(decoder.decode(zipBytes.subarray(offset + 30, offset + 30 + nameLen)));
    offset += 30 + nameLen + extraLen + compSize;
  }
  return names;
}

describe('COLLADA (.dae) export', () => {
  let tmp: string;

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-dae-'));
  });

  afterEach(() => {
    fs.rmSync(tmp, { recursive: true, force: true });
  });

  it('produces well-formed and complete COLLADA 1.4.1', () => {
    const scene = SkpFile.open(TEXTURED).buildScene();
    const doc = toDAE(scene);

    expect(doc.xml).toContain('version="1.4.1"');
    expect(doc.xml).toContain('<up_axis>Z_UP</up_axis>');
    expect(doc.xml).toContain('<unit name="meter" meter="1"/>');

    const triCounts = [...doc.xml.matchAll(/<triangles\b[^>]*\bcount="(\d+)"/g)].map((m) =>
      Number(m[1])
    );
    const written = triCounts.reduce((a, b) => a + b, 0);
    expect(written).toBe(doc.triangleCount);
    expect(doc.triangleCount).toBe(sceneTriangles(scene));

    // Every <p> index points inside its own vertex arrays.
    for (const geomMatch of doc.xml.matchAll(/<geometry\b[\s\S]*?<\/geometry>/g)) {
      const block = geomMatch[0];
      const accessorMatch = block.match(/<accessor\b[^>]*\bcount="(\d+)"/);
      expect(accessorMatch).not.toBeNull();
      const count = Number(accessorMatch![1]);
      const pMatch = block.match(/<p>([\s\S]*?)<\/p>/);
      expect(pMatch).not.toBeNull();
      const indices = pMatch![1].trim().split(/\s+/).map(Number);
      expect(indices.length).toBeGreaterThan(0);
      expect(Math.max(...indices)).toBeLessThan(count);
    }

    // Every image is shipped, and only those.
    const referenced = new Set(
      [...doc.xml.matchAll(/<image\b[^>]*><init_from>([^<]+)<\/init_from><\/image>/g)].map(
        (m) => m[1]
      )
    );
    expect(referenced).toEqual(new Set(Object.keys(doc.textures)));
    expect(referenced.size).toBeGreaterThan(0);
    for (const data of Object.values(doc.textures)) {
      const isPng =
        data[0] === 0x89 && data[1] === 0x50 && data[2] === 0x4e && data[3] === 0x47;
      const isJpeg = data[0] === 0xff && data[1] === 0xd8 && data[2] === 0xff;
      expect(isPng || isJpeg).toBe(true);
    }
  });

  it('converts glTF Y-up to COLLADA Z-up', () => {
    const scene = SkpFile.open(TEXTURED).buildScene();
    const doc = toDAE(scene);
    const ys: number[] = [];
    const zs: number[] = [];
    for (const p of scene.glbPrimitives) {
      for (let i = 1; i < p.positions.length; i += 3) ys.push(p.positions[i]);
      for (let i = 2; i < p.positions.length; i += 3) zs.push(p.positions[i]);
    }
    expect(doc.bounds).not.toBeNull();
    const [[, loY, loZ], [, hiY, hiZ]] = doc.bounds!;
    expect(loZ).toBeCloseTo(Math.min(...ys), 5);
    expect(hiZ).toBeCloseTo(Math.max(...ys), 5);
    expect(loY).toBeCloseTo(-Math.max(...zs), 5);
    expect(hiY).toBeCloseTo(-Math.min(...zs), 5);
  });

  it('supports include filter and writes textures on exportDAE', () => {
    const scene = SkpFile.open(TEXTURED).buildScene();
    const first = scene.glbPrimitives[0].geomName;
    const outPath = path.join(tmp, 'out', 'model.dae');
    const doc = exportDAE(scene, outPath, {
      include: (prim) => prim.geomName !== first,
    });
    expect(doc.triangleCount).toBe(
      sceneTriangles(scene) - Math.floor(scene.glbPrimitives[0].indices.length / 3)
    );
    expect(fs.readFileSync(outPath, 'utf-8')).toBe(doc.xml);
    for (const rel of Object.keys(doc.textures)) {
      expect(fs.statSync(path.join(tmp, 'out', rel)).isFile()).toBe(true);
    }
  });

  it('escapes XML attributes and sanitizes COLLADA NCNames', () => {
    expect(_xmlAttr('a<b>&"c"\n\x01')).toBe('a&lt;b&gt;&amp;&quot;c&quot;&#10;');
    expect(_ncname('[0037_SandyBrown]')).toBe('_0037_SandyBrown_');
    expect(_ncname('01 Wall\x01')).toBe('_01_Wall');
    expect(_ncname('SketchUp model')).toBe('SketchUp_model');
  });

  it('omits empty libraries and writes deterministic asset timestamps', () => {
    const untextured = SkpFile.open(NOT_GEOLOCATED).buildScene();
    const doc = toDAE(untextured);
    expect(doc.xml).toContain('<created>1970-01-01T00:00:00Z</created>');
    expect(doc.xml).toContain('<modified>1970-01-01T00:00:00Z</modified>');
    expect(doc.xml).not.toContain('<library_images>');

    const emptyDoc = toDAE(emptyScene());
    expect(emptyDoc.triangleCount).toBe(0);
    expect(emptyDoc.bounds).toBeNull();
    expect(emptyDoc.xml).not.toContain('<library_geometries>');
    expect(emptyDoc.xml).not.toContain('<scene>');
  });
});

describe('Geo-location and Google Earth (.kmz) export', () => {
  let tmp: string;
  let out: string[];
  let err: string[];

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-kmz-'));
    out = [];
    err = [];
    vi.spyOn(console, 'log').mockImplementation((...args: unknown[]) => void out.push(args.join(' ')));
    vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => void err.push(args.join(' ')));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    fs.rmSync(tmp, { recursive: true, force: true });
  });

  it('requires UsesGeoReferencing rather than the template default', () => {
    const model = SkpFile.open(NOT_GEOLOCATED).parse();
    expect(model.attributeDictionaries.GeoReference?.Latitude).toBeTruthy();
    expect(locationFromModel(model)).toBeNull();
  });

  it.each([true, 1, 'true', '1'])('computes heading from GeoReferenceNorthAngle (%j)', (flag) => {
    const loc = locationFromAttributes({
      GeoReference: {
        UsesGeoReferencing: flag,
        Latitude: 39.62,
        Longitude: 118.17,
        GeoReferenceNorthAngle: 359.25,
      },
    });
    expect(loc).not.toBeNull();
    expect(loc!.latitude).toBeCloseTo(39.62, 6);
    expect(loc!.longitude).toBeCloseTo(118.17, 6);
    expect(loc!.heading).toBeCloseTo(0.75, 6);
  });

  it('validates GeoLocation latitude and longitude ranges', () => {
    expect(() => new GeoLocation(91.0, 0.0)).toThrow(/latitude/);
    expect(() => new GeoLocation(0.0, 181.0)).toThrow(/longitude/);
  });

  it('skips location ground and hidden tags in defaultInclude', () => {
    const scene = emptyScene({ Layer0: false, 'Hidden tag': true });
    const include = defaultInclude(scene);
    const metaFor = (layer: string): MeshMetadata => ({
      name: 'm',
      definitionName: 'd',
      layer,
      positionMm: [0, 0, 0],
      properties: {},
      attributeDictionaries: {},
      path: '/m',
    });
    const dummyPrim = null as any;
    expect(include(dummyPrim, metaFor('Layer0'))).toBe(true);
    expect(include(dummyPrim, undefined)).toBe(true);
    for (const layer of [
      'Location Terrain',
      'Location Snapshot',
      'Google Earth Terrain',
      'Google Earth Snapshot',
      'Hidden tag',
    ]) {
      expect(include(dummyPrim, metaFor(layer))).toBe(false);
    }
  });

  it('throws when exporting KMZ without a geo-location', () => {
    expect(() => toKMZBytes(SkpFile.open(NOT_GEOLOCATED))).toThrow(/not geo-located/);
  });

  it('writes a KMZ archive with doc.kml first, model.dae, and all textures', () => {
    const location = new GeoLocation(39.6243, 118.1117, 0.75);
    const outPath = path.join(tmp, 'model.kmz');
    exportKMZ(SkpFile.open(TEXTURED), outPath, { location });

    const zipBytes = fs.readFileSync(outPath);
    const order = zipEntryOrder(zipBytes);
    expect(order[0]).toBe('doc.kml');

    const files = unzipSync(zipBytes);
    const decoder = new TextDecoder('utf-8');
    const kml = decoder.decode(files['doc.kml']);
    expect(kml).toContain('<href>models/model.dae</href>');
    expect(kml).toContain('<altitudeMode>relativeToGround</altitudeMode>');
    const modelBlock = kml.match(/<Model>([\s\S]*?)<\/Model>/)![1];
    expect(Number(modelBlock.match(/<latitude>([^<]+)<\/latitude>/)![1])).toBeCloseTo(39.6243, 6);
    expect(Number(modelBlock.match(/<longitude>([^<]+)<\/longitude>/)![1])).toBeCloseTo(118.1117, 6);
    expect(Number(modelBlock.match(/<heading>([^<]+)<\/heading>/)![1])).toBeCloseTo(0.75, 6);

    const collada = decoder.decode(files['models/model.dae']);
    for (const m of collada.matchAll(/<image\b[^>]*><init_from>([^<]+)<\/init_from><\/image>/g)) {
      expect(files[`models/${m[1]}`]).toBeDefined();
    }
  });

  it('rejects unknown altitudeMode', () => {
    expect(() =>
      toKML('x', new GeoLocation(0, 0), 'models/model.dae', { altitudeMode: 'onTheMoon' })
    ).toThrow(/altitudeMode/);
  });

  it('supports CLI convert to .dae and .kmz with explicit location', () => {
    const daeOut = path.join(tmp, 'model.dae');
    expect(main(['convert', TEXTURED, daeOut])).toBe(0);
    expect(fs.readFileSync(daeOut, 'utf-8')).toContain('<COLLADA');

    err.length = 0;
    const kmzOut = path.join(tmp, 'model.kmz');
    expect(main(['convert', NOT_GEOLOCATED, kmzOut])).toBe(1);
    expect(err.join('\n')).toContain('not geo-located');

    err.length = 0;
    expect(
      main(['convert', NOT_GEOLOCATED, kmzOut, '--latitude', '40.0', '--longitude', '-105.2'])
    ).toBe(0);
    const files = unzipSync(fs.readFileSync(kmzOut));
    expect(files['doc.kml']).toBeDefined();
    expect(files['models/model.dae']).toBeDefined();

    err.length = 0;
    expect(
      main(['convert', TEXTURED, path.join(tmp, 'x.obj'), '--latitude', '1', '--longitude', '2'])
    ).toBe(1);
    expect(err.join('\n')).toContain('only apply to .kmz');
  });
});
