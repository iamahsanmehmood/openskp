import { describe, expect, it, vi } from 'vitest';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import {
  PurgeCheck,
  SkpFile,
  SkpParseError,
  buildPlainPng,
  checkIntegrity,
  create,
  createVff,
  formatPurgeResult,
  purge,
  purgeCheck,
  purgeCheckFile,
  purgeFile,
} from '../src/index';
import { _purgeScanners } from '../src/purge';
import { main as cliMain } from '../src/cli';
import { ZIP_LOCAL, ZipEntry, buildSkp, entriesOf, findSubarray } from '../src/vff-writer/archive';

function stripContainerSizeWords(vffBytes: Uint8Array): Uint8Array {
  const zipAt = findSubarray(vffBytes, ZIP_LOCAL);
  expect(zipAt).toBeGreaterThan(0);
  const header = vffBytes.subarray(0, zipAt);
  const entries = entriesOf(vffBytes);
  const mdEntry = entries.find((e) => e.name === 'model.dat')!;
  const md = mdEntry.data;
  const view = new DataView(md.buffer, md.byteOffset, md.byteLength);

  // Locate the four 10-byte 0063 records on F401, F901, 7017, 7117.
  expect(view.getUint16(0, true)).toBe(0x01f4);
  expect(view.getUint16(6, true)).toBe(0x0063);
  const f4Size = view.getUint32(2, true);
  let pos = 16;
  let f9Pos = -1;
  while (pos + 6 <= md.length) {
    const t = view.getUint16(pos, true);
    const sz = view.getUint32(pos + 2, true);
    if (t === 0x01f9) {
      f9Pos = pos;
      break;
    }
    pos += 6 + sz;
  }
  expect(f9Pos).toBeGreaterThan(0);
  const p70 = f9Pos + 16;
  const p71 = p70 + 16;
  expect(view.getUint16(f9Pos + 6, true)).toBe(0x0063);
  expect(view.getUint16(p70, true)).toBe(0x1770);
  expect(view.getUint16(p70 + 6, true)).toBe(0x0063);
  expect(view.getUint16(p71, true)).toBe(0x1771);
  expect(view.getUint16(p71 + 6, true)).toBe(0x0063);

  const f9Size = view.getUint32(f9Pos + 2, true);
  const w70Size = view.getUint32(p70 + 2, true);
  const l71Size = view.getUint32(p71 + 2, true);

  // Strip the 10-byte 0063 record after each of F401, F901, 7017, 7117 and shrink sizes.
  const out = new Uint8Array(md.length - 40);
  const ov = new DataView(out.buffer);
  let w = 0;
  ov.setUint16(w, 0x01f4, true);
  ov.setUint32(w + 2, f4Size - 40, true);
  w += 6;
  const beforeF9 = md.subarray(16, f9Pos);
  out.set(beforeF9, w);
  w += beforeF9.length;
  ov.setUint16(w, 0x01f9, true);
  ov.setUint32(w + 2, f9Size - 30, true);
  w += 6;
  ov.setUint16(w, 0x1770, true);
  ov.setUint32(w + 2, w70Size - 20, true);
  w += 6;
  ov.setUint16(w, 0x1771, true);
  ov.setUint32(w + 2, l71Size - 10, true);
  w += 6;
  const rest = md.subarray(p71 + 16);
  out.set(rest, w);
  expect(w + rest.length).toBe(out.length);

  const rebuilt = entries.map((e) =>
    e.name === 'model.dat' ? new ZipEntry(e.name, out, e.flag, e.internalAttr) : e
  );
  return buildSkp(header, rebuilt);
}

function buildModelWithUnused(): Uint8Array {
  const b = createVff();
  const usedTag = b.addLayer('UsedTag');
  const unusedTag = b.addLayer('UnusedTag');
  const defOnlyTag = b.addLayer('OnlyInUnusedDef');

  const usedMat = b.addTextureMaterialBytes('UsedBrick', buildPlainPng(2, 2, [200, 60, 40, 255]), {
    appliedWidth: 12,
    appliedHeight: 12,
    filename: 'used.png',
  });
  const unusedMat = b.addTextureMaterialBytes('UnusedTile', buildPlainPng(2, 2, [30, 120, 200, 255]), {
    appliedWidth: 10,
    appliedHeight: 10,
    filename: 'unused.png',
  });
  const usedPaint = b.addMaterial('UsedBlue', [40, 80, 220, 255]);
  const unusedPaint = b.addMaterial('UnusedGreen', [20, 180, 50, 255]);

  b.addFace(
    [
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ],
    { material: usedMat, layer: usedTag }
  );

  // Used nested hierarchy: OuterUsed -> InnerUsed
  const innerUsed = b.addComponentDefinition('InnerUsed');
  innerUsed.addFace(
    [
      [0, 0, 0],
      [2, 0, 0],
      [2, 2, 0],
      [0, 2, 0],
    ],
    { material: usedPaint }
  );
  innerUsed.close();

  const outerUsed = b.addComponentDefinition('OuterUsed');
  outerUsed.addInstance(innerUsed, { translation: [1, 1, 0] });
  outerUsed.close();
  b.addInstance(outerUsed, { translation: [20, 0, 0], layer: usedTag });

  // Unused nested hierarchy: OuterUnused -> InnerUnused (using unusedMat, unusedPaint, defOnlyTag)
  const innerUnused = b.addComponentDefinition('InnerUnused');
  innerUnused.addFace(
    [
      [0, 0, 0],
      [3, 0, 0],
      [3, 3, 0],
      [0, 3, 0],
    ],
    { material: unusedMat, layer: defOnlyTag }
  );
  innerUnused.close();

  const outerUnused = b.addComponentDefinition('OuterUnused');
  outerUnused.addFace(
    [
      [0, 0, 0],
      [5, 0, 0],
      [5, 5, 0],
      [0, 5, 0],
    ],
    { material: unusedPaint }
  );
  outerUnused.addInstance(innerUnused, { translation: [2, 0, 0] });
  outerUnused.close();

  // Hide the unused tag in a scene to ensure scene hidden-tag lists are cleaned too.
  b.addScene('Main', [0, -50, 20], [10, 5, 0], {
    hiddenLayers: [unusedTag],
  });

  return b.toBytes();
}

describe('purge (TypeScript)', () => {
  it('removes unused definitions, materials, and tags while preserving visible geometry and integrity', () => {
    const raw = buildModelWithUnused();
    const copyBefore = raw.slice();

    const preview = purge(raw, { dryRun: true });
    expect(preview.data).toBeNull();
    expect(preview.written).toBe(false);
    expect(preview.definitionsBefore).toBe(4);
    expect(preview.definitionsRemoved).toBe(2);
    expect(preview.materialsRemoved).toBeGreaterThanOrEqual(1);
    expect(preview.tagsRemoved).toBe(2); // UnusedTag + OnlyInUnusedDef
    expect(preview.modelDataBytesAfter).toBeLessThan(preview.modelDataBytesBefore);

    const res = purge(raw);
    expect(raw).toEqual(copyBefore); // never mutates input buffer
    expect(res.written).toBe(true);
    expect(res.data).not.toBeNull();
    expect(res.outputBytes).toBe(res.data!.length);
    expect(res.definitionsRemoved).toBe(preview.definitionsRemoved);
    expect(res.materialsRemoved).toBe(preview.materialsRemoved);
    expect(res.tagsRemoved).toBe(preview.tagsRemoved);
    expect(res.archiveEntriesRemoved).toBe(preview.archiveEntriesRemoved);
    expect(res.modelDataBytesAfter).toBe(preview.modelDataBytesAfter);

    // Integrity word matches the purged archive.
    expect(checkIntegrity(res.data!)).toBe(true);

    // Parsed model has only the kept definitions, materials, and tags.
    const beforeModel = SkpFile.fromBuffer(raw).parse();
    const afterModel = SkpFile.fromBuffer(res.data!).parse();
    expect(afterModel.definitions.size).toBe(2);
    expect(Array.from(afterModel.definitions.values()).map((d) => d.name).sort()).toEqual([
      'InnerUsed',
      'OuterUsed',
    ]);
    expect(afterModel.layers.map((l) => l.name)).toContain('Layer0');
    expect(afterModel.layers.map((l) => l.name)).toContain('UsedTag');
    expect(afterModel.layers.map((l) => l.name)).not.toContain('UnusedTag');
    expect(afterModel.layers.map((l) => l.name)).not.toContain('OnlyInUnusedDef');

    // Visible scene geometry is unchanged.
    const beforeScene = SkpFile.fromBuffer(raw).buildScene();
    const afterScene = SkpFile.fromBuffer(res.data!).buildScene();
    expect(afterScene.triangleCount).toBe(beforeScene.triangleCount);
    expect(afterScene.vertexCount).toBe(beforeScene.vertexCount);
    expect(afterModel.pages.length).toBe(beforeModel.pages.length);

    // Re-purging is a no-op on counts.
    const second = purge(res.data!, { dryRun: true });
    expect(second.definitionsRemoved).toBe(0);
    expect(second.materialsRemoved).toBe(0);
    expect(second.tagsRemoved).toBe(0);
    expect(second.stylesRemoved).toBe(0);
    expect(second.archiveEntriesRemoved).toBe(0);
  });

  it('refuses pre-2021 classic files and damaged archives', () => {
    const classic = create();
    classic.addFace([
      [0, 0, 0],
      [1, 0, 0],
      [1, 1, 0],
      [0, 1, 0],
    ]);
    expect(() => purge(classic.toBytes())).toThrow(/SketchUp 2021/i);

    const vff = buildModelWithUnused();
    const truncated = vff.subarray(0, vff.length - 200);
    expect(() => purge(truncated)).toThrow(/cannot purge/i);
  });

  it('preserves geometry and integrity across real 2021+ test fixtures', () => {
    const fixturesDir = path.resolve(__dirname, 'fixtures');
    const candidates = [
      'Untitled.skp',
      'material_folder_names_2025.skp',
      'vff_2025_styles.skp',
    ].filter((name) => fs.existsSync(path.join(fixturesDir, name)));

    for (const name of candidates) {
      const raw = new Uint8Array(fs.readFileSync(path.join(fixturesDir, name)));
      const res = purge(raw);
      expect(res.data).not.toBeNull();
      expect(checkIntegrity(res.data!)).toBe(true);
      const beforeScene = SkpFile.fromBuffer(raw).buildScene();
      const afterScene = SkpFile.fromBuffer(res.data!).buildScene();
      expect(afterScene.triangleCount).toBe(beforeScene.triangleCount);
    }
  });

  it('supports purgeFile, refuses same-file overwrite, and runs via CLI', () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-ts-purge-'));
    try {
      const src = path.join(tmpDir, 'in.skp');
      const dst = path.join(tmpDir, 'out.skp');
      fs.writeFileSync(src, buildModelWithUnused());

      expect(() => purgeFile(src, src)).toThrow(/overwrite/i);

      const dry = purgeFile(src, null, { dryRun: true });
      expect(dry.written).toBe(false);
      expect(dry.definitionsRemoved).toBe(2);
      expect(formatPurgeResult(dry, { inputPath: src })).toContain('not written (dry run)');

      const written = purgeFile(src, dst);
      expect(written.written).toBe(true);
      expect(fs.existsSync(dst)).toBe(true);
      expect(checkIntegrity(new Uint8Array(fs.readFileSync(dst)))).toBe(true);

      // CLI dry-run + write + error cases
      const logs: string[] = [];
      const errs: string[] = [];
      const origLog = console.log;
      const origErr = console.error;
      console.log = (...a: unknown[]) => logs.push(a.join(' '));
      console.error = (...a: unknown[]) => errs.push(a.join(' '));
      try {
        expect(cliMain(['purge', src])).toBe(1);
        expect(errs.join('\n')).toContain('--dry-run');

        logs.length = 0;
        expect(cliMain(['purge', src, '--dry-run', '--json'])).toBe(0);
        const parsed = JSON.parse(logs.join('\n'));
        expect(parsed.written).toBe(false);
        expect(parsed.definitionsRemoved).toBe(2);

        const cliOut = path.join(tmpDir, 'cli_out.skp');
        logs.length = 0;
        expect(cliMain(['purge', src, cliOut])).toBe(0);
        expect(logs.join('\n')).toContain('Definitions:');
        expect(fs.existsSync(cliOut)).toBe(true);
      } finally {
        console.log = origLog;
        console.error = origErr;
      }
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('purges SketchUp 2021.0/2021.1 VFF files that have no 0063 container size words', () => {
    const with63 = buildModelWithUnused();
    const no63 = stripContainerSizeWords(with63);

    // Confirm stripped fixture starts F401 <u32> 0A02 (no 0063) like SketchUp 2021.0/2021.1.
    const inMd = entriesOf(no63).find((e) => e.name === 'model.dat')!.data;
    const inView = new DataView(inMd.buffer, inMd.byteOffset, inMd.byteLength);
    expect(inView.getUint16(0, true)).toBe(0x01f4);
    expect(inView.getUint16(6, true)).not.toBe(0x0063);

    const refRes = purge(with63);
    const preview = purge(no63, { dryRun: true });
    expect(preview.definitionsRemoved).toBe(refRes.definitionsRemoved);
    expect(preview.materialsRemoved).toBe(refRes.materialsRemoved);
    expect(preview.tagsRemoved).toBe(refRes.tagsRemoved);
    expect(preview.modelDataBytesAfter).toBe(refRes.modelDataBytesAfter - 40);

    const res = purge(no63);
    expect(res.written).toBe(true);
    expect(res.data).not.toBeNull();
    expect(checkIntegrity(res.data!)).toBe(true);

    // Output preserves the no-0063 container layout (never invents 0063 records).
    const outMd = entriesOf(res.data!).find((e) => e.name === 'model.dat')!.data;
    const outView = new DataView(outMd.buffer, outMd.byteOffset, outMd.byteLength);
    expect(outView.getUint16(0, true)).toBe(0x01f4);
    expect(outView.getUint16(6, true)).not.toBe(0x0063);
    expect(outMd.length).toBe(refRes.modelDataBytesAfter - 40);

    // Scene geometry matches original and re-purging is a no-op.
    const beforeScene = SkpFile.fromBuffer(no63).buildScene();
    const afterScene = SkpFile.fromBuffer(res.data!).buildScene();
    expect(afterScene.triangleCount).toBe(beforeScene.triangleCount);
    expect(afterScene.vertexCount).toBe(beforeScene.vertexCount);
    expect(purge(res.data!, { dryRun: true }).definitionsRemoved).toBe(0);
  });

  it('strips entity IDs belonging to removed definitions from scene 714B hidden-entities lists', () => {
    const b = createVff();
    const kept = b.addComponentDefinition('KeptDef');
    kept.addFace([
      [0, 0, 0],
      [4, 0, 0],
      [4, 4, 0],
      [0, 4, 0],
    ]);
    kept.close();
    const unused = b.addComponentDefinition('UnusedDef');
    unused.addFace([
      [0, 0, 0],
      [2, 0, 0],
      [2, 2, 0],
      [0, 2, 0],
    ]);
    unused.close();
    b.addInstance(kept, { translation: [0, 0, 0] });
    b.addScene('Plan', [0, -30, 20], [0, 0, 0]);
    const base = b.toBytes();

    const parsed = SkpFile.fromBuffer(base).parse();
    const keptDef = Array.from(parsed.definitions.values()).find((d) => d.name === 'KeptDef')!;
    const unusedDef = Array.from(parsed.definitions.values()).find((d) => d.name === 'UnusedDef')!;
    const keptEntId = keptDef.faces[0].id;
    const unusedEntId = unusedDef.faces[0].id;

    const encodeIdRun = (eid: number): Uint8Array => {
      const bytes: number[] = [];
      let v = BigInt(eid);
      do {
        bytes.push(Number(v & 0xffn));
        v >>= 8n;
      } while (v > 0n);
      return new Uint8Array([bytes.length, ...bytes]);
    };
    const packTlv = (tag: number, body: Uint8Array): Uint8Array => {
      const buf = new Uint8Array(6 + body.length);
      const dv = new DataView(buf.buffer);
      dv.setUint16(0, tag, true);
      dv.setUint32(2, body.length, true);
      buf.set(body, 6);
      return buf;
    };
    const concat = (chunks: Uint8Array[]): Uint8Array => {
      const total = chunks.reduce((s, c) => s + c.length, 0);
      const out = new Uint8Array(total);
      let off = 0;
      for (const c of chunks) {
        out.set(c, off);
        off += c.length;
      }
      return out;
    };
    const splitChildren = (buf: Uint8Array): Array<{ tag: number; body: Uint8Array }> => {
      const out: Array<{ tag: number; body: Uint8Array }> = [];
      const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
      let pos = 0;
      while (pos + 6 <= buf.length) {
        const tag = dv.getUint16(pos, true);
        const sz = dv.getUint32(pos + 2, true);
        out.push({ tag, body: buf.subarray(pos + 6, pos + 6 + sz) });
        pos += 6 + sz;
      }
      return out;
    };

    const hiddenBlob = concat([encodeIdRun(keptEntId), encodeIdRun(unusedEntId)]);
    const entries = entriesOf(base);
    const md = entries.find((e) => e.name === 'model.dat')!.data;
    const dv = new DataView(md.buffer, md.byteOffset, md.byteLength);
    const parts: Uint8Array[] = [md.subarray(0, 16)];
    let pos = 16;
    while (pos + 6 <= md.length) {
      const tag = dv.getUint16(pos, true);
      const sz = dv.getUint32(pos + 2, true);
      let body = md.subarray(pos + 6, pos + 6 + sz);
      if (tag === 0x0207) {
        const top = splitChildren(body);
        const d60 = splitChildren(top[0].body).map((c) => {
          if (c.tag !== 0x6d61) return packTlv(c.tag, c.body);
          const scenes = splitChildren(c.body).map((sc) => {
            const fields = splitChildren(sc.body);
            let replaced = false;
            const newFields = fields.map((f) => {
              if (f.tag === 0x714b) {
                replaced = true;
                return packTlv(f.tag, hiddenBlob);
              }
              return packTlv(f.tag, f.body);
            });
            if (!replaced) newFields.push(packTlv(0x714b, hiddenBlob));
            return packTlv(sc.tag, concat(newFields));
          });
          return packTlv(c.tag, concat(scenes));
        });
        body = packTlv(top[0].tag, concat(d60));
      }
      parts.push(packTlv(tag, body));
      pos += 6 + sz;
    }
    const patchedMd = concat(parts);
    new DataView(patchedMd.buffer).setUint32(2, patchedMd.length - 6, true);

    const zipAt = findSubarray(base, ZIP_LOCAL);
    const header = base.subarray(0, zipAt);
    const with714b = buildSkp(
      header,
      entries.map((e) =>
        e.name === 'model.dat' ? new ZipEntry(e.name, patchedMd, e.flag, e.internalAttr) : e
      )
    );

    const before = SkpFile.fromBuffer(with714b).parse();
    expect(before.pages[0].hiddenEntityIds).toEqual([keptEntId, unusedEntId]);

    const res = purge(with714b);
    expect(res.written).toBe(true);
    expect(res.definitionsRemoved).toBe(1);
    expect(checkIntegrity(res.data!)).toBe(true);

    const after = SkpFile.fromBuffer(res.data!).parse();
    expect(after.pages[0].hiddenEntityIds).toEqual([keptEntId]);
  });
});

function buildCleanModel(): Uint8Array {
  const b = createVff();
  const inner = b.addComponentDefinition('InnerUsed');
  inner.addFace([
    [0, 0, 0],
    [2, 0, 0],
    [2, 2, 0],
    [0, 2, 0],
  ]);
  inner.close();
  const outer = b.addComponentDefinition('OuterUsed');
  outer.addInstance(inner, { translation: [1, 1, 0] });
  outer.close();
  b.addInstance(outer, { translation: [20, 0, 0] });
  return b.toBytes();
}

describe('purgeCheck (TypeScript)', () => {
  it('finds the same unused definitions as a dry run without mutating input', () => {
    const raw = buildModelWithUnused();
    const copyBefore = raw.slice();

    const check = purgeCheck(raw);
    const dry = purge(raw, { dryRun: true });
    const mdLen = entriesOf(raw).find((e) => e.name === 'model.dat')!.data.length;

    expect(check).toBeInstanceOf(PurgeCheck);
    expect(check.inputPath).toBeNull();
    expect(check.definitions).toBe(dry.definitionsBefore);
    expect(check.unusedDefinitions).toBe(dry.definitionsRemoved);
    expect(check.unusedDefinitionBytes).toBe(dry.definitionBytesRemoved);
    expect(check.modelDataBytes).toBe(dry.modelDataBytesBefore);
    expect(check.modelDataBytes).toBe(mdLen);
    expect([check.definitions, check.unusedDefinitions]).toEqual([4, 2]);
    expect(check.unusedShare).toBe(check.unusedDefinitionBytes / mdLen);
    expect(check.worthPurging(check.unusedShare / 2)).toBe(true);
    expect(check.worthPurging(check.unusedShare)).toBe(false);
    expect(JSON.parse(JSON.stringify(check))).toEqual({
      inputPath: null,
      modelDataBytes: mdLen,
      definitions: 4,
      unusedDefinitions: 2,
      unusedDefinitionBytes: check.unusedDefinitionBytes,
      unusedShare: check.unusedShare,
    });
    expect(raw).toEqual(copyBefore);
  });

  it('reports zero unused share on a model with nothing unused', () => {
    const raw = buildCleanModel();
    const check = purgeCheck(raw);
    const dry = purge(raw, { dryRun: true });

    expect(check.definitions).toBe(dry.definitionsBefore);
    expect(check.unusedDefinitions).toBe(0);
    expect(check.unusedDefinitionBytes).toBe(0);
    expect(check.modelDataBytes).toBe(dry.modelDataBytesBefore);
    expect(check.unusedShare).toBe(0);
    expect(check.worthPurging(0)).toBe(false);
  });

  it('matches purge dry-run across all repository fixtures and rejects pre-2021 files', () => {
    const fixturesDir = path.resolve(__dirname, 'fixtures');
    const files = fs
      .readdirSync(fixturesDir)
      .filter((name) => name.endsWith('.skp'))
      .sort();

    let checkedVff = 0;
    let rejectedClassic = 0;
    for (const name of files) {
      const fullPath = path.join(fixturesDir, name);
      const raw = new Uint8Array(fs.readFileSync(fullPath));
      let dry;
      try {
        dry = purge(raw, { dryRun: true });
      } catch (err) {
        if (err instanceof SkpParseError) {
          expect(() => purgeCheck(raw)).toThrow(SkpParseError);
          continue;
        }
        expect((err as Error).message).toMatch(/does not support older files yet/i);
        expect(() => purgeCheck(raw)).toThrow(/does not support older files yet/i);
        expect(() => purgeCheckFile(fullPath)).toThrow(/does not support older files yet/i);
        rejectedClassic++;
        continue;
      }

      const check = purgeCheck(raw);
      expect(check.definitions).toBe(dry.definitionsBefore);
      expect(check.unusedDefinitions).toBe(dry.definitionsRemoved);
      expect(check.unusedDefinitionBytes).toBe(dry.definitionBytesRemoved);
      expect(check.modelDataBytes).toBe(dry.modelDataBytesBefore);

      const fileCheck = purgeCheckFile(fullPath);
      expect(fileCheck.inputPath).toBe(fullPath);
      expect(fileCheck.definitions).toBe(check.definitions);
      expect(fileCheck.unusedDefinitions).toBe(check.unusedDefinitions);
      expect(fileCheck.unusedDefinitionBytes).toBe(check.unusedDefinitionBytes);
      expect(fileCheck.modelDataBytes).toBe(check.modelDataBytes);
      checkedVff++;
    }

    expect(checkedVff).toBeGreaterThan(0);
    expect(rejectedClassic).toBeGreaterThan(0);
  });

  it('scans only for definition references and skips materials, layers, and thumbnails', () => {
    const raw = buildModelWithUnused();
    const kinds: string[] = [];
    const origScanRefs = _purgeScanners.scanRefs;
    const scanRefsSpy = vi.spyOn(_purgeScanners, 'scanRefs').mockImplementation((buf, kind) => {
      kinds.push(kind);
      return origScanRefs(buf, kind);
    });
    const thumbSpy = vi.spyOn(_purgeScanners, 'scanThumbnailRefs').mockImplementation(() => {
      throw new Error('purgeCheck should not scan thumbnail refs');
    });
    const cc32Spy = vi.spyOn(_purgeScanners, 'scanCc32Strings').mockImplementation(() => {
      throw new Error('purgeCheck should not scan material folder strings');
    });

    try {
      const check = purgeCheck(raw);
      expect(check.unusedDefinitions).toBe(2);
      expect(new Set(kinds)).toEqual(new Set(['def']));
      expect(thumbSpy).not.toHaveBeenCalled();
      expect(cc32Spy).not.toHaveBeenCalled();
    } finally {
      scanRefsSpy.mockRestore();
      thumbSpy.mockRestore();
      cc32Spy.mockRestore();
    }
  });

  it('supports purgeCheckFile without modifying the input or writing extra files', () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-ts-purge-check-'));
    try {
      const src = path.join(tmpDir, 'bloated.skp');
      const raw = buildModelWithUnused();
      fs.writeFileSync(src, raw);

      const check = purgeCheckFile(src);
      expect(check).toBeInstanceOf(PurgeCheck);
      expect(check.inputPath).toBe(src);
      expect(check.definitions).toBe(4);
      expect(check.unusedDefinitions).toBe(2);
      expect(JSON.parse(JSON.stringify(check)).inputPath).toBe(src);
      expect(new Uint8Array(fs.readFileSync(src))).toEqual(raw);
      expect(fs.readdirSync(tmpDir)).toEqual(['bloated.skp']);
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('supports SketchUp 2021.0/2021.1 VFF files without 0063 container size words', () => {
    const no63 = stripContainerSizeWords(buildModelWithUnused());
    const check = purgeCheck(no63);
    const dry = purge(no63, { dryRun: true });
    expect(check.definitions).toBe(dry.definitionsBefore);
    expect(check.unusedDefinitions).toBe(dry.definitionsRemoved);
    expect(check.unusedDefinitionBytes).toBe(dry.definitionBytesRemoved);
    expect(check.modelDataBytes).toBe(dry.modelDataBytesBefore);
  });

  it('refuses older classic files, truncated archives, and bad model.dat checksums', () => {
    const classic = create();
    classic.addFace([
      [0, 0, 0],
      [1, 0, 0],
      [1, 1, 0],
      [0, 1, 0],
    ]);
    expect(() => purgeCheck(classic.toBytes())).toThrow(/does not support older files yet/i);

    const vff = buildModelWithUnused();
    const truncated = vff.subarray(0, vff.length - 200);
    expect(() => purgeCheck(truncated)).toThrow(SkpParseError);

    // Corrupt model.dat's CRC-32 in the ZIP central directory.
    const badCrc = vff.slice();
    const view = new DataView(badCrc.buffer);
    let eocdPos = -1;
    for (let p = badCrc.length - 22; p >= 0; p--) {
      if (view.getUint32(p, true) === 0x06054b50) {
        eocdPos = p;
        break;
      }
    }
    expect(eocdPos).toBeGreaterThan(0);
    const zipAt = findSubarray(badCrc, ZIP_LOCAL);
    const cdOffset = view.getUint32(eocdPos + 16, true);
    let cdPos = zipAt + cdOffset;
    if (cdPos + 4 > badCrc.length || view.getUint32(cdPos, true) !== 0x02014b50) {
      cdPos = cdOffset;
    }
    let flipped = false;
    const count = view.getUint16(eocdPos + 10, true);
    for (let i = 0; i < count; i++) {
      const nlen = view.getUint16(cdPos + 28, true);
      const xlen = view.getUint16(cdPos + 30, true);
      const clen = view.getUint16(cdPos + 32, true);
      const name = new TextDecoder().decode(badCrc.subarray(cdPos + 46, cdPos + 46 + nlen));
      if (name === 'model.dat') {
        view.setUint32(cdPos + 16, (view.getUint32(cdPos + 16, true) ^ 0x01) >>> 0, true);
        flipped = true;
        break;
      }
      cdPos += 46 + nlen + xlen + clen;
    }
    expect(flipped).toBe(true);
    expect(() => purgeCheck(badCrc)).toThrow(/CRC mismatch/i);
  });
});
