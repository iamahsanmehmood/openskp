import { zipSync } from 'fflate';
import { PrimitiveFilter, _xmlAttr, toDAE } from './dae';
import type { SkpFile } from './index';
import { GlbPrimitive, MeshMetadata, SkpModel, SkpScene } from './model';
import { nodeFs, nodePath } from './node-builtins';

declare const process: any;

/** Tags SketchUp creates for the ground it imports with a geo-location. */
export const LOCATION_TAGS = /^(Location|Google Earth) (Terrain|Snapshot)$/;

/** Supported KML `<altitudeMode>` values. */
export const ALTITUDE_MODES = ['relativeToGround', 'absolute', 'clampToGround'] as const;
export type AltitudeMode = (typeof ALTITUDE_MODES)[number];

/** Where a model's origin sits on the globe. */
export class GeoLocation {
  readonly latitude: number;
  readonly longitude: number;
  readonly heading: number;

  constructor(latitude: number, longitude: number, heading = 0.0) {
    if (!Number.isFinite(latitude) || latitude < -90.0 || latitude > 90.0) {
      throw new RangeError(`latitude must be within [-90, 90], not ${latitude}`);
    }
    if (!Number.isFinite(longitude) || longitude < -180.0 || longitude > 180.0) {
      throw new RangeError(`longitude must be within [-180, 180], not ${longitude}`);
    }
    this.latitude = latitude;
    this.longitude = longitude;
    this.heading = heading;
  }
}

function isTruthy(value: unknown): boolean {
  if (typeof value === 'string') {
    const s = value.trim().toLowerCase();
    return s === '1' || s === 'true' || s === 'yes';
  }
  if (Array.isArray(value)) {
    return value.length > 0;
  }
  return Boolean(value);
}

function toFiniteFloat(value: unknown): number | null {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null;
  }
  if (typeof value === 'boolean') {
    return value ? 1.0 : 0.0;
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return null;
    const n = Number(trimmed);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/**
 * Read a {@link GeoLocation} from a model's attribute dictionaries, or `null`
 * unless `GeoReference.UsesGeoReferencing` is set.
 */
export function locationFromAttributes(
  attributeDictionaries: Record<string, Record<string, unknown>> | undefined | null
): GeoLocation | null {
  const geo = attributeDictionaries?.GeoReference;
  if (!geo || !isTruthy(geo.UsesGeoReferencing)) {
    return null;
  }
  const latitude = toFiniteFloat(geo.Latitude);
  const longitude = toFiniteFloat(geo.Longitude);
  if (latitude === null || longitude === null) {
    return null;
  }
  const northRaw = geo.GeoReferenceNorthAngle;
  const north = northRaw ? (toFiniteFloat(northRaw) ?? 0.0) : 0.0;
  let heading = (((360.0 - north) % 360.0) + 360.0) % 360.0;
  if (heading > 180.0) {
    heading -= 360.0;
  }
  return new GeoLocation(latitude, longitude, heading);
}

/** The model's own geo-location, or `null` if it has none. */
export function locationFromModel(model: SkpModel): GeoLocation | null {
  return locationFromAttributes(
    model.attributeDictionaries as Record<string, Record<string, unknown>>
  );
}

/**
 * Default KMZ primitive filter: skips SketchUp's imported location ground
 * (`Location Terrain`, `Location Snapshot`, `Google Earth Terrain`,
 * `Google Earth Snapshot`) and anything on a hidden tag.
 */
export function defaultInclude(scene: SkpScene): PrimitiveFilter {
  const hidden = new Set<string>();
  if (scene.layerHidden) {
    for (const [layerName, isHidden] of Object.entries(scene.layerHidden)) {
      if (isHidden) hidden.add(layerName);
    }
  }
  return (_prim: GlbPrimitive, meta: MeshMetadata | undefined): boolean => {
    const layer = meta?.layer ?? '';
    return !(LOCATION_TAGS.test(layer) || hidden.has(layer));
  };
}

function formatGeneral(v: number): string {
  if (v === 0 || !Number.isFinite(v)) return v === 0 ? '0' : String(v);
  const abs = Math.abs(v);
  const exp = Math.floor(Math.log10(abs));
  if (exp >= -4 && exp < 6) {
    const decimals = Math.max(0, 5 - exp);
    const s = v.toFixed(decimals);
    return decimals > 0 ? s.replace(/0+$/, '').replace(/\.$/, '') : s;
  }
  const [mantissa, rawExp] = v.toExponential(5).split('e');
  const cleanMantissa = mantissa.replace(/0+$/, '').replace(/\.$/, '');
  const sign = rawExp.startsWith('-') ? '-' : '+';
  const digits = rawExp.replace(/^[+-]/, '').padStart(2, '0');
  return `${cleanMantissa}e${sign}${digits}`;
}

/** Options for {@link toKML}. */
export interface KmlOptions {
  /** Altitude in metres, interpreted per `altitudeMode` (default `0`). */
  altitude?: number;
  /** `'relativeToGround'` (default), `'absolute'`, or `'clampToGround'`. */
  altitudeMode?: string;
  /** Model height in metres, used only to frame `<LookAt>` range. */
  height?: number;
}

/** Build the KML document placing one COLLADA model at `location`. */
export function toKML(
  name: string,
  location: GeoLocation,
  modelHref: string,
  options?: KmlOptions
): string {
  const altitude = options?.altitude ?? 0.0;
  const altitudeMode = options?.altitudeMode ?? 'relativeToGround';
  const height = options?.height ?? 0.0;
  if (!(ALTITUDE_MODES as readonly string[]).includes(altitudeMode)) {
    throw new Error(
      `altitudeMode must be one of (${ALTITUDE_MODES.join(', ')}), not ${JSON.stringify(altitudeMode)}`
    );
  }
  const lat = (location.latitude === 0 ? 0 : location.latitude).toFixed(8);
  const lon = (location.longitude === 0 ? 0 : location.longitude).toFixed(8);
  const viewRange = Math.max(200.0, 4.0 * height).toFixed(0);
  const heading = (location.heading === 0 ? 0 : location.heading).toFixed(6);
  return (
    '<?xml version="1.0" encoding="UTF-8"?>\n' +
    '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>' +
    `<name>${_xmlAttr(name)}</name><Placemark><name>${_xmlAttr(name)}</name>` +
    `<LookAt><longitude>${lon}</longitude><latitude>${lat}</latitude>` +
    '<altitude>0</altitude><heading>0</heading><tilt>60</tilt>' +
    `<range>${viewRange}</range><altitudeMode>relativeToGround</altitudeMode></LookAt>` +
    `<Model><altitudeMode>${altitudeMode}</altitudeMode>` +
    `<Location><longitude>${lon}</longitude><latitude>${lat}</latitude>` +
    `<altitude>${formatGeneral(altitude)}</altitude></Location>` +
    `<Orientation><heading>${heading}</heading><tilt>0</tilt><roll>0</roll></Orientation>` +
    '<Scale><x>1</x><y>1</y><z>1</z></Scale>' +
    `<Link><href>${_xmlAttr(modelHref)}</href></Link></Model></Placemark></Document></kml>\n`
  );
}

/** Options for {@link toKMZBytes} and {@link exportKMZ}. */
export interface KmzOptions {
  /** Explicit placement; read from the model's `GeoReference` when omitted. */
  location?: GeoLocation;
  /** Altitude in metres (default `0`). */
  altitude?: number;
  /** `'relativeToGround'` (default), `'absolute'`, or `'clampToGround'`. */
  altitudeMode?: string;
  /** Primitive filter; {@link defaultInclude} when omitted. */
  include?: PrimitiveFilter;
  /** Reuse an already-built scene instead of building one. */
  scene?: SkpScene;
  /** Placemark name; the file's stem (or `'model'`) when omitted. */
  name?: string;
}

function stemFromPath(filePath: string | undefined): string {
  if (!filePath) return 'model';
  const base = filePath.replace(/^.*[/\\]/, '');
  const dot = base.lastIndexOf('.');
  const stem = dot > 0 ? base.slice(0, dot) : base;
  return stem || 'model';
}

/** Build a KMZ archive (ZIP bytes) for a model. */
export function toKMZBytes(skp: SkpFile, options?: KmzOptions): Uint8Array {
  let location = options?.location ?? null;
  if (location === null) {
    location = locationFromModel(skp.parse());
    if (location === null) {
      const target = skp.path ?? '<buffer>';
      throw new Error(
        `${target} is not geo-located in SketchUp; pass location: new GeoLocation(latitude, longitude)`
      );
    }
  }
  const scene = options?.scene ?? skp.buildScene();
  const label = options?.name || stemFromPath(skp.path);
  const doc = toDAE(scene, {
    textureDir: 'textures',
    include: options?.include ?? defaultInclude(scene),
    name: label,
  });
  const height = doc.bounds ? doc.bounds[1][2] : 0.0;
  const kml = toKML(label, location, 'models/model.dae', {
    altitude: options?.altitude,
    altitudeMode: options?.altitudeMode,
    height,
  });

  const encoder = new TextEncoder();
  const entries: Record<string, Uint8Array> = {
    // Google Earth opens the first .kml in the archive, so it goes first.
    'doc.kml': encoder.encode(kml),
    'models/model.dae': encoder.encode(doc.xml),
  };
  for (const [rel, data] of Object.entries(doc.textures)) {
    entries[`models/${rel}`] = data;
  }
  return zipSync(entries, { level: 6 });
}

/** Write a Google Earth `.kmz` file for a model (Node.js environment only). */
export function exportKMZ(skp: SkpFile, outputPath: string, options?: KmzOptions): void {
  if (!(typeof process !== 'undefined' && process.versions && process.versions.node)) {
    throw new Error('exportKMZ file writing is only supported in Node.js environment');
  }
  const fs = nodeFs();
  const path = nodePath();
  const data = toKMZBytes(skp, options);
  const dir = path.dirname(outputPath);
  if (dir && !fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }
  fs.writeFileSync(outputPath, data);
}
