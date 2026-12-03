import { describe, it, expect } from 'vitest';
import { execSync } from 'child_process';
import * as crypto from 'crypto';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as zlib from 'zlib';
import {
  buildBlankVff,
  buildPlainPng,
  checkIntegrity,
  parseSkp,
} from '../src/index';
import { crc32Bytes, readZip, verifyIntegrity } from '../src/vff-writer/archive';
import { parseRecords } from '../src/vff-writer/tlv';
import { META_CONTAINERS, T_META, T_META_GUID } from '../src/vff-writer/template';

const PKG_DIR = path.resolve(__dirname, '..');
const SRC_DIR = path.join(PKG_DIR, 'src');
const FIXTURES_DIR = path.join(__dirname, 'fixtures');

// Pinned SHA-256 digests matching Python's test_blank_document_vff.py byte-for-byte.
const EXPECTED_BLANK_VFF_CANONICAL_SHA256 =
  '4b59a714e863714e5479c9d848cbfc7241f05814f5f6f20e259cfd4653393429';
const EXPECTED_HEADER_SHA256 =
  '87cc740c7e54bb4991a97bb89c61d8454c158c5991e2e3a8e45d70cf868bcf10';
const EXPECTED_META_DAT_SHA256 =
  'b3a7e8753545c35eaa53fd7d62f1272b41f78345bb1dcdec7eb97d6261dcb1c4';
const EXPECTED_LAYER0_MATERIAL_XML_SHA256 =
  'cf284f189af03d937ac35d845c4e9560ccdb8417845ef70ac76f379026ad9a14';
const EXPECTED_STYLE_XML_SHA256 =
  'c296a302f6875fcbeb360511df1e7e89ae808af7401d83c5392cc123a281ab08';
const EXPECTED_THUMBNAIL_PNG_SHA256 =
  '482a18eb975091b28cb560e4db17862c876cc7234ae8b67d1600799b00277d97';
const EXPECTED_MODEL_DAT_SHA256 =
  'd19d8734da4f9b8d2b40689aa1ad00b6b4d03b742926d931103628aefb291e56';

const OLD_TEMPLATE_DIGESTS = new Set([
  '795c5cb831a0474d633cf7db2022177678347e767e115bf5a4ee361167eb306c',
  'e045c77085990b26630f534b4cce87720dd75b24a95f6beed7476aa485f754b4',
  '07bed0ef57d1138a48c4af94a053c636a395bf1836a855bacc7c847286449bff',
  '31fe57e93a665dde711f14ea338d4dec6201b6694984bb488630e7084ffed3ac',
  '278b40862cfb556a6534900f9325f5fab7bc3f0b43c711ee8c66783c42039ca5',
]);

const OLD_TEMPLATE_GUIDS = [
  'ccc9e7ac-a198-46ae-b942-b609057c057e',
  '89cb0288-1dbb-432d-a638-fcd642799541',
];

const SKP_MAGIC = Buffer.concat([
  Buffer.from([0xff, 0xfe, 0xff, 0x0e]),
  Buffer.from('SketchUp Model', 'utf16le'),
]);

const OLD_MODEL_DAT_PREFIX = Buffer.from('f4019c14000063000400000000000000', 'hex');

function sha256Hex(data: Uint8Array | Buffer): string {
  return crypto.createHash('sha256').update(data).digest('hex');
}

function collectFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectFiles(full));
    } else if (entry.isFile()) {
      out.push(full);
    }
  }
  return out.sort();
}

function extractHexByteTokens(text: string): Buffer {
  const bytes: number[] = [];
  const regex = /0x([0-9a-fA-F]{2})\b/g;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    bytes.push(parseInt(match[1], 16));
  }
  return Buffer.from(bytes);
}

function assertNoSkpOrVffTemplateBlobsInEntries(
  entries: ReadonlyArray<{ relPath: string; raw: Buffer }>,
  options: { checkLongBase64?: boolean } = {}
): void {
  const checkLongBase64 = options.checkLongBase64 ?? true;
  const skpFiles = entries
    .filter((e) => e.relPath.toLowerCase().endsWith('.skp'))
    .map((e) => e.relPath);
  if (skpFiles.length > 0) {
    throw new Error(`Unexpected .skp file(s): ${skpFiles.join(', ')}`);
  }

  const forbiddenPrefixes: Array<[string, Buffer]> = [
    ['VFF .skp header', SKP_MAGIC],
    ['old blank_vff model.dat', OLD_MODEL_DAT_PREFIX],
  ];
  const hexTokens = forbiddenPrefixes.map(([label, pref]) => [label, pref.toString('hex')] as const);
  const b64Tokens = forbiddenPrefixes.map(
    ([label, pref]) => [label, pref.toString('base64').replace(/=+$/, '')] as const
  );

  for (const { relPath, raw } of entries) {
    if (OLD_TEMPLATE_DIGESTS.has(sha256Hex(raw))) {
      throw new Error(`${relPath} matches a removed blank_vff template digest`);
    }
    for (const [label, pref] of forbiddenPrefixes) {
      if (raw.indexOf(pref) !== -1) {
        throw new Error(`${relPath} embeds raw ${label}`);
      }
    }

    const text = raw.toString('utf8');
    const compact = text.replace(/[\s"']+/g, '');
    const lowerCompact = compact.toLowerCase();
    for (const [label, htok] of hexTokens) {
      if (lowerCompact.includes(htok)) {
        throw new Error(`${relPath} embeds hex ${label}`);
      }
    }
    for (const [label, btok] of b64Tokens) {
      if (compact.includes(btok)) {
        throw new Error(`${relPath} embeds base64 ${label}`);
      }
    }
    if (/[0-9a-fA-F]{128,}/.test(text)) {
      throw new Error(`${relPath} contains a long hex byte blob`);
    }
    if (checkLongBase64 && /[A-Za-z0-9+/]{128,}={0,2}/.test(text)) {
      throw new Error(`${relPath} contains a long base64 blob`);
    }

    const hexBytes = extractHexByteTokens(text);
    for (const [label, pref] of forbiddenPrefixes) {
      if (hexBytes.indexOf(pref.subarray(0, 16)) !== -1) {
        throw new Error(`${relPath} embeds 0x.. byte array from ${label}`);
      }
    }

    const decRuns = text.match(/(?:\b\d{1,3}\s*,\s*){15,}\b\d{1,3}\b/g) ?? [];
    for (const grp of decRuns) {
      const nums = grp
        .split(',')
        .map((tok) => tok.trim())
        .filter((tok) => /^\d+$/.test(tok))
        .map((tok) => parseInt(tok, 10) & 0xff);
      const runBuf = Buffer.from(nums);
      for (const [label, pref] of forbiddenPrefixes) {
        if (runBuf.indexOf(pref.subarray(0, 16)) !== -1) {
          throw new Error(`${relPath} embeds decimal byte array from ${label}`);
        }
      }
    }

    const lowerText = text.toLowerCase();
    for (const guid of OLD_TEMPLATE_GUIDS) {
      if (lowerText.includes(guid)) {
        throw new Error(`${relPath} still references old template GUID ${guid}`);
      }
    }
  }
}

function assertNoSkpOrVffTemplateBlobs(srcRoot: string): void {
  if (fs.existsSync(path.join(srcRoot, '_scaffold'))) {
    throw new Error('Unexpected _scaffold directory under src/');
  }
  const entries = collectFiles(srcRoot).map((full) => ({
    relPath: path.relative(srcRoot, full).replace(/\\/g, '/'),
    raw: fs.readFileSync(full),
  }));
  assertNoSkpOrVffTemplateBlobsInEntries(entries);
}

/** Extract `{ relPath, raw }` entries from a standard gzipped POSIX ustar `.tgz` tarball. */
function unpackTarGz(tgzBytes: Buffer): Array<{ relPath: string; raw: Buffer }> {
  const tar = zlib.gunzipSync(tgzBytes);
  const out: Array<{ relPath: string; raw: Buffer }> = [];
  let offset = 0;
  let paxPathOverride: string | null = null;

  while (offset + 512 <= tar.length) {
    const header = tar.subarray(offset, offset + 512);
    let allZero = true;
    for (let i = 0; i < 512; i++) {
      if (header[i] !== 0) {
        allZero = false;
        break;
      }
    }
    if (allZero) break;

    const readCString = (start: number, len: number): string => {
      const slice = header.subarray(start, start + len);
      const nul = slice.indexOf(0);
      return (nul >= 0 ? slice.subarray(0, nul) : slice).toString('utf8');
    };

    const name = readCString(0, 100);
    const prefix = readCString(345, 155);
    const sizeOctal = readCString(124, 12).trim();
    const size = sizeOctal.length > 0 ? parseInt(sizeOctal, 8) : 0;
    const typeFlag = header[156];
    offset += 512;

    const content = Buffer.from(tar.subarray(offset, offset + size));
    offset += Math.ceil(size / 512) * 512;

    if (typeFlag === 0x78 /* 'x' PAX extended header */) {
      const paxText = content.toString('utf8');
      const m = /\bpath=([^\n]+)\n/.exec(paxText);
      if (m) paxPathOverride = m[1];
      continue;
    }

    const fullPath = paxPathOverride ?? (prefix ? `${prefix}/${name}` : name);
    paxPathOverride = null;
    if (typeFlag === 0 || typeFlag === 0x30 /* '0' regular file */) {
      out.push({ relPath: fullPath, raw: content });
    }
  }
  return out;
}

describe('Blank 2021+ VFF document builder and package guard', () => {
  it('guards against .skp files or template blobs in src/ and pins canonical SHA-256 digests', () => {
    expect(fs.existsSync(path.join(FIXTURES_DIR, 'blank_vff.skp'))).toBe(false);
    assertNoSkpOrVffTemplateBlobs(SRC_DIR);

    const vffWriterPaths = [
      path.join(SRC_DIR, 'blank-document-vff.ts'),
      path.join(SRC_DIR, 'create-vff.ts'),
      ...collectFiles(path.join(SRC_DIR, 'vff-writer')),
    ];
    for (const modPath of vffWriterPaths) {
      const modText = fs.readFileSync(modPath, 'utf8');
      for (const forbidden of [
        'Boulder',
        '[Simple Style]',
        'C:/Temp/vff/blank.skp',
        'SketchUp Client',
      ]) {
        expect(modText.includes(forbidden)).toBe(false);
      }
    }

    const doc = buildBlankVff();
    expect(verifyIntegrity(doc.data)).toBe(true);
    expect(checkIntegrity(doc.data)).toBe(true);
    expect(doc.zipOffset).toBe(69);
    expect(doc.headerVffOffset).toBe(56);
    expect(doc.integrityWordOffset).toBe(65);
    expect(Buffer.from(doc.data.subarray(0, 69))).toEqual(Buffer.from(doc.header));

    const unzipped = readZip(doc.data, doc.zipOffset);
    const canonical = crypto.createHash('sha256');
    canonical.update(doc.header);
    for (const entry of unzipped) {
      const metaHeader = Buffer.alloc(6);
      metaHeader.writeUInt16LE(entry.flag, 0);
      metaHeader.writeUInt32LE(entry.data.length, 2);
      canonical.update(Buffer.from(entry.name, 'utf8'));
      canonical.update(Buffer.from([0x00]));
      canonical.update(metaHeader);
      canonical.update(entry.data);
    }
    expect(canonical.digest('hex')).toBe(EXPECTED_BLANK_VFF_CANONICAL_SHA256);

    expect(doc.header.length).toBe(69);
    expect(sha256Hex(doc.header)).toBe(EXPECTED_HEADER_SHA256);
    expect(doc.metaDat.length).toBe(311);
    expect(sha256Hex(doc.metaDat)).toBe(EXPECTED_META_DAT_SHA256);
    expect(doc.layer0MaterialXml.length).toBe(995);
    expect(sha256Hex(doc.layer0MaterialXml)).toBe(EXPECTED_LAYER0_MATERIAL_XML_SHA256);
    expect(doc.styleXml.length).toBe(5217);
    expect(sha256Hex(doc.styleXml)).toBe(EXPECTED_STYLE_XML_SHA256);
    expect(doc.thumbnailPng.length).toBe(70);
    expect(sha256Hex(doc.thumbnailPng)).toBe(EXPECTED_THUMBNAIL_PNG_SHA256);
    expect(doc.modelDat.length).toBe(4721);
    expect(sha256Hex(doc.modelDat)).toBe(EXPECTED_MODEL_DAT_SHA256);

    expect(unzipped.map((e) => e.name)).toEqual([
      'meta/model_thumbnail.png',
      'meta/preview_thumbnail.png',
      'meta/meta.dat',
      'materials/Layer_Layer0/material.xml',
      'styles/OpenSKP Default/style.xml',
      'styles/OpenSKP Default_1/style.xml',
      'model.dat',
    ]);
    const builtEntries = new Map(unzipped.map((e) => [e.name, e.data]));
    expect(Buffer.from(builtEntries.get('meta/meta.dat')!)).toEqual(Buffer.from(doc.metaDat));
    expect(Buffer.from(builtEntries.get('materials/Layer_Layer0/material.xml')!)).toEqual(
      Buffer.from(doc.layer0MaterialXml)
    );
    expect(Buffer.from(builtEntries.get('styles/OpenSKP Default/style.xml')!)).toEqual(
      Buffer.from(doc.styleXml)
    );
    expect(Buffer.from(builtEntries.get('styles/OpenSKP Default_1/style.xml')!)).toEqual(
      Buffer.from(doc.styleXml)
    );
    expect(Buffer.from(builtEntries.get('model.dat')!)).toEqual(Buffer.from(doc.modelDat));
  });

  it('verifies npm pack tarball contains no .skp file and no raw, base64, or hex copy of one', () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-pack-guard-'));
    try {
      const stdout = execSync(
        `npm pack --ignore-scripts --pack-destination "${tmpDir}"`,
        {
          cwd: PKG_DIR,
          encoding: 'utf8',
          stdio: ['ignore', 'pipe', 'ignore'],
        }
      );
      const tgzName = stdout
        .trim()
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter((line) => line.endsWith('.tgz'))
        .pop();
      expect(tgzName).toBeDefined();
      const tgzPath = path.join(tmpDir, tgzName!);
      const entries = unpackTarGz(fs.readFileSync(tgzPath));
      expect(entries.length).toBeGreaterThan(0);
      expect(entries.some((e) => e.relPath === 'package/dist/index.js')).toBe(true);
      expect(entries.some((e) => e.relPath === 'package/dist/index.mjs')).toBe(true);
      // Bundled JS identifiers can legitimately have >128 [A-Za-z0-9+/] chars only if minified,
      // while all .skp files, raw/hex/base64 .skp headers, byte arrays, and old digests/GUIDs are forbidden.
      assertNoSkpOrVffTemplateBlobsInEntries(entries, { checkLongBase64: false });

      // Also check classic .skp magic in raw/hex/base64 across all packed files (redundant with SKP_MAGIC, explicit here).
      const classicHex = SKP_MAGIC.toString('hex');
      const classicB64 = SKP_MAGIC.toString('base64').replace(/=+$/, '');
      for (const entry of entries) {
        expect(entry.relPath.toLowerCase().endsWith('.skp')).toBe(false);
        expect(entry.raw.indexOf(SKP_MAGIC)).toBe(-1);
        const compact = entry.raw.toString('utf8').replace(/[\s"']+/g, '');
        expect(compact.toLowerCase().includes(classicHex)).toBe(false);
        expect(compact.includes(classicB64)).toBe(false);
      }
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('produces valid 70-byte 1x1 RGBA PNG thumbnails with verified CRC and scanline', () => {
    const doc = buildBlankVff();
    const builtEntries = new Map(readZip(doc.data, doc.zipOffset).map((e) => [e.name, e]));
    const png = buildPlainPng();
    expect(Buffer.from(doc.thumbnailPng)).toEqual(Buffer.from(png));

    for (const thumbName of ['meta/model_thumbnail.png', 'meta/preview_thumbnail.png']) {
      const builtThumb = Buffer.from(builtEntries.get(thumbName)!.data);
      expect(builtThumb).toEqual(Buffer.from(png));
      expect(OLD_TEMPLATE_DIGESTS.has(sha256Hex(builtThumb))).toBe(false);
      expect(builtThumb.length).toBe(70);
      expect(builtThumb.subarray(0, 8)).toEqual(
        Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
      );

      let pos = 8;
      const chunks: Array<[string, Buffer]> = [];
      while (pos < builtThumb.length) {
        const clen = builtThumb.readUInt32BE(pos);
        const ctype = builtThumb.subarray(pos + 4, pos + 8);
        const cbody = builtThumb.subarray(pos + 8, pos + 8 + clen);
        const ccrc = builtThumb.readUInt32BE(pos + 8 + clen);
        const computedCrc = crc32Bytes(Buffer.concat([ctype, cbody]));
        expect(computedCrc).toBe(ccrc);
        chunks.push([ctype.toString('ascii'), cbody]);
        pos += 12 + clen;
      }
      expect(chunks.map(([t]) => t)).toEqual(['IHDR', 'IDAT', 'IEND']);
      const ihdr = chunks[0][1];
      expect(ihdr.readUInt32BE(0)).toBe(1);
      expect(ihdr.readUInt32BE(4)).toBe(1);
      expect(Array.from(ihdr.subarray(8, 13))).toEqual([8, 6, 0, 0, 0]);
      const rawScanline = zlib.inflateSync(chunks[1][1]);
      expect(rawScanline).toEqual(Buffer.from([0x00, 0xff, 0xff, 0xff, 0x00]));
    }
  });

  it('reads back cleanly in parseSkp() with clean metadata and sequential entity IDs', () => {
    const doc = buildBlankVff();
    const model = parseSkp(doc.data);
    expect(model.version).toBe('{25.0.571}');
    expect(model.units).toBe('Inches');
    expect(model.layers.map((lay) => lay.name)).toEqual(['Layer0']);
    expect(model.layers[0].hidden).toBe(false);
    expect(model.layers[0].color).toEqual({ r: 120, g: 120, b: 120 });
    expect(model.materials).toEqual([]);
    expect(model.definitions.size).toBe(0);
    expect(model.root.faces).toEqual([]);
    expect(model.root.edges).toEqual([]);
    expect(model.root.vertices).toEqual([]);
    expect(model.root.instances).toEqual([]);
    expect(model.pages).toEqual([]);
    expect(model.unreadRootEntities).toBe(0);
    expect(model.faceFrontColor).toEqual([242, 242, 242]);
    expect(model.faceBackColor).toEqual([148, 166, 184]);
    expect(model.colorByTag).toBe(false);
    expect(model.styles.length).toBe(2);
    expect(new Set(model.styles.map((s) => s.name))).toEqual(new Set(['OpenSKP Default']));
    expect(model.attributeDictionaries).toEqual({});

    expect(doc.initialNextId).toBe(17);
    expect(doc.defaultLayerId).toBe(1);
    expect(doc.defaultLayerMaterialId).toBe(2);
    expect(doc.defaultFontId).toBe(3);
    expect(doc.defaultStyleId).toBe(4);
    expect(doc.lineStyleIds.map(([, pid]) => pid)).toEqual([
      5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16,
    ]);

    // Verify clean meta/meta.dat GUID and absence of saved-path/client-app strings.
    const metaRoot = parseRecords(doc.metaDat, META_CONTAINERS)[0];
    expect(metaRoot.tag).toBe(T_META);
    const guidPayload = metaRoot.child(T_META_GUID)!.payload;
    expect(guidPayload.length).toBe(16);
    const winOrder = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
    const hex = winOrder.map((idx) => guidPayload[idx].toString(16).padStart(2, '0')).join('');
    const formattedGuid = `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    expect(formattedGuid).toBe('47a410a7-cea2-539e-8be9-a61d34f0bda9');
  });

  it('detects every violation class in negative guard tests', () => {
    const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-vff-guard-'));
    try {
      const clean = path.join(tmpBase, 'clean');
      fs.mkdirSync(clean, { recursive: true });
      fs.writeFileSync(path.join(clean, 'ok.ts'), 'export const X = 1;\n', 'utf8');
      expect(() => assertNoSkpOrVffTemplateBlobs(clean)).not.toThrow();

      // 1. Stray .skp file
      const caseSkp = path.join(tmpBase, 'case_skp');
      fs.mkdirSync(caseSkp, { recursive: true });
      fs.writeFileSync(path.join(caseSkp, 'stray.skp'), Buffer.from('dummy'));
      expect(() => assertNoSkpOrVffTemplateBlobs(caseSkp)).toThrow(/Unexpected \.skp/);

      // 2. Raw model.dat prefix bytes
      const caseRaw = path.join(tmpBase, 'case_raw');
      fs.mkdirSync(caseRaw, { recursive: true });
      fs.writeFileSync(
        path.join(caseRaw, 'blob.bin'),
        Buffer.concat([OLD_MODEL_DAT_PREFIX, Buffer.alloc(32)])
      );
      expect(() => assertNoSkpOrVffTemplateBlobs(caseRaw)).toThrow(
        /embeds raw old blank_vff model\.dat/
      );

      // 3. Hex string of VFF .skp header
      const caseHex = path.join(tmpBase, 'case_hex');
      fs.mkdirSync(caseHex, { recursive: true });
      fs.writeFileSync(
        path.join(caseHex, 'hexblob.ts'),
        `export const DATA = "${SKP_MAGIC.toString('hex')}";\n`,
        'utf8'
      );
      expect(() => assertNoSkpOrVffTemplateBlobs(caseHex)).toThrow(/embeds hex VFF \.skp header/);

      // 4. Base64 string of VFF .skp header
      const caseB64 = path.join(tmpBase, 'case_b64');
      fs.mkdirSync(caseB64, { recursive: true });
      fs.writeFileSync(
        path.join(caseB64, 'b64blob.ts'),
        `export const DATA = "${SKP_MAGIC.toString('base64')}";\n`,
        'utf8'
      );
      expect(() => assertNoSkpOrVffTemplateBlobs(caseB64)).toThrow(
        /embeds base64 VFF \.skp header/
      );

      // 5. 0x.. byte-literal array of old model.dat prefix
      const caseArr = path.join(tmpBase, 'case_arr');
      fs.mkdirSync(caseArr, { recursive: true });
      const arrStr = Array.from(OLD_MODEL_DAT_PREFIX)
        .map((b) => `0x${b.toString(16).padStart(2, '0').toUpperCase()}`)
        .join(', ');
      fs.writeFileSync(path.join(caseArr, 'arrblob.ts'), `const DATA = [${arrStr}];\n`, 'utf8');
      expect(() => assertNoSkpOrVffTemplateBlobs(caseArr)).toThrow(
        /embeds 0x\.\. byte array from old blank_vff model\.dat/
      );

      // 6. Decimal byte-literal array of VFF .skp header
      const caseDec = path.join(tmpBase, 'case_dec');
      fs.mkdirSync(caseDec, { recursive: true });
      const decStr = Array.from(SKP_MAGIC).join(', ');
      fs.writeFileSync(path.join(caseDec, 'decblob.ts'), `const DATA = [${decStr}];\n`, 'utf8');
      expect(() => assertNoSkpOrVffTemplateBlobs(caseDec)).toThrow(
        /embeds decimal byte array from VFF \.skp header/
      );

      // 7. Old template GUID string
      const caseGuid = path.join(tmpBase, 'case_guid');
      fs.mkdirSync(caseGuid, { recursive: true });
      fs.writeFileSync(
        path.join(caseGuid, 'guid.ts'),
        `const GUID = "${OLD_TEMPLATE_GUIDS[0]}";\n`,
        'utf8'
      );
      expect(() => assertNoSkpOrVffTemplateBlobs(caseGuid)).toThrow(
        /still references old template GUID/
      );
    } finally {
      fs.rmSync(tmpBase, { recursive: true, force: true });
    }
  });
});
