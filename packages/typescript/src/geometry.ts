import { TlvNode, readF64, readI32, readU32, parseVarInt, parseTlvRecursive } from './parser';
import { TypedAttributeValue } from './blank-document';
import { ParseOptions, emitLog } from './observability';
import { EdgeFlagStore } from './edge-flags';
import { DefaultVertexStore, type VertexStore } from './vertex-store';
import { DefaultEdgeStore, type EdgeStore } from './edge-store';

export interface GeometryBuilderInstance {
  persistentId?: string;
  offset: number;
  id?: number | null;
  refGuid: string;
  refIdx: number;
  name: string;
  matrix: number[];
  materialId: number | null;
  /** Layer ID this instance belongs to (D007 -> D207), or null. Internal -
   * used for scene-graph layer inheritance, not part of the public API. */
  layerId?: number | null;
  hidden?: boolean;
  isGroup?: boolean;
  children: TlvNode[];
  /** Dynamic Component properties precomputed for legacy (pre-2021 MFC)
   * instances (see legacy.ts's extractLegacyDynamicProperties) - VFF
   * instances don't set this, since their properties come from a lazy
   * D007/DC05 TLV walk over `children` instead (see model.ts). */
  properties?: Record<string, string>;
  /** Every attribute dictionary precomputed for legacy (pre-2021 MFC)
   * instances (see legacy.ts's extractLegacyAttributeDictionaries). */
  attributeDicts?: Record<string, Record<string, VffAttrValue>>;
  typedAttributeDicts?: ReadonlyArray<[string, Record<string, TypedAttributeValue>]>;
}

export interface GeometryBuilderFace {
  loops: { edgeId: number; orientation: number }[][];
  normal: [number, number, number];
  materialId?: number | null;
  backMaterialId?: number | null;
  uvTransform?: number[] | null;
  uvTransformBack?: number[] | null;
  uvProjected?: boolean;
  uvProjectedBack?: boolean;
  /** Direction a projected texture is projected along, or null when the side
   * is not projected or the stored vector has no length. */
  uvProjection?: [number, number, number] | null;
  uvProjectionBack?: [number, number, number] | null;
  hidden?: boolean;
  persistentId?: number;
  /** Layer ID this face belongs to (VFF D007 -> D207, or classic drawbase), or null. */
  layerId?: number | null;
  attributeDicts?: Record<string, Record<string, VffAttrValue>>;
  typedAttributeDicts?: ReadonlyArray<[string, Record<string, TypedAttributeValue>]>;
}

/** The analytic frame of a Curve that is one arc: the points
 * `center + cos(t) * xAxis + sin(t) * yAxis` for `t` from `startAngle` to
 * `endAngle`. */
export interface ArcFrame {
  center: [number, number, number];
  normal: [number, number, number];
  xAxis: [number, number, number];
  yAxis: [number, number, number];
  startAngle: number;
  endAngle: number;
}

export class GeometryBuilder {
  /** id -> [x, y, z]. Backed by a flat Float64Array rather than a Map of
   * boxed arrays: see vertex-store.ts for the memory rationale. */
  vertices: VertexStore = new DefaultVertexStore();
  /** id -> [v1, v2]. Backed by flat typed arrays rather than a Map of
   * boxed pairs: see edge-store.ts for the memory rationale. */
  edges: EdgeStore = new DefaultEdgeStore();
  /** Edge id -> display flag byte (D307). Backed by a Uint8Array rather
   * than a Map: the value is one byte, and a Map entry costs ~30. */
  edgeFlags = new EdgeFlagStore();
  /** Edge id -> layer entity id (VFF D207 or classic drawbase layer id). */
  edgeLayers = new Map<number, number>();
  /** Edge id -> the entity id of the Curve the edge belongs to (SketchUp's
   * `Edge#curve`). Absent means the edge belongs to no curve. */
  edgeCurves = new Map<number, number>();
  /** Legacy edge slot -> persistent id (undefined for VFF, where edge id is already persistent). */
  edgePids?: Map<number, number>;
  /** Curve id -> its analytic arc, for the curves that are arcs. */
  arcCurves = new Map<number, ArcFrame>();
  faces = new Map<number, GeometryBuilderFace>(); // id -> face data
  instances: GeometryBuilderInstance[] = [];
  sectionPlanes: {
    plane: [number, number, number, number];
    name: string;
    label: string;
    hidden: boolean;
    layer?: string;
    layerId?: number | null;
  }[] = [];
  texts: {
    text: string;
    hidden: boolean;
    layer?: string;
    layerId?: number | null;
    point?: [number, number, number] | null;
    labelPoint?: [number, number, number] | null;
    leader?: [number, number, number] | null;
    screenPosition?: [number, number] | null;
    leaderType?: number;
    arrowType?: number;
    displayLeader?: boolean;
    materialId?: number | null;
  }[] = [];
  dimensions: {
    text: string;
    hidden: boolean;
    layer?: string;
    layerId?: number | null;
    materialId?: number | null;
    a?: [number, number, number] | null;
    b?: [number, number, number] | null;
    offset?: number;
    planeX?: [number, number, number] | null;
    normal?: [number, number, number] | null;
    offsetVector?: [number, number, number] | null;
  }[] = [];
  constructionLines: {
    point: [number, number, number];
    direction: [number, number, number];
    start: [number, number, number] | null;
    end: [number, number, number] | null;
    layerId?: number | null;
    hidden?: boolean;
  }[] = [];
  constructionPoints: { position: [number, number, number]; layerId?: number | null; hidden?: boolean }[] = [];
}

const WIN_GUID_ORDER = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];

/** Convert 16 Windows-order GUID bytes into a canonical 32-char uppercase UUID. */
export function guidFromWindowsBytes(bytes: Uint8Array): string {
  if (bytes.length !== 16) throw new Error('GUID must contain exactly 16 bytes');
  let hex = '';
  for (const idx of WIN_GUID_ORDER) {
    const h = bytes[idx].toString(16).toUpperCase();
    hex += h.length === 1 ? '0' + h : h;
  }
  return hex;
}

export interface ParsedDefinition {
  guid: string;
  name: string;
  isImage: boolean;
  isGroup?: boolean;
  alwaysFacesCamera: boolean;
  shadowsFaceSun?: boolean;
  attributeDictionaries?: Record<string, Record<string, VffAttrValue>>;
  typedAttributeDictionaries?: ReadonlyArray<[string, Record<string, TypedAttributeValue>]>;
  sectionPlanes?: {
    plane: [number, number, number, number];
    name: string;
    label: string;
    hidden: boolean;
    layer?: string;
    layerId?: number | null;
  }[];
  texts?: {
    text: string;
    hidden: boolean;
    layer?: string;
    layerId?: number | null;
    point?: [number, number, number] | null;
    labelPoint?: [number, number, number] | null;
    leader?: [number, number, number] | null;
    screenPosition?: [number, number] | null;
    leaderType?: number;
    arrowType?: number;
    displayLeader?: boolean;
    materialId?: number | null;
  }[];
  dimensions?: {
    text: string;
    hidden: boolean;
    layer?: string;
    layerId?: number | null;
    materialId?: number | null;
    a?: [number, number, number] | null;
    b?: [number, number, number] | null;
    offset?: number;
    planeX?: [number, number, number] | null;
    normal?: [number, number, number] | null;
    offsetVector?: [number, number, number] | null;
  }[];
  constructionLines?: {
    point: [number, number, number];
    direction: [number, number, number];
    start: [number, number, number] | null;
    end: [number, number, number] | null;
    layerId?: number | null;
    hidden?: boolean;
  }[];
  constructionPoints?: { position: [number, number, number]; layerId?: number | null; hidden?: boolean }[];
  builder: GeometryBuilder;
}

export function findChildTag(nodes: TlvNode[], target: string): TlvNode | null {
  for (const n of nodes) {
    if (n.tag === target) {
      return n;
    }
    const res = findChildTag(n.children, target);
    if (res) return res;
  }
  return null;
}

export function findAllNodesRec(nodes: TlvNode[], targetTag: string, results: TlvNode[]): void {
  for (const n of nodes) {
    if (n.tag === targetTag) {
      results.push(n);
    }
    findAllNodesRec(n.children, targetTag, results);
  }
}

export function extractEntityId(node: TlvNode): number | null {
  for (const child of node.children) {
    if (child.tag === 'DE05') {
      return parseVarInt(child.payload, 0, child.payload.length);
    }
    if (child.tag === 'DC05') {
      const payload = child.payload;
      if (payload.length >= 6 && payload[0] === 0xDE && payload[1] === 0x05) {
        const de05Len = readU32(payload, 2);
        return parseVarInt(payload, 6, de05Len);
      } else {
        return parseVarInt(payload, 0, payload.length);
      }
    }
  }
  for (const child of node.children) {
    const res = extractEntityId(child);
    if (res !== null) return res;
  }
  return null;
}

/** Walk a raw payload as a flat TLV sequence; returns [tag, body] pairs. */
function tlvFlat(payload: Uint8Array): [string, Uint8Array][] {
  let pos = 0;
  const out: [string, Uint8Array][] = [];
  while (pos <= payload.length - 6) {
    const tagBytes = payload.subarray(pos, pos + 2);
    let tagHex = '';
    for (let i = 0; i < 2; i++) {
      const h = tagBytes[i].toString(16).toUpperCase();
      tagHex += h.length === 1 ? '0' + h : h;
    }
    const size = readU32(payload, pos + 2);
    if (pos + 6 + size > payload.length) break;
    out.push([tagHex, payload.subarray(pos + 6, pos + 6 + size)]);
    pos += 6 + size;
  }
  return out;
}

function findFlat(seq: [string, Uint8Array][], tag: string): Uint8Array | null {
  for (const [t, body] of seq) {
    if (t === tag) return body;
  }
  return null;
}

/**
 * Per-face texture-mapping matrices from a face's DC05 entity-info blob.
 *
 * A positioned / photo-fitted texture stores its mapping per face under
 * DC05 -> DD05 -> B136 -> B236 -> 1027 -> 1127 (front) / 1227 (back)
 * -> 1327 -> 1527: a 3x3 row-major matrix of f64 that maps
 * texture space -> face plane; consumers invert it to get UVs
 * (see the Face.uvTransform docs in index.ts for the exact recipe).
 *
 * Returns [front, back] - each a 9-element array of numbers, or null when
 * the face carries no positioned mapping on that side.
 */
export function extractUvTransforms(
  dc05Payload: Uint8Array
): [number[] | null, number[] | null] {
  const { front, back } = extractUvMapping(dc05Payload);
  return [front.transform, back.transform];
}

export interface FaceSideUvMapping {
  transform: number[] | null;
  projection: [number, number, number] | null;
}

/** A projection direction read from a file, or null when it has no length. */
export function uvProjectionVector(v: number[]): [number, number, number] | null {
  return v[0] * v[0] + v[1] * v[1] + v[2] * v[2] > 1e-18 ? [v[0], v[1], v[2]] : null;
}

/**
 * Both sides' texture mapping: the matrix of {@link extractUvTransforms}, and
 * from the same 1327 record the direction (1627, three f64) a projected texture
 * (1427, bit 1) is projected along.
 */
export function extractUvMapping(
  dc05Payload: Uint8Array
): { front: FaceSideUvMapping; back: FaceSideUvMapping } {
  const none = (): FaceSideUvMapping => ({ transform: null, projection: null });
  const mapping = { front: none(), back: none() };
  const dd05 = findFlat(tlvFlat(dc05Payload), 'DD05');
  if (dd05 === null) return mapping;
  const b136 = findFlat(tlvFlat(dd05), 'B136');
  if (b136 === null) return mapping;
  const b236 = findFlat(tlvFlat(b136), 'B236');
  if (b236 === null) return mapping;
  const t1027 = findFlat(tlvFlat(b236), '1027');
  if (t1027 === null) return mapping;
  const sides = tlvFlat(t1027);
  for (const [key, sideTag] of [['front', '1127'], ['back', '1227']] as const) {
    const side = findFlat(sides, sideTag);
    if (side === null) continue;
    const t1327 = findFlat(tlvFlat(side), '1327');
    if (t1327 === null) continue;
    const fields = tlvFlat(t1327);
    const t1527 = findFlat(fields, '1527');
    if (t1527 !== null && t1527.length === 72) {
      const mat: number[] = [];
      for (let i = 0; i < 9; i++) {
        mat.push(readF64(t1527, i * 8));
      }
      mapping[key].transform = mat;
    }
    const t1427 = findFlat(fields, '1427');
    if (t1427 === null || t1427.length < 4 || (t1427[0] & 2) === 0) continue;
    const t1627 = findFlat(fields, '1627');
    if (t1627 !== null && t1627.length === 24) {
      mapping[key].projection = uvProjectionVector([readF64(t1627, 0), readF64(t1627, 8), readF64(t1627, 16)]);
    }
  }
  return mapping;
}

export function extractGeometryFromNodes(
  elements: TlvNode[],
  builder: GeometryBuilder,
  options?: ParseOptions
): void {
  for (const el of elements) {
    const tag = el.tag;

    if (tag === 'C409') {
      const vId = extractEntityId(el);
      const c509 = findChildTag(el.children, 'C509');
      if (vId !== null && c509 && c509.payload.length >= 24) {
        const x = readF64(c509.payload, 0);
        const y = readF64(c509.payload, 8);
        const z = readF64(c509.payload, 16);
        builder.vertices.set(vId, [x, y, z]);
      }
    } else if (tag === 'B80B') {
      const eId = extractEntityId(el);
      if (eId !== null) {
        const v1Node = findChildTag(el.children, 'B90B');
        const v2Node = findChildTag(el.children, 'BA0B');
        const v1 = v1Node ? parseVarInt(v1Node.payload, 0, v1Node.payload.length) : null;
        const v2 = v2Node ? parseVarInt(v2Node.payload, 0, v2Node.payload.length) : null;
        builder.edges.set(eId, [v1, v2]);

        // D007 -> D307 = edge display flags: base 0x06, plus 0x01 hidden,
        // 0x08|0x10 soft/smooth.
        const d007 = el.children.find((c) => c.tag === 'D007');
        if (d007) {
          const d307 = d007.children.find((c) => c.tag === 'D307');
          if (d307 && d307.payload.length > 0) {
            builder.edgeFlags.set(eId, d307.payload[0]);
          }
          const d207 = d007.children.find((c) => c.tag === 'D207');
          if (d207 && d207.payload.length > 0) {
            builder.edgeLayers.set(eId, parseVarInt(d207.payload, 0, d207.payload.length));
          }
        }

        // BB0B = the parent Curve's entity id (Edge#curve).
        const bb0b = findChildTag(el.children, 'BB0B');
        if (bb0b && bb0b.payload.length > 0) {
          const curveId = parseVarInt(bb0b.payload, 0, bb0b.payload.length);
          if (curveId) builder.edgeCurves.set(eId, curveId);
        }
      }
    } else if (tag === '2C4C') {
      // A Curve (384A: its entity id and edge count) and, when the curve is an
      // arc, 2D4C: 16 doubles - center, normal, the plane constant, x axis,
      // y axis, radius, start angle, end angle. Checked against SketchUp
      // 2025's own SUArcCurve getters.
      const curve = findChildTag(el.children, '384A');
      const arc = findChildTag(el.children, '2D4C');
      if (curve && arc && arc.payload.length === 128) {
        const curveId = extractEntityId(curve);
        if (curveId !== null) {
          const f = (i: number) => readF64(arc.payload, i * 8);
          builder.arcCurves.set(curveId, {
            center: [f(0), f(1), f(2)],
            normal: [f(3), f(4), f(5)],
            xAxis: [f(7), f(8), f(9)],
            yAxis: [f(10), f(11), f(12)],
            startAngle: f(14),
            endAngle: f(15),
          });
        }
      }
    } else if (tag === 'AC0D') {
      const fId = extractEntityId(el);
      if (fId !== null) {
        let normal: [number, number, number] = [0.0, 0.0, 1.0];
        const ad0d = findChildTag(el.children, 'AD0D');
        if (ad0d && ad0d.payload.length >= 24) {
          const nx = readF64(ad0d.payload, 0);
          const ny = readF64(ad0d.payload, 8);
          const nz = readF64(ad0d.payload, 16);
          normal = [nx, ny, nz];
        }

        const ae0d = findChildTag(el.children, 'AE0D');
        const loops: { edgeId: number; orientation: number }[][] = [];
        if (ae0d) {
          const loopNodes: TlvNode[] = [];
          findAllNodesRec(ae0d.children, '9411', loopNodes);
          for (const ln of loopNodes) {
            const coEdges: { edgeId: number; orientation: number }[] = [];
            const coNodes: TlvNode[] = [];
            findAllNodesRec(ln.children, 'A00F', coNodes);
            for (const cn of coNodes) {
              const payload = cn.payload;
              let edgeId: number | null = null;
              let orient: number | null = null;
              let subPos = 0;
              while (subPos < payload.length - 6) {
                const subSize = readU32(payload, subPos + 2);
                if (subPos + 6 + subSize <= payload.length) {
                  const val = parseVarInt(payload, subPos + 6, subSize);
                  if (payload[subPos] === 0xA1 && payload[subPos + 1] === 0x0F) {
                    edgeId = val;
                  } else if (payload[subPos] === 0xA2 && payload[subPos + 1] === 0x0F) {
                    orient = val;
                  }
                }
                subPos += 6 + subSize;
              }
              if (edgeId !== null && orient !== null) {
                // Normalize to the documented CoEdge contract (+1 = same
                // direction as the edge, -1 = reversed) - the raw A20F
                // value is SketchUp's own bit (0 = forward, 1 = reversed).
                coEdges.push({ edgeId, orientation: orient === 0 ? 1 : -1 });
              }
            }
            if (coEdges.length > 0) {
              loops.push(coEdges);
            }
          }
        }
        let faceMatId: number | null = null;
        let faceLayerId: number | null = null;
        let uv: ReturnType<typeof extractUvMapping> | null = null;
        let faceHidden = false;
        let faceAttrDicts: Record<string, Record<string, VffAttrValue>> | undefined;
        const d007 = el.children.find((c) => c.tag === 'D007');
        if (d007) {
          const d107 = d007.children.find((c) => c.tag === 'D107');
          if (d107) {
            faceMatId = parseVarInt(d107.payload, 0, d107.payload.length);
          }
          const d207 = d007.children.find((c) => c.tag === 'D207');
          if (d207 && d207.payload.length > 0) {
            faceLayerId = parseVarInt(d207.payload, 0, d207.payload.length);
          }
          const dc05 = d007.children.find((c) => c.tag === 'DC05');
          if (dc05) {
            uv = extractUvMapping(dc05.payload);
            if (findFlat(tlvFlat(dc05.payload), 'DD05') !== null) {
              const dicts = extractAttributeDictionaries(d007, options);
              if (Object.keys(dicts).length > 0) {
                faceAttrDicts = dicts;
              }
            }
          }
          // D307 = display flags, same record edges already read (base
          // 0x06, +0x01 hidden) - faces carry the identical tag under
          // their own D007 container.
          const d307 = d007.children.find((c) => c.tag === 'D307');
          if (d307 && d307.payload.length > 0) {
            faceHidden = (d307.payload[0] & 0x01) !== 0;
          }
        }
        // Back-side material: the AF0D child of the face node (a face
        // painted only on its back - common when the author paints the
        // visible side of a downward-facing cap - carries AF0D but no
        // D107).
        let backMatId: number | null = null;
        const af0d = el.children.find((c) => c.tag === 'AF0D');
        if (af0d && af0d.payload.length > 0) {
          backMatId = parseVarInt(af0d.payload, 0, af0d.payload.length);
        }
        builder.faces.set(fId, {
          loops,
          normal,
          materialId: faceMatId,
          backMaterialId: backMatId,
          uvTransform: uv?.front.transform ?? null,
          uvTransformBack: uv?.back.transform ?? null,
          uvProjection: uv?.front.projection ?? null,
          uvProjectionBack: uv?.back.projection ?? null,
          hidden: faceHidden,
          layerId: faceLayerId,
          attributeDicts: faceAttrDicts,
        });
      }
    } else if (tag === '6419') {
      const nodesToSearch = el.children.length > 0 ? el.children : [el];
      let guid: string | null = null;
      let defIdx: number | null = null;
      let name: string | null = null;
      const matrix: number[] = [];

      const guidNode = findChildTag(nodesToSearch, '6819');
      if (guidNode && guidNode.payload.length === 16) {
        guid = guidFromWindowsBytes(guidNode.payload);
      }

      const defIdxNode = findChildTag(nodesToSearch, '6719');
      if (defIdxNode) {
        defIdx = parseVarInt(defIdxNode.payload, 0, defIdxNode.payload.length);
      }

      const nameNode = findChildTag(nodesToSearch, '6519');
      if (nameNode) {
        try {
          const decoder = new TextDecoder('utf-8');
          name = decoder.decode(nameNode.payload);
        } catch (e) {
          name = '';
          emitLog(options, 'debug', `Failed to decode instance name: ${(e as Error).message}`);
        }
      }

      const matNode = findChildTag(nodesToSearch, '6619');
      if (matNode && matNode.payload.length >= 104) {
        for (let idx = 0; idx < 13; idx++) {
          matrix.push(readF64(matNode.payload, idx * 8));
        }
      }

      // Instance-level material (SketchUp "paint the component"): same
      // D007/D107 structure faces use. Faces whose own materialId is null
      // inherit this - the SDK resolves that inheritance when exporting,
      // so consumers need the raw value to do the same.
      let instMatId: number | null = null;
      let instLayerId: number | null = null;
      let instHidden = false;
      let instPid = '';
      let instAttrDicts: Record<string, Record<string, VffAttrValue>> | undefined;
      let instProps: Record<string, string> | undefined;
      const d007 = el.children.find((c) => c.tag === 'D007');
      if (d007) {
        const dc05 = d007.children.find((c) => c.tag === 'DC05');
        if (dc05 && dc05.payload.length > 0) {
          let idb = dc05.payload;
          if (idb.length >= 6 && idb[0] === 0xde && idb[1] === 0x05) {
            const z = readU32(idb, 2);
            if (z <= idb.length - 6) idb = idb.subarray(6, 6 + z);
          }
          for (let k = 0; k < idb.length; k++) {
            const h = idb[k].toString(16).toUpperCase();
            instPid += h.length === 1 ? '0' + h : h;
          }
          if (findFlat(tlvFlat(dc05.payload), 'DD05') !== null) {
            const dicts = extractAttributeDictionaries(d007, options);
            if (Object.keys(dicts).length > 0) {
              instAttrDicts = dicts;
              const dynamic = dicts['dynamic_attributes'];
              if (dynamic) {
                instProps = {};
                for (const key of Object.keys(dynamic)) {
                  instProps[key] = stringifyVffAttrValue(dynamic[key]);
                }
              }
            }
          }
        }
        const d107 = d007.children.find((c) => c.tag === 'D107');
        if (d107) {
          instMatId = parseVarInt(d107.payload, 0, d107.payload.length);
        }
        const d207 = d007.children.find((c) => c.tag === 'D207');
        if (d207 && d207.payload.length > 0) {
          const p = d207.payload;
          instLayerId = p.length === 1 ? p[0] : parseVarInt(p, 0, p.length);
        }
        // D307 = display flags, same record edges/faces already read
        // (base 0x06, +0x01 hidden).
        const d307 = d007.children.find((c) => c.tag === 'D307');
        if (d307 && d307.payload.length > 0) {
          instHidden = (d307.payload[0] & 0x01) !== 0;
        }
      }

      builder.instances.push({
        persistentId: instPid,
        offset: el.offset,
        id: extractEntityId(el),
        refGuid: guid || '',
        refIdx: defIdx !== null ? defIdx : -1,
        name: name || '',
        matrix: matrix,
        materialId: instMatId,
        layerId: instLayerId,
        hidden: instHidden,
        properties: instProps,
        attributeDicts: instAttrDicts,
        children: el.children,
      });
    } else if (tag === '6942') {
      // VFF guide line (9113 -> 6942 -> 6A42): 3 point doubles,
      // 3 direction doubles, then the start/end distance parameters;
      // 6842 -> D007 holds D307 (display flags, +0x01 hidden) and D207 (layer id).
      const body = findChildTag(el.children, '6A42');
      if (body && body.payload.length >= 64) {
        const p = body.payload;
        const point: [number, number, number] = [readF64(p, 0), readF64(p, 8), readF64(p, 16)];
        const direction: [number, number, number] = [readF64(p, 24), readF64(p, 32), readF64(p, 40)];
        const endpoint = (distance: number): [number, number, number] | null =>
          Math.abs(distance) < 1e20
            ? [
                point[0] + direction[0] * distance,
                point[1] + direction[1] * distance,
                point[2] + direction[2] * distance,
              ]
            : null;
        const flagsNode = findChildTag(el.children, 'D307');
        const hidden = flagsNode && flagsNode.payload.length > 0 ? (flagsNode.payload[0] & 0x01) !== 0 : false;
        const layerNode = findChildTag(el.children, 'D207');
        const layerId =
          layerNode && layerNode.payload.length > 0
            ? parseVarInt(layerNode.payload, 0, layerNode.payload.length)
            : null;
        builder.constructionLines.push({
          point,
          direction,
          start: endpoint(readF64(p, 48)),
          end: endpoint(readF64(p, 56)),
          layerId,
          hidden,
        });
      }
    } else if (tag === '6C42') {
      // VFF guide point (9213 -> 6C42 -> 6D42).
      const pos = findChildTag(el.children, '6D42');
      if (pos && pos.payload.length >= 24) {
        const flagsNode = findChildTag(el.children, 'D307');
        const hidden = flagsNode && flagsNode.payload.length > 0 ? (flagsNode.payload[0] & 0x01) !== 0 : false;
        const layerNode = findChildTag(el.children, 'D207');
        const layerId =
          layerNode && layerNode.payload.length > 0
            ? parseVarInt(layerNode.payload, 0, layerNode.payload.length)
            : null;
        builder.constructionPoints.push({
          position: [readF64(pos.payload, 0), readF64(pos.payload, 8), readF64(pos.payload, 16)],
          layerId,
          hidden,
        });
      }
    } else if (tag === '5C44') {
      // VFF section plane (9313 -> 5C44 -> 5D44 plane, 5E44 name, 5F44 symbol, D007 drawbase).
      const planeNode = findChildTag(el.children, '5D44');
      const nameNode = findChildTag(el.children, '5E44');
      const symbolNode = findChildTag(el.children, '5F44');
      const flagsNode = findChildTag(el.children, 'D307');
      const hidden = flagsNode && flagsNode.payload.length > 0 ? (flagsNode.payload[0] & 0x01) !== 0 : false;
      const layerNode = findChildTag(el.children, 'D207');
      const layerId =
        layerNode && layerNode.payload.length > 0
          ? parseVarInt(layerNode.payload, 0, layerNode.payload.length)
          : null;
      const plane: [number, number, number, number] =
        planeNode && planeNode.payload.length === 32
          ? [
              readF64(planeNode.payload, 0),
              readF64(planeNode.payload, 8),
              readF64(planeNode.payload, 16),
              readF64(planeNode.payload, 24),
            ]
          : [0.0, 0.0, 1.0, 0.0];
      const decoder = new TextDecoder('utf-8');
      builder.sectionPlanes.push({
        plane,
        name: nameNode ? decoder.decode(nameNode.payload) : '',
        label: symbolNode ? decoder.decode(symbolNode.payload) : '',
        hidden,
        layerId,
      });
    } else if (el.children && el.children.length > 0) {
      extractGeometryFromNodes(el.children, builder, options);
    }
  }
}

export function collectLayers(
  nodes: TlvNode[],
  layerIdToName: Map<number, string> = new Map(),
  options?: ParseOptions,
  layerHidden?: Map<string, boolean>,
  layerStyles?: Map<string, number>,
  layerFolderToName?: Map<string, string>
): Map<number, string> {
  for (const el of nodes) {
    if (el.tag === '993A') {
      for (const child of el.children) {
        if (child.tag === '8C3C') {
          const dc05 = findChildTag(child.children, 'DC05');
          const nameNode = findChildTag(child.children, '8D3C');
          if (dc05 && nameNode) {
            const payload = dc05.payload;
            let lId: number;
            if (payload.length >= 6 && payload[0] === 0xDE && payload[1] === 0x05) {
              const de05Len = readU32(payload, 2);
              lId = parseVarInt(payload, 6, de05Len);
            } else {
              lId = parseVarInt(payload, 0, payload.length);
            }
            let lName = '';
            try {
              const decoder = new TextDecoder('utf-8');
              lName = decoder.decode(nameNode.payload);
            } catch (e) {
              emitLog(options, 'debug', `Failed to decode layer name for id ${lId}: ${(e as Error).message}`);
            }
            layerIdToName.set(lId, lName);

            if (layerFolderToName) {
              const matWrap = findChildTag(child.children, '8F3C');
              if (matWrap && matWrap.payload.length >= 6) {
                const pl = matWrap.payload;
                let pos = 0;
                while (pos <= pl.length - 6) {
                  const subSize = readU32(pl, pos + 2);
                  if (pos + 6 + subSize > pl.length) break;
                  if (pl[pos] === 0xc8 && pl[pos + 1] === 0x32) {
                    let ip = pos + 6;
                    const iend = pos + 6 + subSize;
                    while (ip <= iend - 6) {
                      const iSize = readU32(pl, ip + 2);
                      if (ip + 6 + iSize > iend) break;
                      if (pl[ip] === 0xcc && pl[ip + 1] === 0x32) {
                        const decoder = new TextDecoder('utf-8');
                        layerFolderToName.set(decoder.decode(pl.subarray(ip + 6, ip + 6 + iSize)), lName);
                      }
                      ip += 6 + iSize;
                    }
                  }
                  pos += 6 + subSize;
                }
              }
            }

            // 8E3C: a single byte, 1 = hidden / 0 = visible - confirmed
            // byte-for-byte against a real production file's own Tags
            // panel (openskp FrameSmart pipeline report, 2026-09-08):
            // every layer showing a hollow (hidden) eye icon had
            // 8E3C=01, every visible one had 8E3C=00. Mirrors Python's
            // own collect_layers exactly (openskp#285) - the VFF-format
            // counterpart of the legacy format's already-known
            // layer-hidden flag.
            if (layerHidden) {
              const hiddenNode = findChildTag(child.children, '8E3C');
              if (hiddenNode && hiddenNode.payload.length > 0) {
                layerHidden.set(lName, hiddenNode.payload[0] === 1);
              }
            }
            if (layerStyles) {
              const styleNode = findChildTag(child.children, '913C');
              if (styleNode && styleNode.payload.length > 0) {
                const sp = styleNode.payload;
                const sid =
                  sp.length >= 6 && sp[0] === 0xDE && sp[1] === 0x05
                    ? parseVarInt(sp, 6, readU32(sp, 2))
                    : parseVarInt(sp, 0, sp.length);
                if (sid) {
                  layerStyles.set(lName, sid);
                }
              }
            }
          }
        }
      }
    }
    if (el.children && el.children.length > 0) {
      collectLayers(el.children, layerIdToName, options, layerHidden, layerStyles, layerFolderToName);
    }
  }
  return layerIdToName;
}

function collectLineStylesBuf(payload: Uint8Array, out: Map<number, string>): void {
  const decoder = new TextDecoder('utf-8');
  for (const [rtag, rbody] of tlvFlat(payload)) {
    if (rtag === '7640') {
      let id = 0;
      let name = '';
      for (const [ctag, cbody] of tlvFlat(rbody)) {
        if (ctag === 'DC05' && cbody.length > 0) {
          id =
            cbody.length >= 6 && cbody[0] === 0xDE && cbody[1] === 0x05
              ? parseVarInt(cbody, 6, readU32(cbody, 2))
              : parseVarInt(cbody, 0, cbody.length);
        } else if (ctag === '7740') {
          name = decoder.decode(cbody);
        }
      }
      if (id && name.length > 0) {
        out.set(id, name);
      }
    } else if (rbody.length > 0) {
      collectLineStylesBuf(rbody, out);
    }
  }
}

export function collectLineStyles(
  nodes: TlvNode[],
  lineStyles: Map<number, string> = new Map()
): Map<number, string> {
  for (const el of nodes) {
    if (el.tag === '0802' && el.payload.length > 0) {
      collectLineStylesBuf(el.payload, lineStyles);
    } else if (el.children && el.children.length > 0) {
      collectLineStyles(el.children, lineStyles);
    }
  }
  return lineStyles;
}

export function collectDefs(
  nodes: TlvNode[],
  defsDict: Map<number | string, ParsedDefinition> = new Map(),
  options?: ParseOptions
): Map<number | string, ParsedDefinition> {
  for (const el of nodes) {
    if (el.tag === '7C15') {
      let guid: string | null = null;
      let name: string | null = null;
      let isImage = false;
      let isGroup = false;
      let facesCamera = false;
      let shadowsFaceSun = false;
      for (const child of el.children) {
        if (child.tag === '7D15' && child.payload.length === 16) {
          guid = guidFromWindowsBytes(child.payload);
        } else if (child.tag === '7E15') {
          try {
            const decoder = new TextDecoder('utf-8');
            name = decoder.decode(child.payload);
          } catch (e) {
            name = '';
            emitLog(options, 'debug', `Failed to decode definition name: ${(e as Error).message}`);
          }
        } else if (child.tag === '8315' && child.payload.length > 0) {
          // Definition kind: 0 for a component, 1 for a group (what
          // SketchUp's own API reports too), 2 for the quad definition
          // backing an Image entity.
          const kind = parseVarInt(child.payload, 0, child.payload.length);
          isImage = kind === 2;
          isGroup = kind === 1;
        } else if (child.tag === '581B') {
          // Component behavior flags: sub-TLV 5D1B == 1 marks "always
          // faces camera" (2D people/tree cut-outs); its companion 5E1B
          // is "shadows face sun".
          let pos = 0;
          const pl = child.payload;
          while (pos <= pl.length - 6) {
            const subSize = readU32(pl, pos + 2);
            if (pos + 6 + subSize > pl.length) break;
            // Tag 0x5d 0x1b contains component definition flags (1 = always faces camera)
            if (pl[pos] === 0x5d && pl[pos + 1] === 0x1b && subSize >= 1) {
              facesCamera = parseVarInt(pl, pos + 6, subSize) === 1;
            } else if (pl[pos] === 0x5e && pl[pos + 1] === 0x1b && subSize >= 1) {
              shadowsFaceSun = parseVarInt(pl, pos + 6, subSize) === 1;
            }
            pos += 6 + subSize;
          }
        }
      }
      const entId = extractEntityId(el);
      if (entId !== null) {
        const builder = new GeometryBuilder();
        extractGeometryFromNodes(el.children, builder, options);
        defsDict.set(entId, {
          guid: guid || '',
          name: name || '',
          isImage,
          isGroup,
          alwaysFacesCamera: facesCamera,
          shadowsFaceSun,
          attributeDictionaries: entityAttributeDictionaries(el.children, options),
          builder,
        });
      }
    }
    if (el.children && el.children.length > 0) {
      collectDefs(el.children, defsDict, options);
    }
  }
  return defsDict;
}

/**
 * Extract Dynamic Component attribute key-value pairs from a D007 container node.
 *
 * Dynamic properties are stored in a nested TLV hierarchy under the DC05 tag:
 * - Container tags (DD05, B536, B136, B236, B336, B036, A438) wrap property sub-trees.
 * - Tag B636 contains the attribute key name (UTF-8 string).
 * - Tag AD38 contains the attribute value (UTF-8 string).
 */
export function extractDynamicProperties(d007: TlvNode, options?: ParseOptions): Record<string, string> {
  const dc05 = d007.children.find((c) => c.tag === 'DC05');
  if (!dc05) {
    return {};
  }
  // TLV container tags nesting the dynamic property key/value nodes
  const propContainerTags = new Set<string>([
    'DD05',
    'B536',
    'B136',
    'B236',
    'B336',
    'B036',
    'A438',
  ]);
  const propElements = parseTlvRecursive(
    dc05.payload,
    0,
    dc05.payload.length,
    propContainerTags
  );
  const properties: Record<string, string> = {};
  let currentKey: string | null = null;

  function extractProps(nodes: TlvNode[]) {
    for (const n of nodes) {
      const tag = n.tag;
      if (tag === 'B636') {
        // Property key name (UTF-8 string)
        try {
          const decoder = new TextDecoder('utf-8');
          currentKey = decoder.decode(n.payload);
        } catch (e) {
          currentKey = null;
          emitLog(options, 'debug', `Failed to decode dynamic property key: ${(e as Error).message}`);
        }
      } else if (tag === 'AD38' && currentKey !== null) {
        // Property value (UTF-8 string) matching preceding key
        try {
          const decoder = new TextDecoder('utf-8');
          const val = decoder.decode(n.payload);
          properties[currentKey] = val;
        } catch (e) {
          emitLog(
            options, 'debug',
            `Failed to decode dynamic property value for key ${currentKey}: ${(e as Error).message}`
          );
        }
        currentKey = null;
      }
      if (n.children && n.children.length > 0) {
        extractProps(n.children);
      }
    }
  }

  extractProps(propElements);
  return properties;
}

// A decoded VFF attribute value - whichever of the 7 documented types
// (of 9 total; no native bool/time_t tag has ever been observed in real
// data, so 7/9 is Python's own real ceiling) `decodeVffAttrValue` below
// recognized: string (AD38), number (AF38/A938 double, A738 int32), a
// flat 3-tuple (B438 Point3d / B538 Vector3d), a recursively-decoded
// array (AE38), or null (an unrecognized tag, or an A438 with no value
// child at all).
export type VffAttrValue =
  | string
  | number
  | boolean
  | [number, number, number]
  | [number, number, number, number]
  | VffAttrValue[]
  | null;

// AF38 (Length) and A938 (plain Float) both encode as a flat 8-byte
// float64 but are genuinely different tags - real SketchUp/FrameBuilder
// data uses both for different keys.
const VFF_ATTR_DOUBLE_TAGS = new Set<string>(['AF38', 'A938']);

/**
 * Decode one A438-wrapped attribute value node into a native JS value.
 * A438 with no children is null; otherwise it has exactly one child
 * holding the value's own type tag. An unrecognized type tag (or a
 * payload of the wrong size for its tag) is left undecoded (returns
 * null) rather than guessed at - matching this project's standing rule
 * to never assume an unverified binary layout. Mirrors Python's
 * `_decode_vff_attr_value` exactly.
 */
export function decodeVffAttrValue(a438Node: TlvNode): VffAttrValue {
  if (!a438Node.children || a438Node.children.length === 0) return null;
  const child = a438Node.children[0];
  const tag = child.tag;
  const payload = child.payload;
  if (tag === 'AD38') {
    try {
      return new TextDecoder('utf-8').decode(payload);
    } catch {
      return null;
    }
  }
  if (tag === 'AA38' && payload.length === 1) return payload[0] !== 0;
  if (VFF_ATTR_DOUBLE_TAGS.has(tag) && payload.length === 8) return readF64(payload, 0);
  if (tag === 'A738' && payload.length === 4) return readI32(payload, 0);
  // a time: Unix seconds, unsigned as in classic files
  if (tag === 'AC38' && payload.length === 4) return readI32(payload, 0) >>> 0;
  if ((tag === 'B438' || tag === 'B538') && payload.length === 24) {
    return [readF64(payload, 0), readF64(payload, 8), readF64(payload, 16)];
  }
  if (tag === 'AE38') {
    return (child.children ?? []).map(decodeVffAttrValue);
  }
  return null;
}

/**
 * Render an already-typed VFF attribute value as a string, matching
 * `extractDynamicProperties`'s pre-existing `Record<string, string>`
 * contract - mirrors Python's `_stringify_vff_attr_value` exactly.
 */
export function stringifyVffAttrValue(value: VffAttrValue): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? '1' : '0';
  if (Array.isArray(value)) {
    return value.map((v) => stringifyVffAttrValue(v)).join(',');
  }
  return String(value);
}

/**
 * Extract EVERY attribute dictionary attached to a D007 container node,
 * keyed by the dictionary's own declared name (tag B436) rather than
 * merged into one flat dict - mirrors Python's
 * `_core.extract_attribute_dictionaries` exactly (openskp#254), decoding
 * every value type the format carries rather than only strings
 * (openskp#285) - see `decodeVffAttrValue` for the full type table this
 * project has ground-truthed.
 *
 * Each dictionary is a B436 (name) node immediately followed by a sibling
 * entries container (typically B536) holding that dictionary's own B636
 * (key name) / A438 (type-tagged value) pairs. Returns `{}` when the
 * entity carries no DC05 subtree at all.
 *
 * NOT the same view as `extractDynamicProperties` above, which flattens
 * every dictionary's entries into one bag regardless of which named
 * dictionary each pair came from - that established, if non-canonically-
 * named, contract is left untouched since real callers depend on it.
 */
export function extractAttributeDictionaries(
  d007: TlvNode,
  options?: ParseOptions
): Record<string, Record<string, VffAttrValue>> {
  const dictionaries: Record<string, Record<string, VffAttrValue>> = {};
  const dc05 = d007.children.find((c) => c.tag === 'DC05');
  if (!dc05) {
    return dictionaries;
  }
  const propContainerTags = new Set<string>([
    'DD05',
    'B536',
    'B136',
    'B236',
    'B336',
    'B036',
    'A438',
    'AE38',
  ]);
  const propElements = parseTlvRecursive(dc05.payload, 0, dc05.payload.length, propContainerTags);

  // currentKey lives OUTSIDE extractEntries (reset per dictionary right
  // before each call, in walk below) rather than as a local inside it -
  // kept for the same defensive reason as extractDynamicProperties's own
  // extractProps: a real file's exact nesting isn't something to assume
  // beyond what's been ground-truthed, even though B636/A438 are direct
  // siblings here (unlike that function's B636/AD38, which can be split
  // across a recursion level).
  let currentKey: string | null = null;
  function extractEntries(nodes: TlvNode[], entries: Record<string, VffAttrValue>) {
    for (const n of nodes) {
      const tag = n.tag;
      if (tag === 'B636') {
        try {
          const decoder = new TextDecoder('utf-8');
          currentKey = decoder.decode(n.payload);
        } catch (e) {
          currentKey = null;
          emitLog(options, 'debug', `Failed to decode attribute dictionary key: ${(e as Error).message}`);
        }
      } else if (tag === 'A438' && currentKey !== null) {
        entries[currentKey] = decodeVffAttrValue(n);
        currentKey = null;
      } else if (n.children && n.children.length > 0) {
        extractEntries(n.children, entries);
      }
    }
  }

  function walk(nodes: TlvNode[]) {
    for (let i = 0; i < nodes.length; i++) {
      if (nodes[i].tag === 'B436') {
        let name = '';
        try {
          const decoder = new TextDecoder('utf-8');
          name = decoder.decode(nodes[i].payload);
        } catch (e) {
          emitLog(options, 'debug', `Failed to decode attribute dictionary name: ${(e as Error).message}`);
        }
        const entries: Record<string, VffAttrValue> = {};
        currentKey = null;
        if (i + 1 < nodes.length && nodes[i + 1].children) {
          extractEntries(nodes[i + 1].children, entries);
        }
        dictionaries[name] = entries;
      } else if (nodes[i].children && nodes[i].children.length > 0) {
        walk(nodes[i].children);
      }
    }
  }

  walk(propElements);
  return dictionaries;
}

/**
 * Every attribute dictionary on the entity whose direct children are `nodes`
 * (a component definition `7C15` or the model `F601`): reads only its direct
 * `8813` entity base -> `D007`, never child instances/faces/edges.
 */
export function entityAttributeDictionaries(
  nodes: TlvNode[],
  options?: ParseOptions
): Record<string, Record<string, VffAttrValue>> {
  const entity = nodes.find((n) => n.tag === '8813');
  if (!entity) return {};
  const d007 = entity.children.find((n) => n.tag === 'D007');
  if (!d007) return {};
  return extractAttributeDictionaries(d007, options);
}

// Matches SketchUp's own auto-generated placeholder definition names
// ("Group#1", "Component#12"), which carry no more meaning than the
// internal index they'd otherwise fall back to - mirrors Python's
// _is_generic_definition_name()/C++'s is_generic_definition_name() exactly
// (same pattern, same purpose). Shared by model.ts's and instanced.ts's own
// display-name resolution.
const GENERIC_DEFINITION_NAME_PATTERN = /^(?:Group|Component)\d*#\d+$/;

export function isGenericDefinitionName(name: string): boolean {
  return GENERIC_DEFINITION_NAME_PATTERN.test(name);
}

// "name"/"label"/"code" checked in this order, first dictionary (other
// than dynamic_attributes/SU_InstanceSet) and first key found wins -
// mirrors Python's/C++'s own name_override_keys default.
const NAME_OVERRIDE_KEYS = ['name', 'label', 'code'];

/**
 * Look for a display-name override in any attribute dictionary the
 * instance carries OTHER than "dynamic_attributes" (SketchUp's own Dynamic
 * Components dictionary, already surfaced separately as `properties`) or
 * "SU_InstanceSet" - whichever third-party plugin wrote it (FrameBuilder's
 * "name", TechSteel's "label", etc.), same fallback order and exclusions
 * as Python's/C++'s own instanced_scene/scene name-resolution. Returns
 * `null` when no override is present.
 */
export function findNameOverride(
  attributeDicts: Record<string, Record<string, VffAttrValue>> | null | undefined
): string | null {
  if (!attributeDicts) return null;
  for (const dictName of Object.keys(attributeDicts)) {
    if (dictName === 'dynamic_attributes' || dictName === 'SU_InstanceSet') continue;
    const entries = attributeDicts[dictName];
    for (const key of NAME_OVERRIDE_KEYS) {
      if (!(key in entries)) continue;
      const val = stringifyVffAttrValue(entries[key]);
      if (val) return val;
    }
  }
  return null;
}

export function reconstructLoopVertices(
  loop: { edgeId: number; orientation: number }[],
  edges: EdgeStore | Map<number, [number | null, number | null]>
): number[] {
  const loopVerts: number[] = [];
  const pushStart = (vStart: number | null): void => {
    if (vStart !== null) {
      if (loopVerts.length === 0 || loopVerts[loopVerts.length - 1] !== vStart) {
        loopVerts.push(vStart);
      }
    }
  };
  if (edges instanceof Map) {
    for (const { edgeId, orientation } of loop) {
      const edge = edges.get(edgeId);
      if (edge) pushStart(orientation === 1 ? edge[0] : edge[1]);
    }
  } else {
    // The builder's store: read the one endpoint needed without
    // allocating a tuple per edge use (this runs once per face loop per
    // instantiation). `undefined` = edge absent, skipped like a Map miss.
    for (const { edgeId, orientation } of loop) {
      const vStart = orientation === 1 ? edges.v1(edgeId) : edges.v2(edgeId);
      if (vStart !== undefined) pushStart(vStart);
    }
  }
  if (loopVerts.length > 1 && loopVerts[0] === loopVerts[loopVerts.length - 1]) {
    loopVerts.pop();
  }
  return loopVerts;
}

/** Decodes the 5 predefined XML entities plus numeric character
 * references (`&#39;`, `&#x27;`) in a raw attribute value extracted by
 * regex rather than a real XML parser. A real material name legitimately
 * contains `<`/`>` - SketchUp's own "&lt;auto&gt;" default-material
 * naming convention - so without this, names like that come through
 * still escaped instead of as the literal characters a real XML parser
 * (this project's other four ports all use one) would produce. A single
 * regex pass, not five sequential .replace() calls: sequential replacement
 * would double-decode `&amp;lt;` into `<` instead of the correct `&lt;`. */
function decodeXmlEntities(value: string): string {
  return value.replace(/&(lt|gt|amp|apos|quot|#\d+|#x[0-9a-fA-F]+);/g, (whole, entity: string) => {
    switch (entity) {
      case 'lt':
        return '<';
      case 'gt':
        return '>';
      case 'amp':
        return '&';
      case 'apos':
        return "'";
      case 'quot':
        return '"';
      default:
        if (entity[0] === '#') {
          const codePoint = entity[1] === 'x' || entity[1] === 'X' ? parseInt(entity.slice(2), 16) : parseInt(entity.slice(1), 10);
          return Number.isFinite(codePoint) && codePoint >= 0 && codePoint <= 0x10ffff
            ? String.fromCodePoint(codePoint)
            : whole;
        }
        return whole;
    }
  });
}

interface XmlMiniNode {
  localTag: string;
  attrs: Record<string, string>;
  text: string;
  children: XmlMiniNode[];
}

function parseXmlTagAttrs(attrStr: string): Record<string, string> {
  const attrs: Record<string, string> = {};
  const attrRe = /([A-Za-z_][\w.:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
  let m: RegExpExecArray | null;
  while ((m = attrRe.exec(attrStr)) !== null) {
    const raw = m[2] !== undefined ? m[2] : (m[3] ?? '');
    attrs[m[1]] = decodeXmlEntities(raw.replace(/\r\n?/g, '\n'));
  }
  return attrs;
}

/**
 * Find the closing `>` of an XML tag starting at `start`, ignoring `>` inside
 * single- or double-quoted attribute values. Returns `-1` if truncated.
 */
function findXmlTagEnd(xml: string, start: number): number {
  let quote: string | null = null;
  for (let i = start; i < xml.length; i++) {
    const ch = xml[i];
    if (quote !== null) {
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === '>') {
      return i;
    }
  }
  return -1;
}

function parseXmlElement(
  xml: string,
  startPos: number,
  depth: number
): { node: XmlMiniNode; nextPos: number } | null {
  if (depth > 64 || startPos >= xml.length || xml[startPos] !== '<') return null;
  const tagEnd = findXmlTagEnd(xml, startPos + 1);
  if (tagEnd < 0) return null;
  let inner = xml.slice(startPos + 1, tagEnd);
  let selfClosing = false;
  if (inner.endsWith('/')) {
    selfClosing = true;
    inner = inner.slice(0, -1);
  }
  const nameMatch = inner.match(/^([A-Za-z_][\w.:-]*)([\s\S]*)$/);
  if (!nameMatch) return null;
  const fullName = nameMatch[1];
  const colonIdx = fullName.indexOf(':');
  const localTag = colonIdx >= 0 ? fullName.slice(colonIdx + 1) : fullName;
  const attrs = parseXmlTagAttrs(nameMatch[2]);
  const node: XmlMiniNode = { localTag, attrs, text: '', children: [] };
  let pos = tagEnd + 1;
  if (selfClosing) {
    return { node, nextPos: pos };
  }
  while (pos < xml.length) {
    const lt = xml.indexOf('<', pos);
    if (lt < 0) {
      node.text += decodeXmlEntities(xml.slice(pos).replace(/\r\n?/g, '\n'));
      return { node, nextPos: xml.length };
    }
    if (lt > pos) {
      node.text += decodeXmlEntities(xml.slice(pos, lt).replace(/\r\n?/g, '\n'));
      pos = lt;
    }
    if (xml.startsWith('<![CDATA[', pos)) {
      const endCdata = xml.indexOf(']]>', pos + 9);
      if (endCdata < 0) {
        node.text += xml.slice(pos + 9).replace(/\r\n?/g, '\n');
        return { node, nextPos: xml.length };
      }
      node.text += xml.slice(pos + 9, endCdata).replace(/\r\n?/g, '\n');
      pos = endCdata + 3;
      continue;
    }
    if (xml.startsWith('<!--', pos)) {
      const endComment = xml.indexOf('-->', pos + 4);
      pos = endComment < 0 ? xml.length : endComment + 3;
      continue;
    }
    if (xml.startsWith('<?', pos)) {
      const endPi = xml.indexOf('?>', pos + 2);
      pos = endPi < 0 ? xml.length : endPi + 2;
      continue;
    }
    if (xml.startsWith('</', pos)) {
      const closeEnd = xml.indexOf('>', pos + 2);
      return { node, nextPos: closeEnd < 0 ? xml.length : closeEnd + 1 };
    }
    const childParsed = parseXmlElement(xml, pos, depth + 1);
    if (!childParsed || childParsed.nextPos <= pos) {
      pos += 1;
      continue;
    }
    node.children.push(childParsed.node);
    pos = childParsed.nextPos;
  }
  return { node, nextPos: pos };
}

function decodeMaterialXmlAttrValue(node: XmlMiniNode, depth = 0): VffAttrValue {
  if (depth > 64) return null;
  const vtype = (node.attrs.type ?? '').trim();
  if (vtype === '0') return null;
  if (vtype === '11') {
    return node.children.map((ch) => decodeMaterialXmlAttrValue(ch, depth + 1));
  }
  if (vtype === '17' || vtype === '18') {
    const geom = node.children.find((ch) => ch.localTag === 'point' || ch.localTag === 'vector');
    if (!geom) return null;
    const x = parseFloat(geom.attrs.x ?? '0');
    const y = parseFloat(geom.attrs.y ?? '0');
    const z = parseFloat(geom.attrs.z ?? '0');
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) return null;
    return [x, y, z];
  }
  if (vtype === '10' || vtype === '') return node.text;
  if (vtype === '7') {
    const s = node.text.trim().toLowerCase();
    return s !== '0' && s !== 'false' && s !== '';
  }
  if (vtype === '2' || vtype === '3' || vtype === '4' || vtype === '9') {
    const parsed = parseInt(node.text.trim(), 10);
    return Number.isFinite(parsed) ? parsed : null;
  }
  if (vtype === '5' || vtype === '6' || vtype === '12') {
    const parsed = parseFloat(node.text.trim());
    return Number.isFinite(parsed) ? parsed : null;
  }
  if (vtype === '8') {
    const s = node.text.trim();
    if (/^-?\d+$/.test(s)) {
      const packed = Number(BigInt(s) & 0xffffffffn);
      return [
        packed & 0xff,
        (packed >>> 8) & 0xff,
        (packed >>> 16) & 0xff,
        (packed >>> 24) & 0xff,
      ];
    }
    return null;
  }
  return node.text;
}

/**
 * Extract `<n0:AttributeDictionaries>` attached to a VFF `material.xml`
 * document. Returns `{}` when no dictionaries are present.
 */
function parseMaterialXmlAttributeDictionaries(
  xmlText: string
): { dicts: Record<string, Record<string, VffAttrValue>>; startOffset: number } {
  const openMatch = xmlText.match(/<(?:[A-Za-z_][\w.-]*:)?AttributeDictionaries\b/);
  if (!openMatch || openMatch.index === undefined) {
    return { dicts: {}, startOffset: xmlText.length };
  }
  const parsed = parseXmlElement(xmlText, openMatch.index, 0);
  if (!parsed) {
    return { dicts: {}, startOffset: openMatch.index };
  }
  const out: Record<string, Record<string, VffAttrValue>> = {};
  for (const ad of parsed.node.children) {
    if (ad.localTag !== 'AttributeDictionary' || ad.attrs.name === undefined) continue;
    const entries: Record<string, VffAttrValue> = {};
    for (const attr of ad.children) {
      if (attr.localTag !== 'Attribute' || attr.attrs.key === undefined) continue;
      entries[attr.attrs.key] = decodeMaterialXmlAttrValue(attr, 0);
    }
    out[ad.attrs.name] = entries;
  }
  return { dicts: out, startOffset: openMatch.index };
}

export function parseMaterialXml(xmlText: string): {
  name: string;
  r: number;
  g: number;
  b: number;
  trans: number;
  colorized: boolean;
  colorizeType: number;
  hasTexture: boolean;
  textureFilename: string;
  xScale: number;
  yScale: number;
  avgColor: [number, number, number, number] | null;
  imagePath: string;
  imagePaths: string[];
  pbrPaths: string[];
  attributeDictionaries: Record<string, Record<string, VffAttrValue>>;
} | null {
  const match = xmlText.match(/<(?:[a-zA-Z0-9_]+:)?material\b([^>]*)\/?>/);
  if (!match) return null;
  const attrsString = match[1];

  const getAttr = (name: string): string | null => {
    const attrRegex = new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`);
    const m = attrsString.match(attrRegex);
    const raw = m ? (m[1] !== undefined ? m[1] : m[2]) : null;
    return raw === null ? null : decodeXmlEntities(raw.replace(/\r\n?/g, '\n'));
  };

  const name = getAttr('name') ?? 'unknown';
  const colorRed = parseInt(getAttr('colorRed') || '128', 10);
  const colorGreen = parseInt(getAttr('colorGreen') || '128', 10);
  const colorBlue = parseInt(getAttr('colorBlue') || '128', 10);

  // 'trans' is a TRANSPARENCY (0 = opaque, 1 = fully transparent) and only
  // applies when useTrans="1"; otherwise it's a leftover default and the
  // material is fully opaque. Expose the resulting OPACITY as 1 - trans
  // (e.g. SketchUp's "Translucent Glass Blue", 70% opacity, stores
  // trans="0.3").
  let trans: number;
  if (getAttr('useTrans') === '1') {
    const rawTrans = parseFloat(getAttr('trans') || '0');
    trans = Math.min(Math.max(1.0 - rawTrans, 0.0), 1.0);
  } else {
    trans = 1.0;
  }

  // type="2" marks a colourized copy ("[Name]1" materials SketchUp creates
  // when you re-colour a textured material); colorizeType 0 = hue shift,
  // 1 = tint.
  const colorized = getAttr('type') === '2';
  const colorizeTypeRaw = parseInt(getAttr('colorizeType') || '0', 10);
  const colorizeType = Number.isNaN(colorizeTypeRaw) ? 0 : colorizeTypeRaw;

  const { dicts: attributeDictionaries, startOffset: attrsOffset } =
    parseMaterialXmlAttributeDictionaries(xmlText);
  const xmlBeforeAttrs = xmlText.slice(0, attrsOffset);

  // <mat:texture ...> sub-element, if the material carries hasTexture="1".
  const textureMatch = xmlBeforeAttrs.match(/<(?:[a-zA-Z0-9_]+:)?texture\b([^>]*)\/?>/);
  let hasTexture = false;
  let textureFilename = '';
  let xScale = 0.0;
  let yScale = 0.0;
  let avgColor: [number, number, number, number] | null = null;
  if (textureMatch) {
    hasTexture = true;
    const texAttrs = textureMatch[1];
    const getTexAttr = (n: string): string | null => {
      const r = new RegExp(`\\b${n}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`);
      const m = texAttrs.match(r);
      const raw = m ? (m[1] !== undefined ? m[1] : m[2]) : null;
      return raw === null ? null : decodeXmlEntities(raw);
    };
    textureFilename = getTexAttr('textureFilename') || '';
    const xs = parseFloat(getTexAttr('xScale') || '0');
    xScale = Number.isNaN(xs) ? 0.0 : xs;
    const ys = parseFloat(getTexAttr('yScale') || '0');
    yScale = Number.isNaN(ys) ? 0.0 : ys;
    const avgAttr = (getTexAttr('avgColor') || '').trim();
    if (/^\d+$/.test(avgAttr)) {
      const packed = BigInt(avgAttr);
      if (packed >= 0n && packed <= 0xffffffffn) {
        const u32 = Number(packed);
        avgColor = [
          u32 & 0xff,
          (u32 >>> 8) & 0xff,
          (u32 >>> 16) & 0xff,
          (u32 >>> 24) & 0xff,
        ];
      }
    }
  }

  // <mat:images>/<mat:image path="..."> - colour image entry (same folder or
  // another material's folder). Scope to <mat:images> when present, and stay
  // before <n0:AttributeDictionaries> so string attributes cannot match.
  const imagePaths: string[] = [];
  const imagesBlockMatch = xmlBeforeAttrs.match(
    /<(?:[A-Za-z_][\w.-]*:)?images\b[^>]*>([\s\S]*?)<\/(?:[A-Za-z_][\w.-]*:)?images>/i
  );
  const imagesSource = imagesBlockMatch ? imagesBlockMatch[1] : xmlBeforeAttrs;
  const imageTagRegex =
    /<(?:[A-Za-z_][\w.-]*:)?image\b[^>]*\bpath\s*=\s*(?:"([^"]*)"|'([^']*)')[^>]*\/?>/gi;
  let im: RegExpExecArray | null;
  while ((im = imageTagRegex.exec(imagesSource)) !== null) {
    const p = decodeXmlEntities(im[1] !== undefined ? im[1] : im[2]!);
    if (p) imagePaths.push(p);
  }
  const imagePath = imagePaths[0] ?? '';

  // <mat:pbrMR> maps (normal, roughness, metallic, occlusion) must never be
  // picked as the colour texture by the folder fallback.
  const pbrPaths: string[] = [];
  const pbrBlockMatch = xmlBeforeAttrs.match(
    /<(?:[A-Za-z_][\w.-]*:)?pbrMR\b[^>]*>([\s\S]*?)<\/(?:[A-Za-z_][\w.-]*:)?pbrMR>/i
  );
  if (pbrBlockMatch) {
    const pbrBody = pbrBlockMatch[1];
    const pbrAttrRegex = /\b(?:path|file_name)\s*=\s*(?:"([^"]*)"|'([^']*)')/gi;
    let pm: RegExpExecArray | null;
    while ((pm = pbrAttrRegex.exec(pbrBody)) !== null) {
      const pv = decodeXmlEntities(pm[1] !== undefined ? pm[1] : pm[2]!);
      if (pv) pbrPaths.push(pv);
    }
  }

  return {
    name,
    r: colorRed,
    g: colorGreen,
    b: colorBlue,
    trans,
    colorized,
    colorizeType,
    hasTexture,
    textureFilename,
    xScale,
    yScale,
    avgColor,
    imagePath,
    imagePaths,
    pbrPaths,
    attributeDictionaries,
  };
}

/**
 * Parse a styles/*\/style.xml document: face colors live as signed-int32
 * ABGR variants under item id 2002 (front / default face color) and 2003
 * (back face color); the 4000-series items are background/sky/ground.
 * Viewers need them to shade unpainted faces the way SketchUp does.
 */
export function parseStyleXml(xmlText: string): {
  name: string;
  description: string;
  frontColor: [number, number, number] | null;
  backColor: [number, number, number] | null;
  items: Record<number, { type: number; value: string }>;
} | null {
  const styleMatch = xmlText.match(/<(?:[A-Za-z_][\w.-]*:)?style\b([^>]*)>/i);
  if (!styleMatch) return null;
  const attrsString = styleMatch[1];
  const getXmlAttr = (src: string, attrName: string): string => {
    const r = new RegExp(`(?:^|\\s)${attrName}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, 'i');
    const m = src.match(r);
    if (!m) return '';
    return decodeXmlEntities(m[1] !== undefined ? m[1] : m[2]!);
  };
  const name = getXmlAttr(attrsString, 'name');
  const description = getXmlAttr(attrsString, 'desc');

  const colors: Record<number, [number, number, number]> = {};
  const items: Record<number, { type: number; value: string }> = {};
  const itemRegex = /<(?:[A-Za-z_][\w.-]*:)?item\b([^>]*)>([\s\S]*?)<\/(?:[A-Za-z_][\w.-]*:)?item>/gi;
  const variantRegex = /<(?:[A-Za-z_][\w.-]*:)?variant\b([^>]*)>([\s\S]*?)<\/(?:[A-Za-z_][\w.-]*:)?variant>/i;
  let m: RegExpExecArray | null;
  while ((m = itemRegex.exec(xmlText)) !== null) {
    const idStr = getXmlAttr(m[1], 'id');
    if (!/^-?\d+$/.test(idStr)) continue;
    const id = parseInt(idStr, 10);
    if (id < 0 || Number.isNaN(id)) continue;
    const vm = m[2].match(variantRegex);
    if (!vm) continue;
    const typeStr = getXmlAttr(vm[1], 'type');
    const typeParsed = /^-?\d+$/.test(typeStr) ? parseInt(typeStr, 10) : 0;
    const vtype = Number.isNaN(typeParsed) ? 0 : typeParsed;
    const value = vm[2].replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, '');
    if (id === 2002 || id === 2003) {
      if (/^[+-]?\d+$/.test(value)) {
        const v = Number(BigInt(value) & 0xffffffffn);
        colors[id] = [v & 255, (v >>> 8) & 255, (v >>> 16) & 255];
      }
    }
    items[id] = { type: vtype, value };
  }

  return {
    name,
    description,
    frontColor: colors[2002] ?? null,
    backColor: colors[2003] ?? null,
    items,
  };
}

/** Normalise backslashes and strip leading `./` or `/` prefixes without consuming a dot-prefixed basename such as `.png`. */
function stripLeadingRelPrefix(raw: string): string {
  let s = raw.replace(/\\/g, '/').trim();
  while (s.startsWith('./') || s.startsWith('/')) {
    s = s.startsWith('./') ? s.slice(2) : s.slice(1);
  }
  return s;
}

/**
 * Resolve a material's texture image bytes from the material files map
 * (the flat "filename -> bytes" view of the embedded ZIP).
 *
 * Lookup order:
 * 1. The entry named by `textureFilename`.
 * 2. `<mat:images><mat:image path>` (with or without leading `./`, in the same
 *    folder or another material's folder).
 * 3. Folder fallback: the first non-XML sibling in `materials/<folder>/`,
 *    excluding `thumbnail.*` and any file listed by `<mat:pbrMR>`.
 */
export function resolveTextureBytes(
  materialFiles: Record<string, Uint8Array>,
  xmlName: string,
  filename: string,
  imagePath: string | readonly string[],
  pbrPaths: readonly string[] = []
): { data: Uint8Array | null; filename: string } {
  const names = Object.keys(materialFiles);
  const namesSet = new Set(names);
  const slashIdx = xmlName.lastIndexOf('/');
  const folder = slashIdx >= 0 ? xmlName.slice(0, slashIdx) : '';

  let data: Uint8Array | null = null;
  let resolvedFilename = filename;

  // 1. Image named by textureFilename.
  if (filename) {
    const fnClean = stripLeadingRelPrefix(filename);
    const fnCandidates = [
      folder ? `${folder}/${filename}` : filename,
      folder && fnClean ? `${folder}/${fnClean}` : fnClean,
      fnClean,
    ];
    for (const cand of fnCandidates) {
      if (cand && namesSet.has(cand)) {
        data = materialFiles[cand];
        break;
      }
    }
  }

  // 2. <mat:images><mat:image path="..."> (same folder or another material's folder).
  if (data === null) {
    const rawList = typeof imagePath === 'string' ? (imagePath ? [imagePath] : []) : imagePath;
    for (const rawImg of rawList) {
      const imgPath = stripLeadingRelPrefix(rawImg);
      if (!imgPath) continue;
      const candidates = [folder ? `${folder}/${imgPath}` : imgPath, imgPath];
      for (const cand of candidates) {
        if (cand && namesSet.has(cand)) {
          data = materialFiles[cand];
          if (!resolvedFilename) {
            resolvedFilename = cand.split('/').pop() || '';
          }
          break;
        }
      }
      if (data !== null) break;
    }
  }

  // 3. Folder fallback — never pick a file listed by <mat:pbrMR> or thumbnail.*.
  if (data === null) {
    const excluded = new Set<string>();
    for (const rawPbr of pbrPaths) {
      const rel = stripLeadingRelPrefix(rawPbr);
      if (rel) {
        excluded.add(rel);
        if (folder) excluded.add(`${folder}/${rel}`);
      }
    }
    const prefix = folder ? `${folder}/` : '';
    for (const entry of names) {
      if (!entry.startsWith(prefix) || entry === xmlName || entry.endsWith('/')) {
        continue;
      }
      const base = entry.slice(entry.lastIndexOf('/') + 1);
      const baseLow = base.toLowerCase();
      if (baseLow.endsWith('.xml') || baseLow === 'thumbnail' || baseLow.startsWith('thumbnail.')) {
        continue;
      }
      if (excluded.has(entry) || excluded.has(base)) {
        continue;
      }
      data = materialFiles[entry];
      if (!resolvedFilename) {
        resolvedFilename = base;
      }
      break;
    }
  }

  return { data, filename: resolvedFilename };
}

export interface FaceLayerSummary {
  uniformLayer: string | null;
  hasUntaggedFace: boolean;
}

/**
 * Summarize a definition's face layers once per definition: `uniformLayer` is
 * set only when every face of the definition has the same tag (other than
 * `Layer0`); `hasUntaggedFace` records whether at least one face has no
 * explicit non-`Layer0` tag.
 */
export function summarizeFaceLayers(
  builder: GeometryBuilder,
  layerIdToName: Map<number, string>
): FaceLayerSummary {
  if (builder.faces.size === 0) {
    return { uniformLayer: null, hasUntaggedFace: false };
  }
  let allSame = true;
  let hasUntaggedFace = false;
  let commonName: string | null = null;
  for (const f of builder.faces.values()) {
    const lid = f.layerId;
    const fname = lid ? (layerIdToName.get(lid) ?? '') : '';
    if (fname && fname !== 'Layer0') {
      if (commonName === null) {
        commonName = fname;
      } else if (fname !== commonName) {
        allSame = false;
      }
    } else {
      allSame = false;
      hasUntaggedFace = true;
    }
  }
  return {
    uniformLayer: allSame ? commonName : null,
    hasUntaggedFace,
  };
}
