/**
 * Pure client-side "Check and clean" analysis & actions for the OpenSKP web
 * viewer (issue #828). Everything runs in the browser on local bytes; nothing
 * is ever uploaded.
 *
 * Kept DOM-free so both `viewer.js` and the automated test suite run the exact
 * same logic.
 */

/** Browser-safe limit for in-tab check/purge/repair (50 MiB). */
export const CHECK_CLEAN_MAX_BYTES = 50 * 1024 * 1024;

const VFF_TRAILER_PREFIX = [0x56, 0x46, 0x46, 0x08, 0x00, 0x01, 0x00];
const ZIP_LOCAL = [0x50, 0x4b, 0x03, 0x04];

export function formatBytes(bytes) {
  if (bytes == null || !Number.isFinite(bytes)) return '-';
  const units = ['B', 'KiB', 'MiB', 'GiB'];
  let value = Math.max(0, bytes);
  for (const unit of units) {
    if (value < 1024 || unit === units[units.length - 1]) {
      return unit === 'B' ? `${Math.round(value)} B` : `${value.toFixed(1)} ${unit}`;
    }
    value /= 1024;
  }
  return `${bytes} B`;
}

function findBytes(haystack, needle, maxEnd) {
  const limit = Math.min(haystack.length, maxEnd) - needle.length;
  outer: for (let i = 0; i <= limit; i++) {
    for (let j = 0; j < needle.length; j++) {
      if (haystack[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  return -1;
}

export function isVff2021Plus(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.length < 32) return false;
  return (
    findBytes(bytes, VFF_TRAILER_PREFIX, 4096) >= 0 &&
    findBytes(bytes, ZIP_LOCAL, 4096) >= 0
  );
}

export function cleanedFilename(filename, suffix) {
  const base = (filename || 'model.skp').replace(/\.skp$/i, '');
  return `${base}_${suffix}.skp`;
}

/**
 * Inspect raw `.skp` bytes using `repair(..., { dryRun: true })` and
 * `purge(..., { dryRun: true })` without mutating the input bytes.
 */
export function analyzeSkpForClean(input, filename, api) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  const name = filename || 'model.skp';

  if (bytes.byteLength > CHECK_CLEAN_MAX_BYTES) {
    return {
      filename: name,
      inputBytes: bytes.byteLength,
      status: 'too-large',
      verdict: 'Too large for browser',
      verdictKind: 'warn',
      message:
        `This file is ${formatBytes(bytes.byteLength)}, above the ${formatBytes(CHECK_CLEAN_MAX_BYTES)} browser limit. ` +
        'For larger files (including models over 4 GiB), run openskp purge or openskp repair from the command line.',
      cliHint: `openskp purge "${name}" "${cleanedFilename(name, 'purged')}"`,
      canRepair: false,
      canPurge: false,
      repairPreview: null,
      purgePreview: null,
      purgeError: null,
    };
  }

  if (!isVff2021Plus(bytes)) {
    return {
      filename: name,
      inputBytes: bytes.byteLength,
      status: 'unsupported-version',
      verdict: 'Pre-2021 format (read-only)',
      verdictKind: 'neutral',
      message:
        'Check & Clean currently supports SketchUp 2021+ (VFF) files. ' +
        'Older classic .skp files can still be viewed and exported in this viewer.',
      cliHint: null,
      canRepair: false,
      canPurge: false,
      repairPreview: null,
      purgePreview: null,
      purgeError: null,
    };
  }

  const repairPreview = api.repair(bytes, { dryRun: true });
  let purgePreview = null;
  let purgeError = null;
  try {
    purgePreview = api.purge(bytes, { dryRun: true });
  } catch (err) {
    purgeError = err instanceof Error ? err.message : String(err);
  }

  const hasRepairFixes = repairPreview.fixes.length > 0;
  const hasUnrepaired = repairPreview.unrepaired.length > 0;
  const canRepair = hasRepairFixes;

  const purgeRemovableCount = purgePreview
    ? purgePreview.definitionsRemoved +
      purgePreview.materialsRemoved +
      purgePreview.tagsRemoved +
      purgePreview.tagFoldersRemoved +
      purgePreview.stylesRemoved +
      purgePreview.archiveEntriesRemoved
    : 0;
  const modelBytesSaved = purgePreview
    ? Math.max(0, purgePreview.modelDataBytesBefore - purgePreview.modelDataBytesAfter)
    : 0;
  const canPurge = purgePreview !== null && (purgeRemovableCount > 0 || modelBytesSaved > 0);

  let status = 'fine';
  let verdict = 'Fine';
  let verdictKind = 'ok';
  let message = 'No archive or container damage detected, and no unused items to purge.';

  if (hasRepairFixes) {
    status = 'needs-repair';
    verdict = 'Needs repair';
    verdictKind = 'error';
    message = hasUnrepaired
      ? `Found ${repairPreview.fixes.length} repairable issue(s) and ${repairPreview.unrepaired.length} issue(s) that cannot be repaired automatically.`
      : `Found ${repairPreview.fixes.length} repairable issue(s). Press Repair & Download to rebuild a clean copy.`;
  } else if (hasUnrepaired) {
    status = 'unrepairable';
    verdict = 'Needs repair (not automatic)';
    verdictKind = 'error';
    message =
      'Damage was detected that cannot be repaired safely without guessing. ' +
      'Review the unrepaired details below.';
  } else if (canPurge) {
    status = 'purge-recommended';
    verdict =
      modelBytesSaved > 0
        ? `Purge saves ${formatBytes(modelBytesSaved)} of model data`
        : `Purge removes ${purgeRemovableCount} unused item(s)`;
    verdictKind = 'warn';
    message =
      'The file structure is healthy, and unused definitions, materials, tags, folders, or styles can be removed.';
  }

  return {
    filename: name,
    inputBytes: bytes.byteLength,
    status,
    verdict,
    verdictKind,
    message,
    cliHint: null,
    canRepair,
    canPurge,
    modelBytesSaved,
    purgeRemovableCount,
    repairPreview,
    purgePreview,
    purgeError,
  };
}

/** Run client-side repair and return the repaired bytes + download filename. */
export function runClientRepair(input, filename, api) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  if (bytes.byteLength > CHECK_CLEAN_MAX_BYTES) {
    throw new Error(`File exceeds the ${formatBytes(CHECK_CLEAN_MAX_BYTES)} browser limit; use openskp repair on the command line.`);
  }
  const result = api.repair(bytes, { dryRun: false });
  if (!result.written || !result.data) {
    throw new Error(
      result.unrepaired[0] ||
        result.notes[0] ||
        'File could not be repaired safely.'
    );
  }
  return {
    result,
    data: result.data,
    downloadName: cleanedFilename(filename, 'repaired'),
  };
}

/** Run client-side purge and return the purged bytes + download filename. */
export function runClientPurge(input, filename, api) {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  if (bytes.byteLength > CHECK_CLEAN_MAX_BYTES) {
    throw new Error(`File exceeds the ${formatBytes(CHECK_CLEAN_MAX_BYTES)} browser limit; use openskp purge on the command line.`);
  }
  const result = api.purge(bytes, { dryRun: false });
  if (!result.written || !result.data) {
    throw new Error('Purge did not produce output bytes.');
  }
  return {
    result,
    data: result.data,
    downloadName: cleanedFilename(filename, 'purged'),
  };
}
