/**
 * Legacy (classic MFC) SketchUp .skp parser - SketchUp 3 to 2020 era.
 *
 * Pre-2021 .skp files are not VFF/ZIP containers: after the same UTF-16
 * header records, the body is one uncompressed MFC CArchive object stream
 * with a single global 1-based store map. This module walks that stream and
 * adapts the result to the same ParsedRawData shape that index.ts's VFF path
 * produces, so parseSkp() handles both eras transparently.
 *
 * Ported line-for-line from the Python implementation (openskp/legacy.py),
 * which was established by clean-room reverse engineering of real SketchUp
 * 2016/2017/2018 files, cross-validated against the same models re-saved as
 * VFF by SketchUp (exact face/edge counts, total area and bounding box
 * parity). See that module's docstring for the full list of format details
 * that differ from the public 2017 format notes.
 */

import { RawPage } from './pages-dimensions';
import {
  TypedAttributeValue,
  attrArray,
  attrBool,
  attrByte,
  attrColor,
  attrDouble,
  attrFloat,
  attrInt32,
  attrLength,
  attrNull,
  attrPoint3d,
  attrShort,
  attrString,
  attrTime,
  attrVector3d,
} from './blank-document';
import {
  ArcFrame,
  GeometryBuilder,
  GeometryBuilderFace,
  GeometryBuilderInstance,
  ParsedDefinition,
  VffAttrValue,
  guidFromWindowsBytes,
  uvProjectionVector,
} from './geometry';
import { EdgeFlagStore } from './edge-flags';
import { DefaultVertexStore, type VertexStore } from './vertex-store';
import { DefaultEdgeStore, type EdgeStore } from './edge-store';
import { Material, Texture, ParsedRawData, Style, ViewCamera } from './model';
import { SkpParseError } from './errors';
import { ParseOptions, PROGRESS_INTERVAL, emitLog, emitProgress } from './observability';
import { transformPoint } from './transforms';

export class LegacyParseError extends Error {}

const STR_MARKER = new Uint8Array([0xff, 0xfe, 0xff]);

/** Widest zero padding seen between the v20 filler's empty string and the
 * count that follows it (9 and 13 bytes occur in real files; the ceiling
 * leaves room without letting the probe wander into unrelated records). */
const MAX_V20_FILLER_PAD = 29;
const MAX_LEGACY_DEPTH = 64;

function bytesEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

/**
 * Locates the count that follows a v20 filler record, given the offset the
 * bad count was read from. Pure byte logic, exported for tests; see
 * {@link retryCountAfterV20Filler} for how it is used.
 *
 * Returns the count and the offset just past it, or null when the bytes do
 * not match the filler layout.
 */
export function findCountAfterV20Filler(
  data: Uint8Array,
  countPos: number,
  limit: number,
  ar?: Archive
): { count: number; next: number } | null {
  // the marker sits within a handful of bytes of the bad read; the window is
  // deliberately tight so a coincidental ff-fe-ff further out cannot match
  let markerAt = -1;
  for (let i = countPos; i < countPos + 12 && i + 4 <= data.length; i++) {
    if (data[i] === 0xff && data[i + 1] === 0xfe && data[i + 2] === 0xff) {
      markerAt = i;
      break;
    }
  }
  if (markerAt < 0) return null;
  if (data[markerAt + 3] !== 0) return null; // non-empty string: real data

  // The count sits past a run of zero padding whose length varies per call
  // site (9 and 13 bytes both occur in real files), but always lands at
  // `markerAt + 4 + pad` with `pad % 4 === 1`. Step through those candidate
  // offsets and take the first plausible u32.
  //
  // Deliberately NOT "scan forward to the first non-zero byte": a count that
  // is an exact multiple of 256 has a 0x00 low byte, which such a scan cannot
  // tell apart from padding, so it would skip into the count and misalign
  // every later read. Probing whole u32s at 4-byte strides never inspects an
  // individual byte, so those counts round-trip correctly.
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  for (let pad = 1; pad <= MAX_V20_FILLER_PAD; pad += 4) {
    const at = markerAt + 4 + pad;
    if (at + 4 > data.length) break;
    const count = view.getUint32(at, true);
    if (count > 0 && count <= limit && (ar === undefined || plausibleListTag(ar, data, at + 4))) {
      return { count, next: at + 4 };
    }
  }
  return null;
}

/**
 * SketchUp 2020 (v20) writes an extra, undocumented record ahead of some
 * counts that v17 does not have, which leaves the reader a few bytes early and
 * makes it read garbage as the count. The filler is an empty UTF-16 string
 * record followed by zero padding:
 *
 *   <ff fe ff> <u8 0>        empty string
 *   <zero padding>           runs up to the real count
 *
 * Rather than hard-code an offset (the number of bytes before the marker
 * differs per call site), locate the marker in the short window ahead, then
 * take the first non-zero u32 that follows the padding. Only the EMPTY-string
 * form counts as filler: a real string here would mean genuine data, and
 * moving the cursor past it would corrupt the parse.
 *
 * This only ever runs after a count came back implausible, so files that were
 * already parsing (v17, and the VFF path) never reach it.
 *
 * `countPos` is the offset the count was read FROM (i.e. r.pos - 4).
 * Returns the corrected count, or null when this is not the v20 layout.
 */
function retryCountAfterV20Filler(r: R, countPos: number, limit: number, ar?: Archive): number | null {
  const hit = findCountAfterV20Filler(r.data, countPos, limit, ar);
  if (hit === null) return null;
  r.pos = hit.next;
  return hit.count;
}

/**
 * The SketchUp 2020 layout of a model with NO component definitions AND no root
 * entities. `findCountAfterV20Filler` cannot see it: behind the filler (an empty
 * string record, then 13 bytes of padding) the only count is the ROOT entity
 * count, and it is 0, which that search skips as "no count".
 *
 * Returns the offset of that root count (so the caller can put the cursor there
 * and read the zero), or null when the bytes are not that layout: the empty
 * string record has to sit within 12 bytes of `countPos`, and the 13 padding
 * bytes and the count behind it have to be all zero.
 */
export function findEmptyRootAfterV20Filler(data: Uint8Array, countPos: number): number | null {
  let markerAt = -1;
  for (let i = countPos; i < countPos + 12 && i + 4 <= data.length; i++) {
    if (data[i] === 0xff && data[i + 1] === 0xfe && data[i + 2] === 0xff) {
      markerAt = i;
      break;
    }
  }
  if (markerAt < 0 || data[markerAt + 3] !== 0) return null; // none, or a non-empty string: real data
  const rootCountAt = markerAt + 4 + 13;
  if (rootCountAt + 4 > data.length) return null;
  for (let i = markerAt + 3; i < rootCountAt + 4; i++) if (data[i] !== 0) return null;
  return rootCountAt;
}

/** True when the u16 at `at` can legally start an object read: a null, an
 * escape, a class definition, a class-ref to a KNOWN class, or an object
 * back-ref within the allocated range. */
function plausibleListTag(ar: Archive, data: Uint8Array, at: number): boolean {
  if (at + 2 > data.length) return false;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const t = view.getUint16(at, true);
  if (t === 0x0000 || t === 0x7fff || t === 0xffff) return true;
  if (t & 0x8000) {
    const ent = ar.slots.get(t & 0x7fff);
    return ent !== undefined && ent[0] === 'class';
  }
  return t < ar.nextSlot;
}

/** Search for `needle` (exact bytes) within [start, end). Returns -1 if absent. */
function findBytes(data: Uint8Array, needle: Uint8Array, start = 0, end = data.length): number {
  const nlen = needle.length;
  const limit = end - nlen;
  outer: for (let i = start; i <= limit; i++) {
    for (let j = 0; j < nlen; j++) {
      if (data[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  return -1;
}

/** Search for a byte pattern where `null` entries are wildcards. */
function findPattern(data: Uint8Array, pattern: (number | null)[], start = 0, end = data.length): number {
  const patLen = pattern.length;
  const limit = end - patLen;
  outer: for (let i = start; i <= limit; i++) {
    for (let j = 0; j < patLen; j++) {
      const want = pattern[j];
      if (want !== null && data[i + j] !== want) continue outer;
    }
    return i;
  }
  return -1;
}

function asciiBytes(s: string): number[] {
  return s.split('').map((c) => c.charCodeAt(0));
}

function matchesAscii(data: Uint8Array, offset: number, str: string): boolean {
  if (offset + str.length > data.length) return false;
  for (let i = 0; i < str.length; i++) {
    if (data[offset + i] !== str.charCodeAt(i)) return false;
  }
  return true;
}

function toHex(data: Uint8Array): string {
  let s = '';
  for (let i = 0; i < data.length; i++) {
    const h = data[i].toString(16).toUpperCase();
    s += h.length === 1 ? '0' + h : h;
  }
  return s;
}

/**
 * True when the bytes at `p` are an MFC class-ref to class `slot`. Mirrors
 * both encodings Archive.readObject decodes: the short 16-bit form
 * (0x8000|slot) and, for slots past 0x7fff, the big-tag escape (0x7fff
 * followed by a u32 of 0x80000000|slot).
 */
export function isClassRef(data: Uint8Array, p: number, slot: number): boolean {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  if (slot < 0x7fff) {
    return p + 2 <= data.length && view.getUint16(p, true) === (0x8000 | slot);
  }
  return (
    p + 6 <= data.length &&
    view.getUint16(p, true) === 0x7fff &&
    view.getUint32(p + 2, true) === (0x80000000 | slot) >>> 0
  );
}

/** Byte cursor, matching Python's `_R`. */
/** @internal exported for the dimension-path tests */
export class R {
  data: Uint8Array;
  pos: number;
  private view: DataView;

  constructor(data: Uint8Array, pos = 0) {
    this.data = data;
    this.pos = pos;
    this.view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  }

  u8(): number {
    const v = this.data[this.pos];
    this.pos += 1;
    return v;
  }

  u16(): number {
    const v = this.view.getUint16(this.pos, true);
    this.pos += 2;
    return v;
  }

  i16(): number {
    const v = this.view.getInt16(this.pos, true);
    this.pos += 2;
    return v;
  }

  u32(): number {
    const v = this.view.getUint32(this.pos, true);
    this.pos += 4;
    return v;
  }

  i32(): number {
    const v = this.view.getInt32(this.pos, true);
    this.pos += 4;
    return v;
  }

  f32(): number {
    const v = this.view.getFloat32(this.pos, true);
    this.pos += 4;
    return v;
  }

  f64(): number {
    const v = this.view.getFloat64(this.pos, true);
    this.pos += 8;
    return v;
  }

  f64s(n: number): number[] {
    const out: number[] = [];
    for (let i = 0; i < n; i++) out.push(this.f64());
    return out;
  }

  raw(n: number): Uint8Array {
    const v = this.data.subarray(this.pos, this.pos + n);
    this.pos += n;
    return v;
  }

  peek(n: number): Uint8Array {
    return this.data.subarray(this.pos, this.pos + n);
  }

  peekU16(): number {
    return this.view.getUint16(this.pos, true);
  }

  utf16(): string {
    if (!bytesEqual(this.peek(3), STR_MARKER)) {
      throw new LegacyParseError(`expected a string record ${this.ctx()}`);
    }
    this.pos += 3;
    let n = this.u8();
    if (n === 0xff) {
      n = this.u16();
      if (n === 0xffff) {
        n = this.u32();
      }
    }
    const bytes = this.raw(2 * n);
    return new TextDecoder('utf-16le').decode(bytes);
  }

  ctx(back = 16, fwd = 32): string {
    const p = this.pos;
    const before = toHex(this.data.subarray(Math.max(0, p - back), p));
    const after = toHex(this.data.subarray(p, p + fwd));
    return `@0x${p.toString(16)}: ...${before} | ${after}...`;
  }
}

type SlotEntry = ['class', string, number | null] | ['obj', string | null, any];

/** MFC CArchive store-map bookkeeping and object-graph walk, matching Python's `_Archive`. */
export class Archive {
  data: Uint8Array;
  ver: number;
  hasPid: boolean;
  r: R;
  slots = new Map<number, SlotEntry>();
  classSlot = new Map<string, number>();
  firstClassSlot = new Map<string, number>();
  classSchema = new Map<string, number>();
  currentClass: string | null = null;
  currentObjSlot: number | null = null;
  pids = new Map<number, number>();
  nextSlot = 0;
  walkBase = 0;
  walkStart = 0;
  readers: Record<string, (ar: Archive, r: R) => any> = {};
  currentLoop: number | null = null;
  inEntityList = false;
  seenLineStyle = false;
  layerSlots = new Set<number>();

  // Burned store-map indices (see readEdgeUse): the writer maps an
  // annotation's connection points into the store map WITHOUT writing
  // bytes, so file back-references beyond each burn run ahead of the
  // walker's numbering. Registrations always stay at WALKER indices - no
  // captured slot ever goes stale - and backref translates file
  // references through the burn bands instead. `burns` holds
  // [fileBandStart, width] per event; `cumDelta` their total;
  // `annotWatermark` the walker slot right after the last annotation
  // record - the only place a band can start.
  burns: [number, number][] = [];
  cumDelta = 0;
  annotWatermark: number | null = null;
  burnStack: number[] = []; // per-entity-list burned-item credits
  // Set when the root list stopped at a record it couldn't read, and how many
  // of its declared entities that left out (see SkpModel.unreadRootEntities).
  rootStoppedEarly = false;
  unreadRootEntities = 0;
  // per-entity-list instances an annotation's path wrote in full (see
  // pathRef) that the list has not listed yet, in order
  inlineStack: Set<number>[] = [];
  // Called as each CComponentDefinition record completes. walkModel uses it
  // to build that definition's geometry right away and release its entity
  // objects, so the walk never holds the whole model's entity graph (see
  // releaseDefinitionEntities). Probe archives leave it null.
  onDefinitionDone: ((slot: number, def: any) => void) | null = null;
  prebuilt = new Map<number, LegacyBuilder>();
  // [first, end) slot range of each built definition's own records.
  releasedSpans: [number, number][] = [];
  clineTail: number | null = null;
  depth = 0;

  constructor(data: Uint8Array, ver: number) {
    this.data = data;
    this.ver = ver;
    this.hasPid = ver >= 17;
    this.r = new R(data);
  }

  alloc(entry: SlotEntry): number {
    const s = this.nextSlot;
    this.slots.set(s, entry);
    this.nextSlot += 1;
    return s;
  }

  readObject(r: R, expect: string | null = null): [number | null, string | null, any] {
    const tag = r.u16();
    if (tag === 0) {
      return [null, null, null];
    }
    if (tag === 0x7fff) {
      const big = r.u32();
      if (big & 0x80000000) {
        return this.newOfClass(r, big & 0x7fffffff, expect);
      }
      return this.backref(big, r);
    }
    if (tag === 0xffff) {
      const schema = r.u16();
      const namelen = r.u16();
      if (namelen > 40) {
        throw new LegacyParseError(`implausible class name length ${r.ctx()}`);
      }
      const nameBytes = r.raw(namelen);
      const name = new TextDecoder('utf-8').decode(nameBytes);
      this.alloc(['class', name, schema]);
      this.classSlot.set(name, this.nextSlot - 1);
      if (!this.firstClassSlot.has(name)) {
        this.firstClassSlot.set(name, this.nextSlot - 1);
      }
      this.classSchema.set(name, schema);
      return this.newObj(r, name);
    }
    if (tag & 0x8000) {
      return this.newOfClass(r, tag & 0x7fff, expect);
    }
    return this.backref(tag, r);
  }

  private newOfClass(r: R, cslot: number, expect: string | null): [number, string, any] {
    let ent = this.slots.get(cslot);
    if (ent === undefined) {
      if (expect === null) {
        throw new LegacyParseError(`class-ref to unknown slot ${cslot} ${r.ctx()}`);
      }
      const newEnt: SlotEntry = ['class', expect, null];
      this.slots.set(cslot, newEnt);
      this.classSlot.set(expect, cslot);
      ent = newEnt;
    }
    if (ent[0] !== 'class') {
      throw new LegacyParseError(`class-ref to non-class slot ${cslot} (${ent[1]}) ${r.ctx()}`);
    }
    return this.newObj(r, ent[1]);
  }

  private newObj(r: R, name: string): [number, string, any] {
    if (this.depth >= MAX_LEGACY_DEPTH) {
      throw new SkpParseError(
        `legacy archive object nesting exceeds maximum depth (${MAX_LEGACY_DEPTH})`,
        { stage: 'legacy_walk', offset: r.pos }
      );
    }
    this.inEntityList = false;
    const slot = this.alloc(['obj', name, null]);
    const reader = this.readers[name];
    if (reader === undefined) {
      throw new LegacyParseError(`no reader for class ${name} ${r.ctx()}`);
    }
    const prevClass = this.currentClass;
    const prevSlot = this.currentObjSlot;
    this.currentClass = name;
    this.currentObjSlot = slot;
    this.depth += 1;
    let value: any;
    try {
      value = reader(this, r);
    } finally {
      this.depth -= 1;
      this.currentClass = prevClass;
      this.currentObjSlot = prevSlot;
    }
    this.slots.set(slot, ['obj', name, value]);
    if (name === 'CComponentDefinition' && value && this.onDefinitionDone) {
      this.onDefinitionDone(slot, value);
    }
    if (name === 'CDimensionLinear' || name === 'CDimensionRadial' || name === 'CText') {
      this.annotWatermark = this.nextSlot;
    }
    return [slot, name, value];
  }

  // 0xffff CLayer, a class-ref to a CLayer already in classSlot, or —
  // when `unmatchedClassRef` — any short 0x8000 class-ref. The last form
  // is only for the throwaway slot-base probe, which numbers from 1<<20 so
  // the file's 0x8000|real_slot will not match classSlot.
  clayerRecordAt(at: number, unmatchedClassRef = false): boolean {
    if (at + 2 > this.data.length) return false;
    const tag = this.data[at] | (this.data[at + 1] << 8);
    if (
      tag === 0xffff &&
      at + 12 <= this.data.length &&
      (this.data[at + 4] | (this.data[at + 5] << 8)) === 6 &&
      matchesAscii(this.data, at + 6, 'CLayer')
    ) {
      return true;
    }
    const layCs = this.classSlot.get('CLayer');
    if (layCs !== undefined && isClassRef(this.data, at, layCs)) return true;
    if (unmatchedClassRef) {
      if ((tag & 0x8000) !== 0 && tag !== 0xffff) return true;
      if (tag === 0x7fff && at + 6 <= this.data.length) {
        return (this.data[at + 5] & 0x80) !== 0;
      }
    }
    return false;
  }

  // A tag may point at a line style right after its 21-byte tail: nothing
  // (u16 0) for a plain tag, the style written in full on first use (a new
  // CCustomLineStyle class record, or a class-ref once the class is known),
  // or a back-ref to the style object a previous tag already wrote. Only
  // these forms are consumed; everything else is left for the callers below.
  //
  // The slot-base probe (single- and no-material files) numbers from 1<<20,
  // so the file's own class-refs and back-refs cannot be looked up there:
  // a class-ref is matched through its distance from the CLayer class-ref
  // (the same in both numberings), and once a style has been read, any
  // other plain object ref at this position is the style's back-ref.
  readClayerLineStyle(r: R): string {
    if (r.pos + 2 > this.data.length) return '';
    const tag = r.peekU16();
    const cls = 'CCustomLineStyle';
    const probing = this.walkBase >= (1 << 20);
    const matchesClsSlot = (refSlot: number): boolean => {
      let cs = this.classSlot.get(cls);
      if (cs === undefined) return false;
      if (probing) {
        const cs0 = this.firstClassSlot.get(cls);
        const lay = this.classSlot.get('CLayer');
        const lay0 = this.firstClassSlot.get('CLayer');
        if (cs0 !== undefined && cs === cs0 && lay !== undefined && lay0 !== undefined) {
          cs += lay - lay0;
        }
      }
      return cs === refSlot;
    };
    const matchesObjSlot = (objSlot: number): boolean => {
      if (probing) return this.seenLineStyle;
      const slot =
        this.burns.length > 0 && objSlot >= this.burns[0][0]
          ? this.translateRef(objSlot)
          : objSlot;
      if (slot === null) return false;
      const ent = this.slots.get(slot);
      return ent !== undefined && ent[0] === 'obj' && ent[1] === cls;
    };
    if (tag === 0xffff) {
      const at = r.pos + 4;
      if (
        at + 2 + cls.length > this.data.length ||
        (this.data[at] | (this.data[at + 1] << 8)) !== cls.length ||
        !matchesAscii(this.data, at + 2, cls)
      ) {
        return '';
      }
    } else if (tag === 0) {
      return '';
    } else if (tag === 0x7fff) {
      if (r.pos + 6 > this.data.length) return '';
      const p = r.pos + 2;
      const big =
        (this.data[p] |
          (this.data[p + 1] << 8) |
          (this.data[p + 2] << 16) |
          (this.data[p + 3] << 24)) >>>
        0;
      if ((big & 0x80000000) !== 0) {
        if (!matchesClsSlot((big & 0x7fffffff) >>> 0)) return '';
      } else if (!matchesObjSlot(big)) {
        return '';
      }
    } else if (tag & 0x8000) {
      if (!matchesClsSlot(tag & 0x7fff)) return '';
    } else if (!matchesObjSlot(tag)) {
      return '';
    }
    const [, , val] = this.readObject(r, cls);
    return val && typeof val.name === 'string' ? val.name : '';
  }

  // Colour CLayer ends in a 21-byte tail. Some v18 zero-material files
  // (custom tag listed first, then Layer0) write 12 zero bytes + u32 after
  // that, then another CLayer. Skip those 16 bytes only when they precede
  // a CLayer; leave a definition-list back-ref alone.
  skipClayerColourExt(): void {
    const pad = 12;
    const ext = 16;
    if (this.r.pos + ext + 2 > this.data.length) return;
    for (let i = 0; i < pad; i++) {
      if (this.data[this.r.pos + i] !== 0) return;
    }
    if (this.clayerRecordAt(this.r.pos + ext, true)) this.r.pos += ext;
  }

  // v18 template Layer0 after a custom tag: <parent u16><active u16><dc u32>.
  // Consume parent only when both u16s are already CLayer objects. A lone
  // back-ref then a definition count (usual layout) stays put.
  skipClayerParentRef(selfSlot: number | null): void {
    if (this.r.pos + 4 > this.data.length || selfSlot === null) return;
    const a = this.data[this.r.pos] | (this.data[this.r.pos + 1] << 8);
    const b = this.data[this.r.pos + 2] | (this.data[this.r.pos + 3] << 8);
    if (!a || a & 0x8000 || a === 0x7fff || a === selfSlot) return;
    if (!b || b & 0x8000 || b === 0x7fff) return;
    const ea = this.slots.get(a);
    const eb = this.slots.get(b);
    if (ea === undefined || eb === undefined) return;
    if (ea[0] === 'class' || eb[0] === 'class') return;
    if (ea[1] !== 'CLayer' || eb[1] !== 'CLayer') return;
    // <anchor u16><def_count u32><definition> is already the usual layout: a
    // def_count whose low u16 matches a CLayer slot is not a parent back-ref.
    if (this.r.pos + 6 < this.data.length && definitionStartsAt(this, this.data, this.r.pos + 6)) {
      return;
    }
    this.r.pos += 2;
  }

  // Extra CLayer records past declared layerCount (v18: count=1 custom
  // tag, then Layer0). Skip null separators; stop at the definition-list
  // anchor. `unmatchedClassRef` only on the throwaway probe.
  collectTrailingLayers(
    slotsOut: number[] | null,
    layersOut: [number, any][] | null,
    unmatchedClassRef = false
  ): void {
    while (this.r.pos + 2 <= this.data.length) {
      const tag = this.r.peekU16();
      if (tag === 0) {
        this.r.pos += 2;
        continue;
      }
      if (!this.clayerRecordAt(this.r.pos, unmatchedClassRef)) break;
      const [s, , v] = this.readObject(this.r, 'CLayer');
      if (v != null) {
        if (slotsOut) slotsOut.push(s as number);
        if (layersOut) layersOut.push([s as number, v]);
      }
    }
  }

  /** Map a FILE store-map index to the walker's numbering through the burn
   * bands. Returns the walker slot, or `null` when the reference points
   * INTO a band (a phantom, never-serialized connection point). */
  translateRef(slot: number): number | null {
    let offset = 0;
    for (const [start, width] of this.burns) {
      if (slot < start) break;
      if (slot < start + width) return null;
      offset += width;
    }
    return slot - offset;
  }

  resolveEntityPid(fileSlot: number): number | null {
    const walker = this.burns.length > 0 && fileSlot >= this.burns[0][0] ? this.translateRef(fileSlot) : fileSlot;
    if (walker === null) return null;
    const ent = this.slots.get(walker);
    if (ent === undefined || ent[0] !== 'obj') return null;
    const pid = this.pids.get(walker) ?? 0;
    return pid !== 0 ? pid : null;
  }

  /** The walker slot of the back-reference at the cursor, without moving
   * it; `null` when the next tag is anything else. */
  peekBackref(r: R): number | null {
    if (r.pos + 2 > r.data.length) return null;
    const view = new DataView(r.data.buffer, r.data.byteOffset, r.data.byteLength);
    const tag = view.getUint16(r.pos, true);
    let slot: number;
    if (tag === 0x7fff) {
      if (r.pos + 6 > r.data.length) return null;
      slot = view.getUint32(r.pos + 2, true);
      if (slot & 0x80000000) return null;
    } else if (tag === 0 || tag & 0x8000) {
      return null;
    } else {
      slot = tag;
    }
    if (this.burns.length > 0 && slot >= this.burns[0][0]) {
      return this.translateRef(slot);
    }
    return slot;
  }

  private backref(slot: number, r: R): [number, string | null, any] {
    if (this.burns.length > 0 && slot >= this.burns[0][0]) {
      const walker = this.translateRef(slot);
      if (walker === null) {
        // a phantom (burned) connection-point index - annotation metadata
        // only; nothing was ever serialized for it
        return [slot, 'reserved', null];
      }
      slot = walker;
    }
    const ent = this.slots.get(slot);
    if (ent === undefined) {
      if (slot < this.walkBase) {
        return [slot, 'premodel', null];
      }
      throw new LegacyParseError(`back-ref to unwalked slot ${slot} ${r.ctx()}`);
    }
    if (ent[0] === 'class') {
      throw new LegacyParseError(`back-ref to class slot ${slot} ${r.ctx()}`);
    }
    return [slot, ent[1], ent[2]];
  }
}

// ── shared record blocks ─────────────────────────────────────────────────

function preamble(ar: Archive, r: R, pidSlot = ar.currentObjSlot): { attrs: any; pid: number; attrsSlot: number | null } {
  const [attrsSlot, , attrs] = ar.readObject(r, 'CAttributeContainer');
  let pid = 0;
  if (ar.hasPid) {
    const mask = r.u8();
    for (let bit = 0; bit < 8; bit++) {
      if (mask & (1 << bit)) {
        pid += r.u8() * 2 ** (8 * bit);
      }
    }
  }
  if (pid !== 0 && pidSlot !== null && !ar.pids.has(pidSlot)) {
    ar.pids.set(pidSlot, pid);
  }
  return { attrs, pid, attrsSlot: attrsSlot as number | null };
}

// SketchUp 3 (header "{3.0.x}") predates several fields every later file
// carries. The differences are gated on `ar.ver < FIRST_V4` and were
// calibrated byte-by-byte on one real SketchUp-written V3 file (a synthetic
// model saved down through SketchUp's own version export) - not on a corpus -
// so they are exactly what that file proves and no more (openskp#284, #407).
// SketchUp 4 and 5 have layout differences of their own (openskp#284): see
// FIRST_DIB_OBJECT, FIRST_NAMED_INSTANCE and the version checks in drawbase,
// readCamera, readThumbnail, readDimLinear and readDefinition.
const FIRST_V4 = 4;

/** The texture image became a first-class CDib object (store-map slot, entity
 * preamble) in SketchUp 6. SketchUp 3, 4 and 5 write it as a bare inline
 * subtype/length/bytes record straight after the material's flag word. */
const FIRST_DIB_OBJECT = 6;

/** First version whose instances and groups carry a name string (SketchUp 3
 * and 4 files have none; where the name is optional the reader checks for one). */
const FIRST_NAMED_INSTANCE = 5;

/** CCustomLineStyle was added with tag line styles in SketchUp 2019, which
 * writes its entity preamble twice; SketchUp 2020 and later write it once. */
const FIRST_SINGLE_PREAMBLE_LINE_STYLE = 20;

/** `preamble` for the entity types that carry NO attribute-container
 * pointer in a SketchUp 3 file: vertex, loop, edge-use, curve, arc-curve,
 * font, material, layer, thumbnail. (Edge, face, definition and instance
 * still open with one.) */
function earlyPreamble(ar: Archive, r: R): { attrs: any; pid: number; attrsSlot: number | null } {
  if (ar.ver < FIRST_V4) return { attrs: null, pid: 0, attrsSlot: null };
  return preamble(ar, r);
}

function drawbase(
  ar: Archive,
  r: R,
): { mat: number; hidden: number; castsShadows: number; receivesShadows: number; soft: number; smooth: number; layer: number } {
  // SketchUp 3's draw block is 5 bytes, and they were identical for every
  // entity in the calibration file - painted and unpainted faces, edges,
  // groups - so nothing in them is decodable from what we have. Material
  // comes from the face's own pointer instead (see readFace); report the
  // rest as unset rather than the meaningless 0x0100 / "hidden" the 8-byte
  // layout would read out of them.
  // 5 bytes in V3, 7 in V4, 8 from V5.
  const b = r.raw(ar.ver < FIRST_V4 ? 5 : ar.ver < 5 ? 7 : 8);
  const view = new DataView(b.buffer, b.byteOffset, b.byteLength);
  // The layer field is normally a u16 id, but an entity can carry the
  // layer BY OBJECT instead (seen on real 2018 instances): a full inline
  // CLayer record on first use, an escaped back-ref to it on later
  // siblings. Layer ids never have the 0x8000 bit and never equal 0x7FFF,
  // so both object forms are unambiguous.
  const layCls = ar.classSlot.get('CLayer');
  const tag = r.peekU16();
  let layer: number;
  if (layCls !== undefined && isClassRef(r.data, r.pos, layCls)) {
    ar.readObject(r, 'CLayer');
    layer = 0; // by-object layer: keep the default id
  } else if (tag === 0x7fff) {
    r.u16();
    const big = r.u32();
    if (big & 0x80000000) {
      throw new LegacyParseError(`drawbase layer: unexpected class ${r.ctx()}`);
    }
    const slot = ar.burns.length > 0 && big >= ar.burns[0][0] ? ar.translateRef(big) : big;
    layer = slot !== null && ar.layerSlots.has(slot) ? slot : 0;
  } else {
    layer = r.u16();
  }
  if (ar.ver < FIRST_V4) {
    return { mat: 0, hidden: 0, castsShadows: 1, receivesShadows: 1, soft: 0, smooth: 0, layer };
  }
  return {
    mat: view.getUint16(0, true),
    hidden: b[2],
    castsShadows: b[3],
    receivesShadows: b[4],
    soft: b[5],
    smooth: b[6],
    layer,
  };
}

// ── entity readers ───────────────────────────────────────────────────────

function readVertex(ar: Archive, r: R): any {
  earlyPreamble(ar, r);
  return { k: 'vertex', xyz: r.f64s(3) };
}

function readEdge(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  const [s1, n1] = ar.readObject(r, 'CVertex');
  if (n1 !== 'CVertex') {
    throw new LegacyParseError(`edge vertex pointer resolved to ${n1} ${r.ctx()}`);
  }
  const [s2, n2] = ar.readObject(r, 'CVertex');
  if (n2 !== 'CVertex') {
    throw new LegacyParseError(`edge vertex pointer resolved to ${n2} ${r.ctx()}`);
  }
  const [cs, cn, cv] = ar.readObject(r);
  if (cn !== null && cn !== 'CCurve' && cn !== 'CArcCurve') {
    throw new LegacyParseError(`edge curve pointer resolved to ${cn} ${r.ctx()}`);
  }
  // cv is the curve itself on the edge that first points at it (a back-ref
  // to a curve already read carries none)
  return { k: 'edge', db, curve: cs, curve_value: cv, v1: s1, v2: s2 };
}

function readCurveV3Edges(ar: Archive, r: R): void {
  // SketchUp 3 CCurve / CArcCurve records begin with two CEdge object pointers
  // (first and last edge; the last edge is serialized inline here).
  for (let i = 0; i < 2; i++) {
    const [, en] = ar.readObject(r, 'CEdge');
    if (en !== null && en !== 'CEdge') {
      throw new LegacyParseError(`curve edge pointer resolved to ${en} ${r.ctx()}`);
    }
  }
}

function readCurve(ar: Archive, r: R): any {
  earlyPreamble(ar, r);
  if (ar.ver < FIRST_V4) readCurveV3Edges(ar, r);
  r.u8();
  const n = r.u32();
  return { k: 'curve', n };
}

function readArcCurve(ar: Archive, r: R): any {
  earlyPreamble(ar, r);
  if (ar.ver < FIRST_V4) readCurveV3Edges(ar, r);
  r.raw(5);
  // center[3], normal[3], x_axis[3], start_angle, end_angle, y_axis[3]; the
  // arc is center + cos(t) * x_axis + sin(t) * y_axis
  const v = r.f64s(14);
  return {
    k: 'arccurve',
    params: {
      center: [v[0], v[1], v[2]],
      normal: [v[3], v[4], v[5]],
      xAxis: [v[6], v[7], v[8]],
      startAngle: v[9],
      endAngle: v[10],
      yAxis: [v[11], v[12], v[13]],
    },
  };
}

/** Record that the writer burned `delta` store-map indices without
 * serializing any bytes for them.
 *
 * SketchUp maps an annotation's connection-point objects into the MFC
 * store map (CArchive::MapObject) when a dimension or leader text is
 * attached to geometry - each mapping consumes an index, but nothing is
 * written to the stream, so the file's later back-references run ahead of
 * a byte-exact walk. The band starts right after the last annotation
 * record (in FILE numbering); registrations never move - backref
 * translates file references through the recorded bands instead, so no
 * slot value captured anywhere can go stale. */
function registerBurn(ar: Archive, delta: number): void {
  ar.burns.push([(ar.annotWatermark as number) + ar.cumDelta, delta]);
  ar.cumDelta += delta;
  ar.annotWatermark = null;
  // each burn event corresponds to ONE phantom top-level entity that the
  // entity list's declared count includes but the stream never carries -
  // credit it so the list doesn't run past its real end
  if (ar.burnStack.length > 0) {
    ar.burnStack[ar.burnStack.length - 1] += 1;
  }
}

function readEdgeUse(ar: Archive, r: R): any {
  earlyPreamble(ar, r);
  const [es] = ar.readObject(r, 'CEdge');
  const sense = r.u8();
  // parent-loop back-ref: the alignment oracle. Read as a RAW file index -
  // after annotations the claimed index can sit AHEAD of the walker's
  // numbering (burned MapObject indices, see registerBurn), which is a
  // correction signal, not a mis-parse.
  const p0 = r.pos;
  const tag = r.u16();
  let ps: number | null;
  if (tag === 0x7fff) {
    const big = r.u32();
    if (big & 0x80000000) {
      throw new LegacyParseError(`edge-use parent is a new object ${r.ctx()}`);
    }
    ps = big;
  } else if (tag === 0xffff || tag & 0x8000) {
    throw new LegacyParseError(`edge-use parent is a new object ${r.ctx()}`);
  } else {
    ps = tag !== 0 ? tag : null;
  }
  const expected = ar.currentLoop !== null ? ar.currentLoop + ar.cumDelta : null;
  if (ps !== expected) {
    const delta = typeof ps === 'number' && expected !== null ? ps - expected : 0;
    if (delta > 0 && delta <= 4096 && ar.annotWatermark !== null) {
      registerBurn(ar, delta);
    } else {
      r.pos = p0;
      throw new LegacyParseError(`edge-use parent slot ${ps} != current loop ${expected} ${r.ctx()}`);
    }
  }
  return { k: 'edgeuse', edge: es, sense };
}

function readLoop(ar: Archive, r: R): any {
  const mySlot = ar.nextSlot - 1;
  const prev = ar.currentLoop;
  ar.currentLoop = mySlot;
  earlyPreamble(ar, r);
  r.raw(2); // 2 flag bytes
  const uses: any[] = [];
  while (true) {
    if (r.peekU16() === 0) {
      r.pos += 2;
      break;
    }
    const [, , v] = ar.readObject(r, 'CEdgeUse');
    uses.push(v);
  }
  ar.currentLoop = prev;
  return { k: 'loop', uses };
}

function readFace(ar: Archive, r: R): any {
  const pre = preamble(ar, r);
  const db = drawbase(ar, r);
  let attrs = pre.attrs;
  if (ar.ver < FIRST_V4 && attrs && typeof attrs === 'object' && attrs.k === 'material') {
    // SketchUp 3: the pointer that opens a face is its FRONT MATERIAL
    // (null for an unpainted face), not an attribute container.
    db.mat = pre.attrsSlot as number;
    attrs = null;
  }
  const plane = r.f64s(4);
  const nloops = r.u32();
  if (nloops > 10000) {
    throw new LegacyParseError(`implausible loop count ${nloops} ${r.ctx()}`);
  }
  const loops: any[] = [];
  for (let i = 0; i < nloops; i++) {
    const [, , v] = ar.readObject(r, 'CLoop');
    loops.push(v);
  }
  // NOTE: edges first inlined inside this face's loops appear right after
  // the back-material word as redundant back-ref LIST ITEMS - the list loop
  // consumes them (handled by the CLoop/CEdgeUse readers themselves).
  const backMat = r.u16();
  return { k: 'face', db, plane, loops, back_mat: backMat, attrs };
}

function readAttrContainer(ar: Archive, r: R): any {
  preamble(ar, r);
  const children: [string | null, any][] = [];
  while (true) {
    if (r.peekU16() === 0) {
      r.pos += 2;
      break;
    }
    const [, n, v] = ar.readObject(r, 'CAttributeNamed');
    children.push([n, v]);
  }
  return { k: 'attrs', children };
}

function readAttrNamed(ar: Archive, r: R): any {
  preamble(ar, r);
  r.raw(4);
  const dictname = r.utf16();

  function readTyped(t: number, depth = 0): [any, TypedAttributeValue] {
    if (t === 0x00) return [null, attrNull()];
    if (t === 0x02) {
      const v = r.u8();
      return [v, attrByte(v)];
    }
    if (t === 0x03) {
      const v = r.i16();
      return [v, attrShort(v)];
    }
    if (t === 0x04) {
      const v = r.i32();
      return [v, attrInt32(v)];
    }
    if (t === 0x05) {
      const v = r.f32();
      return [v, attrFloat(v)];
    }
    if (t === 0x06) {
      const v = r.f64();
      return [v, attrDouble(v)];
    }
    if (t === 0x07) {
      const v = r.u8();
      return [v, attrBool(v !== 0)];
    }
    if (t === 0x08) {
      const c = r.raw(4);
      return [[c[0], c[1], c[2], c[3]], attrColor(c[0], c[1], c[2], c[3])];
    }
    if (t === 0x09) {
      const v = r.u32(); // time_t
      return [v, attrTime(v)];
    }
    if (t === 0x0a) {
      const v = r.utf16();
      return [v, attrString(v)];
    }
    if (t === 0x0c) {
      const v = r.f64(); // Length (a double, inches)
      return [v, attrLength(v)];
    }
    if (t === 0x0b) {
      if (depth >= MAX_LEGACY_DEPTH) {
        throw new SkpParseError(
          `legacy attribute array nesting exceeds maximum depth (${MAX_LEGACY_DEPTH})`,
          { stage: 'legacy_walk', offset: r.pos }
        );
      }
      const n = r.u32();
      if (n > 100000) {
        throw new LegacyParseError(`implausible attr array count ${r.ctx()}`);
      }
      const arr: any[] = [];
      const typedArr: TypedAttributeValue[] = [];
      for (let i = 0; i < n; i++) {
        const [pv, tv] = readTyped(r.u8(), depth + 1);
        arr.push(pv);
        typedArr.push(tv);
      }
      return [arr, attrArray(typedArr)];
    }
    if (t === 0x11) {
      const p = r.f64s(3); // 3D point (Geom::Point3d)
      return [p, attrPoint3d(p[0], p[1], p[2])];
    }
    if (t === 0x12) {
      const p = r.f64s(3); // 3D vector (Geom::Vector3d)
      return [p, attrVector3d(p[0], p[1], p[2])];
    }
    throw new LegacyParseError(`unknown attribute value type 0x${t.toString(16)} ${r.ctx()}`);
  }

  const entries: Record<string, any> = {};
  const typedEntries: Array<[string, TypedAttributeValue]> = [];
  while (true) {
    const key = r.utf16();
    if (key === '') break;
    const [plainVal, typedVal] = readTyped(r.u8());
    entries[key] = plainVal;
    typedEntries.push([key, typedVal]);
  }
  // CAttributeNamed's own trailing u32 is a v7+ addition: a real SketchUp 6
  // file ends the record at the empty-key terminator with nothing after it.
  // Reading it unconditionally eats 4 bytes belonging to the next sibling's
  // own tag, which surfaces many reads later as an unrelated "back-ref to
  // unwalked slot" (openskp#284 / #385). The class's own schema is never
  // observed (it is learned from the unwalked pre-model region), so the
  // file's version is the only signal available.
  if (ar.ver >= 7) r.u32();
  return { k: 'dict', name: dictname, entries, typedEntries };
}

// SketchUp's Dynamic Components extension stores its data in an attribute
// dictionary literally named "dynamic_attributes" - a stable, publicly
// documented part of the SketchUp Ruby API
// (Entity#attribute_dictionary("dynamic_attributes")). readAttrContainer/
// readAttrNamed above already fully decode an entity's
// CAttributeContainer into typed (dict-name, {key: value}) pairs for
// other purposes (CFaceTextureCoords lookup on faces) - this just looks
// up that one dictionary by name, mirroring what the VFF path's
// extractDynamicProperties() (geometry.ts) does for D007/DC05 TLV data.
const DYNAMIC_ATTRIBUTES_DICT_NAME = 'dynamic_attributes';

/** Render an already-typed legacy attribute value (number, string, array,
 * or null) as a string, matching the string-valued Record<string, string>
 * contract the VFF path's extractDynamicProperties() produces. */
export function stringifyAttrValue(value: any): string {
  if (value === null || value === undefined) return '';
  if (Array.isArray(value)) return value.map(stringifyAttrValue).join(',');
  return String(value);
}

/** Extract Dynamic Component attribute key/value pairs from a legacy
 * entity's already-parsed CAttributeContainer, or {} when the entity
 * carries no attribute container or no dynamic_attributes dictionary. */
export function extractLegacyDynamicProperties(attrs: any): Record<string, string> {
  if (!attrs || typeof attrs !== 'object') return {};
  // Each child tuple's first element is the entity CLASS NAME (always
  // 'CAttributeNamed', from ar.readObject) - never the dictionary's own
  // declared name, which lives in value.name.
  for (const [, value] of attrs.children || []) {
    if (value && typeof value === 'object' && value.name === DYNAMIC_ATTRIBUTES_DICT_NAME) {
      const entries = value.entries || {};
      const properties: Record<string, string> = {};
      for (const key of Object.keys(entries)) {
        properties[key] = stringifyAttrValue(entries[key]);
      }
      return properties;
    }
  }
  return {};
}

/** Extract every attribute dictionary attached to a legacy entity's
 * already-parsed CAttributeContainer, keyed by the dictionary's own
 * declared name. */
export function extractLegacyAttributeDictionaries(attrs: any): Record<string, Record<string, VffAttrValue>> {
  const out: Record<string, Record<string, VffAttrValue>> = {};
  if (!attrs || typeof attrs !== 'object') return out;
  for (const [, value] of attrs.children || []) {
    if (!value || typeof value !== 'object') continue;
    const name = value.name;
    if (typeof name !== 'string') continue;
    out[name] = { ...(out[name] || {}), ...(value.entries || {}) };
  }
  return out;
}

export function extractLegacyTypedAttributeDictionaries(
  attrs: any
): Array<[string, Record<string, TypedAttributeValue>]> {
  const out: Array<[string, Record<string, TypedAttributeValue>]> = [];
  const byName = new Map<string, number>();
  if (!attrs || typeof attrs !== 'object') return out;
  for (const [, value] of attrs.children || []) {
    if (!value || typeof value !== 'object' || typeof value.name !== 'string') continue;
    let idx = byName.get(value.name);
    if (idx === undefined) {
      idx = out.length;
      byName.set(value.name, idx);
      out.push([value.name, {}]);
    }
    const target = out[idx][1];
    for (const [k, tv] of (value.typedEntries || []) as Array<[string, TypedAttributeValue]>) {
      target[k] = tv;
    }
  }
  return out;
}

function readLayer(ar: Archive, r: R): any {
  const pre = earlyPreamble(ar, r);
  const name = r.utf16();
  const hidden = r.u8();
  // The inline colour material has its own attribute container and persistent
  // ID. Walk the container so its dictionaries occupy their archive slots.
  // Its ID does not belong to the enclosing layer.
  if (ar.ver >= FIRST_V4) preamble(ar, r, null);
  r.utf16(); // internal name ("Layer_<name>")
  const flags = r.u16();
  if (flags & 0x00ff) {
    // Colour-by-layer with a TEXTURED material: instead of the flat RGBA,
    // the layer embeds the same texture block a CMaterial carries
    // (SketchUp Pro assigns full materials to layers). Low byte of the
    // flag word set = textured; a plain colour layer has 0 there (its high
    // byte carries an unrelated flag, so the word as a whole is non-zero
    // either way).
    const tex = textureBlock(ar, r);
    r.raw(4); // trailing u32
    const lineStyle = ar.readClayerLineStyle(r);
    ar.skipClayerParentRef(ar.currentObjSlot);
    return { k: 'layer', name, hidden, rgba: tex.rgba, lineStyle, attrs: pre.attrs };
  }
  const rgba = r.raw(4);
  r.utf16();
  r.raw(ar.ver < FIRST_V4 ? 17 : 21); // SketchUp 3's tail is 4 bytes shorter
  const lineStyle = ar.readClayerLineStyle(r);
  ar.skipClayerColourExt();
  ar.skipClayerParentRef(ar.currentObjSlot);
  return { k: 'layer', name, hidden, rgba: Array.from(rgba), lineStyle, attrs: pre.attrs };
}

/** A tag's line style (SketchUp 2019 and 2020, "Dash", "Solid Basic", ...).
 *
 * Written inline at the point where a tag first uses it, so it is an object in
 * the walk like any other and takes a store-map slot. SketchUp 2020 opens it
 * with one entity preamble; SketchUp 2019 writes the preamble twice. After the
 * preamble come the style's name, its dash pattern as text ("12.0, -6.0") and
 * three doubles. */
function readCustomLineStyle(ar: Archive, r: R): any {
  earlyPreamble(ar, r);
  if (ar.ver < FIRST_SINGLE_PREAMBLE_LINE_STYLE) {
    earlyPreamble(ar, r);
  }
  const name = r.utf16();
  const pattern = r.utf16();
  const values = [r.f64(), r.f64(), r.f64()];
  ar.seenLineStyle = true;
  return { k: 'linestyle', name, pattern, values };
}

/** The textured-material payload: an embedded CDib plus applied size,
 * source file name, average colour, and opacity. Shared verbatim between a
 * CMaterial with a texture and a colour-by-layer CLayer that carries a
 * textured material.
 *
 * The texture is an entity in its own right, so right after the u8 "has
 * texture" flag it opens with the standard entity preamble: an
 * attribute-container ref (null unless an extension stored a dictionary on
 * the Texture itself, as render plugins do) and, from v17 on, the
 * persistent-id mask. Callers read the flag as a u16, so step back over
 * its high byte - the first byte of that preamble.
 *
 * SketchUp 3 has neither: the image follows the flag directly as a bare
 * subtype/length/bytes record - no preamble, no object tag, and so no
 * store-map slot (`tex_dib` is null; the bytes ride along as `tex_data`). */
function textureBlock(
  ar: Archive,
  r: R
): {
  rgba: number[];
  opacity: number;
  use_opacity: number;
  tex_dib: number | null;
  tex_data: Uint8Array | null;
  tex_w: number;
  tex_h: number;
  tex_file: string;
  colorized: boolean;
  colorize_type: number;
} {
  let s: number | null;
  let dib: any;
  if (ar.ver < FIRST_DIB_OBJECT) {
    s = null;
    dib = readDib(ar, r);
  } else {
    r.pos -= 1;
    preamble(ar, r);
    [s, , dib] = ar.readObject(r, 'CDib') as [number, string | null, any];
    if (!(dib && typeof dib === 'object' && dib.k === 'dib')) {
      throw new LegacyParseError(`texture object is not a dib ${r.ctx()}`);
    }
  }
  // Defensive check for any trailing u32 before the 2 x f64 applied size
  // (JPEG CDib's trailing quality u32 is now consumed in readDib).
  const marker = findBytes(r.data, STR_MARKER, r.pos, r.pos + 28);
  if (marker - r.pos === 20) {
    r.u32();
  } else if (marker - r.pos !== 16) {
    throw new LegacyParseError(`texture size block misaligned ${r.ctx()}`);
  }
  const w = r.f64();
  const h = r.f64();
  const fname = r.utf16();
  const avg = r.raw(9); // image average RGBA + 00 + the material's paint RGBA
  r.utf16();
  const blob = r.raw(8); // u32 material type (1 textured, 2 colorized) + u32 colorize mode
  const opacity = r.f64();
  const useOp = r.u8();
  // Checked against materials written by SketchUp's own library: the first
  // blob u32 is SUMaterialGetType (2 = a colorized texture, which keeps the
  // ORIGINAL image and stores the tint as the paint colour) and the second is
  // SUMaterialGetColorizeType (0 shift, 1 tint). The alpha byte of the image
  // average says nothing about either - it is 0xFF on plain textures too.
  const colorized = blob[0] === 2;
  return {
    rgba: [avg[5], avg[6], avg[7], 255],
    opacity,
    use_opacity: useOp,
    tex_dib: s,
    tex_data: s === null ? (dib.data as Uint8Array) : null,
    tex_w: w,
    tex_h: h,
    tex_file: fname,
    colorized,
    colorize_type: blob[4] === 1 ? 1 : 0,
  };
}

function readMaterial(ar: Archive, r: R): any {
  const pre = earlyPreamble(ar, r);
  const name = r.utf16();
  const texflag = r.u16();
  const out: Record<string, any> = { k: 'material', name, attrs: pre.attrs };
  if (texflag === 0) {
    const rgba = r.raw(4);
    r.utf16(); // texture path (empty)
    r.raw(8);
    const opacity = r.f64();
    const useOp = r.u8();
    out.rgba = Array.from(rgba);
    out.opacity = opacity;
    out.use_opacity = useOp;
  } else {
    const tex = textureBlock(ar, r);
    out.rgba = tex.rgba;
    out.opacity = tex.opacity;
    out.use_opacity = tex.use_opacity;
    out.tex_dib = tex.tex_dib;
    out.tex_data = tex.tex_data;
    out.tex_w = tex.tex_w;
    out.tex_h = tex.tex_h;
    out.tex_file = tex.tex_file;
    out.colorized = tex.colorized;
    out.colorize_type = tex.colorize_type;
  }
  return out;
}

function readDib(ar: Archive, r: R): any {
  const subtype = r.u32();
  const length = r.u32();
  if (length > r.data.length) {
    throw new LegacyParseError(`implausible dib length ${length} ${r.ctx()}`);
  }
  const data = r.raw(length);
  // SketchUp 6+ (CDib schema 3, FIRST_DIB_OBJECT) appends a trailing u32
  // JPEG quality value (e.g. 90 = 0x5a, 70 = 0x46) to JPEG CDib payloads
  // (subtype 1) wherever CDib appears — both textured materials and
  // CThumbnail / CViewPage thumbnails. SketchUp 3-5 omit it, as do PNG (4),
  // TIFF (3) and TGA (7) payloads in every version.
  if (subtype === 1 && ar.ver >= FIRST_DIB_OBJECT) {
    r.u32();
  }
  return { k: 'dib', subtype, data };
}

/** CFaceTextureCoords: texture-mapping matrices + pins. The two trailing
 * u32s are per-side flags: bit 0 = side painted/positioned, bit 1 = texture
 * PROJECTED (e.g. the Add Location terrain drape). */
function readFtc(ar: Archive, r: R): any {
  preamble(ar, r);
  r.u32();
  const ks = r.f64s(24);
  const frontPinsCount = r.u32();
  const frontPins: number[][] = [];
  for (let i = 0; i < frontPinsCount; i++) frontPins.push(r.f64s(4));
  const backPinsCount = r.u32();
  const backPins: number[][] = [];
  for (let i = 0; i < backPinsCount; i++) backPins.push(r.f64s(4));
  const fflags = r.u32();
  const bflags = r.u32();
  return {
    k: 'ftc',
    front: ks.slice(0, 9),
    back: ks.slice(12, 21),
    front_pins: frontPins,
    back_pins: backPins,
    front_projected: Boolean(fflags & 2),
    back_projected: Boolean(bflags & 2),
    front_projection: fflags & 2 ? uvProjectionVector(ks.slice(9, 12)) : null,
    back_projection: bflags & 2 ? uvProjectionVector(ks.slice(21, 24)) : null,
  };
}

function readCamera(ar: Archive, r: R): any {
  r.raw(137);
  r.u16();
  r.utf16();
  r.raw(ar.ver >= 6 ? 33 : 8);
  return { k: 'camera' };
}

function readThumbnail(ar: Archive, r: R): any {
  if (ar.ver < FIRST_V4) {
    // SketchUp 3: no entity preamble; a fixed 129-byte inline camera block
    // followed by the CDib thumbnail pointer (null or a CDib).
    r.raw(129);
  } else {
    preamble(ar, r);
    ar.readObject(r, 'CCamera');
  }
  const [, , dib] = ar.readObject(r, 'CDib');
  return { k: 'thumbnail', dib };
}

/** CImage: an Image entity - instance-shaped: a back-ref to the (already
 * walked) CComponentDefinition holding the image's face and texture, a 3x4
 * placement, a constant 1.0, an optional source path string (SketchUp 5+),
 * and a 16-byte GUID (SketchUp 2014+ / ver >= 14, matching
 * CComponentInstance and CGroup; #853). */
function readImage(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  const [ds] = ar.readObject(r); // the image's definition
  const xform = r.f64s(12);
  r.f64(); // constant 1.0
  if (ar.ver >= FIRST_NAMED_INSTANCE || bytesEqual(r.peek(3), STR_MARKER)) {
    r.utf16(); // source path (SketchUp 5+)
  }
  const guid = ar.ver >= 14 ? r.raw(16) : new Uint8Array(0);
  return {
    k: 'image',
    db,
    def: ds,
    xform,
    guid: guid.length === 16 ? guidFromWindowsBytes(guid) : '',
  };
}

/** A reference-to-entity tag: dimension connection points and text leader
 * attachments. Unlike `readObject`'s back-ref path, this tolerates a slot
 * the walk has not reached yet - SketchUp serializes a label/dimension
 * BEFORE the entity it anchors to when both live in the same entity list,
 * so the reference can legitimately point forward. Returns the slot
 * number, or `null` for a null reference. */
function entityRef(ar: Archive, r: R): number | null {
  const tag = r.u16();
  if (tag === 0) return null;
  if (tag === 0x7fff) {
    const big = r.u32();
    if (big & 0x80000000) {
      throw new LegacyParseError(`entity ref is a new object ${r.ctx()}`);
    }
    return big;
  }
  if (tag === 0xffff || tag & 0x8000) {
    throw new LegacyParseError(`entity ref is a new object ${r.ctx()}`);
  }
  return tag;
}

function connectionPathsFull(
  ar: Archive,
  r: R
): [number | null, (number | null)[], (number | null)[], boolean[]] {
  const extra = entityRef(ar, r);
  const count1 = r.u32();
  if (count1 > 1000) {
    throw new LegacyParseError(`implausible dimension path length ${r.ctx()}`);
  }
  const first: (number | null)[] = [];
  const firstNew: boolean[] = [];
  for (let i = 0; i < count1; i++) {
    const [s, isNew] = pathRefFull(ar, r, i === 0);
    first.push(s);
    firstNew.push(isNew);
  }
  const count2 = r.u32();
  if (count2 > 1000) {
    throw new LegacyParseError(`implausible dimension path length ${r.ctx()}`);
  }
  const second: (number | null)[] = [];
  for (let i = 0; i < count2; i++) second.push(pathRef(ar, r, i === 0));
  return [extra, first, second, firstNew];
}

/**
 * What follows a dimension connection ref (see readDimLinear):
 * [entity ref][u32 n1][n1 refs][u32 n2][n2 refs]. Returns
 * [ref, refs1, refs2].
 * @internal exported for the dimension-path tests
 */
export function connectionPaths(
  ar: Archive,
  r: R
): [number | null, number[], number[]] {
  const [extra, first, second] = connectionPathsFull(ar, r);
  return [extra, first as number[], second as number[]];
}

function pathRefFull(ar: Archive, r: R, member = false): [number | null, boolean] {
  const tag = r.peekU16();
  let isNew = tag === 0xffff || (tag !== 0x7fff && (tag & 0x8000) !== 0);
  if (tag === 0x7fff) {
    const view = new DataView(r.data.buffer, r.data.byteOffset, r.data.byteLength);
    isNew = (view.getUint32(r.pos + 2, true) & 0x80000000) !== 0;
  }
  if (isNew) {
    const [slot] = ar.readObject(r);
    const inline = ar.inlineStack;
    if (member && inline && inline.length > 0) {
      inline[inline.length - 1].add(slot as number);
    }
    return [slot as number, true];
  }
  return [entityRef(ar, r), false];
}

/**
 * One instance of a dimension's path. Usually a reference, but MFC writes an
 * object IN FULL the first time anything points at it - and a dimension
 * serialized before the group it is anchored in carries that whole group
 * right here (the root list later holds a back-reference). Read it like any
 * object then, so it is registered and the stream stays aligned; return its
 * slot either way. A path runs from the outermost instance in, so its first
 * one (`member`) is an entity of the list the annotation is in; one written
 * here in full is noted for that list (see readEntityList).
 */
function pathRef(ar: Archive, r: R, member = false): number {
  return pathRefFull(ar, r, member)[0] as number;
}

function readRelationship(ar: Archive, r: R): any {
  // two object pointers (small maps: two u16 back-refs - which read like
  // the "u32" of the public notes; big maps escalate them to big-tags).
  // They bind an annotation to the entity it labels, and the annotation
  // side is routinely serialized BEFORE the geometry side - so these can
  // point forward, past the walk cursor; entityRef tolerates that where
  // readObject's back-ref path (rightly) does not.
  preamble(ar, r);
  const a = entityRef(ar, r);
  const b = entityRef(ar, r);
  return { k: 'relationship', refs: [a, b] };
}

const LISTED_KINDS = new Set([
  'CEdge', 'CFace', 'CComponentInstance', 'CGroup', 'CImage', 'CText',
  'CDimensionLinear', 'CConstructionLine', 'CConstructionPoint', 'CSectionPlane',
]);

/** True when the guide line whose doubles end at `at` is followed by its usual
 * four-byte field (0, or 0x0000FFFF) and then a back-reference to an entity
 * already read, i.e. its list goes on with an edge or the like that was
 * written earlier. strictNextTag() can't accept a back-reference on its own,
 * but this one names what it points at. A build that writes no trailer can end
 * a definition here instead (u32 0, u16, GUID, name), so the definition tail's
 * name marker rules that out. */
function listedAfterTrailer(ar: Archive, data: Uint8Array, at: number): boolean {
  if (at + 10 > data.length) return false;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const field = view.getUint32(at, true);
  if (field !== 0 && field !== 0xffff) return false;
  if (bytesEqual(data.subarray(at + 22, at + 25), STR_MARKER)) return false;
  let slot = view.getUint16(at + 4, true);
  if (slot === 0x7fff) slot = view.getUint32(at + 6, true);
  // A class tag has its top bit set, so it is never a slot number
  const ent = ar.slots.get(slot);
  return ent !== undefined && ent[0] !== 'class' && LISTED_KINDS.has(ent[1] as string);
}

/** True when the u16 at `at` starts an object read in one of the
 * UNAMBIGUOUS forms: null, escape, class definition, or a class-ref to a
 * class already known. Plain object back-refs are excluded on purpose -
 * any 2-byte junk below 0x8000 would qualify, which is exactly the
 * ambiguity this check exists to avoid. */
function strictNextTag(ar: Archive, data: Uint8Array, at: number, allowNull = true): boolean {
  if (at + 2 > data.length) return false;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const t = view.getUint16(at, true);
  if (t === 0x0000) return allowNull;
  if (t === 0x7fff || t === 0xffff) return true;
  if (t & 0x8000) {
    const ent = ar.slots.get(t & 0x7fff);
    return ent !== undefined && ent[0] === 'class';
  }
  return false;
}

/** A final guide can precede the definition's relationship count. Its first
 * class tag is four bytes past the count, not the end of the guide. */
function startsRelationshipList(ar: Archive, data: Uint8Array, at: number): boolean {
  if (at + 6 > data.length) return false;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const count = view.getUint32(at, true);
  if (count === 0 || count > 100_000) return false;
  const tag = view.getUint16(at + 4, true);
  if (tag === 0xffff) {
    return at + 10 <= data.length && view.getUint16(at + 8, true) === 13 &&
      matchesAscii(data, at + 10, 'CRelationship');
  }
  const slot = ar.classSlot.get('CRelationship');
  return slot !== undefined && tag === (0x8000 | slot);
}

function readConstructionLine(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  const point = r.f64s(3);
  const direction = r.f64s(3);
  if (ar.ver < FIRST_V4) {
    return {
      k: 'cline',
      db,
      point: [point[0], point[1], point[2]],
      direction: [direction[0], direction[1], direction[2]],
      start: null,
      end: null,
    };
  }
  // Signed distance along `direction` from `point` marking where the visible segment
  // starts/ends - ground truth (real SketchUp 2025, SDK/Ruby cross-checked): a bounded
  // segment's start/end exactly equal point/direction scaled by these two parameters
  // (verified against Sketchup::ConstructionLine#start/#end/#direction byte-for-byte,
  // including the segment LENGTH as end_param); an unbounded direction uses a +-1e30
  // sentinel, matching Sketchup::ConstructionLine#start/#end returning nil for that side.
  const [startParam, endParam] = r.f64s(2); // line params (+-~4.4e29 = infinite)
  // The trailing block varies by the WRITING BUILD, not cleanly by
  // version: 7 bytes on the v17 calibration corpus, 4 on v16 and on a real
  // v18, 0 on another real v17. Self-calibrate on the first guide line of
  // the file - the length that lands on a legitimate next tag (strict
  // forms, or a back-reference behind the four-byte field) - and cache it
  // for the rest of the file. A wrong guess reads the trailer as null list
  // items, which can end a list early without any error.
  let k = ar.clineTail;
  if (k === null) {
    const dflt = ar.ver === 17 ? 7 : 4;
    const order = [dflt, ...[0, 4, 7].filter((c) => c !== dflt)];
    k = order.find(cand => startsRelationshipList(ar, r.data, r.pos + cand)) ?? null;
    // Asked before the other lengths: the zeros of a four-byte field pass
    // for null items, and its 0xFFFF for a class definition.
    const four = !strictNextTag(ar, r.data, r.pos + dflt, false) && listedAfterTrailer(ar, r.data, r.pos);
    if (k === null && four) k = 4;
    // Otherwise try strong tags (escape / known class / class definition). A
    // following entity at +4 or +7 is unambiguous. The weak (null) pass is
    // the last-in-list case: a construction line that is the last entity in
    // a CComponentDefinition is followed by nrel=0, which looks like a null
    // tag at every candidate including v17's preferred 7. Preferring 7
    // there swallows three bytes of the definition tail and caches 7 for
    // every later guide in the file; the writer uses a 4-byte trailer, so
    // the weak pass prefers 4.
    k ??= order.find(cand => strictNextTag(ar, r.data, r.pos + cand, false)) ?? null;
    if (k === null) {
      for (const cand of [4, 0, 7]) {
        if (strictNextTag(ar, r.data, r.pos + cand, true)) {
          k = cand;
          break;
        }
      }
    }
    if (k === null) k = 4;
    ar.clineTail = k;
  }
  r.raw(k);

  const huge = 1e20; // well below the real +-1e30 sentinel, far above any real geometry extent
  const start = Math.abs(startParam) >= huge
    ? null
    : [point[0] + direction[0] * startParam, point[1] + direction[1] * startParam, point[2] + direction[2] * startParam];
  const end = Math.abs(endParam) >= huge
    ? null
    : [point[0] + direction[0] * endParam, point[1] + direction[1] * endParam, point[2] + direction[2] * endParam];
  return { k: 'cline', db, point: [point[0], point[1], point[2]], direction: [direction[0], direction[1], direction[2]], start, end };
}

function readConstructionPoint(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  const pos = r.f64s(3);
  r.f64s(3);
  r.u8();
  return { k: 'cpoint', db, pos };
}

function readSectionPlane(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  // optional object pointer before the plane; a real plane starts with a
  // unit-normal component (|x| <= 1) - a tag word does not decode as one
  const view = new DataView(r.data.buffer, r.data.byteOffset, r.data.byteLength);
  const first = view.getFloat64(r.pos, true);
  if (!(Math.abs(first) <= 1.0001)) {
    ar.readObject(r);
  }
  const plane = r.f64s(4);
  let name = '';
  let label = '';
  if (bytesEqual(r.peek(3), STR_MARKER)) {
    // v18: name + short label
    name = r.utf16();
    label = r.utf16();
  }
  return { k: 'sectionplane', plane, name, label, db };
}

function readSkFont(ar: Archive, r: R): any {
  if (ar.ver >= FIRST_V4) {
    ar.readObject(r, 'CAttributeContainer');
    if (ar.hasPid) {
      // the mask byte says how many pid bytes follow (SketchUp 2017+ writes two or more here)
      const mask = r.u8();
      let n = 0;
      for (let bit = 0; bit < 8; bit++) if (mask & (1 << bit)) n++;
      r.raw(n);
    }
  }
  r.utf16();
  r.raw(ar.ver < FIRST_V4 ? 6 : 15);
  return { k: 'font' };
}

/** Walk radial dimensions so subsequent entities remain readable. The public
 * linear dimension model cannot represent these annotations. */
function readDimRadial(ar: Archive, r: R) {
  preamble(ar, r);
  const db = drawbase(ar, r);
  const text = r.utf16();
  ar.readObject(r, 'CSkFont');
  r.raw(5);
  // The arc edge can be written inline on first use, allocating archive slots.
  ar.readObject(r);
  r.f64s(2); // leader parameters
  r.u8(); // flag
  return { k: 'dimradial', db, text };
}

export function readDimLinear(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  const text = r.utf16();
  if (ar.ver >= 6) ar.readObject(r, 'CSkFont');
  // The tail is NOT a fixed 165-byte blob: it embeds two object
  // references (the dimension's connection points into the geometry).
  // Each is a normal MFC tag - 2 bytes in small files, but 6 bytes once
  // the archive holds more than 0x7FFE objects and the 0x7FFF big-tag
  // escape kicks in - so a fixed-size skip walks off the rails exactly on
  // large models.
  //
  // Each connection ref is followed by a second entity ref and two ref
  // lists, [ref][u32 n1][n1 refs][u32 n2][n2 refs] - the INSTANCE PATHS of
  // the anchored entity: the groups/components it lives in. A dimension on
  // loose geometry has a null ref and two empty lists (the zeros the fixed
  // 42/82-byte blocks used to skip); one anchored to a vertex inside nested
  // groups carries a ref per group, and the fixed-size read slid off the
  // record by exactly those refs - silently truncating the ROOT entity list
  // after it, because the root reader stops at the first unreadable item.
  // Every record is 161 fixed bytes plus its refs (openskp#384, the Python
  // fix; found again on a real SketchUp 2017 cabinet, openskp#412).
  // SketchUp 4 and 5 write neither the font object above nor the 5 bytes in
  // front of the first connection block, nor the trailing u32 of the last one.
  if (ar.ver >= 6) r.raw(5);
  interface DimConnection {
    kind: number;
    target: { slot: number; walker: boolean };
    path: { slot: number; walker: boolean }[];
    params: [number, number, number];
  }
  function readConnection(): [
    [number, number, number] | null,
    number | null,
    DimConnection | null,
    [number | null, number[], number[]]
  ] {
    const block = r.raw(32);
    const dv = new DataView(block.buffer, block.byteOffset, block.byteLength);
    const connKind = dv.getUint32(0, true);
    const params: [number, number, number] = [
      dv.getFloat64(8, true),
      dv.getFloat64(16, true),
      dv.getFloat64(24, true),
    ];
    const [refSlot, refNew] = pathRefFull(ar, r);
    const [extra, first, second, firstNew] = connectionPathsFull(ar, r);
    const path: [number | null, number[], number[]] = [extra, first as number[], second as number[]];
    if (extra !== null || second.length > 0) {
      return [null, null, null, path];
    }
    if (connKind === 1) {
      if (first.length > 0) return [null, null, null, path];
      return [params, null, null, path];
    }
    if (refSlot === null || first.some((p) => p === null)) {
      return [null, null, null, path];
    }
    const conn: DimConnection = {
      kind: connKind,
      target: { slot: refSlot, walker: refNew },
      path: first.map((s, i) => ({ slot: s as number, walker: firstNew[i] })),
      params,
    };
    return [null, first.length === 0 ? refSlot : null, conn, path];
  }
  const [a, c1, conn1, path1] = readConnection();
  const [b, c2, conn2, path2] = readConnection();
  const placement = r.raw(ar.ver >= 6 ? 72 : 68);
  const pdv = new DataView(placement.buffer, placement.byteOffset, placement.byteLength);
  const normal: [number, number, number] = [
    pdv.getFloat64(0, true),
    pdv.getFloat64(8, true),
    pdv.getFloat64(16, true),
  ];
  const planeX: [number, number, number] = [
    pdv.getFloat64(24, true),
    pdv.getFloat64(32, true),
    pdv.getFloat64(40, true),
  ];
  const axis = pdv.getUint32(48, true);
  const offset = pdv.getFloat64(52, true);
  let offsetVector: [number, number, number] | null = null;
  if (axis === 1) {
    offsetVector = [
      (normal[1] * planeX[2] - normal[2] * planeX[1]) * offset + 0,
      (normal[2] * planeX[0] - normal[0] * planeX[2]) * offset + 0,
      (normal[0] * planeX[1] - normal[1] * planeX[0]) * offset + 0,
    ];
  } else if (axis === 2) {
    offsetVector = [
      -planeX[0] * offset + 0,
      -planeX[1] * offset + 0,
      -planeX[2] * offset + 0,
    ];
  }
  return {
    k: 'dimension',
    db,
    text,
    a,
    b,
    offset,
    planeX,
    normal,
    offsetVector,
    connect: [c1, c2],
    connections: [conn1, conn2],
    paths: [path1, path2],
  };
}

/** The text's string start: the variable-length variant middle ends in an
 * 11-byte block `01 00 00 00 ?? 00 <arrow type> 00 00 00 <00|01>` right before
 * it (`blk[6]` is arrow type 0-8; `blk[10]` is boolean `display_leader`). */
function textDelimiter(r: R): number {
  const start = r.pos;
  let p = start;
  while (true) {
    const idx = findBytes(r.data, STR_MARKER, p, start + 512);
    if (idx < 0) {
      throw new LegacyParseError(`text delimiter not found ${r.ctx()}`);
    }
    if (idx >= start + 11) {
      const blk = r.data.subarray(idx - 11, idx);
      if (
        blk[0] === 0x01 && blk[1] === 0x00 && blk[2] === 0x00 && blk[3] === 0x00 &&
        blk[6] <= 8 && blk[7] === 0x00 && blk[8] === 0x00 && blk[9] === 0x00 &&
        blk[10] <= 1
      ) {
        return idx;
      }
    }
    p = idx + 3;
  }
}

/** Whether the text whose font ends at `pos` is anchored to an entity:
 * after the two screen-fraction f64s comes the connection block,
 * [u32 type][u32 4][point3d], and a type other than 0 or 1 (2, 4, 5 and 7
 * seen; see docs/dimension-record-notes.md) anchors the label. */
function anchoredConnection(data: Uint8Array, pos: number): boolean {
  if (pos + 24 > data.length) return false;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  if (view.getUint32(pos + 20, true) !== 4) return false;
  const kind = view.getUint32(pos + 16, true);
  return kind >= 2 && kind <= 15;
}

function readText(ar: Archive, r: R): any {
  preamble(ar, r);
  const db = drawbase(ar, r);
  ar.readObject(r, 'CSkFont');
  const fontEnd = r.pos;
  const view = new DataView(r.data.buffer, r.data.byteOffset, r.data.byteLength);
  let point: [number, number, number] | null = null;
  let labelPoint: [number, number, number] | null = null;
  let screenPosition: [number, number] | null = null;
  let vertex: number | null = null;
  let vertexPath: { slot: number; walker: boolean }[] = [];
  let faceAnchor: {
    face: number;
    path: number[];
    params: [number, number, number];
  } | null = null;
  let connect: number | null = null;
  let paths: [number | null, number[], number[]] | null = null;
  const anchored = anchoredConnection(r.data, r.pos);
  if (anchored) {
    screenPosition = [view.getFloat64(fontEnd, true), view.getFloat64(fontEnd + 8, true)];
    const connKind = view.getUint32(fontEnd + 16, true);
    const connParams: [number, number, number] = [
      view.getFloat64(fontEnd + 24, true),
      view.getFloat64(fontEnd + 32, true),
      view.getFloat64(fontEnd + 40, true),
    ];
    r.raw(16 + 32);
    // The anchored entity itself is written in full here too when the
    // label is the first thing to point at it.
    [connect] = pathRefFull(ar, r);
    const [extra, first, second, firstNew] = connectionPathsFull(ar, r);
    paths = [extra, first as number[], second as number[]];
    if (connKind === 2 && extra === null && first.length === 0 && second.length === 0) {
      vertex = connect;
    } else if (
      connKind === 2 &&
      connect !== null &&
      extra === null &&
      second.length === 0 &&
      first.every((p): p is number => p !== null)
    ) {
      vertex = connect;
      vertexPath = first.map((s, i) => ({ slot: s, walker: firstNew[i] }));
    } else if (
      connKind === 7 &&
      connect !== null &&
      extra === null &&
      second.length === 0 &&
      first.every((p): p is number => p !== null)
    ) {
      faceAnchor = { face: connect, path: [...first], params: connParams };
    }
  }
  const idx = textDelimiter(r);
  const displayLeader = r.data[idx - 1] !== 0;
  let leaderType = 2;
  let arrowType = 3;
  if (idx >= r.pos + 63) {
    leaderType = view.getUint32(idx - 15, true);
    arrowType = view.getUint32(idx - 5, true);
    labelPoint = [
      view.getFloat64(idx - 63, true),
      view.getFloat64(idx - 55, true),
      view.getFloat64(idx - 47, true),
    ];
    if (!anchored) {
      for (let q = r.pos; q + 32 <= idx - 63; q++) {
        const ctype = view.getUint32(q, true);
        if (ctype > 2 || view.getUint32(q + 4, true) !== 4) continue;
        if (q >= r.pos + 16) {
          screenPosition = [view.getFloat64(q - 16, true), view.getFloat64(q - 8, true)];
        }
        if (ctype === 0 || ctype === 1) {
          point = [
            view.getFloat64(q + 8, true),
            view.getFloat64(q + 16, true),
            view.getFloat64(q + 24, true),
          ];
        } else if (q + 34 <= idx - 63) {
          const ref = view.getUint16(q + 32, true);
          if (ref > 0 && ref < 0x7fff) {
            vertex = ref;
          } else if (ref === 0x7fff && q + 38 <= idx - 63) {
            const large = view.getUint32(q + 34, true);
            if (!(large & 0x80000000)) vertex = large;
          }
        }
        break;
      }
    }
  }
  r.raw(idx - r.pos);
  const text = r.utf16();
  r.raw(5);
  // Optional leader-attachment refs follow the fixed tail (a text label
  // anchored to geometry stores the anchored entities here; they can
  // point FORWARD - see entityRef). Only the escaped 6-byte form is
  // recognisable without risk: a 2-byte back-ref here would be
  // indistinguishable from the next list item's tag, and every known
  // sample either has no attachments or lives in a >0x7FFE-object file
  // where the escape is mandatory anyway.
  const attach: number[] = [];
  while (true) {
    const head = r.peek(2);
    if (!(head.length === 2 && head[0] === 0xff && head[1] === 0x7f)) break;
    const full = r.peek(6);
    if (full.length < 6) break;
    const dv = new DataView(full.buffer, full.byteOffset, full.byteLength);
    const val = dv.getUint32(2, true);
    if (val & 0x80000000) break; // new-object tag - the next entity
    r.raw(6);
    attach.push(val);
  }
  return {
    k: 'text',
    text,
    db,
    attach,
    point,
    labelPoint,
    screenPosition,
    leaderType,
    arrowType,
    displayLeader,
    vertex,
    vertexPath,
    faceAnchor,
    connect,
    paths,
  };
}

/** @internal exported for the anchored-text tests */
export function readEntityList(ar: Archive, r: R, count: number, owner: string): [number, string | null, any][] {
  const ents: [number, string | null, any][] = [];
  if (owner === 'root') {
    ar.rootStoppedEarly = false;
    ar.unreadRootEntities = 0;
  }
  ar.burnStack.push(0);
  ar.inlineStack.push(new Set<number>());
  try {
    readEntityListInner(ar, r, count, owner, ents);
    // An instance an annotation wrote in full (see pathRef) is one of this
    // list's items, and the declared count holds it - but SketchUp does not
    // always list it again with a back-reference (labels anchored to the
    // loudspeakers of an auditorium: of five instances written in a
    // definition's labels, three were listed again, two not). Keep the ones
    // never listed, as the list's own entities.
    for (const slot of ar.inlineStack[ar.inlineStack.length - 1]) {
      if (ents.length >= count) break;
      const ent = ar.slots.get(slot);
      ents.push([slot, ent ? ent[1] : null, ent ? ent[2] : null]);
    }
    if (owner === 'root' && ar.rootStoppedEarly) {
      // Burned indices count phantom entries the stream never carries (see
      // registerBurn); the rest of the shortfall is entities the reader
      // couldn't read and dropped.
      const phantoms = Math.max(0, ar.burnStack[ar.burnStack.length - 1]);
      const missing = Math.max(0, count - ents.length);
      ar.unreadRootEntities = Math.max(0, missing - phantoms);
    }
    return ents;
  } finally {
    ar.burnStack.pop();
    ar.inlineStack.pop();
  }
}

function readEntityListInner(
  ar: Archive,
  r: R,
  count: number,
  owner: string,
  ents: [number, string | null, any][]
): [number, string | null, any][] {
  const view = new DataView(r.data.buffer, r.data.byteOffset, r.data.byteLength);
  while (ents.length < count) {
    const p = r.pos;
    const inline = ar.inlineStack.length > 0 ? ar.inlineStack[ar.inlineStack.length - 1] : null;
    if (inline && inline.size > 0 && ents.length + inline.size >= count) {
      const next = ar.peekBackref(r);
      if (next === null || !inline.has(next)) {
        // every item left is an instance an annotation already wrote in full
        // and the list does not list again (see readEntityList)
        break;
      }
    }
    const hasBurnCredit = owner === 'def' && ar.burnStack.length > 0 && ar.burnStack[ar.burnStack.length - 1] > 0;
    if (
      hasBurnCredit &&
      p + 25 <= r.data.length &&
      view.getUint32(p, true) === 0 &&
      bytesEqual(r.data.subarray(p + 22, p + 25), STR_MARKER)
    ) {
      // burned MapObject indices (see registerBurn) mean the declared
      // count includes phantom entities the stream never carries; the
      // definition tail signature (nrel=0 + pad + 16-byte GUID + name
      // marker at +22) marks the list's REAL end
      break;
    }
    const prevFlag = ar.inEntityList;
    ar.inEntityList = true;
    try {
      const [s, n, v] = ar.readObject(r);
      ar.inEntityList = prevFlag;
      if (s !== null) inline?.delete(s);
      ents.push([s ?? 0, n, v]);
    } catch (e) {
      ar.inEntityList = prevFlag;
      if (!(e instanceof LegacyParseError)) {
        throw e;
      }
      if (owner === 'root') {
        if (ents.length === 0) {
          throw new LegacyParseError(
            `root entity list unreadable (declared ${count}, read 0): ${e.message}`,
          );
        }
        // over-declared root counts run into the document tail - stop
        r.pos = p;
        ar.rootStoppedEarly = true;
        break;
      }
      if (hasBurnCredit) {
        // this list had burned MapObject indices (see registerBurn): the
        // phantom connection points were also counted as items, so the
        // declared count overshoots the real records. Stop at the failed
        // item - the definition tail that follows (nrel, GUID anchor,
        // thumbnail scan) validates the cut.
        r.pos = p;
        break;
      }
      throw e;
    }
  }
  return ents;
}

function readDefinition(ar: Archive, r: R): any {
  const pre = preamble(ar, r);
  // undecoded base block: 13 bytes in SketchUp 3, 19 in 4, 20 from 5, 22 from 2017
  r.raw(ar.ver >= 17 ? 22 : ar.ver >= 5 ? 20 : ar.ver >= FIRST_V4 ? 19 : 13);
  const nlayers = r.u32();
  if (nlayers > 10000) {
    throw new LegacyParseError(`implausible def layer count ${r.ctx()}`);
  }
  // like the model-level layer list, the count is REAL layers (new
  // records or back-refs); SketchUp 2020 interleaves null separators
  // between them
  let got = 0;
  while (got < nlayers) {
    if (r.peekU16() === 0) {
      r.pos += 2;
      continue;
    }
    ar.readObject(r, 'CLayer');
    got += 1;
  }
  if (ar.ver === 19 && nlayers > 0 && r.peekU16() === 0) {
    // SketchUp 2019 follows the LAST layer with a separator null too (2020
    // does as well, but its count recovery already absorbs it).
    r.pos += 2;
  }
  const decl = r.u16();
  if (decl === 0x7fff) {
    r.u32();
  }
  // v20 can drop its undocumented filler right here, swallowing the u32
  // field (and, behind a layer-separator null, even the decl itself): if
  // the empty-string marker sits in the next few bytes, the real count is
  // the first non-zero u32 after its padding.
  let count: number | null = null;
  if (ar.ver >= 20) {
    count = retryCountAfterV20Filler(r, r.pos, 5_000_000, ar);
  }
  if (count === null) {
    r.u32();
    count = r.u32();
  }
  // A zero count is as much a symptom of the v20 filler as an implausibly
  // large one: the reader lands on the leading zero bytes of the filler
  // instead of the count. A genuinely empty definition reads zero with no
  // filler ahead, and retryCountAfterV20Filler leaves those alone.
  if (count > 5_000_000 || count === 0) {
    const retry = retryCountAfterV20Filler(r, r.pos - 4, 5_000_000, ar);
    if (retry !== null) count = retry;
  }
  if (count > 5_000_000) {
    throw new LegacyParseError(`implausible def entity count ${r.ctx()}`);
  }
  const ents = readEntityList(ar, r, count, 'def');
  let nrel = r.u32();
  if (nrel > 100000) {
    const retry = retryCountAfterV20Filler(r, r.pos - 4, 100_000, ar);
    if (retry !== null) nrel = retry;
  }
  if (nrel > 100000) {
    throw new LegacyParseError(`definition list misaligned ${r.ctx()}`);
  }
  for (let i = 0; i < nrel; i++) {
    ar.readObject(r, 'CRelationship');
  }
  r.u16();
  // The GUID is followed immediately by the name string. Some files skew the
  // prefix by a few bytes in either direction (SketchUp 2020 carries two extra
  // bytes ahead of the GUID; some older/imported definitions run two bytes
  // shorter). Anchor on the string marker that must follow the 16 GUID bytes,
  // searching nearest offsets in both directions like Python's
  // _reanchor_on_string_marker.
  if (!bytesEqual(r.peek(19).subarray(16, 19), STR_MARKER)) {
    for (const skip of [-1, 1, -2, 2, -3, 3, -4, 4]) {
      const at = r.pos + skip;
      if (at >= 0 && at + 19 <= r.data.length && bytesEqual(r.data.subarray(at + 16, at + 19), STR_MARKER)) {
        r.pos = at;
        break;
      }
    }
  }
  const guid = r.raw(16);
  const name = r.utf16();
  r.utf16();
  r.utf16();
  r.u32(); // timestamp

  // undecoded block (~39-47 bytes), then the CThumbnail object
  let tpos: number | null = null;
  const thumbSlot = ar.classSlot.get('CThumbnail');
  for (let off = 0; off < 96; off++) {
    const p = r.pos + off;
    if (
      r.data[p] === 0xff && r.data[p + 1] === 0xff &&
      r.data[p + 4] === 0x0a && r.data[p + 5] === 0x00 &&
      matchesAscii(r.data, p + 6, 'CThumbnail')
    ) {
      tpos = p;
      break;
    }
    if (thumbSlot !== undefined && isClassRef(r.data, p, thumbSlot)) {
      tpos = p;
      break;
    }
  }
  if (tpos === null) {
    throw new LegacyParseError(`definition tail: thumbnail not found ${r.ctx()}`);
  }
  const gap = r.raw(tpos - r.pos);
  // component-behavior flags sit 9 bytes before the thumbnail:
  // bit 0 = always-faces-camera, bit 1 = shadows-face-sun
  const behavior = gap.length >= 9 ? gap[gap.length - 9] : 0;
  // the last u32 before the thumbnail is 1 for the definition of a group and
  // 0 for a component's (what SketchUp's SUComponentDefinitionGetType
  // reports), measured against SketchUp 2025's own counts
  const isGroup =
    gap.length >= 4 &&
    (gap[gap.length - 4] | (gap[gap.length - 3] << 8) | (gap[gap.length - 2] << 16) | (gap[gap.length - 1] << 24)) === 1;
  ar.readObject(r, 'CThumbnail');
  return {
    k: 'definition',
    name,
    guid: guidFromWindowsBytes(guid),
    ents,
    attrs: pre.attrs,
    faces_camera: Boolean(behavior & 1),
    shadows_face_sun: Boolean(behavior & 2),
    is_group: isGroup,
  };
}

function readInstance(ar: Archive, r: R): any {
  const pre = preamble(ar, r);
  const db = drawbase(ar, r);
  let attrs = pre.attrs;
  if (ar.ver < FIRST_V4 && attrs && typeof attrs === 'object' && attrs.k === 'material') {
    // SketchUp 3: as on CFace, CDrawingElement opens with its material pointer
    // rather than an attribute container.
    db.mat = pre.attrsSlot as number;
    attrs = null;
  }
  const [ds, dn] = ar.readObject(r, 'CComponentDefinition');
  if (dn !== 'CComponentDefinition') {
    throw new LegacyParseError(`instance definition ref is ${dn} ${r.ctx()}`);
  }
  const xf = r.f64s(13);
  // SketchUp 3 and 4 instances carry no name string (5 is the first to write
  // one); where it is optional, take it only if a string is there.
  const name = ar.ver >= FIRST_NAMED_INSTANCE || bytesEqual(r.peek(3), STR_MARKER) ? r.utf16() : '';

  // The trailing instance GUID is a version-14 (SketchUp 2014) addition for
  // BOTH CComponentInstance and CGroup - gated by the file's own version,
  // not by the class's own schema. Schema doesn't generalize: a v7
  // file's CComponentInstance reports schema 6, and CGroup reports schema 1
  // on every version, so a schema gate is always true for it and forces a
  // phantom 16-byte read on every pre-2014 group (openskp#284 / #310).
  const guid = ar.ver >= 14 ? r.raw(16) : new Uint8Array(0);

  return {
    k: 'instance',
    db,
    def: ds,
    xf,
    name,
    guid: guid.length === 16 ? guidFromWindowsBytes(guid) : '',
    attrs,
  };
}

export const READERS: Record<string, (ar: Archive, r: R) => any> = {
  CVertex: readVertex,
  CEdge: readEdge,
  CCurve: readCurve,
  CArcCurve: readArcCurve,
  CEdgeUse: readEdgeUse,
  CLoop: readLoop,
  CFace: readFace,
  CLayer: readLayer,
  CMaterial: readMaterial,
  CDib: readDib,
  CAttributeContainer: readAttrContainer,
  CAttributeNamed: readAttrNamed,
  CCamera: readCamera,
  CThumbnail: readThumbnail,
  CRelationship: readRelationship,
  CComponentDefinition: readDefinition,
  CImage: readImage,
  CComponentInstance: readInstance,
  CGroup: (ar, r) => ({ ...readInstance(ar, r), is_group: true }),
  CFaceTextureCoords: readFtc,
  CConstructionLine: readConstructionLine,
  CConstructionPoint: readConstructionPoint,
  CSectionPlane: readSectionPlane,
  CSkFont: readSkFont,
  CDimensionLinear: readDimLinear,
  CDimensionRadial: readDimRadial,
  CText: readText,
  CCustomLineStyle: readCustomLineStyle,
};

// ── walk driver ──────────────────────────────────────────────────────────

/** True when `data` is a classic (pre-2021) MFC-container .skp. */
export function isLegacy(data: Uint8Array): boolean {
  if (!(data.length >= 4 && data[0] === 0xff && data[1] === 0xfe && data[2] === 0xff && data[3] === 0x0e)) {
    return false;
  }
  const head100 = data.subarray(0, Math.min(0x100, data.length));
  if (findBytes(head100, new Uint8Array([0x50, 0x4b, 0x03, 0x04])) >= 0) {
    return false;
  }
  const head200 = data.subarray(0, Math.min(0x200, data.length));
  return findBytes(head200, new Uint8Array(asciiBytes('CVersionMap'))) >= 0;
}

const CMATERIAL_PATTERN: (number | null)[] = [
  0xff, 0xff, null, null, 0x09, 0x00,
  ...asciiBytes('CMaterial'),
];

const CLAYER_PATTERN: (number | null)[] = [
  0xff, 0xff, null, null, 0x06, 0x00,
  ...asciiBytes('CLayer'),
];

function findVersionMajor(data: Uint8Array): number | null {
  const head = data.subarray(0, Math.min(0x60, data.length));
  // strip all 0x00 bytes (UTF-16LE ASCII text becomes plain ASCII-like)
  const stripped: number[] = [];
  for (let i = 0; i < head.length; i++) {
    if (head[i] !== 0x00) stripped.push(head[i]);
  }
  const text = new TextDecoder('latin1').decode(new Uint8Array(stripped));
  const m = text.match(/\{(\d+)\./);
  if (!m) return null;
  return parseInt(m[1], 10);
}

export interface WalkResult {
  ar: Archive;
  root: [number, string | null, any][];
  layers: [number, any][];
  materials: [number, any][];
}

/** Bootstrap the absolute slot base: parse material 1 with a throwaway
 * archive; material 2's class-ref tag names CMaterial's true slot. */
function bootstrapTwoMaterials(data: Uint8Array, ver: number, matHdr: number): number {
  const boot = new Archive(data, ver);
  Object.assign(boot.readers, READERS);
  boot.nextSlot = 1 << 20;
  boot.walkBase = 1 << 20;
  boot.r.pos = matHdr;
  boot.readObject(boot.r, 'CMaterial');
  const tag = boot.r.peekU16();
  if (tag === 0x7fff) {
    boot.r.u16();
    const big = boot.r.u32();
    if ((big & 0x80000000) === 0) {
      throw new LegacyParseError('cannot bootstrap the slot base');
    }
    return (big & 0x7fffffff) >>> 0;
  }
  if (tag === 0xffff || !(tag & 0x8000)) {
    throw new LegacyParseError('cannot bootstrap the slot base');
  }
  return tag & 0x7fff;
}

/** Slot-base candidates for files where the two-material trick is
 * unavailable (0 or 1 materials).
 *
 * Parse the model prefix (materials, layer list) with a throwaway base;
 * the object right after the layer list is the definition-list anchor - an
 * ABSOLUTE back-ref to the active layer, an object we just allocated
 * relatively. Each walked layer yields one candidate base; with a single
 * layer (the common case) the answer is exact. */
function probeLayerAnchorBases(data: Uint8Array, ver: number, start: number, matCount: number): number[] {
  const boot = new Archive(data, ver);
  Object.assign(boot.readers, READERS);
  const b0 = 1 << 20;
  boot.nextSlot = b0;
  boot.walkBase = b0;
  boot.r.pos = start;
  for (let i = 0; i < matCount; i++) {
    boot.readObject(boot.r, 'CMaterial');
  }
  boot.r.u32();
  if (ver >= 17) {
    boot.r.u8();
  }
  // SketchUp 3 writes no layer count: the layer records simply run until the
  // definition-list anchor, which collectTrailingLayers (below) already stops
  // at. Reading a count here would consume the first layer record and reject
  // every single-material V3 file.
  let layerCount = 0;
  if (ver >= FIRST_V4) {
    layerCount = boot.r.u32();
    if (!(layerCount >= 1 && layerCount <= 100000)) {
      throw new LegacyParseError('implausible layer count in base probe');
    }
  }
  const layerSlots: number[] = [];
  for (let i = 0; i < layerCount; i++) {
    const [s] = boot.readObject(boot.r, 'CLayer');
    // a null entry in the layer list has no slot, so it is no candidate (files
    // saved through SketchUp's C API as 2019 or 2020 have one)
    if (s !== null) layerSlots.push(s);
  }
  boot.collectTrailingLayers(layerSlots, null, true);
  const [s, n] = boot.readObject(boot.r);
  if (n !== 'premodel') {
    // under the throwaway base every absolute back-ref classifies as
    // premodel; anything else means the prefix did not parse
    throw new LegacyParseError(`base probe: anchor resolved to ${n}`);
  }
  return layerSlots
    .map((rel) => (s as number) - (rel - b0))
    .filter((cand) => cand > 0 && cand < b0);
}

export function walk(data: Uint8Array): WalkResult {
  const ver = findVersionMajor(data);
  if (ver === null) {
    throw new LegacyParseError('no version string in header');
  }

  // anchor: the material manager (u32 count right before the first
  // CMaterial new-class record); zero-material files have no CMaterial
  // record anywhere, so fall back to the first CLayer class record and
  // start at the layer-list marker just before it
  const headerView = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const matHdr = findPattern(data, CMATERIAL_PATTERN);
  let start: number;
  let matCount: number;
  if (matHdr >= 0) {
    start = matHdr;
    matCount = headerView.getUint32(matHdr - 4, true);
    if (matCount > 100000) {
      throw new LegacyParseError('implausible material count');
    }
  } else {
    const layerHdr = findPattern(data, CLAYER_PATTERN);
    if (layerHdr < 0) {
      throw new LegacyParseError('no CMaterial or CLayer class record found');
    }
    matCount = 0;
    start = layerHdr - (ver >= 17 ? 9 : ver < FIRST_V4 ? 4 : 8);
  }

  const bases =
    matCount >= 2 ? [bootstrapTwoMaterials(data, ver, start)] : probeLayerAnchorBases(data, ver, start, matCount);

  // Every candidate but the right one dies almost immediately (the slot
  // numbers it hands out disagree with the file's own class-refs), while the
  // right one only fails where the file really differs from what we know. So
  // report the failure that got FURTHEST into the file - not the last
  // candidate's, which is the earliest to fail and says nothing useful.
  let bestExc: unknown = null;
  let bestAt = -1;
  for (const base of bases) {
    try {
      return walkModel(data, ver, start, matCount, base);
    } catch (exc) {
      if (!(exc instanceof LegacyParseError)) throw exc;
      const m = /@0x([0-9a-f]+)/.exec(exc.message);
      const at = m ? parseInt(m[1], 16) : -1;
      if (bestExc === null || at > bestAt) {
        bestExc = exc;
        bestAt = at;
      }
    }
  }
  if (bestExc !== null) throw bestExc;
  throw new LegacyParseError('no viable slot base candidate');
}

/** Entity kinds whose objects only the owning definition's geometry needs.
 * Once that definition is built (fillBuilder) their slot values are swapped
 * for one shared placeholder per class - same tag and class name, value
 * null - so later back-refs still resolve and type-check, but the objects
 * themselves (and the definition's `ents` graph) can be collected.
 *
 * Why: the walk used to keep every face, loop, edge-use, edge and vertex of
 * the model alive until the end, and only then build each definition. On a
 * real 411 MB SketchUp 2020 file that was 11.4 million slots and ~3.5 GB of
 * live heap before a single builder existed; nearly all of them sat inside
 * 4,113 definitions, the largest holding 100k slots. */
const RELEASED_ENTITIES = new Map<string, SlotEntry>(
  ['CVertex', 'CEdge', 'CEdgeUse', 'CLoop', 'CFace'].map((name) => [name, ['obj', name, null] as SlotEntry])
);

/** Build definition `slot`'s geometry now and release its entity objects
 * (every RELEASED_ENTITIES slot allocated since the definition began). */
function buildAndReleaseDefinition(ar: Archive, slot: number, def: any): void {
  const builder = new LegacyBuilder();
  try {
    fillBuilder(builder, def.ents, ar.slots, ar.pids, ar.prebuilt, ar);
  } catch (e) {
    throw new SkpParseError(`Failed while building component definitions: ${(e as Error).message}`, {
      stage: 'legacy_defs',
      definitionId: slot,
      cause: e,
    });
  }
  ar.prebuilt.set(slot, builder);
  def.ents = [];
  ar.releasedSpans.push([slot + 1, ar.nextSlot]);
  for (let k = slot + 1; k < ar.nextSlot; k++) {
    const ent = ar.slots.get(k);
    if (ent === undefined || ent[0] !== 'obj' || ent[2] === null || ent[1] === null) continue;
    const placeholder = RELEASED_ENTITIES.get(ent[1]);
    if (placeholder !== undefined) ar.slots.set(k, placeholder);
  }
}

/** True when the bytes at `at` begin a CComponentDefinition entry: its
 * first-use class declaration, a class-ref to its known slot, or an object
 * back-reference to a CComponentDefinition already in the store map. */
function definitionStartsAt(ar: Archive, data: Uint8Array, at: number): boolean {
  if (
    at + 26 <= data.length &&
    data[at] === 0xff &&
    data[at + 1] === 0xff &&
    matchesAscii(data.subarray(at, at + 26), 6, 'CComponentDefinition')
  ) {
    return true;
  }
  const defCls = ar.classSlot.get('CComponentDefinition');
  if (defCls !== undefined && isClassRef(data, at, defCls)) {
    return true;
  }
  if (at + 2 > data.length) return false;
  const tag = data[at] | (data[at + 1] << 8);
  let slot: number;
  if (tag === 0x7fff) {
    if (at + 6 > data.length) return false;
    const big =
      (data[at + 2] |
        (data[at + 3] << 8) |
        (data[at + 4] << 16) |
        (data[at + 5] << 24)) >>>
      0;
    if ((big & 0x80000000) !== 0) return false;
    slot = big;
  } else if (tag === 0 || (tag & 0x8000) !== 0) {
    return false;
  } else {
    slot = tag;
  }
  const walker =
    ar.burns.length > 0 && slot >= ar.burns[0][0] ? ar.translateRef(slot) : slot;
  if (walker === null) return false;
  const ent = ar.slots.get(walker);
  return ent !== undefined && ent[0] === 'obj' && ent[1] === 'CComponentDefinition';
}

function walkModel(data: Uint8Array, ver: number, start: number, matCount: number, base: number): WalkResult {
  const ar = new Archive(data, ver);
  Object.assign(ar.readers, READERS);
  ar.nextSlot = base;
  ar.walkBase = base;
  ar.walkStart = start;
  ar.onDefinitionDone = (slot, def) => buildAndReleaseDefinition(ar, slot, def);
  const r = ar.r;

  // material manager
  r.pos = start;
  const materials: [number, any][] = [];
  for (let i = 0; i < matCount; i++) {
    const [s, , v] = ar.readObject(r, 'CMaterial');
    materials.push([s as number, v]);
  }

  // layer list marker: v16 <u32 X><u32 count>, v17+ <u32 X><u8 0><u32 count>
  r.u32();
  if (ver >= 17) {
    r.u8();
  }
  // SketchUp 3 writes no layer count: the layer records simply run until the
  // definition-list anchor, which the loop below already stops at (a
  // back-ref, not a layer record).
  const layerCount = ver < FIRST_V4 ? 2 ** 30 : r.u32();
  if (layerCount > 100000 && ver >= FIRST_V4) {
    throw new LegacyParseError('implausible layer count');
  }
  // layerCount counts REAL layers. SketchUp 2020 interleaves a null
  // object-ref after each layer record (a separator, not a layer), so
  // counting reads walks off mid-list on files with several layers; count
  // parsed layers instead, skip the separators, and stop early if the
  // next tag is a back-ref (the definition-list anchor) - a v20 variant
  // where the count over-includes separators.
  const layers: [number, any][] = [];
  while (layers.length < layerCount) {
    const tag = r.peekU16();
    if (tag === 0) {
      r.pos += 2;
      continue;
    }
    if (tag !== 0xffff && !(tag & 0x8000)) {
      if (!(tag === 0x7fff && r.pos + 6 <= data.length && (data[r.pos + 5] & 0x80) !== 0)) {
        break;
      }
    }
    const [s, , v] = ar.readObject(r, 'CLayer');
    if (v === null) continue;
    layers.push([s as number, v]);
  }
  // trailing separators (and any layer records past the declared count)
  ar.collectTrailingLayers(null, layers);
  ar.layerSlots = new Set(layers.map(([s]) => s));

  // definition list: object pointer to the ACTIVE layer, then count
  const [, dn] = ar.readObject(r);
  if (dn !== 'CLayer') {
    throw new LegacyParseError(`definition-list anchor is ${dn}, not a layer`);
  }
  let defCount = r.u32();
  if (defCount > 1_000_000) {
    const retry = retryCountAfterV20Filler(r, r.pos - 4, 1_000_000, ar);
    if (retry !== null) {
      defCount = retry;
      if (!definitionStartsAt(ar, r.data, r.pos)) {
        // A model with NO component definitions has no definition count to
        // find: SketchUp 2020 writes its filler where the count would be, and
        // the first count behind it is the ROOT entity count. The retry cannot
        // tell the two apart, so it handed the root count over as a definition
        // count - and the root entities were then read (and silently dropped)
        // as "definitions". A real definition count is always followed by a
        // definition record; anything else means this is the root count, so
        // put it back.
        defCount = 0;
        r.pos -= 4;
      }
    } else {
      // No count behind the filler at all: an entirely empty model, whose root
      // count is 0 (the retry only accepts counts > 0).
      const rootCountAt = findEmptyRootAfterV20Filler(r.data, r.pos - 4);
      if (rootCountAt !== null) {
        defCount = 0;
        r.pos = rootCountAt;
      }
    }
  }
  if (defCount > 1_000_000) {
    throw new LegacyParseError('implausible definition count');
  }
  // Older SketchUp files (e.g. v7) can write a definition count that is
  // higher than the definitions that actually follow, jumping straight to
  // the root entity count (#853). Stop once the cursor no longer points at
  // a CComponentDefinition record so the root count is not misread.
  for (let i = 0; i < defCount; i++) {
    if (!definitionStartsAt(ar, r.data, r.pos)) {
      break;
    }
    ar.readObject(r, 'CComponentDefinition');
  }

  // trailing definitions, back-to-back
  const defCls = ar.classSlot.get('CComponentDefinition');
  while (true) {
    const tag = r.peekU16();
    let isDef = defCls !== undefined && tag === (0x8000 | defCls);
    if (!isDef && tag === 0xffff && matchesAscii(r.peek(26), 6, 'CComponentDefinition')) {
      isDef = true;
    }
    if (!isDef) break;
    ar.readObject(r);
  }

  // root entity list
  let rootCount = r.u32();
  if (rootCount > 5_000_000) {
    const retry = retryCountAfterV20Filler(r, r.pos - 4, 5_000_000, ar);
    if (retry !== null) rootCount = retry;
  }
  if (rootCount > 5_000_000) {
    throw new LegacyParseError('implausible root entity count');
  }
  const root = readEntityList(ar, r, rootCount, 'root');

  return { ar, root, layers, materials };
}

// ── adapter to the shared ParsedRawData shape ───────────────────────────

/** Mirror of geometry.ts's GeometryBuilder (structurally compatible, kept
 * dependency-free from the VFF-specific TLV machinery). */
// ── full scene records ───────────────────────────────────────────────────
//
// Ground truth, all read byte-exactly: the gondola_v20.skp fixture (SketchUp 2020, one scene,
// flags 0x1FF); SketchUp's own 3D Warehouse model "Skill Builder: Creating Section Animations
// with Scenes" in its SketchUp 2017 format (eight scenes, 0x7F) and SketchUp 2015 saves (nine
// scenes, 0x7F) - not redistributable, so not committed; files written by openskp.create, which
// SketchUp Free opens with working scenes; and files built and saved through SketchUp's C API as
// 2017 to 2020 (schema 15), whose names, cameras and hidden layers SketchUp's own library reads
// back identically.
//
// The scene list sits in the document tail as a u32 count right before the first record (which
// declares the CViewPage class), then one record per scene, then a ref to the selected scene. A
// record is: the class tag | a null attribute ref | (schema 13+, SketchUp 2017+) a pid | name |
// description | u32 capture flags | the camera (CCamera, or null) | the thumbnail (CDib, or null) |
// (schema 13) a byte | then one section per capture flag that is set:
//
//   0x02 style       the rendering options (length by file version, see RENDERING_OPTIONS_LEN)
//                    + a CSkpStyle ref or object
//   0x04 shadows     2 bytes (2017+: 3) + the shadow info
//   0x08 axes        (2017+: a pid byte +) 108 bytes + a closing byte
//   0x10 hidden      u32 n, n entity refs
//   0x20 layers      u32 n, n refs to the layers (tags) the scene hides
//   0x40 sections    u32 n, n section-plane refs
//
// | 22 bytes (transition and delay time, flags) | u32 n + an n-byte PNG.
//
// Schema 15 (a file saved through the C API as 2015 to 2020; persistent ids start at 2017) differs:
// flag 0x01 is the camera, which is only there when the flag is set, with no CDib tag, no byte
// after it and no thumbnail; the rendering options are 2 bytes longer (3 in 2017+); the style
// options have two more value types (3: 2 bytes, 5: 4 bytes); and the trailer is 21 bytes with no
// PNG after it.
//
// Bit 0x200 (SUSceneSetUseEnvironment, added in SketchUp 2025) adds no section in classic
// CViewPage records (#836). A record this reader can't fully read, or flags outside 0x3FF, make
// readPageList give up (it returns null). parseLegacy then falls back to scanPages, which finds
// scene names and hidden layers only - the same order as Python.
const PAGE_DECL_RE = [0xff, 0xff, null, 0x00, 0x09, 0x00, 0x43, 0x56, 0x69, 0x65, 0x77, 0x50, 0x61, 0x67, 0x65];
const PAGE_KNOWN_FLAGS = 0x3ff;
const PAGE_ALLOWED_FLAGS = [0xc00, 0xc20];
const PAGE_HIDDEN_LAYERS_BIT = 0x20;
// The rendering options' length by SketchUp major version, measured on the model-level copy of the
// same block in every fixture from 2014 to 2020 (and in the 2020 scene); other versions aren't
// known, so give up there.
const RENDERING_OPTIONS_LEN: Record<number, number> = { 14: 206, 15: 206, 16: 206, 17: 206, 18: 211, 19: 212, 20: 213 };
const PAGE_AXES_LEN = 108;
const PAGE_TRAILER_LEN = 22;
const SHADOW_INFO_FIXED_LEN = 62; // after the city and country strings
// CSkpStyle option values: type tag -> byte size
const STYLE_VALUE_SIZES: Record<number, number> = { 1: 1, 3: 2, 4: 4, 5: 4, 6: 4, 7: 8 };

/** The first CViewPage declaration at or after `from`: `ff ff <schema 12|13|15> 00 09 00 CViewPage`. */
function findPageDecl(data: Uint8Array, from: number): number {
  const n = PAGE_DECL_RE.length;
  for (let i = from; i + n <= data.length; i++) {
    let ok = true;
    for (let j = 0; j < n; j++) {
      const want = PAGE_DECL_RE[j];
      if (want === null) {
        const v = data[i + j];
        if (v !== 0x0c && v !== 0x0d && v !== 0x0f) {
          ok = false;
          break;
        }
      } else if (data[i + j] !== want) {
        ok = false;
        break;
      }
    }
    if (ok) return i;
  }
  return -1;
}

type PageTagKind = 'null' | 'decl' | 'class' | 'obj';

/** One archive tag, with the 0x7FFF escape to 32 bits resolved. */
function readTag(r: R): [PageTagKind, number] {
  const v = r.u16();
  if (v === 0) return ['null', 0];
  if (v === 0xffff) return ['decl', 0];
  if (v === 0x7fff) {
    const w = r.u32();
    return (w & 0x80000000) !== 0 ? ['class', w & 0x7fffffff] : ['obj', w];
  }
  return (v & 0x8000) !== 0 ? ['class', v & 0x7fff] : ['obj', v];
}

function popcount8(mask: number): number {
  let n = 0;
  for (let bit = 0; bit < 8; bit++) if (mask & (1 << bit)) n++;
  return n;
}

function skipPid(r: R): void {
  r.raw(popcount8(r.u8()));
}

/** The classes the scene records declare or refer to: the schema each was declared with and, once
 * seen, the slot its class-refs use - every class-ref to one class must carry the same slot, which
 * catches a record read from the wrong offset early. */
class PageClasses {
  // How many archive numbers the list has used so far: one per class declaration and one per object.
  used = 0;
  // CCamera and CDib are declared in the document prefix; the scene records only refer to them, at
  // the schemas every v6+ file uses.
  schema = new Map<string, number>([
    ['CCamera', 5],
    ['CDib', 3],
  ]);
  slot = new Map<string, number>();

  /** After a 'decl' or 'class' tag: the declaration's header (if any); returns the schema the
   * object was written with. */
  object(r: R, kind: PageTagKind, slot: number, name: string): number {
    this.used += kind === 'decl' ? 2 : 1;
    if (kind === 'decl') {
      const schema = r.u16();
      const n = r.u16();
      const got = new TextDecoder('ascii').decode(r.raw(n));
      if (n !== name.length || got !== name) {
        throw new LegacyParseError(`expected a ${name} declaration ${r.ctx()}`);
      }
      this.schema.set(name, schema);
    } else {
      const have = this.slot.get(name);
      if (have === undefined) this.slot.set(name, slot);
      else if (have !== slot) throw new LegacyParseError(`${name} class-ref to another slot ${r.ctx()}`);
    }
    const schema = this.schema.get(name);
    if (schema === undefined) throw new LegacyParseError(`${name} object of an unknown schema ${r.ctx()}`);
    return schema;
  }
}

interface PageCamera {
  eye: [number, number, number];
  target: [number, number, number];
  up: [number, number, number];
  fov: number;
  parallel: boolean;
  orthoHeight: number;
}

function readPageCamera(r: R): PageCamera {
  const eye = r.f64s(3) as [number, number, number];
  const target = r.f64s(3) as [number, number, number];
  const up = r.f64s(3) as [number, number, number];
  r.f64s(2); // constants 1.0, 1000.0
  const perspective = r.u8();
  const fov = r.f64();
  const orthoHeight = r.f64();
  r.raw(137 - 105);
  r.u16();
  r.utf16();
  r.raw(33);
  return { eye, target, up, fov, parallel: perspective === 0, orthoHeight };
}

/** A CSkpStyle object's body: no attributes, a pid (schema 2+ in 2017+), GUID, a string, u32, name,
 * description, then its options - each a u32 key and a u32 count of (u32 type, value) pairs. */
function skipPageStyle(r: R, schema: number, hasPid: boolean): void {
  if (r.u16() !== 0) throw new LegacyParseError(`style with attributes ${r.ctx()}`);
  if (schema >= 2 && hasPid) skipPid(r);
  r.raw(16);
  r.utf16();
  r.u32();
  r.utf16();
  r.utf16();
  const n = r.u32();
  for (let i = 0; i < n; i++) {
    r.u32();
    const m = r.u32();
    for (let j = 0; j < m; j++) {
      const size = STYLE_VALUE_SIZES[r.u32()];
      if (size === undefined) throw new LegacyParseError(`unknown style value type ${r.ctx()}`);
      r.raw(size);
    }
  }
}

function readPageRefs(r: R, n: number): number[] {
  if (n > Math.floor((r.data.length - r.pos) / 2)) {
    throw new LegacyParseError(`implausible ref count ${n} ${r.ctx()}`);
  }
  const refs: number[] = [];
  for (let i = 0; i < n; i++) {
    const [kind, v] = readTag(r);
    if (kind !== 'obj') throw new LegacyParseError(`expected a back-ref ${r.ctx()}`);
    refs.push(v);
  }
  return refs;
}

interface PageLayout {
  pid: boolean;
  compact: boolean;
}

function readPageRecord(
  ar: Archive,
  r: R,
  classes: PageClasses,
  forced: PageLayout | null = null
): RawPage {
  let [kind, slot] = readTag(r);
  if (kind !== 'decl' && kind !== 'class') throw new LegacyParseError(`expected a CViewPage record ${r.ctx()}`);
  const schema = classes.object(r, kind, slot, 'CViewPage');
  if (r.u16() !== 0) throw new LegacyParseError(`scene with attributes ${r.ctx()}`);
  const layout: PageLayout = forced ?? { pid: schema >= 13 && ar.ver >= 17, compact: schema >= 15 };
  const hasPid = layout.pid;
  if (hasPid) skipPid(r);
  const page: RawPage = {
    name: r.utf16(),
    eye: null,
    target: null,
    up: null,
    fov: 35.0,
    parallel: false,
    orthoHeight: 0.0,
    hiddenLayerIds: [],
    hiddenEntityIds: [],
    selected: false,
    captureFlags: null,
  };
  r.utf16(); // description
  const flags = r.u32();
  page.captureFlags = flags;
  if (flags & ~PAGE_KNOWN_FLAGS) throw new LegacyParseError(`scene capture flags 0x${flags.toString(16)} ${r.ctx()}`);
  const takeCamera = (): void => {
    [kind, slot] = readTag(r);
    if (kind === 'decl' || kind === 'class') {
      classes.object(r, kind, slot, 'CCamera');
      const c = readPageCamera(r);
      page.eye = c.eye;
      page.target = c.target;
      page.up = c.up;
      page.fov = c.fov;
      page.parallel = c.parallel;
      page.orthoHeight = c.orthoHeight;
    }
  };
  if (layout.compact) {
    // saved through SketchUp's C API: the camera is there when its flag is, and there is no
    // thumbnail
    if (flags & 0x01) {
      [kind, slot] = readTag(r);
      if (kind !== 'decl' && kind !== 'class') throw new LegacyParseError(`expected a camera ${r.ctx()}`);
      classes.object(r, kind, slot, 'CCamera');
      const c = readPageCamera(r);
      page.eye = c.eye;
      page.target = c.target;
      page.up = c.up;
      page.fov = c.fov;
      page.parallel = c.parallel;
      page.orthoHeight = c.orthoHeight;
    }
  } else {
    takeCamera();
    [kind, slot] = readTag(r);
    if (kind === 'decl' || kind === 'class') {
      classes.object(r, kind, slot, 'CDib');
      readDib(ar, r);
    }
    if (schema >= 13) r.u8();
  }
  if (flags & 0x02) {
    const base = RENDERING_OPTIONS_LEN[ar.ver];
    if (base === undefined) throw new LegacyParseError(`rendering options of a v${ar.ver} scene`);
    r.raw(base + (layout.compact ? (hasPid ? 3 : 2) : 0));
    [kind, slot] = readTag(r);
    if (kind === 'decl' || kind === 'class') skipPageStyle(r, classes.object(r, kind, slot, 'CSkpStyle'), hasPid);
  }
  if (flags & 0x04) {
    r.raw(hasPid ? 3 : 2);
    r.u32(); // time
    r.u8();
    r.utf16(); // city
    r.utf16(); // country
    r.raw(SHADOW_INFO_FIXED_LEN);
  }
  if (flags & 0x08) r.raw(PAGE_AXES_LEN + 1 + (hasPid ? 1 : 0));
  if (flags & 0x10) page.hiddenEntityIds = readPageRefs(r, r.u32());
  if (flags & 0x20) page.hiddenLayerIds = readPageRefs(r, r.u32());
  if (flags & 0x40) readPageRefs(r, r.u32());
  if (layout.compact) {
    r.raw(PAGE_TRAILER_LEN - 1);
    return page;
  }
  r.raw(PAGE_TRAILER_LEN);
  const png = r.u32();
  if (png > r.data.length - r.pos) throw new LegacyParseError(`implausible thumbnail length ${png} ${r.ctx()}`);
  r.raw(png);
  return page;
}

/** Every scene, with its camera and hidden layers, read as a sequence from the scene list in the
 * file tail. `null` when there is a scene list this reader can't fully read; `[]` when there is
 * none. */
function readPageList(data: Uint8Array, ar: Archive): RawPage[] | null {
  const start = findPageDecl(data, ar.r.pos);
  if (start < 0) {
    // a scene list in a schema this reader doesn't know
    return findBytes(data, new TextEncoder().encode('CViewPage'), ar.r.pos, data.length) >= 0 ? null : [];
  }
  if (start < 4) return null;
  const layouts: (PageLayout | null)[] = [
    null,
    { pid: true, compact: true },
    { pid: true, compact: false },
    { pid: false, compact: true },
    { pid: false, compact: false },
  ];
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  for (const layout of layouts) {
    try {
      const count = view.getUint32(start - 4, true);
      if (count < 1 || count > 10000) throw new LegacyParseError(`implausible scene count ${count}`);
      const r = new R(data, start);
      const classes = new PageClasses();
      const pages: RawPage[] = [];
      const numbers: number[] = [];
      for (let i = 0; i < count; i++) {
        numbers.push(classes.used + (i === 0 ? 1 : 0));
        pages.push(readPageRecord(ar, r, classes, layout));
      }
      // the list ends with a ref to the selected scene (or a null ref)
      const [kind, selV] = readTag(r);
      if (kind !== 'obj' && kind !== 'null') {
        throw new LegacyParseError(`no selected-scene ref after the scenes ${r.ctx()}`);
      }
      for (const page of pages) {
        const kept = page.hiddenLayerIds.filter((id) => {
          const ent = ar.slots.get(id);
          return ent !== undefined && ent[0] === 'obj' && ent[1] === 'CLayer';
        });
        if (layout !== null && kept.length !== page.hiddenLayerIds.length) {
          throw new LegacyParseError('hidden layer that is no layer');
        }
        page.hiddenLayerIds = kept;
        const pids: number[] = [];
        for (const id of page.hiddenEntityIds) {
          const pid = ar.resolveEntityPid(id);
          if (pid !== null) pids.push(pid);
        }
        page.hiddenEntityIds = pids;
      }
      if (kind === 'obj') {
        if (count === 1) {
          pages[0].selected = true;
        } else {
          const declared = classes.slot.get('CViewPage');
          if (declared !== undefined) {
            for (let i = 0; i < count; i++) {
              pages[i].selected = declared + numbers[i] === selV;
            }
          }
        }
      }
      return pages;
    } catch (e) {
      if (e instanceof LegacyParseError || e instanceof RangeError) continue;
      throw e;
    }
  }
  return null;
}

function skipTypedRef(ar: Archive, r: R, clsName: string, readerFn: (ar: Archive, r: R) => void): void {
  const tag = r.peekU16();
  if (tag === 0) {
    r.u16();
    return;
  }
  if (tag === 0xffff) {
    r.u16();
    const schema = r.u16();
    const namelen = r.u16();
    if (namelen > 40) throw new LegacyParseError('implausible class name length');
    const rawName = r.raw(namelen);
    let name = '';
    for (let i = 0; i < rawName.length; i++) {
      if (rawName[i] >= 0x80) throw new LegacyParseError('non-ASCII class name');
      name += String.fromCharCode(rawName[i]);
    }
    if (name !== clsName) throw new LegacyParseError(`expected ${clsName} decl, got ${name}`);
    if (!ar.classSlot.has(clsName)) {
      ar.classSlot.set(clsName, ar.alloc(['class', clsName, schema]));
    }
    readerFn(ar, r);
    return;
  }
  if (tag & 0x8000) {
    const cslot = tag & 0x7fff;
    let ent = ar.slots.get(cslot);
    if (ent === undefined) {
      ent = ['class', clsName, null];
      ar.slots.set(cslot, ent);
    }
    if (!(ent[0] === 'class' && ent[1] === clsName)) {
      throw new LegacyParseError(`unexpected ${clsName} class-ref`);
    }
    r.u16();
    readerFn(ar, r);
    return;
  }
  r.u16(); // plain back-ref - the referenced value isn't needed here
}

/** Best-effort scan for CViewPage (scene) records in the file tail: name + hidden-layer slot ids
 * only, for the narrow flag combinations this reader understands (`0xC00`, `0xC20`), mirroring
 * Python's `legacy._scan_pages`.
 * @internal */
export function scanPages(data: Uint8Array, ar: Archive): RawPage[] {
  const pages: RawPage[] = [];
  let pos = ar.r.pos;
  const n = data.length;
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const utf16Decoder = new TextDecoder('utf-16le');
  while (true) {
    const idx = findBytes(data, STR_MARKER, pos, n);
    if (idx === -1) break;
    pos = idx + 1;
    const nlenPos = idx + 3;
    if (nlenPos >= n) break;
    const nlen = data[nlenPos];
    if (nlen === 0 || nlen > 40) continue;
    const nameStart = nlenPos + 1;
    const nameEnd = nameStart + 2 * nlen;
    if (nameEnd + 7 > n) continue;
    if (!bytesEqual(data.subarray(nameEnd, nameEnd + 3), STR_MARKER) || data[nameEnd + 3] !== 0) {
      continue; // second name must be empty
    }
    const flagsPos = nameEnd + 4;
    const flags = view.getUint32(flagsPos, true);
    if (!PAGE_ALLOWED_FLAGS.includes(flags)) continue;
    const name = utf16Decoder.decode(data.subarray(nameStart, nameEnd));
    const hiddenIds: number[] = [];
    try {
      const r = new R(data, flagsPos + 4);
      skipTypedRef(ar, r, 'CCamera', readCamera);
      skipTypedRef(ar, r, 'CDib', readDib);
      if (flags & PAGE_HIDDEN_LAYERS_BIT) {
        while (true) {
          const save = r.pos;
          const v = r.u16();
          const ent = ar.slots.get(v);
          if (ent !== undefined && ent[0] === 'obj' && ent[1] === 'CLayer') {
            hiddenIds.push(v);
          } else {
            r.pos = save;
            break;
          }
        }
        if (r.u32() !== 1) throw new LegacyParseError('unexpected hidden-layers marker');
      }
    } catch (e) {
      if (e instanceof LegacyParseError || e instanceof RangeError) continue;
      throw e;
    }
    pages.push({
      name,
      eye: null,
      target: null,
      up: null,
      fov: 35.0,
      parallel: false,
      orthoHeight: 0.0,
      hiddenLayerIds: hiddenIds,
      hiddenEntityIds: [],
      captureFlags: flags & ~PAGE_KNOWN_FLAGS ? null : flags,
    });
  }
  return pages;
}

function faceColorsDistanceAfterCamera(ver: number): number | null {
  if (ver === 4) return 50;
  if (ver === 5) return 61;
  if (ver >= 6 && ver <= 16) return 63;
  if (ver === 17 || ver === 18) return 64;
  if (ver === 19) return 65;
  if (ver === 20) return 66;
  return null;
}

function colorByTagDistanceAfterCamera(ver: number): number | null {
  if (ver === 4 || ver === 5) return 29;
  if (ver >= 6 && ver <= 16) return 31;
  if (ver === 17 || ver === 18) return 32;
  if (ver === 19 || ver === 20) return 33;
  return null;
}

/** The view the model was saved on: the document prefix's first `CCamera`
 * ahead of `end`, or `null` when absent or unusable. */
function readModelCamera(data: Uint8Array, end: number): ViewCamera | null {
  const bodyLen = 105; // up to orthoHeight
  const limit = Math.min(end, data.length);
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  for (let i = 0; i + 13 + bodyLen <= limit; i++) {
    if (
      data[i] !== 0xff ||
      data[i + 1] !== 0xff ||
      data[i + 3] !== 0x00 ||
      data[i + 4] !== 0x07 ||
      data[i + 5] !== 0x00 ||
      data[i + 6] !== 0x43 || // 'C'
      data[i + 7] !== 0x43 || // 'C'
      data[i + 8] !== 0x61 || // 'a'
      data[i + 9] !== 0x6d || // 'm'
      data[i + 10] !== 0x65 || // 'e'
      data[i + 11] !== 0x72 || // 'r'
      data[i + 12] !== 0x61 // 'a'
    ) {
      continue;
    }
    const at = i + 13;
    const vec = (off: number): [number, number, number] => [
      view.getFloat64(at + off, true),
      view.getFloat64(at + off + 8, true),
      view.getFloat64(at + off + 16, true),
    ];
    const eye = vec(0);
    const target = vec(24);
    const up = vec(48);
    const parallel = data[at + 88] === 0;
    const fov = view.getFloat64(at + 89, true);
    const orthoHeight = view.getFloat64(at + 97, true);
    let sight = 0;
    let upSq = 0;
    let finite = Number.isFinite(fov) && Number.isFinite(orthoHeight);
    for (let axis = 0; axis < 3; axis++) {
      finite = finite && Number.isFinite(eye[axis]) && Number.isFinite(target[axis]) && Number.isFinite(up[axis]);
      sight += (target[axis] - eye[axis]) * (target[axis] - eye[axis]);
      upSq += up[axis] * up[axis];
    }
    if (!finite || !(sight > 0) || !(upSq > 0) || !(fov > 0) || !(fov < 180) || (parallel && !(orthoHeight > 0))) {
      return null;
    }
    return { eye, target, up, fov, parallel, orthoHeight };
  }
  return null;
}

function cameraEndOffset(data: Uint8Array, ver: number): number | null {
  let camEnd = -1;
  for (let i = 0; i + 13 <= data.length; i++) {
    if (
      data[i] === 0xff &&
      data[i + 1] === 0xff &&
      data[i + 4] === 0x07 &&
      data[i + 5] === 0x00 &&
      data[i + 6] === 0x43 && // 'C'
      data[i + 7] === 0x43 && // 'C'
      data[i + 8] === 0x61 && // 'a'
      data[i + 9] === 0x6d && // 'm'
      data[i + 10] === 0x65 && // 'e'
      data[i + 11] === 0x72 && // 'r'
      data[i + 12] === 0x61 // 'a'
    ) {
      camEnd = i + 13;
      break;
    }
  }
  if (camEnd < 0) return null;
  let p = camEnd;
  if (p + 139 > data.length) return null;
  p += 139; // 137-byte camera body + u16
  if (p + 4 > data.length || data[p] !== 0xff || data[p + 1] !== 0xfe || data[p + 2] !== 0xff) {
    return null;
  }
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  let n = data[p + 3];
  p += 4;
  if (n === 0xff) {
    if (p + 2 > data.length) return null;
    n = view.getUint16(p, true);
    p += 2;
    if (n === 0xffff) {
      if (p + 4 > data.length) return null;
      n = view.getUint32(p, true);
      p += 4;
    }
  }
  if (n > Math.floor((data.length - p) / 2)) return null;
  p += 2 * n;
  const tail = ver >= 6 ? 33 : 10;
  if (tail > data.length - p) return null;
  return p + tail;
}

/** `[front, back]` - the model's face colours from the rendering options after
 * the model's first `CCamera` record (SketchUp 4..2020), or `null`. */
function modelFaceColors(
  data: Uint8Array,
  ver: number
): [[number, number, number], [number, number, number]] | null {
  const distance = faceColorsDistanceAfterCamera(ver);
  if (distance === null) return null;
  const camEnd = cameraEndOffset(data, ver);
  if (camEnd === null || distance > data.length - camEnd) return null;
  const at = camEnd + distance;
  if (8 > data.length - at || data[at + 3] !== 0xff || data[at + 7] !== 0xff) {
    return null;
  }
  return [
    [data[at], data[at + 1], data[at + 2]],
    [data[at + 4], data[at + 5], data[at + 6]],
  ];
}

function modelColorByTag(data: Uint8Array, ver: number): boolean {
  const distance = colorByTagDistanceAfterCamera(ver);
  if (distance === null) return false;
  const camEnd = cameraEndOffset(data, ver);
  if (camEnd === null || distance >= data.length - camEnd) return false;
  const val = data[camEnd + distance];
  return val <= 1 && val === 1;
}

class LegacyBuilder {
  vertices: VertexStore = new DefaultVertexStore();
  edges: EdgeStore = new DefaultEdgeStore();
  edgeFlags = new EdgeFlagStore();
  faces = new Map<number, GeometryBuilderFace>();
  instances: GeometryBuilderInstance[] = [];
  sectionPlanes: GeometryBuilder['sectionPlanes'] = [];
  texts: GeometryBuilder['texts'] = [];
  dimensions: GeometryBuilder['dimensions'] = [];
  constructionLines: {
    point: [number, number, number];
    direction: [number, number, number];
    start: [number, number, number] | null;
    end: [number, number, number] | null;
    layerId?: number | null;
    hidden?: boolean;
  }[] = [];
  constructionPoints: { position: [number, number, number]; layerId?: number | null; hidden?: boolean }[] = [];
  edgeLayers = new Map<number, number>();
  edgeCurves = new Map<number, number>();
  edgePids = new Map<number, number>();
  arcCurves = new Map<number, ArcFrame>();
  pendingTexts: { idx: number; v: any }[] = [];
  pendingDimensions: { idx: number; v: any }[] = [];
}

function addEdge(
  builder: LegacyBuilder,
  slot: number,
  e: any,
  slots: Map<number, SlotEntry>,
  pids?: Map<number, number>
): void {
  if (builder.edges.has(slot)) return;
  const v1 = e.v1;
  const v2 = e.v2;
  for (const vs of [v1, v2]) {
    if (vs === null || vs === undefined) {
      throw new LegacyParseError(`edge ${slot} vertex pointer is null`);
    }
    const ent = slots.get(vs);
    if (ent === undefined || ent[0] !== 'obj' || ent[1] !== 'CVertex') {
      throw new LegacyParseError(`edge ${slot} vertex pointer ${vs} resolved to ${ent ? ent[1] : null}`);
    }
    if (ent[2] !== null && !builder.vertices.has(vs)) {
      const xyz = ent[2].xyz as number[];
      if (!Array.isArray(xyz) || xyz.length < 3) {
        throw new LegacyParseError(`edge ${slot} vertex ${vs} missing xyz`);
      }
      builder.vertices.set(vs, [xyz[0], xyz[1], xyz[2]]);
    }
  }
  builder.edges.set(slot, [v1, v2]);
  const pid = pids?.get(slot);
  if (pid !== undefined) {
    builder.edgePids.set(slot, pid);
  }
  const db = e.db || {};
  const flags =
    (db.soft ? 0x08 : 0) |
    (db.smooth ? 0x10 : 0) |
    ((db.castsShadows ?? 1) ? 0x02 : 0) |
    ((db.receivesShadows ?? 1) ? 0x04 : 0) |
    (db.hidden ? 0x01 : 0);
  builder.edgeFlags.set(slot, flags);
  if (db.layer) {
    builder.edgeLayers.set(slot, db.layer);
  }
  // The edge's parent Curve (the CCurve/CArcCurve slot), and, if that curve
  // is an analytic arc, its frame: it arrives on the edge that first
  // references the CArcCurve; every later edge on the arc back-refs it.
  if (e.curve !== null && e.curve !== undefined) {
    builder.edgeCurves.set(slot, e.curve);
    const cv = e.curve_value;
    if (cv && typeof cv === 'object' && cv.k === 'arccurve') {
      builder.arcCurves.set(e.curve, cv.params);
    }
  }
}

function faceUvPointFromPts(
  normal: [number, number, number],
  pts: [number, number, number][],
  c0: number,
  c1: number,
  c2: number
): [number, number, number] | null {
  if (pts.length < 3) return null;
  const [nx, ny, nz] = normal;
  if (!Number.isFinite(nx) || !Number.isFinite(ny) || !Number.isFinite(nz)) return null;
  const nLen = Math.sqrt(nx * nx + ny * ny + nz * nz);
  if (!Number.isFinite(nLen) || nLen < 1e-12) return null;
  const nhx = nx / nLen;
  const nhy = ny / nLen;
  const nhz = nz / nLen;
  const [p0x, p0y, p0z] = pts[0];
  let uhx = 0;
  let uhy = 0;
  let uhz = 0;
  let foundU = false;
  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i][0] - p0x;
    const dy = pts[i][1] - p0y;
    const dz = pts[i][2] - p0z;
    const uLen = Math.sqrt(dx * dx + dy * dy + dz * dz);
    if (Number.isFinite(uLen) && uLen >= 1e-12) {
      uhx = dx / uLen;
      uhy = dy / uLen;
      uhz = dz / uLen;
      foundU = true;
      break;
    }
  }
  if (!foundU) return null;
  const vhx = nhy * uhz - nhz * uhy;
  const vhy = nhz * uhx - nhx * uhz;
  const vhz = nhx * uhy - nhy * uhx;
  let uMin = 0;
  let uMax = 0;
  let vMin = 0;
  let vMax = 0;
  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i][0] - p0x;
    const dy = pts[i][1] - p0y;
    const dz = pts[i][2] - p0z;
    const du = dx * uhx + dy * uhy + dz * uhz;
    const dv = dx * vhx + dy * vhy + dz * vhz;
    if (du < uMin) uMin = du;
    if (du > uMax) uMax = du;
    if (dv < vMin) vMin = dv;
    if (dv > vMax) vMax = dv;
  }
  const su = c0 * (uMax - uMin);
  const sv = c1 * (vMax - vMin);
  const pt: [number, number, number] = [
    p0x + su * uhx + sv * vhx + c2 * nhx,
    p0y + su * uhy + sv * vhy + c2 * nhy,
    p0z + su * uhz + sv * vhz + c2 * nhz,
  ];
  if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) return null;
  return pt;
}

function resolveLegacyFaceAnchor(
  faceAnchor: { face: number; path: number[]; params: [number, number, number] },
  slots: Map<number, SlotEntry>,
  prebuilt?: Map<number, LegacyBuilder>
): [number, number, number] | null {
  const [c0, c1, c2] = faceAnchor.params;
  if (!Number.isFinite(c0) || !Number.isFinite(c1) || !Number.isFinite(c2)) return null;
  const fent = slots.get(faceAnchor.face);
  if (!fent || fent[0] !== 'obj') return null;

  let pt: [number, number, number] | null = null;
  if (fent[2] && fent[2].k === 'face') {
    const fval = fent[2];
    const plane = fval.plane as number[] | undefined;
    const loops = fval.loops as { uses: { edge: number | null; sense: number }[] }[] | undefined;
    if (!plane || plane.length < 3 || !loops || loops.length === 0 || !loops[0].uses || loops[0].uses.length < 3) {
      return null;
    }
    const pts: [number, number, number][] = [];
    for (const u of loops[0].uses) {
      if (u.edge === null || u.edge === undefined) return null;
      const eent = slots.get(u.edge);
      if (!eent || eent[0] !== 'obj' || !eent[2] || eent[2].k !== 'edge') return null;
      const eval_ = eent[2];
      const vs = u.sense ? eval_.v2 : eval_.v1;
      if (vs === null || vs === undefined) return null;
      const vent = slots.get(vs);
      if (!vent || vent[0] !== 'obj' || vent[1] !== 'CVertex' || !vent[2] || !Array.isArray(vent[2].xyz) || vent[2].xyz.length < 3) {
        return null;
      }
      const px = vent[2].xyz[0];
      const py = vent[2].xyz[1];
      const pz = vent[2].xyz[2];
      if (!Number.isFinite(px) || !Number.isFinite(py) || !Number.isFinite(pz)) return null;
      pts.push([px, py, pz]);
    }
    pt = faceUvPointFromPts([plane[0], plane[1], plane[2]], pts, c0, c1, c2);
  } else if (fent[1] === 'CFace' && fent[2] === null && prebuilt && faceAnchor.path.length > 0) {
    // Definition entities were already converted into `prebuilt` and evicted from `slots`.
    const leafInstEnt = slots.get(faceAnchor.path[faceAnchor.path.length - 1]);
    if (!leafInstEnt || leafInstEnt[0] !== 'obj' || !leafInstEnt[2] || leafInstEnt[2].k !== 'instance') {
      return null;
    }
    const leafBuilder = prebuilt.get(leafInstEnt[2].def);
    const bface = leafBuilder?.faces.get(faceAnchor.face);
    if (!leafBuilder || !bface || bface.loops.length === 0 || bface.loops[0].length < 3) {
      return null;
    }
    const pts: [number, number, number][] = [];
    for (const co of bface.loops[0]) {
      const vid = co.orientation >= 0 ? leafBuilder.edges.v1(co.edgeId) : leafBuilder.edges.v2(co.edgeId);
      if (vid === null || vid === undefined) return null;
      const vpt = leafBuilder.vertices.get(vid);
      if (!vpt || !Number.isFinite(vpt[0]) || !Number.isFinite(vpt[1]) || !Number.isFinite(vpt[2])) {
        return null;
      }
      pts.push(vpt);
    }
    pt = faceUvPointFromPts(bface.normal, pts, c0, c1, c2);
  }
  if (pt === null) return null;

  for (let i = faceAnchor.path.length - 1; i >= 0; i--) {
    const ient = slots.get(faceAnchor.path[i]);
    if (!ient || ient[0] !== 'obj' || !ient[2] || ient[2].k !== 'instance') return null;
    const xf = ient[2].xf as number[] | undefined;
    if (!xf || xf.length < 13) return null;
    pt = transformPoint(xf, pt);
    if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) return null;
  }
  return pt;
}

function attachedTextPoint(
  v: any,
  slots: Map<number, SlotEntry>,
  prebuilt?: Map<number, LegacyBuilder>,
  ar?: Archive
): [number, number, number] | null {
  if (v.vertex === null || v.vertex === undefined) return null;
  const vent = slots.get(v.vertex);
  if (!vent || vent[0] !== 'obj' || vent[1] !== 'CVertex') return null;

  const path: { slot: number; walker: boolean }[] = v.vertexPath || [];
  let pt: [number, number, number] | null = null;
  if (vent[2] && Array.isArray(vent[2].xyz) && vent[2].xyz.length >= 3) {
    pt = [vent[2].xyz[0], vent[2].xyz[1], vent[2].xyz[2]];
  } else if (vent[2] === null && prebuilt && path.length > 0) {
    const last = path[path.length - 1];
    const leafSlot = last.walker || !ar ? last.slot : ar.translateRef(last.slot);
    if (leafSlot === null) return null;
    const leafInst = slots.get(leafSlot);
    if (!leafInst || leafInst[0] !== 'obj' || !leafInst[2] || leafInst[2].k !== 'instance') {
      return null;
    }
    const leafBuilder = prebuilt.get(leafInst[2].def);
    const vpt = leafBuilder?.vertices.get(v.vertex);
    if (!vpt) return null;
    pt = [vpt[0], vpt[1], vpt[2]];
  }
  if (pt === null) return null;

  for (let i = path.length - 1; i >= 0; i--) {
    const entry = path[i];
    const instSlot = entry.walker || !ar ? entry.slot : ar.translateRef(entry.slot);
    if (instSlot === null) return null;
    const ient = slots.get(instSlot);
    if (!ient || ient[0] !== 'obj' || !ient[2] || ient[2].k !== 'instance') return null;
    const xf = ient[2].xf as number[] | undefined;
    if (!xf || xf.length < 13) return null;
    pt = transformPoint(xf, pt);
  }
  return pt;
}

function resolveDimensionEndpoint(
  conn:
    | {
        kind: number;
        target: { slot: number; walker: boolean };
        path: { slot: number; walker: boolean }[];
        params: [number, number, number];
      }
    | null
    | undefined,
  slots: Map<number, SlotEntry>,
  prebuilt?: Map<number, LegacyBuilder>,
  ar?: Archive,
  ownerBuilder?: LegacyBuilder
): [number, number, number] | null {
  if (!conn) return null;
  const targetSlot = conn.target.walker || !ar ? conn.target.slot : ar.translateRef(conn.target.slot);
  if (targetSlot === null) return null;

  const xfs: number[][] = [];
  let leafDefSlot: number | null = null;
  for (const entry of conn.path) {
    const instSlot = entry.walker || !ar ? entry.slot : ar.translateRef(entry.slot);
    if (instSlot === null) return null;
    const ient = slots.get(instSlot);
    if (!ient || ient[0] !== 'obj' || !ient[2] || ient[2].k !== 'instance') return null;
    const xf = ient[2].xf as number[] | undefined;
    if (!xf || xf.length < 13) return null;
    xfs.push(xf);
    leafDefSlot = ient[2].def as number;
  }
  const leafBuilder = leafDefSlot !== null ? prebuilt?.get(leafDefSlot) : ownerBuilder;

  const lookupVertex = (vslot: number): [number, number, number] | null => {
    const vent = slots.get(vslot);
    if (!vent || vent[0] !== 'obj' || vent[1] !== 'CVertex') return null;
    if (vent[2] && Array.isArray(vent[2].xyz) && vent[2].xyz.length >= 3) {
      return [vent[2].xyz[0], vent[2].xyz[1], vent[2].xyz[2]];
    }
    if (vent[2] === null && leafBuilder) {
      const vpt = leafBuilder.vertices.get(vslot);
      if (vpt) return [vpt[0], vpt[1], vpt[2]];
    }
    return null;
  };

  const ent = slots.get(targetSlot);
  if (!ent || ent[0] !== 'obj') return null;

  let pt: [number, number, number] | null = null;
  const { kind, params } = conn;
  if (kind === 2) {
    pt = lookupVertex(targetSlot);
  } else if (kind === 3) {
    if (ent[2] && ent[2].k === 'cpoint' && Array.isArray(ent[2].pos) && ent[2].pos.length >= 3) {
      pt = [ent[2].pos[0], ent[2].pos[1], ent[2].pos[2]];
    }
  } else if (kind === 4 || kind === 5) {
    if (ent[1] === 'CEdge') {
      const t = kind === 4 ? 0.5 : params[0];
      if (Number.isFinite(t)) {
        let v1: number | null | undefined;
        let v2: number | null | undefined;
        if (ent[2] && ent[2].k === 'edge') {
          v1 = ent[2].v1;
          v2 = ent[2].v2;
        } else if (ent[2] === null && leafBuilder && leafBuilder.edges.has(targetSlot)) {
          v1 = leafBuilder.edges.v1(targetSlot);
          v2 = leafBuilder.edges.v2(targetSlot);
        }
        if (v1 != null && v2 != null) {
          const p1 = lookupVertex(v1);
          const p2 = lookupVertex(v2);
          if (p1 && p2) {
            pt = [p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]), p1[2] + t * (p2[2] - p1[2])];
          }
        }
      }
    }
  } else if (kind === 6) {
    if (
      ent[2] &&
      ent[2].k === 'cline' &&
      Array.isArray(ent[2].point) &&
      ent[2].point.length >= 3 &&
      Array.isArray(ent[2].direction) &&
      ent[2].direction.length >= 3 &&
      Number.isFinite(params[0])
    ) {
      const t = params[0];
      const p0 = ent[2].point as number[];
      const d = ent[2].direction as number[];
      pt = [p0[0] + t * d[0], p0[1] + t * d[1], p0[2] + t * d[2]];
    }
  } else if (kind === 7) {
    const [c0, c1, c2] = params;
    if (Number.isFinite(c0) && Number.isFinite(c1) && Number.isFinite(c2) && ent[1] === 'CFace') {
      if (ent[2] && ent[2].k === 'face') {
        const fval = ent[2];
        const plane = fval.plane as number[] | undefined;
        const loops = fval.loops as { uses: { edge: number | null; sense: number }[] }[] | undefined;
        if (plane && plane.length >= 3 && loops && loops.length > 0 && loops[0].uses && loops[0].uses.length >= 3) {
          const pts: [number, number, number][] = [];
          let ok = true;
          for (const u of loops[0].uses) {
            if (u.edge === null || u.edge === undefined) {
              ok = false;
              break;
            }
            const eent = slots.get(u.edge);
            if (!eent || eent[0] !== 'obj' || !eent[2] || eent[2].k !== 'edge') {
              ok = false;
              break;
            }
            const vs = u.sense ? eent[2].v2 : eent[2].v1;
            const vp = vs !== null && vs !== undefined ? lookupVertex(vs) : null;
            if (!vp || !Number.isFinite(vp[0]) || !Number.isFinite(vp[1]) || !Number.isFinite(vp[2])) {
              ok = false;
              break;
            }
            pts.push(vp);
          }
          if (ok) pt = faceUvPointFromPts([plane[0], plane[1], plane[2]], pts, c0, c1, c2);
        }
      } else if (ent[2] === null && leafBuilder) {
        const bface = leafBuilder.faces.get(targetSlot);
        if (bface && bface.loops.length > 0 && bface.loops[0].length >= 3) {
          const pts: [number, number, number][] = [];
          let ok = true;
          for (const co of bface.loops[0]) {
            const vid = co.orientation >= 0 ? leafBuilder.edges.v1(co.edgeId) : leafBuilder.edges.v2(co.edgeId);
            const vpt = vid !== null && vid !== undefined ? leafBuilder.vertices.get(vid) : undefined;
            if (!vpt || !Number.isFinite(vpt[0]) || !Number.isFinite(vpt[1]) || !Number.isFinite(vpt[2])) {
              ok = false;
              break;
            }
            pts.push(vpt);
          }
          if (ok) pt = faceUvPointFromPts(bface.normal, pts, c0, c1, c2);
        }
      }
    }
  }

  if (pt === null || !Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) {
    return null;
  }
  for (let i = xfs.length - 1; i >= 0; i--) {
    pt = transformPoint(xfs[i], pt);
    if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) return null;
  }
  return pt;
}

function fillBuilder(
  builder: LegacyBuilder,
  ents: [number, string | null, any][],
  slots: Map<number, SlotEntry>,
  pids?: Map<number, number>,
  prebuilt?: Map<number, LegacyBuilder>,
  ar?: Archive
): void {
  for (const [s, , v] of ents) {
    if (v === null || typeof v !== 'object') continue;
    const k = v.k;
    if (k === 'edge') {
      addEdge(builder, s, v, slots, pids);
    } else if (k === 'arccurve') {
      builder.arcCurves.set(s, v.params);
    } else if (k === 'face') {
      const loops: { edgeId: number; orientation: number }[][] = [];
      for (const lp of v.loops) {
        const loop: { edgeId: number; orientation: number }[] = [];
        for (const u of lp.uses) {
          const es = u.edge;
          const ent = slots.get(es);
          if (ent === undefined || ent[2] === null) continue;
          addEdge(builder, es, ent[2], slots, pids);
          // Normalize to the documented CoEdge contract (+1 = same
          // direction as the edge, -1 = reversed) - u.sense is the raw
          // SketchUp bit (0 = forward, 1 = reversed).
          loop.push({ edgeId: es, orientation: u.sense ? -1 : 1 });
        }
        loops.push(loop);
      }
      const face: GeometryBuilderFace = {
        loops,
        normal: [v.plane[0], v.plane[1], v.plane[2]],
        materialId: v.db.mat || null,
        backMaterialId: v.back_mat || null,
        uvTransform: null,
        uvTransformBack: null,
        uvProjected: false,
        uvProjectedBack: false,
        hidden: Boolean(v.db.hidden),
        persistentId: pids?.get(s) ?? 0,
        layerId: v.db.layer || null,
      };
      const attrs = v.attrs;
      face.attributeDicts = extractLegacyAttributeDictionaries(attrs);
      face.typedAttributeDicts = extractLegacyTypedAttributeDictionaries(attrs);
      if (attrs && typeof attrs === 'object') {
        for (const [, cv] of attrs.children || []) {
          if (cv && typeof cv === 'object' && cv.k === 'ftc') {
            face.uvTransform = [...cv.front];
            face.uvTransformBack = [...cv.back];
            face.uvProjected = cv.front_projected;
            face.uvProjectedBack = cv.back_projected;
            face.uvProjection = cv.front_projection;
            face.uvProjectionBack = cv.back_projection;
            // SketchUp (and our 2021+ reader) uses the first
            // CFaceTextureCoords record when a face carries more than one.
            break;
          }
        }
      }
      builder.faces.set(s, face);
    } else if (k === 'instance') {
      builder.instances.push({
        offset: 0,
        id: pids?.get(s) ?? null,
        name: v.name,
        refIdx: v.def,
        refGuid: '',
        matrix: [...v.xf],
        materialId: v.db.mat || null,
        layerId: v.db.layer || null,
        hidden: Boolean(v.db.hidden),
        isGroup: Boolean(v.is_group),
        children: [],
        properties: extractLegacyDynamicProperties(v.attrs),
        attributeDicts: extractLegacyAttributeDictionaries(v.attrs),
        typedAttributeDicts: extractLegacyTypedAttributeDictionaries(v.attrs),
      });
    } else if (k === 'image') {
      // Placed exactly like an ordinary component instance - same
      // transform/definition-reference shape - the only difference is the
      // definition it points at is flagged isImage=true (set below via
      // imageDefIds), matching how the VFF/modern reader already treats
      // an Image entity as "a component placed through the same instance
      // machinery as any other". Previously dropped here entirely: this
      // object's `k` matched none of the branches above, so an Image
      // entity parsed without error but never appeared anywhere a caller
      // could see it.
      builder.instances.push({
        offset: 0,
        id: pids?.get(s) ?? null,
        name: '',
        refIdx: v.def,
        refGuid: v.guid || '',
        matrix: [...v.xform],
        materialId: v.db.mat || null,
        layerId: v.db.layer || null,
        hidden: Boolean(v.db.hidden),
        children: [],
        properties: {},
      });
    } else if (k === 'sectionplane') {
      builder.sectionPlanes.push({
        plane: v.plane || [0, 0, 1, 0],
        name: v.name || '',
        label: v.label || '',
        hidden: Boolean(v.db && v.db.hidden),
        layerId: (v.db && v.db.layer) || null,
      });
    } else if (k === 'text') {
      let pt: [number, number, number] | null = v.point ?? null;
      if (pt === null && v.vertex != null) {
        pt = attachedTextPoint(v, slots, prebuilt, ar);
      }
      if (pt === null && v.faceAnchor != null) {
        pt = resolveLegacyFaceAnchor(v.faceAnchor, slots, prebuilt);
      }
      const idx = builder.texts.length;
      if (pt === null && (v.vertex != null || v.faceAnchor != null)) {
        builder.pendingTexts.push({ idx, v });
      }
      builder.texts.push({
        text: v.text || '',
        hidden: Boolean(v.db && v.db.hidden),
        layerId: v.db && v.db.layer ? v.db.layer : null,
        materialId: v.db && v.db.mat ? v.db.mat : null,
        point: pt,
        labelPoint: v.labelPoint ?? null,
        leader: v.labelPoint ? [v.labelPoint[0], v.labelPoint[1], v.labelPoint[2]] : null,
        screenPosition: v.screenPosition ?? null,
        leaderType: v.leaderType ?? 2,
        arrowType: v.arrowType ?? 3,
        displayLeader: v.displayLeader ?? true,
      });
    } else if (k === 'dimension') {
      const resolveLegacyFlat = (
        pt: [number, number, number] | null | undefined,
        cs: number | null | undefined
      ): [number, number, number] | null => {
        if (pt !== null && pt !== undefined) return pt;
        if (cs === null || cs === undefined) return null;
        const ent = slots.get(cs);
        const val = ent !== undefined && ent[0] === 'obj' ? ent[2] : null;
        if (val && typeof val === 'object' && Array.isArray(val.xyz) && val.xyz.length >= 3) {
          return [val.xyz[0], val.xyz[1], val.xyz[2]];
        }
        return null;
      };
      const conns = v.connections;
      const connect: [number | null, number | null] = v.connect || [null, null];
      const a =
        v.a != null
          ? v.a
          : conns
            ? resolveDimensionEndpoint(conns[0], slots, prebuilt, ar, builder)
            : resolveLegacyFlat(v.a, connect[0]);
      const b =
        v.b != null
          ? v.b
          : conns
            ? resolveDimensionEndpoint(conns[1], slots, prebuilt, ar, builder)
            : resolveLegacyFlat(v.b, connect[1]);
      const idx = builder.dimensions.length;
      if (conns && ((a === null && conns[0] != null) || (b === null && conns[1] != null))) {
        builder.pendingDimensions.push({ idx, v });
      }
      builder.dimensions.push({
        text: v.text || '',
        hidden: Boolean(v.db && v.db.hidden),
        layerId: v.db && v.db.layer ? v.db.layer : null,
        materialId: v.db && v.db.mat ? v.db.mat : null,
        a,
        b,
        offset: typeof v.offset === 'number' ? v.offset : 0,
        planeX: v.planeX ?? null,
        normal: v.normal ?? null,
        offsetVector: v.offsetVector ?? null,
      });
    } else if (k === 'cline') {
      builder.constructionLines.push({
        point: v.point,
        direction: v.direction,
        start: v.start,
        end: v.end,
        layerId: (v.db && v.db.layer) || null,
        hidden: Boolean(v.db && v.db.hidden),
      });
    } else if (k === 'cpoint') {
      builder.constructionPoints.push({
        position: [v.pos[0], v.pos[1], v.pos[2]],
        layerId: (v.db && v.db.layer) || null,
        hidden: Boolean(v.db && v.db.hidden),
      });
    }
  }
}

/** Parse a classic MFC .skp into the shared raw-parse shape, which both
 * parseSkp() and buildScene() convert onward from exactly like the VFF
 * path. */
function findBytesRange(hay: Uint8Array, needle: Uint8Array, from: number, to: number): number {
  const limit = Math.min(to, hay.length);
  if (from >= limit || needle.length === 0 || needle.length > limit - from) return -1;
  outer: for (let i = from; i + needle.length <= limit; i++) {
    for (let j = 0; j < needle.length; j++) {
      if (hay[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  return -1;
}

/** The MODEL's own attribute dictionaries of a classic file (Python's
 * `_premodel_attribute_dictionaries`, #532), stored in the header region
 * ahead of the material manager, layer list, and definitions. */
function premodelAttributeDictionaries(
  data: Uint8Array,
  ver: number
): [Record<string, Record<string, VffAttrValue>>, Array<[string, Record<string, TypedAttributeValue>]>] {
  const out: Record<string, Record<string, VffAttrValue>> = {};
  const typedOut: Array<[string, Record<string, TypedAttributeValue>]> = [];

  let end = data.length;
  for (const clsName of ['CMaterial', 'CLayer', 'CComponentDefinition']) {
    const tail = new Uint8Array(2 + clsName.length);
    tail[0] = clsName.length & 0xff;
    tail[1] = (clsName.length >> 8) & 0xff;
    for (let i = 0; i < clsName.length; i++) tail[2 + i] = clsName.charCodeAt(i);
    let from = 0;
    while (true) {
      const at = findBytesRange(data, tail, from + 4, end);
      if (at < 0) break;
      if (data[at - 4] === 0xff && data[at - 3] === 0xff) {
        if (at - 4 < end) end = at - 4;
        break;
      }
      from = at - 3;
    }
  }

  const containerTail = new Uint8Array(2 + 19);
  containerTail[0] = 0x13;
  containerTail[1] = 0x00;
  for (let i = 0; i < 19; i++) containerTail[2 + i] = 'CAttributeContainer'.charCodeAt(i);
  const newClassTag = new Uint8Array([0xff, 0xff]);
  let cls = findBytesRange(data, newClassTag, 0, end);
  while (cls >= 0) {
    if (
      cls + 4 + containerTail.length <= end &&
      bytesEqual(data.subarray(cls + 4, cls + 4 + containerTail.length), containerTail)
    ) {
      break;
    }
    cls = findBytesRange(data, newClassTag, cls + 1, end);
  }
  if (cls < 0) return [out, typedOut];

  const gap = ver >= 17 ? 5 : 4;
  const counts = new Map<number, number>();
  for (let i = cls; i + 2 + 2 + gap + 3 <= end; i++) {
    const ok =
      data[i] !== 0 &&
      (data[i + 1] & 0x80) !== 0 &&
      !(data[i] === 0xff && data[i + 1] === 0xff) &&
      data[i + 2] === 0 &&
      data[i + 3] === 0 &&
      (ver < 17 || data[i + 4] === 0) &&
      data[i + 4 + gap] === 0xff &&
      data[i + 4 + gap + 1] === 0xfe &&
      data[i + 4 + gap + 2] === 0xff;
    if (ok) {
      const tag = (data[i] | (data[i + 1] << 8)) & 0x7fff;
      counts.set(tag, (counts.get(tag) ?? 0) + 1);
    }
  }

  let named = 3;
  let bestCount = 0;
  for (const [tag, count] of counts.entries()) {
    if (count > bestCount) {
      bestCount = count;
      named = tag;
    }
  }
  const base = Math.max(named - 2, 1);

  const ar = new Archive(data, ver);
  Object.assign(ar.readers, READERS);
  ar.nextSlot = base;
  ar.walkBase = base;
  const containers: any[] = [];
  ar.r.pos = cls;
  try {
    const [, cname, val] = ar.readObject(ar.r);
    if (cname === 'CAttributeContainer' && val) containers.push(val);
  } catch {
    return [out, typedOut];
  }

  let cslot = ar.classSlot.get('CAttributeContainer');
  if (!(containers.length > 0 && Array.isArray(containers[0].children) && containers[0].children.length > 0)) {
    const namedTail = new Uint8Array(2 + 15);
    namedTail[0] = 0x0f;
    namedTail[1] = 0x00;
    for (let i = 0; i < 15; i++) namedTail[2 + i] = 'CAttributeNamed'.charCodeAt(i);
    let ndFrom = ar.r.pos;
    while (true) {
      const ndAt = findBytesRange(data, namedTail, ndFrom + 4, end);
      if (ndAt < 0) break;
      if (data[ndAt - 4] === 0xff && data[ndAt - 3] === 0xff) {
        const ndAbs = ndAt - 4;
        const back = ver >= 17 ? 5 : 4;
        if (ndAbs >= back) {
          const candRef = data[ndAbs - back] | (data[ndAbs - back + 1] << 8);
          if ((candRef & 0x8000) !== 0 && candRef !== 0xffff) {
            cslot = candRef & 0x7fff;
            ar.classSlot.set('CAttributeContainer', cslot);
            ar.slots.set(cslot, ['class', 'CAttributeContainer', 0]);
            if (counts.size > 0) ar.nextSlot = Math.max(named - 1, cslot + 1);
          }
        }
        break;
      }
      ndFrom = ndAt - 3;
    }
  }

  if (cslot !== undefined && (0x8000 | cslot) <= 0xffff) {
    const tagVal = 0x8000 | cslot;
    const tagBytes = new Uint8Array([tagVal & 0xff, (tagVal >> 8) & 0xff]);
    let pos = ar.r.pos;
    while (true) {
      const at = findBytesRange(data, tagBytes, pos, end);
      if (at < 0) break;
      const saved = ar.nextSlot;
      ar.r.pos = at;
      try {
        const [, cname, val] = ar.readObject(ar.r);
        if (cname === 'CAttributeContainer' && val) containers.push(val);
        pos = Math.max(ar.r.pos, at + 1);
      } catch {
        ar.nextSlot = saved;
        pos = at + 1;
      }
    }
  }

  const typedByName = new Map<string, number>();
  for (const c of containers) {
    const dicts = extractLegacyAttributeDictionaries(c);
    for (const dictName of Object.keys(dicts)) {
      if (!out[dictName]) out[dictName] = {};
      Object.assign(out[dictName], dicts[dictName]);
    }
    for (const [dictName, tEntries] of extractLegacyTypedAttributeDictionaries(c)) {
      if (dictName === 'ModelProperties') continue;
      let idx = typedByName.get(dictName);
      if (idx === undefined) {
        idx = typedOut.length;
        typedByName.set(dictName, idx);
        typedOut.push([dictName, {}]);
      }
      Object.assign(typedOut[idx][1], tEntries);
    }
  }
  // `ModelProperties` (Name, Description, IsDynamic, ...) is SketchUp's own
  // model-info record, not listed by `Sketchup::Model#attribute_dictionaries`.
  delete out['ModelProperties'];
  return [out, typedOut];
}

export function parseLegacyToRaw(data: Uint8Array, options?: ParseOptions): ParsedRawData {
  const t0 = Date.now();
  emitLog(options, 'info', `Parsing legacy buffer (${data.length} bytes)`);

  let version = 'unknown';
  const second = findBytes(data, STR_MARKER, 4);
  if (second > 0) {
    const textBytes = data.subarray(second + 4, Math.min(second + 100, data.length));
    const text = new TextDecoder('utf-16le', { fatal: false }).decode(textBytes);
    const braceStart = text.indexOf('{');
    const braceEnd = text.indexOf('}');
    if (braceStart >= 0 && braceEnd >= 0) {
      version = text.slice(braceStart, braceEnd + 1);
    }
  }
  emitLog(options, 'debug', `Detected legacy version ${version}`);

  let walkResult: WalkResult;
  try {
    walkResult = walk(data);
  } catch (e) {
    if (e instanceof SkpParseError) throw e;
    if (e instanceof RangeError && /call stack/i.test(String(e.message))) throw e;
    throw new SkpParseError(`legacy .skp parse failed: ${(e as Error)?.message ?? String(e)}`, {
      stage: 'legacy_walk',
      cause: e,
    });
  }

  const { ar, root, layers, materials } = walkResult;
  const slots = ar.slots;
  emitLog(options, 'debug', `Legacy walk complete: ${materials.length} materials, ${layers.length} layers`);
  if (ar.unreadRootEntities > 0) {
    emitLog(
      options,
      'warn',
      `Classic .skp root entity list stopped early after ${root.length} entities (${ar.unreadRootEntities} unread): this file was read only in part`
    );
  }

  // Scanned before the definitions loop below so isImage can be set
  // correctly the first time a definition is built, matching the VFF
  // reader's Definition.isImage field.
  const imageDefIds = new Set<number>();
  for (const ent of slots.values()) {
    if (ent[0] === 'obj' && ent[1] === 'CImage' && ent[2]) {
      imageDefIds.add(ent[2].def);
    }
  }

  // materials - keyed by name like the VFF path
  const materialsMap = new Map<string, Material>();
  const materialIdToName = new Map<number, string>();
  for (const [s, v] of materials) {
    const rgba: number[] = v.rgba || [128, 128, 128, 255];
    // the stored f64 is a TRANSPARENCY (0 = opaque), gated by the trailing
    // use-flag byte; expose opacity like the VFF path. SketchUp ignores
    // CMaterial's 4th RGBA byte (#837), so colour alpha stays 255 here just
    // like VFF and textured CMaterial.
    let trans: number;
    if (v.use_opacity) {
      trans = Math.min(Math.max(1.0 - v.opacity, 0.0), 1.0);
    } else {
      trans = 1.0;
    }
    const colorized: boolean = v.colorized || false;
    let texture: Texture | null = null;
    if ('tex_dib' in v) {
      const dib = v.tex_dib !== null ? slots.get(v.tex_dib) : undefined;
      const texData: Uint8Array | null = dib && dib[2] ? (dib[2].data as Uint8Array) : (v.tex_data ?? null);
      const isPng = texData && texData.length >= 4 &&
        texData[0] === 0x89 && texData[1] === 0x50 && texData[2] === 0x4e && texData[3] === 0x47;
      const isTiff = texData && texData.length >= 4 &&
        ((texData[0] === 0x49 && texData[1] === 0x49 && texData[2] === 0x2a && texData[3] === 0x00) ||
          (texData[0] === 0x4d && texData[1] === 0x4d && texData[2] === 0x00 && texData[3] === 0x2a));
      const ext = isPng ? '.png' : isTiff ? '.tif' : '.jpg';
      const fname = v.tex_file || `${v.name}${ext}`;
      texture = { filename: fname, width: v.tex_w, height: v.tex_h, data: texData };
    }
    const matObj: Material = {
      name: v.name,
      color: { r: rgba[0], g: rgba[1], b: rgba[2], a: 255 },
      transparency: trans,
      id: null,
      texture,
      colorized,
      colorizeType: v.colorize_type ?? 0,
      attributeDictionaries: extractLegacyAttributeDictionaries(v.attrs),
      typedAttributeDictionaries: extractLegacyTypedAttributeDictionaries(v.attrs),
    };
    materialsMap.set(v.name, matObj);
    materialIdToName.set(s, v.name);
  }

  // layers
  const layerColors = new Map<string, [number, number, number]>();
  const layerHidden = new Map<string, boolean>();
  const layerLineStyles = new Map<string, string>();
  const layerAttributeDictionaries = new Map<string, Record<string, Record<string, VffAttrValue>>>();
  const layerTypedAttributeDictionaries = new Map<string, Array<[string, Record<string, TypedAttributeValue>]>>();
  const layerIdToName = new Map<number, string>();
  for (const [s, v] of layers) {
    const rgba: number[] = v.rgba || [136, 136, 136, 255];
    layerColors.set(v.name, [rgba[0], rgba[1], rgba[2]]);
    layerHidden.set(v.name, Boolean(v.hidden));
    if (v.lineStyle) {
      layerLineStyles.set(v.name, v.lineStyle);
    }
    const ldicts = extractLegacyAttributeDictionaries(v.attrs);
    if (Object.keys(ldicts).length > 0) layerAttributeDictionaries.set(v.name, ldicts);
    const ltdicts = extractLegacyTypedAttributeDictionaries(v.attrs);
    if (ltdicts.length > 0) layerTypedAttributeDictionaries.set(v.name, ltdicts);
    layerIdToName.set(s, v.name);
  }
  if (!layerColors.has('Layer0')) {
    layerColors.set('Layer0', [136, 136, 136]);
  }
  if (!layerHidden.has('Layer0')) {
    layerHidden.set('Layer0', false);
  }

  // definitions
  const defsDict = new Map<number | string, ParsedDefinition>();
  let processed = 0;
  let lastSlot: number | undefined;
  try {
    for (const [s, ent] of slots.entries()) {
      lastSlot = s;
      if (ent[0] === 'obj' && ent[1] === 'CComponentDefinition' && ent[2]) {
        const d = ent[2];
        // Built (and its entities released) as the walk completed it.
        let b = ar.prebuilt.get(s);
        if (b === undefined) {
          b = new LegacyBuilder();
          fillBuilder(b, d.ents, slots, ar.pids, ar.prebuilt, ar);
        } else {
          if (b.pendingTexts.length > 0) {
            for (const pending of b.pendingTexts) {
              let pt = attachedTextPoint(pending.v, slots, ar.prebuilt, ar);
              if (pt === null && pending.v.faceAnchor != null) {
                pt = resolveLegacyFaceAnchor(pending.v.faceAnchor, slots, ar.prebuilt);
              }
              if (pt !== null) b.texts[pending.idx].point = pt;
            }
            b.pendingTexts = [];
          }
          if (b.pendingDimensions.length > 0) {
            for (const pending of b.pendingDimensions) {
              const dim = b.dimensions[pending.idx];
              const conns = pending.v.connections;
              if (dim.a === null && conns?.[0]) {
                dim.a = resolveDimensionEndpoint(conns[0], slots, ar.prebuilt, ar, b);
              }
              if (dim.b === null && conns?.[1]) {
                dim.b = resolveDimensionEndpoint(conns[1], slots, ar.prebuilt, ar, b);
              }
            }
            b.pendingDimensions = [];
          }
        }
        defsDict.set(s, {
          guid: d.guid,
          name: d.name,
          isImage: imageDefIds.has(s),
          isGroup: d.is_group || false,
          alwaysFacesCamera: d.faces_camera || false,
          shadowsFaceSun: d.shadows_face_sun || false,
          attributeDictionaries: extractLegacyAttributeDictionaries(d.attrs),
          typedAttributeDictionaries: extractLegacyTypedAttributeDictionaries(d.attrs),
          builder: b,
        });
        processed++;
        if (processed % PROGRESS_INTERVAL === 0) {
          emitProgress(options, 'legacy_defs', processed, processed);
          emitLog(options, 'debug', `Processed ${processed} component definitions`);
        }
      }
    }
  } catch (e) {
    throw new SkpParseError(`Failed while building component definitions: ${(e as Error).message}`, {
      stage: 'legacy_defs',
      definitionId: lastSlot,
      cause: e,
    });
  }

  const rootBuilder = new LegacyBuilder();
  try {
    fillBuilder(rootBuilder, root, slots, ar.pids, ar.prebuilt, ar);
  } catch (e) {
    throw new SkpParseError(`Failed while building root entities: ${(e as Error).message}`, {
      stage: 'legacy_defs',
      definitionId: 'ROOT',
      cause: e,
    });
  }
  let modelAttributeDictionaries: Record<string, Record<string, VffAttrValue>>;
  let modelTypedAttributeDictionaries: Array<[string, Record<string, TypedAttributeValue>]>;
  try {
    [modelAttributeDictionaries, modelTypedAttributeDictionaries] = premodelAttributeDictionaries(data, ar.ver);
  } catch {
    modelAttributeDictionaries = {};
    modelTypedAttributeDictionaries = [];
  }

  defsDict.set('ROOT', {
    guid: 'ROOT',
    name: 'ROOT_MODEL',
    isImage: false,
    isGroup: false,
    alwaysFacesCamera: false,
    shadowsFaceSun: false,
    attributeDictionaries: modelAttributeDictionaries,
    typedAttributeDictionaries: modelTypedAttributeDictionaries,
    builder: rootBuilder,
  });

  let camera: ViewCamera | null;
  try {
    camera = readModelCamera(data, ar.walkStart);
  } catch {
    camera = null;
  }

  const tail = ar.r.pos;
  let pages: RawPage[];
  try {
    pages = readPageList(data, ar) ?? scanPages(data, ar);
  } catch {
    pages = [];
  }
  const styles = readModelStyles(data, tail);

  let faceColors: [[number, number, number], [number, number, number]] | null;
  try {
    faceColors = modelFaceColors(data, ar.ver);
  } catch {
    faceColors = null;
  }
  let colorByTag: boolean;
  try {
    colorByTag = modelColorByTag(data, ar.ver);
  } catch {
    colorByTag = false;
  }

  emitLog(
    options,
    'info',
    `Parse complete: ${defsDict.size} defs (${((Date.now() - t0) / 1000).toFixed(2)}s)`
  );

  return {
    version,
    // Legacy (pre-2021 MFC) files carry no meta/meta.dat container -
    // that's a VFF/ZIP-only construct - so there is no known source for
    // the model's unit-system string here.
    units: null,
    layerColors,
    layerHidden,
    layerLineStyles,
    layerAttributeDictionaries,
    layerTypedAttributeDictionaries,
    layerIdToName,
    // Scenes come from the scene list in the document tail (see readPageList).
    // Classic files carry no model-level linear dimensions - they surface as
    // text-only dimensions per definition, via each entity list's own
    // CDimensionLinear reads.
    pages,
    camera,
    dimensions: [],
    materialIdToName,
    materialsMap,
    materialsByFolder: new Map(),
    styles,
    faceColors,
    colorByTag,
    modelAttributeDictionaries,
    modelTypedAttributeDictionaries,
    defsDict,
    unreadRootEntities: ar.unreadRootEntities,
  };
}

// ── Model styles (#739) ──────────────────────────────────────────────────

function spellRyuGeneral(rawDigits: string, exp10: number, neg: boolean): string {
  const digits = rawDigits.replace(/0+$/, '') || '0';
  const sciMant = digits.length === 1 ? digits : `${digits[0]}.${digits.slice(1)}`;
  const expSign = exp10 >= 0 ? '+' : '-';
  const expDigits = String(Math.abs(exp10)).padStart(2, '0');
  const sci = `${sciMant}e${expSign}${expDigits}`;
  let chosen = sci;
  if (exp10 >= -10 && exp10 <= 30) {
    const dlen = digits.length;
    let fixed: string;
    if (exp10 >= dlen - 1) {
      fixed = digits + '0'.repeat(exp10 - dlen + 1);
    } else if (exp10 >= 0) {
      const split = exp10 + 1;
      fixed = `${digits.slice(0, split)}.${digits.slice(split)}`;
    } else {
      fixed = `0.${'0'.repeat(-exp10 - 1)}${digits}`;
    }
    if (fixed.length <= sci.length) chosen = fixed;
  }
  return neg ? `-${chosen}` : chosen;
}

function spellF32(bits: number, val: number): string {
  const neg = (bits >>> 31) !== 0;
  if (Number.isNaN(val)) return 'nan';
  if (!Number.isFinite(val)) return neg ? '-inf' : 'inf';
  const aval = Math.abs(val);
  if (aval === 0) return neg ? '-0' : '0';
  for (let prec = 1; prec <= 9; prec++) {
    const cand = aval.toExponential(prec - 1);
    if (Math.fround(Number(cand)) === aval) {
      const [mant, expStr] = cand.split('e');
      return spellRyuGeneral(mant.replace('.', ''), parseInt(expStr, 10), neg);
    }
  }
  const [mant, expStr] = aval.toExponential(8).split('e');
  return spellRyuGeneral(mant.replace('.', ''), parseInt(expStr, 10), neg);
}

function spellF64(val: number): string {
  if (Number.isNaN(val)) return 'nan';
  const neg = val < 0 || Object.is(val, -0);
  if (!Number.isFinite(val)) return neg ? '-inf' : 'inf';
  const aval = Math.abs(val);
  if (aval === 0) return neg ? '-0' : '0';
  const s = aval.toString();
  if (s.includes('e')) {
    const [mant, expStr] = s.split('e');
    return spellRyuGeneral(mant.replace('.', ''), parseInt(expStr, 10), neg);
  }
  const dotIdx = s.indexOf('.');
  const intPart = dotIdx < 0 ? s : s.slice(0, dotIdx);
  const fracPart = dotIdx < 0 ? '' : s.slice(dotIdx + 1);
  if (intPart !== '0') {
    return spellRyuGeneral(intPart + fracPart, intPart.length - 1, neg);
  }
  const stripped = fracPart.replace(/^0+/, '');
  return spellRyuGeneral(stripped, -(fracPart.length - stripped.length + 1), neg);
}

function readStyleValue(r: R, type: number): string | null {
  switch (type) {
    case 1:
      if (r.pos + 1 > r.data.length) return null;
      return r.u8() !== 0 ? '1' : '0';
    case 3:
      if (r.pos + 2 > r.data.length) return null;
      return String(r.i16());
    case 4:
    case 5:
      if (r.pos + 4 > r.data.length) return null;
      return String(r.i32());
    case 6: {
      if (r.pos + 4 > r.data.length) return null;
      const view = new DataView(r.data.buffer, r.data.byteOffset + r.pos, 4);
      const bits = view.getUint32(0, true);
      const val = view.getFloat32(0, true);
      r.pos += 4;
      return spellF32(bits, val);
    }
    case 7:
      if (r.pos + 8 > r.data.length) return null;
      return spellF64(r.f64());
    default:
      return null;
  }
}

function styleHeadPrecedes(data: Uint8Array, at: number): boolean {
  const kClass = 'CSkpStyle';
  const kGuidLen = 16;
  const tagEndsAt = (q: number): boolean => {
    if (q < 2) return false;
    if ((data[q - 1] & 0x80) !== 0) return data[q - 1] !== 0xff || data[q - 2] !== 0xff;
    return q >= kClass.length && matchesAscii(data, q - kClass.length, kClass);
  };
  const nullAttrsEndAt = (q: number): boolean =>
    q >= 2 && data[q - 1] === 0 && data[q - 2] === 0 && tagEndsAt(q - 2);

  if (at < kGuidLen) return false;
  const guid = at - kGuidLen;
  if (nullAttrsEndAt(guid)) return true;
  for (let k = 0; k <= 8 && guid >= k + 1; k++) {
    if (popcount8(data[guid - k - 1]) === k && nullAttrsEndAt(guid - k - 1)) return true;
  }
  return false;
}

function readStyleString(r: R): string | null {
  const p = r.pos;
  const d = r.data;
  if (p + 4 > d.length || d[p] !== 0xff || d[p + 1] !== 0xfe || d[p + 2] !== 0xff) return null;
  let chars = d[p + 3];
  let hdr = 4;
  if (chars === 255) {
    if (p + 6 > d.length) return null;
    chars = d[p + 4] | (d[p + 5] << 8);
    hdr = 6;
  }
  if (chars > 4096 || p + hdr + chars * 2 > d.length) return null;
  return r.utf16();
}

function readModelStyle(data: Uint8Array, at: number): { style: Style; end: number } | null {
  if (!styleHeadPrecedes(data, at)) return null;
  try {
    const r = new R(data, at);
    if (readStyleString(r) === null) return null;
    if (r.pos + 4 > data.length) return null;
    r.u32();
    const name = readStyleString(r);
    if (name === null) return null;
    const description = readStyleString(r);
    if (description === null) return null;
    if (r.pos + 4 > data.length) return null;
    const count = r.u32();
    if (count < 8 || count > 512) return null;
    const items: Record<number, { type: number; value: string }> = {};
    let frontColor: [number, number, number] | null = null;
    let backColor: [number, number, number] | null = null;
    let lastId = 0;
    const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
    for (let i = 0; i < count; i++) {
      if (r.pos + 8 > data.length) return null;
      const id = r.u32();
      const values = r.u32();
      if (id < 1000 || id > 0xffff || id <= lastId || values > 4) return null;
      lastId = id;
      for (let j = 0; j < values; j++) {
        if (r.pos + 4 > data.length) return null;
        const type = r.u32();
        const valueAt = r.pos;
        const value = readStyleValue(r, type);
        if (value === null) return null;
        if (j > 0) continue;
        if ((id === 2002 || id === 2003) && (type === 4 || type === 5)) {
          const n = view.getUint32(valueAt, true);
          const c: [number, number, number] = [n & 0xff, (n >>> 8) & 0xff, (n >>> 16) & 0xff];
          if (id === 2002) frontColor = c;
          else backColor = c;
        }
        items[id] = { type, value };
      }
    }
    return {
      style: {
        name,
        description,
        frontColor,
        backColor,
        items,
        folder: '',
        active: false,
        workingCopy: false,
        modified: false,
      },
      end: r.pos,
    };
  } catch {
    return null;
  }
}

function styleItemsEqual(
  a: Record<number, { type: number; value: string }>,
  b: Record<number, { type: number; value: string }>
): boolean {
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  for (const k of ka) {
    const numK = Number(k);
    const va = a[numK];
    const vb = b[numK];
    if (!vb || va.type !== vb.type || va.value !== vb.value) return false;
  }
  return true;
}

function readModelStyles(data: Uint8Array, tail: number): Style[] {
  const kGuidLen = 16;
  const styles: Style[] = [];
  const guids: Uint8Array[] = [];
  for (let i = Math.max(tail, kGuidLen); i + 3 <= data.length; ) {
    let hit: { style: Style; end: number } | null = null;
    if (data[i] === 0xff && data[i + 1] === 0xfe && data[i + 2] === 0xff) {
      hit = readModelStyle(data, i);
    }
    if (!hit) {
      i++;
      continue;
    }
    guids.push(data.subarray(i - kGuidLen, i));
    styles.push(hit.style);
    i = hit.end;
  }
  if (styles.length < 2) {
    if (styles.length > 0) styles[0].active = true;
    return styles;
  }
  const copy = styles.length - 1;
  styles[copy].workingCopy = true;
  let current = copy;
  for (let i = 0; i < copy && current === copy; i++) {
    if (bytesEqual(guids[i], guids[copy])) current = i;
  }
  for (let i = 0; i < copy && current === copy; i++) {
    if (styles[i].name === styles[copy].name) current = i;
  }
  if (current === copy && copy === 1) current = 0;
  if (current === copy) return styles;
  styles[current].active = true;
  styles[current].modified = !styleItemsEqual(styles[current].items, styles[copy].items);
  return styles;
}
