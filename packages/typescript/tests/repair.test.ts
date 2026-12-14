import { describe, expect, it } from 'vitest';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import {
  SkpFile,
  buildPlainPng,
  checkIntegrity,
  create,
  createVff,
  formatRepairResult,
  repair,
  repairFile,
} from '../src/index';
import { main as cliMain } from '../src/cli';
import {
  ZIP_LOCAL,
  ZipEntry,
  buildZip,
  crc32Bytes,
  findSubarray,
  headerWordOffset,
  readZip,
  vffIntegrityWordFromCrcs,
} from '../src/vff-writer/archive';
import { concatBytes } from '../src/vff-writer/tlv';

function buildWriterModel(): Uint8Array {
  const b = createVff();
  const walls = b.addLayer('Walls');
  const brick = b.addTextureMaterialBytes('RedBrick', buildPlainPng(2, 2, [180, 60, 50, 255]), {
    appliedWidth: 12,
    appliedHeight: 12,
    filename: 'brick.png',
  });
  const blue = b.addMaterial('BluePaint', [40, 90, 200, 255]);
  b.addFace(
    [
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ],
    { material: brick, layer: walls }
  );
  const d1 = b.addComponentDefinition('BoxA');
  d1.addFace(
    [
      [0, 0, 0],
      [4, 0, 0],
      [4, 4, 0],
      [0, 4, 0],
    ],
    { material: blue }
  );
  d1.close();
  const d2 = b.addComponentDefinition('BoxB');
  d2.addFace(
    [
      [0, 0, 0],
      [2, 0, 0],
      [2, 2, 0],
      [0, 2, 0],
    ],
    { material: brick }
  );
  d2.close();
  b.addInstance(d1, { translation: [20, 0, 0], layer: walls });
  b.addInstance(d2, { translation: [30, 0, 0] });
  b.addScene('Front', [0, -50, 20], [10, 5, 2]);
  return b.toBytes();
}

function findContainers(md: Uint8Array): Record<string, number> {
  const view = new DataView(md.buffer, md.byteOffset, md.byteLength);
  let pos = 16;
  while (pos + 6 <= md.length) {
    const tag = view.getUint16(pos, true);
    const sz = view.getUint32(pos + 2, true);
    if (tag === 0x01f9) {
      return { F401: 0, F901: pos, '7017': pos + 16, '7117': pos + 32 };
    }
    pos += 6 + sz;
  }
  return { F401: 0 };
}

function findCdStart(raw: Uint8Array): number {
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const zipAt = findSubarray(raw, ZIP_LOCAL);
  for (let p = raw.length - 22; p >= zipAt; p--) {
    if (view.getUint32(p, true) === 0x06054b50) {
      return zipAt + view.getUint32(p + 16, true);
    }
  }
  throw new Error('EOCD not found');
}

function findLocalEntryRange(raw: Uint8Array, targetName: string): { headerOff: number; payloadOff: number; csize: number } {
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  let pos = findSubarray(raw, ZIP_LOCAL);
  const dec = new TextDecoder();
  while (pos + 30 <= raw.length && view.getUint32(pos, true) === 0x04034b50) {
    const csize = view.getUint32(pos + 18, true);
    const nlen = view.getUint16(pos + 26, true);
    const xlen = view.getUint16(pos + 28, true);
    const name = dec.decode(raw.subarray(pos + 30, pos + 30 + nlen));
    const payloadOff = pos + 30 + nlen + xlen;
    if (name === targetName) return { headerOff: pos, payloadOff, csize };
    pos = payloadOff + csize;
  }
  throw new Error(`entry ${targetName} not found`);
}

function rewriteVff(
  raw: Uint8Array,
  opts: {
    mdFn?: (buf: Uint8Array) => Uint8Array | void;
    filterEntry?: (name: string) => boolean;
    wordXor?: number;
  } = {}
): Uint8Array {
  const zipAt = findSubarray(raw, ZIP_LOCAL);
  const header = raw.subarray(0, zipAt).slice();
  const entries = readZip(raw, zipAt);
  const next: ZipEntry[] = [];
  for (const e of entries) {
    if (opts.filterEntry && !opts.filterEntry(e.name)) continue;
    let data = e.data;
    if (e.name === 'model.dat' && opts.mdFn) {
      const copy = data.slice();
      const replaced = opts.mdFn(copy);
      data = replaced ?? copy;
    }
    next.push(new ZipEntry(e.name, data, e.flag, e.internalAttr));
  }
  const crcs = next.map((e) => crc32Bytes(e.data));
  const word = (vffIntegrityWordFromCrcs(crcs) ^ (opts.wordXor ?? 0)) >>> 0;
  new DataView(header.buffer, header.byteOffset, header.byteLength).setUint32(
    headerWordOffset(header),
    word,
    true
  );
  return concatBytes([header, buildZip(next)]);
}

function expectCleanModel(data: Uint8Array): void {
  expect(checkIntegrity(data)).toBe(true);
  const model = SkpFile.fromBuffer(data).parse();
  expect(model.definitions.size).toBe(2);
  expect(model.root.faces.length).toBe(1);
  expect(model.root.instances.length).toBe(2);
  expect(model.materials.length).toBe(2);
  expect(model.pages.length).toBe(1);
}

describe('repair (TypeScript)', () => {
  it('passes through a healthy file with repaired=false and never mutates input', () => {
    const raw = buildWriterModel();
    const snap = raw.slice();
    const res = repair(raw);
    expect(raw).toEqual(snap);
    expect(res.written).toBe(true);
    expect(res.repaired).toBe(false);
    expect(res.fixes).toEqual([]);
    expect(res.unrepaired).toEqual([]);
    expect(res.entriesLost).toBe(0);
    expectCleanModel(res.data!);
  });

  it('rebuilds a missing, cut, or truncated ZIP archive directory', () => {
    const raw = buildWriterModel();
    const cdStart = findCdStart(raw);
    const cuts = [
      raw.subarray(0, cdStart),
      raw.subarray(0, cdStart + 100),
      raw.subarray(0, raw.length - 100),
    ];
    for (const damaged of cuts) {
      const res = repair(damaged);
      expect(res.written).toBe(true);
      expect(res.repaired).toBe(true);
      expect(res.entriesLost).toBe(0);
      expect(res.unrepaired).toEqual([]);
      expect(res.fixes.some((f) => f.includes('ZIP archive directory'))).toBe(true);
      expectCleanModel(res.data!);
    }
  });

  it('recomputes a wrong VFF header integrity word', () => {
    const dmg = rewriteVff(buildWriterModel(), { wordXor: 0x5a5a5a5a });
    expect(checkIntegrity(dmg)).toBe(false);
    const res = repair(dmg);
    expect(res.written).toBe(true);
    expect(res.repaired).toBe(true);
    expect(res.unrepaired).toEqual([]);
    expect(res.fixes.some((f) => f.includes('integrity word'))).toBe(true);
    expectCleanModel(res.data!);
  });

  it('recomputes wrong low sizes and 0063 high words on F401, F901, 7017, and 7117', () => {
    const base = buildWriterModel();
    const md0 = readZip(base, findSubarray(base, ZIP_LOCAL)).find((e) => e.name === 'model.dat')!.data;
    const cs = findContainers(md0);

    // Wrong low size +100 on F401, -50 on 7117, high=1 on F901 and 7017, wrong word, AND cut CD!
    const combo = rewriteVff(base, {
      wordXor: 0x12345678,
      mdFn: (buf) => {
        const v = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
        v.setUint32(cs.F401 + 2, v.getUint32(cs.F401 + 2, true) + 100, true);
        v.setUint32(cs.F901 + 12, 1, true);
        v.setUint32(cs['7017'] + 12, 1, true);
        v.setUint32(cs['7117'] + 2, v.getUint32(cs['7117'] + 2, true) - 50, true);
      },
    });
    const cutCombo = combo.subarray(0, findCdStart(combo));

    const preview = repair(cutCombo, { dryRun: true });
    expect(preview.written).toBe(false);
    expect(preview.data).toBeNull();
    expect(preview.repaired).toBe(true);
    expect(preview.fixes.length).toBe(6);
    expect(preview.unrepaired).toEqual([]);

    const res = repair(cutCombo);
    expect(res.written).toBe(true);
    expect(res.repaired).toBe(true);
    expect(res.fixes).toEqual(preview.fixes);
    expect(res.unrepaired).toEqual([]);
    expectCleanModel(res.data!);
  });

  it('omits a damaged non-essential texture entry and reports it', () => {
    const raw = buildWriterModel().slice();
    const tex = findLocalEntryRange(raw, 'materials/RedBrick/RedBrick.png');
    raw[tex.payloadOff + Math.floor(tex.csize / 2)] ^= 0xff;

    const res = repair(raw);
    expect(res.written).toBe(true);
    expect(res.repaired).toBe(true);
    expect(res.entriesLost).toBe(1);
    expect(res.unrepaired.some((u) => u.includes('RedBrick.png'))).toBe(true);
    expect(res.fixes.some((f) => f.includes('omitted 1 damaged non-essential'))).toBe(true);
    expectCleanModel(res.data!);
  });

  it('refuses to guess on cut or corrupt model.dat and reports unrepaired structural issues', () => {
    const base = buildWriterModel();
    const mdLoc = findLocalEntryRange(base, 'model.dat');

    // Cut inside model.dat
    const cutMd = base.subarray(0, mdLoc.payloadOff + Math.floor(mdLoc.csize / 2));
    const rCut = repair(cutMd);
    expect(rCut.written).toBe(false);
    expect(rCut.data).toBeNull();
    expect(rCut.unrepaired.some((u) => u.includes('model.dat'))).toBe(true);

    // Flipped byte inside packed model.dat
    const flipMd = base.slice();
    flipMd[mdLoc.payloadOff + Math.floor(mdLoc.csize / 2)] ^= 0xff;
    const rFlip = repair(flipMd);
    expect(rFlip.written).toBe(false);
    expect(rFlip.data).toBeNull();
    expect(rFlip.unrepaired.some((u) => u.includes('model.dat'))).toBe(true);

    // Inner record inside 7C15 claiming too many bytes
    const md0 = readZip(base, findSubarray(base, ZIP_LOCAL)).find((e) => e.name === 'model.dat')!.data;
    const cs = findContainers(md0);
    const dmgInner = rewriteVff(base, {
      mdFn: (buf) => {
        const v = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
        v.setUint32(cs['7117'] + 16 + 6 + 2, 0x00ffffff, true);
      },
    });
    const rInner = repair(dmgInner);
    expect(rInner.written).toBe(false);
    expect(rInner.data).toBeNull();
    expect(rInner.unrepaired.some((u) => u.includes('inner record'))).toBe(true);

    // Missing styles
    const dmgStyles = rewriteVff(base, { filterEntry: (n) => !n.startsWith('styles/') });
    const rStyles = repair(dmgStyles);
    expect(rStyles.written).toBe(false);
    expect(rStyles.data).toBeNull();
    expect(rStyles.unrepaired.some((u) => u.includes('styles are missing'))).toBe(true);
  });

  it('refuses pre-2021 classic files, refuses same-file overwrite, and runs via CLI', () => {
    const classic = create();
    classic.addFace([
      [0, 0, 0],
      [1, 0, 0],
      [1, 1, 0],
      [0, 1, 0],
    ]);
    expect(() => repair(classic.toBytes())).toThrow(/SketchUp 2021/i);

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-ts-repair-'));
    try {
      const base = buildWriterModel();
      const dmg = path.join(tmpDir, 'cut.skp');
      const dst = path.join(tmpDir, 'fixed.skp');
      fs.writeFileSync(dmg, base.subarray(0, findCdStart(base)));

      expect(() => repairFile(dmg, dmg)).toThrow(/overwrite/i);

      const preview = repairFile(dmg, null, { dryRun: true });
      expect(preview.written).toBe(false);
      expect(preview.repaired).toBe(true);
      expect(formatRepairResult(preview, { inputPath: dmg })).toContain('Repaired:     yes');

      const fixed = repairFile(dmg, dst);
      expect(fixed.written).toBe(true);
      expect(fs.existsSync(dst)).toBe(true);
      expectCleanModel(new Uint8Array(fs.readFileSync(dst)));

      const logs: string[] = [];
      const errs: string[] = [];
      const origLog = console.log;
      const origErr = console.error;
      console.log = (...a: unknown[]) => logs.push(a.join(' '));
      console.error = (...a: unknown[]) => errs.push(a.join(' '));
      try {
        expect(cliMain(['repair', dmg])).toBe(1);
        expect(errs.join('\n')).toContain('--dry-run');

        logs.length = 0;
        expect(cliMain(['repair', dmg, '--dry-run', '--json'])).toBe(0);
        const parsed = JSON.parse(logs.join('\n'));
        expect(parsed.written).toBe(false);
        expect(parsed.repaired).toBe(true);

        const cliDst = path.join(tmpDir, 'cli_fixed.skp');
        logs.length = 0;
        expect(cliMain(['repair', dmg, cliDst])).toBe(0);
        expect(fs.existsSync(cliDst)).toBe(true);

        // Unrecoverable file returns exit code 1 and does not write output.
        const unrec = path.join(tmpDir, 'unrec.skp');
        const unrecOut = path.join(tmpDir, 'unrec_out.skp');
        const mdLoc = findLocalEntryRange(base, 'model.dat');
        fs.writeFileSync(unrec, base.subarray(0, mdLoc.headerOff));
        expect(cliMain(['repair', unrec, unrecOut])).toBe(1);
        expect(fs.existsSync(unrecOut)).toBe(false);
      } finally {
        console.log = origLog;
        console.error = origErr;
      }
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('dry-runs clean and repairs damaged SketchUp 2021.0/2021.1 files without 0063 size words', () => {
    const base = buildWriterModel();
    const baseMd = readZip(base, findSubarray(base, ZIP_LOCAL)).find(
      (e) => e.name === 'model.dat'
    )!.data;
    const bv = new DataView(baseMd.buffer, baseMd.byteOffset, baseMd.byteLength);

    // Strip the four 10-byte 0063 records on F401, F901, 7017, 7117 and shrink sizes.
    expect(bv.getUint16(0, true)).toBe(0x01f4);
    expect(bv.getUint16(6, true)).toBe(0x0063);
    const f4Size = bv.getUint32(2, true);
    let pos = 16;
    let f9Pos = -1;
    while (pos + 6 <= baseMd.length) {
      const t = bv.getUint16(pos, true);
      const sz = bv.getUint32(pos + 2, true);
      if (t === 0x01f9) {
        f9Pos = pos;
        break;
      }
      pos += 6 + sz;
    }
    expect(f9Pos).toBeGreaterThan(0);
    const p70 = f9Pos + 16;
    const p71 = p70 + 16;
    const cleanNo63Md = new Uint8Array(baseMd.length - 40);
    const ov = new DataView(cleanNo63Md.buffer);
    let w = 0;
    ov.setUint16(w, 0x01f4, true);
    ov.setUint32(w + 2, f4Size - 40, true);
    w += 6;
    cleanNo63Md.set(baseMd.subarray(16, f9Pos), w);
    w += f9Pos - 16;
    const no63F9 = w;
    ov.setUint16(w, 0x01f9, true);
    ov.setUint32(w + 2, bv.getUint32(f9Pos + 2, true) - 30, true);
    w += 6;
    const no63P70 = w;
    ov.setUint16(w, 0x1770, true);
    ov.setUint32(w + 2, bv.getUint32(p70 + 2, true) - 20, true);
    w += 6;
    const no63P71 = w;
    ov.setUint16(w, 0x1771, true);
    ov.setUint32(w + 2, bv.getUint32(p71 + 2, true) - 10, true);
    w += 6;
    cleanNo63Md.set(baseMd.subarray(p71 + 16), w);

    const no63Clean = rewriteVff(base, {
      mdFn: () => cleanNo63Md,
    });

    // 1. Clean no-0063 file dry-runs with zero fixes and zero unrepaired items.
    const dry = repair(no63Clean, { dryRun: true });
    expect(dry.written).toBe(false);
    expect(dry.repaired).toBe(false);
    expect(dry.fixes).toEqual([]);
    expect(dry.unrepaired).toEqual([]);

    // 2. Damaged copy: wrong container u32 sizes + cut ZIP directory + flipped integrity word.
    const dmgMd = cleanNo63Md.slice();
    const dv = new DataView(dmgMd.buffer);
    dv.setUint32(2, 12345, true);
    dv.setUint32(no63F9 + 2, 12345, true);
    dv.setUint32(no63P70 + 2, 12345, true);
    dv.setUint32(no63P71 + 2, 12345, true);
    const withBadSizes = rewriteVff(no63Clean, {
      mdFn: () => dmgMd,
      wordXor: 0x55,
    });
    const damaged = withBadSizes.subarray(0, findCdStart(withBadSizes));

    const res = repair(damaged);
    expect(res.written).toBe(true);
    expect(res.repaired).toBe(true);
    expect(res.unrepaired).toEqual([]);
    expect(res.data).not.toBeNull();
    expect(checkIntegrity(res.data!)).toBe(true);

    // Repaired model.dat matches original cleanNo63Md byte-for-byte (no 0063 invented).
    const repMd = readZip(res.data!, findSubarray(res.data!, ZIP_LOCAL)).find(
      (e) => e.name === 'model.dat'
    )!.data;
    expect(repMd).toEqual(cleanNo63Md);
    expectCleanModel(res.data!);
  });
});
