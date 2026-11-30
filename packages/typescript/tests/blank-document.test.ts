import { describe, it, expect } from 'vitest';
import * as crypto from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { parseSkp } from '../src/index';
import { buildBlankV17, SCAFFOLD_SHA256, VERSION_MAP_V17 } from '../src/blank-document';

const EXPECTED_BLANK_V17_SHA256 = '2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5';
const OLD_TEMPLATE_SHA256 = '809a1ab73a20a192ab13aaff197afb1c67d0e9352f6a353a9cd8030919f8a6c3';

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
  return out;
}

function extractHexByteTokens(text: string): Buffer {
  const bytes: number[] = [];
  const hexVal = (c: number): number => {
    if (c >= 0x30 && c <= 0x39) return c - 0x30;
    if (c >= 0x61 && c <= 0x66) return c - 0x61 + 10;
    if (c >= 0x41 && c <= 0x46) return c - 0x41 + 10;
    return -1;
  };
  for (let i = 0; i + 3 < text.length; i++) {
    if (text.charCodeAt(i) === 0x30 && (text.charCodeAt(i + 1) === 0x78 || text.charCodeAt(i + 1) === 0x58)) {
      const hi = hexVal(text.charCodeAt(i + 2));
      const lo = hexVal(text.charCodeAt(i + 3));
      const nextIsHex = i + 4 < text.length && hexVal(text.charCodeAt(i + 4)) >= 0;
      if (hi >= 0 && lo >= 0 && !nextIsHex) {
        bytes.push((hi << 4) | lo);
        i += 3;
      }
    }
  }
  return Buffer.from(bytes);
}

describe('Blank v17 document builder', () => {
  const srcDir = path.resolve(__dirname, '..', 'src');

  it('guards against .skp files or template bytes in src/ and pins canonical SHA-256', () => {
    const doc = buildBlankV17();
    expect(SCAFFOLD_SHA256).toBe(EXPECTED_BLANK_V17_SHA256);
    expect(doc.data.length).toBe(6068);
    const digest = crypto.createHash('sha256').update(doc.data).digest('hex');
    expect(digest).toBe(EXPECTED_BLANK_V17_SHA256);
    expect(doc.modelGuidOffset).toBe(52);
    expect(doc.pidCounterOffset).toBe(1987);
    expect(doc.nextPid).toBe(6);
    expect(doc.noScaleMaskOffset).toBe(2008);
    expect(doc.scaffoldNextSlot).toBe(11);
    expect(VERSION_MAP_V17.length).toBe(58);
    expect(fs.existsSync(path.join(__dirname, 'fixtures', 'blank_v17.skp'))).toBe(false);

    const classicMagic = Buffer.concat([
      Buffer.from([0xff, 0xfe, 0xff, 0x0e]),
      Buffer.from('SketchUp Model', 'utf16le'),
    ]);
    const magicHex = classicMagic.toString('hex');
    const magicB64 = classicMagic.toString('base64').replace(/=+$/, '');
    const oldGuids = [
      '3093d39a-aa69-4e29-8d53-15cbfe3d94b0',
      '94fee66b-2dce-4b79-ada7-4be56f9266a2',
      '667aac7a-d15a-409d-9d21-24ffa8045e61',
      '6169a8d0-443c-472d-99a4-667d1adfa836',
      '44c8534e-0277-4692-bba9-5827bba7e261',
    ];

    const files = collectFiles(srcDir);
    expect(files.length).toBeGreaterThan(0);

    for (const file of files) {
      expect(path.extname(file).toLowerCase()).not.toBe('.skp');
      const raw = fs.readFileSync(file);
      expect(crypto.createHash('sha256').update(raw).digest('hex')).not.toBe(OLD_TEMPLATE_SHA256);
      expect(raw.indexOf(classicMagic)).toBe(-1);

      const text = raw.toString('utf8');
      const compact = text.replace(/[\s"']+/g, '');
      expect(compact.toLowerCase().includes(magicHex)).toBe(false);
      expect(compact.includes(magicB64)).toBe(false);
      expect(/[0-9a-fA-F]{128,}/.test(text)).toBe(false);
      expect(/[A-Za-z0-9+/]{128,}={0,2}/.test(text)).toBe(false);
      expect(extractHexByteTokens(text).indexOf(classicMagic.subarray(0, 16))).toBe(-1);

      const decRuns = text.match(/(?:\b\d{1,3}\s*,\s*){16,}\b\d{1,3}\b/g) ?? [];
      for (const run of decRuns) {
        const nums = run.split(',').map((t) => parseInt(t.trim(), 10) & 0xff);
        expect(Buffer.from(nums).indexOf(classicMagic.subarray(0, 16))).toBe(-1);
      }

      for (const g of oldGuids) {
        expect(text.toLowerCase().includes(g)).toBe(false);
      }
      expect(text.includes('Boulder')).toBe(false);
    }
  });

  it('reads back cleanly in the classic reader', () => {
    const doc = buildBlankV17();
    const view = new DataView(doc.data.buffer, doc.data.byteOffset, doc.data.byteLength);
    let pos = 0;
    const readUtf16 = (): string => {
      expect(doc.data[pos]).toBe(0xff);
      expect(doc.data[pos + 1]).toBe(0xfe);
      expect(doc.data[pos + 2]).toBe(0xff);
      const n = doc.data[pos + 3];
      pos += 4;
      let s = '';
      for (let i = 0; i < n; i++) {
        s += String.fromCharCode(view.getUint16(pos + i * 2, true));
      }
      pos += n * 2;
      return s;
    };

    expect(readUtf16()).toBe('SketchUp Model');
    expect(readUtf16()).toBe('{17.0.1}');
    pos += 16; // model GUID
    expect(readUtf16()).toBe('');
    expect(view.getUint32(pos, true)).toBe(946684800);
    pos += 4;
    expect(view.getUint16(pos, true)).toBe(0xffff);
    expect(view.getUint16(pos + 2, true)).toBe(0);
    const vmapNameLen = view.getUint16(pos + 4, true);
    pos += 6;
    expect(Buffer.from(doc.data.subarray(pos, pos + vmapNameLen)).toString('ascii')).toBe('CVersionMap');
    pos += vmapNameLen;

    const parsedVmap: Array<readonly [string, number]> = [];
    for (;;) {
      const cls = readUtf16();
      if (cls === 'End-Of-Version-Map') break;
      const schema = view.getUint32(pos, true);
      pos += 4;
      parsedVmap.push([cls, schema]);
    }
    expect(parsedVmap).toEqual(VERSION_MAP_V17);

    const ab = doc.data.buffer.slice(doc.data.byteOffset, doc.data.byteOffset + doc.data.byteLength) as ArrayBuffer;
    const model = parseSkp(ab);
    expect(model.version).toBe('{17.0.1}');
    expect(model.layers.map((l) => l.name)).toEqual(['Layer0']);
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
    expect(model.attributeDictionaries).toEqual({});
  });
});
