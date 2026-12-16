import { round6 } from './curves';
import { GlbPrimitive, MeshMetadata, SkpScene, worldPositions } from './model';
import { nodeFs, nodePath } from './node-builtins';

declare const process: any;

/**
 * Filter deciding whether a baked primitive is written.
 * `meshMetadata` is `scene.meshIndex[primitive.geomName]`.
 */
export type PrimitiveFilter = (
  primitive: GlbPrimitive,
  meshMetadata: MeshMetadata | undefined
) => boolean;

/** A COLLADA 1.4.1 document and the texture files it references. */
export interface DaeDocument {
  /** The document text (UTF-8 when written). */
  xml: string;
  /** Relative path (as referenced from the document) -> raw image bytes. */
  textures: Record<string, Uint8Array>;
  /** Triangles written. */
  triangleCount: number;
  /** `[[minX, minY, minZ], [maxX, maxY, maxZ]]` in Z-up metres, or `null` when empty. */
  bounds: [[number, number, number], [number, number, number]] | null;
}

/** Options for {@link toDAE} and {@link exportDAE}. */
export interface DaeOptions {
  /** Directory relative to the document where textures are referenced (default `'textures'`). */
  textureDir?: string;
  /** Optional filter deciding which baked primitives are written. */
  include?: PrimitiveFilter;
  /** Name of the document's visual scene (default `'SketchUp model'`). */
  name?: string;
}

const EXTENSIONS: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
};

const FIXED_TIMESTAMP = '1970-01-01T00:00:00Z';

const NCNAME_START: ReadonlyArray<readonly [number, number]> = [
  [0x41, 0x5a],
  [0x5f, 0x5f],
  [0x61, 0x7a],
  [0xc0, 0xd6],
  [0xd8, 0xf6],
  [0xf8, 0xff],
  [0x0401, 0x040c],
  [0x040e, 0x044f],
  [0x0451, 0x045c],
  [0x045e, 0x045f],
  [0x3041, 0x3094],
  [0x30a1, 0x30fa],
  [0x4e00, 0x9fa5],
  [0xac00, 0xd7a3],
];

const NCNAME_CONT_EXTRA: ReadonlyArray<readonly [number, number]> = [
  [0x2d, 0x2e],
  [0x30, 0x39],
  [0xb7, 0xb7],
  [0x30fc, 0x30fe],
];

function inRanges(cp: number, ranges: ReadonlyArray<readonly [number, number]>): boolean {
  for (const [lo, hi] of ranges) {
    if (cp >= lo && cp <= hi) return true;
  }
  return false;
}

function stripInvalidXml(input: string): string {
  let out = '';
  for (const ch of input) {
    const cp = ch.codePointAt(0)!;
    if (cp <= 0x1f && cp !== 0x09 && cp !== 0x0a && cp !== 0x0d) continue;
    out += ch;
  }
  return out;
}

/** Escape text content for XML 1.0, stripping forbidden C0 control characters. */
export function _xmlText(value: unknown): string {
  return stripInvalidXml(String(value))
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

/** Escape attribute value for XML 1.0, stripping forbidden C0 control characters. */
export function _xmlAttr(value: unknown): string {
  return _xmlText(value)
    .replace(/"/g, '&quot;')
    .replace(/\n/g, '&#10;')
    .replace(/\r/g, '&#13;')
    .replace(/\t/g, '&#9;');
}

/** Sanitize a COLLADA `name` attribute to a valid XML Schema 1.0 `xs:NCName`. */
export function _ncname(value: unknown, fallback = '_'): string {
  const text = stripInvalidXml(String(value));
  if (!text) return fallback;
  const chars: string[] = [];
  for (const ch of text) {
    const cp = ch.codePointAt(0)!;
    chars.push(inRanges(cp, NCNAME_START) || inRanges(cp, NCNAME_CONT_EXTRA) ? ch : '_');
  }
  const firstCp = chars[0].codePointAt(0)!;
  if (!inRanges(firstCp, NCNAME_START)) {
    chars.unshift('_');
  }
  return chars.join('');
}

function fmtFloat(v: number): string {
  if (v === 0) return '0';
  const r = round6(v);
  if (r === 0) return '0';
  const s = r.toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
  return s === '' || s === '-0' ? '0' : s;
}

function floats(values: ArrayLike<number>): string {
  const parts = new Array<string>(values.length);
  for (let i = 0; i < values.length; i++) {
    parts[i] = fmtFloat(values[i]);
  }
  return parts.join(' ');
}

function effectXml(mid: string, mat: any, imageId: string | null): string {
  const pbr = mat?.pbrMetallicRoughness ?? {};
  const base: number[] = Array.isArray(pbr.baseColorFactor) && pbr.baseColorFactor.length > 0
    ? pbr.baseColorFactor
    : [0.8, 0.8, 0.8, 1.0];
  const r = base[0] ?? 0.8;
  const g = base[1] ?? 0.8;
  const b = base[2] ?? 0.8;
  const a = base[3] ?? 1.0;

  let params = '';
  let diffuse: string;
  if (imageId !== null) {
    params =
      `<newparam sid="${imageId}-surface"><surface type="2D">` +
      `<init_from>${imageId}</init_from></surface></newparam>` +
      `<newparam sid="${imageId}-sampler"><sampler2D>` +
      `<source>${imageId}-surface</source></sampler2D></newparam>`;
    diffuse = `<texture texture="${imageId}-sampler" texcoord="UVSET0"/>`;
  } else {
    diffuse = `<color>${floats([r, g, b])} 1</color>`;
  }

  const transparent =
    a < 0.999
      ? `<transparent opaque="A_ONE"><color>1 1 1 ${floats([a])}</color></transparent>` +
        '<transparency><float>1</float></transparency>'
      : '';

  const doubleSided = mat?.doubleSided
    ? '<extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided></technique></extra>'
    : '';

  return (
    `<effect id="${mid}-fx"><profile_COMMON>${params}<technique sid="COMMON"><lambert>` +
    `<diffuse>${diffuse}</diffuse>${transparent}</lambert></technique>` +
    `</profile_COMMON>${doubleSided}</effect>`
  );
}

interface MaterialGroup {
  pos: number[];
  nor: number[];
  uv: number[];
  idx: number[];
}

/**
 * Build a COLLADA 1.4.1 document for a baked scene: one `<geometry>` per
 * material, Z-up, in metres, with per-vertex normals and texture coordinates.
 */
export function toDAE(scene: SkpScene, options?: DaeOptions): DaeDocument {
  const textureDir = options?.textureDir ?? 'textures';
  const include = options?.include;
  const name = options?.name ?? 'SketchUp model';

  const groups = new Map<number, MaterialGroup>();
  const meshIndex = scene.meshIndex ?? {};
  for (const prim of scene.glbPrimitives ?? []) {
    if (include && !include(prim, meshIndex[prim.geomName])) {
      continue;
    }
    const pos = worldPositions(prim);
    const count = Math.floor(pos.length / 3);
    if (!prim.indices || prim.indices.length === 0 || count === 0) {
      continue;
    }
    let group = groups.get(prim.materialIndex);
    if (!group) {
      group = { pos: [], nor: [], uv: [], idx: [] };
      groups.set(prim.materialIndex, group);
    }
    const base = Math.floor(group.pos.length / 3);
    const { normals: nor, uvs: uv } = prim;
    const hasNor = nor && nor.length === pos.length;
    const hasUv = uv && uv.length === 2 * count;
    for (let i = 0; i < count; i++) {
      const x = pos[3 * i];
      const y = pos[3 * i + 1];
      const z = pos[3 * i + 2];
      group.pos.push(x, -z, y);
      if (hasNor) {
        const nx = nor[3 * i];
        const ny = nor[3 * i + 1];
        const nz = nor[3 * i + 2];
        group.nor.push(nx, -nz, ny);
      } else {
        group.nor.push(0.0, 0.0, 1.0);
      }
      if (hasUv) {
        group.uv.push(uv[2 * i], uv[2 * i + 1]);
      } else {
        group.uv.push(0.0, 0.0);
      }
    }
    for (let i = 0; i < prim.indices.length; i++) {
      group.idx.push(base + prim.indices[i]);
    }
  }

  const strippedDir = textureDir.replace(/^\/+|\/+$/g, '');
  const prefix = strippedDir ? `${strippedDir}/` : '';
  const images = new Map<number, string>();
  const textures: Record<string, Uint8Array> = {};
  const effects: string[] = [];
  const materials: string[] = [];
  const geometries: string[] = [];
  const nodes: string[] = [];
  let triangles = 0;
  const lo: [number, number, number] = [Infinity, Infinity, Infinity];
  const hi: [number, number, number] = [-Infinity, -Infinity, -Infinity];

  const sortedMatIndices = [...groups.keys()].sort((a, b) => a - b);
  const sceneMaterials = scene.gltfMaterials ?? [];
  const sceneTextures = scene.textures ?? [];

  for (const mi of sortedMatIndices) {
    const group = groups.get(mi)!;
    const mat: any = mi >= 0 && mi < sceneMaterials.length ? sceneMaterials[mi] : {};
    const mid = `material${mi}`;
    const label = _ncname(mat?.name || mid, mid);
    const tex = mat?.pbrMetallicRoughness?.baseColorTexture;
    let imageId: string | null = null;
    const texIdx = typeof tex?.index === 'number' ? tex.index : -1;
    if (tex && texIdx >= 0 && texIdx < sceneTextures.length) {
      const texture = sceneTextures[texIdx];
      const fallbackExt = texture.mimeType.includes('/')
        ? texture.mimeType.slice(texture.mimeType.lastIndexOf('/') + 1)
        : texture.mimeType;
      const ext = EXTENSIONS[texture.mimeType] ?? fallbackExt;
      imageId = `image${texIdx}`;
      if (!images.has(texIdx)) {
        const relPath = `${prefix}texture${texIdx}.${ext}`;
        textures[relPath] = texture.data;
        images.set(texIdx, `<image id="${imageId}"><init_from>${_xmlText(relPath)}</init_from></image>`);
      }
    }
    effects.push(effectXml(mid, mat, imageId));
    materials.push(`<material id="${mid}" name="${label}"><instance_effect url="#${mid}-fx"/></material>`);

    const { pos, nor, uv, idx } = group;
    for (let i = 0; i < pos.length; i += 3) {
      for (let axis = 0; axis < 3; axis++) {
        const v = pos[i + axis];
        if (v < lo[axis]) lo[axis] = v;
        if (v > hi[axis]) hi[axis] = v;
      }
    }
    const nVert = Math.floor(pos.length / 3);
    const nTri = Math.floor(idx.length / 3);
    triangles += nTri;
    const gid = `geometry${mi}`;
    const xyz =
      '<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>';
    let uvSource = '';
    let uvInput = '';
    if (imageId !== null) {
      uvSource =
        `<source id="${gid}-uv"><float_array id="${gid}-uv-array" count="${uv.length}">` +
        `${floats(uv)}</float_array><technique_common>` +
        `<accessor source="#${gid}-uv-array" count="${nVert}" stride="2">` +
        '<param name="S" type="float"/><param name="T" type="float"/>' +
        '</accessor></technique_common></source>';
      uvInput = `<input semantic="TEXCOORD" source="#${gid}-uv" offset="0" set="0"/>`;
    }
    geometries.push(
      `<geometry id="${gid}" name="${label}"><mesh>` +
        `<source id="${gid}-position"><float_array id="${gid}-position-array" count="${pos.length}">` +
        `${floats(pos)}</float_array><technique_common>` +
        `<accessor source="#${gid}-position-array" count="${nVert}" stride="3">${xyz}` +
        '</accessor></technique_common></source>' +
        `<source id="${gid}-normal"><float_array id="${gid}-normal-array" count="${nor.length}">` +
        `${floats(nor)}</float_array><technique_common>` +
        `<accessor source="#${gid}-normal-array" count="${nVert}" stride="3">${xyz}` +
        '</accessor></technique_common></source>' +
        `${uvSource}` +
        `<vertices id="${gid}-vertices"><input semantic="POSITION" source="#${gid}-position"/></vertices>` +
        `<triangles material="${mid}" count="${nTri}">` +
        `<input semantic="VERTEX" source="#${gid}-vertices" offset="0"/>` +
        `<input semantic="NORMAL" source="#${gid}-normal" offset="0"/>${uvInput}` +
        `<p>${idx.join(' ')}</p></triangles></mesh></geometry>`
    );
    const bindUv =
      imageId !== null
        ? '<bind_vertex_input semantic="UVSET0" input_semantic="TEXCOORD" input_set="0"/>'
        : '';
    nodes.push(
      `<node id="node${mi}" name="${label}"><instance_geometry url="#${gid}">` +
        '<bind_material><technique_common>' +
        `<instance_material symbol="${mid}" target="#${mid}">${bindUv}</instance_material>` +
        '</technique_common></bind_material></instance_geometry></node>'
    );
  }

  const sortedImageKeys = [...images.keys()].sort((a, b) => a - b);
  const imagesXml =
    sortedImageKeys.length > 0
      ? `<library_images>${sortedImageKeys.map((k) => images.get(k)!).join('')}</library_images>`
      : '';
  const sceneBody =
    nodes.length > 0
      ? `<library_effects>${effects.join('')}</library_effects>` +
        `<library_materials>${materials.join('')}</library_materials>` +
        `<library_geometries>${geometries.join('')}</library_geometries>` +
        `<library_visual_scenes><visual_scene id="scene" name="${_ncname(name)}">` +
        `${nodes.join('')}</visual_scene></library_visual_scenes>` +
        '<scene><instance_visual_scene url="#scene"/></scene>'
      : '';
  const xml =
    '<?xml version="1.0" encoding="utf-8"?>\n' +
    '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">' +
    '<asset><contributor><authoring_tool>OpenSKP</authoring_tool></contributor>' +
    `<created>${FIXED_TIMESTAMP}</created><modified>${FIXED_TIMESTAMP}</modified>` +
    '<unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>' +
    `${imagesXml}${sceneBody}</COLLADA>\n`;

  const bounds: [[number, number, number], [number, number, number]] | null =
    triangles > 0 ? [lo, hi] : null;
  return { xml, textures, triangleCount: triangles, bounds };
}

/**
 * Write a baked scene to a COLLADA `.dae` file and its companion textures
 * (Node.js environment only).
 */
export function exportDAE(
  scene: SkpScene,
  outputPath: string,
  options?: Omit<DaeOptions, 'name'>
): DaeDocument {
  if (!(typeof process !== 'undefined' && process.versions && process.versions.node)) {
    throw new Error('exportDAE file writing is only supported in Node.js environment');
  }
  const fs = nodeFs();
  const path = nodePath();
  const stem = path.basename(outputPath, path.extname(outputPath));
  const doc = toDAE(scene, { ...options, name: stem });
  const outDir = path.dirname(outputPath);
  if (outDir && !fs.existsSync(outDir)) {
    fs.mkdirSync(outDir, { recursive: true });
  }
  fs.writeFileSync(outputPath, doc.xml, 'utf-8');
  for (const [rel, data] of Object.entries(doc.textures)) {
    const target = path.join(outDir, rel);
    const targetDir = path.dirname(target);
    if (targetDir && !fs.existsSync(targetDir)) {
      fs.mkdirSync(targetDir, { recursive: true });
    }
    fs.writeFileSync(target, data);
  }
  return doc;
}
