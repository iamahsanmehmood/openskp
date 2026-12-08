import { describe, expect, it } from 'vitest';
import {
  SkpFile,
  buildPlainPng,
  checkIntegrity,
  create,
  createVff,
  purge,
  repair,
} from '../src/index';
import { ZIP_LOCAL, findSubarray } from '../src/vff-writer/archive';
// @ts-expect-error -- plain ESM module loaded directly by the browser web viewer
import {
  CHECK_CLEAN_MAX_BYTES,
  analyzeSkpForClean,
  cleanedFilename,
  runClientPurge,
  runClientRepair,
} from '../../../examples/web-viewer/check-clean.js';

function buildHealthyCleanModel(): Uint8Array {
  const b = createVff();
  const mat = b.addMaterial('WallPaint', [200, 195, 190, 255]);
  b.addFace(
    [
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ],
    { material: mat }
  );
  return b.toBytes();
}

function buildBloatedModel(): Uint8Array {
  const b = createVff();
  const usedLayer = b.addLayer('Used');
  b.addLayer('UnusedLayer');
  const usedMat = b.addMaterial('UsedRed', [200, 50, 50, 255]);
  const unusedMat = b.addTextureMaterialBytes(
    'UnusedBrick',
    buildPlainPng(2, 2, [150, 80, 60, 255]),
    { appliedWidth: 12, appliedHeight: 12, filename: 'unused.png' }
  );
  b.addFace(
    [
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ],
    { material: usedMat, layer: usedLayer }
  );
  const unusedDef = b.addComponentDefinition('SparePart');
  unusedDef.addFace(
    [
      [0, 0, 0],
      [4, 0, 0],
      [4, 4, 0],
      [0, 4, 0],
    ],
    { material: unusedMat }
  );
  unusedDef.close();
  return b.toBytes();
}

function cutDirectory(raw: Uint8Array): Uint8Array {
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const zipAt = findSubarray(raw, ZIP_LOCAL);
  for (let p = raw.length - 22; p >= zipAt; p--) {
    if (view.getUint32(p, true) === 0x06054b50) {
      return raw.subarray(0, zipAt + view.getUint32(p + 16, true));
    }
  }
  throw new Error('EOCD not found');
}

describe('web viewer Check & Clean (#828)', () => {
  const api = { purge, repair };

  it('reports fine for a clean writer-built 2021+ model', () => {
    const clean = buildHealthyCleanModel();
    const res = analyzeSkpForClean(clean, 'clean.skp', api);
    expect(res.status).toBe('fine');
    expect(res.verdict).toBe('Fine');
    expect(res.canRepair).toBe(false);
    expect(res.canPurge).toBe(false);
  });

  it('detects unused data on a bloated writer model and purges it in-browser', () => {
    const bloated = buildBloatedModel();
    const snap = bloated.slice();
    const check = analyzeSkpForClean(bloated, 'bloated.skp', api);
    expect(check.status).toBe('purge-recommended');
    expect(check.canRepair).toBe(false);
    expect(check.canPurge).toBe(true);
    expect(check.purgePreview.definitionsRemoved).toBe(1);
    expect(check.purgePreview.tagsRemoved).toBe(1);

    const { data, downloadName, result } = runClientPurge(bloated, 'bloated.skp', api);
    expect(bloated).toEqual(snap);
    expect(downloadName).toBe('bloated_purged.skp');
    expect(result.definitionsRemoved).toBe(1);
    expect(checkIntegrity(data)).toBe(true);

    // Re-checking the purged file reports fine!
    const after = analyzeSkpForClean(data, downloadName, api);
    expect(after.status).toBe('fine');
    expect(after.canPurge).toBe(false);
  });

  it('detects a cut-directory damaged copy, repairs it, and lets the user purge afterward', () => {
    const bloated = buildBloatedModel();
    const damaged = cutDirectory(bloated);

    const check = analyzeSkpForClean(damaged, 'broken.skp', api);
    expect(check.status).toBe('needs-repair');
    expect(check.canRepair).toBe(true);
    expect(check.canPurge).toBe(false);
    expect(check.repairPreview.fixes.length).toBeGreaterThanOrEqual(1);

    const { data, downloadName } = runClientRepair(damaged, 'broken.skp', api);
    expect(downloadName).toBe('broken_repaired.skp');
    expect(checkIntegrity(data)).toBe(true);
    expect(SkpFile.fromBuffer(data).parse().root.faces.length).toBe(1);

    // After repair, unused bloat is immediately purgeable!
    const postRepair = analyzeSkpForClean(data, downloadName, api);
    expect(postRepair.status).toBe('purge-recommended');
    expect(postRepair.canRepair).toBe(false);
    expect(postRepair.canPurge).toBe(true);
  });

  it('reports unrepairable damage cleanly without offering Repair', () => {
    const base = buildHealthyCleanModel();
    // Cut off before model.dat ends (halfway through file)
    const cutMd = base.subarray(0, Math.floor(base.length * 0.75));
    const check = analyzeSkpForClean(cutMd, 'truncated.skp', api);
    expect(check.status).toBe('unrepairable');
    expect(check.canRepair).toBe(false);
    expect(check.repairPreview.unrepaired.length).toBeGreaterThan(0);
    expect(() => runClientRepair(cutMd, 'truncated.skp', api)).toThrow();
  });

  it('enforces the 50 MiB browser size limit and handles pre-2021 classic files cleanly', () => {
    const bigBuf = new Uint8Array(CHECK_CLEAN_MAX_BYTES + 1);
    const bigRes = analyzeSkpForClean(bigBuf, 'huge.skp', api);
    expect(bigRes.status).toBe('too-large');
    expect(bigRes.canRepair).toBe(false);
    expect(bigRes.canPurge).toBe(false);
    expect(bigRes.cliHint).toContain('openskp purge');
    expect(() => runClientPurge(bigBuf, 'huge.skp', api)).toThrow(/browser limit/i);

    const classic = create();
    classic.addFace([
      [0, 0, 0],
      [1, 0, 0],
      [1, 1, 0],
      [0, 1, 0],
    ]);
    const classicRes = analyzeSkpForClean(classic.toBytes(), 'old2017.skp', api);
    expect(classicRes.status).toBe('unsupported-version');
    expect(classicRes.canRepair).toBe(false);
    expect(classicRes.canPurge).toBe(false);
    expect(cleanedFilename('My Model.SKP', 'purged')).toBe('My Model_purged.skp');
  });
});
