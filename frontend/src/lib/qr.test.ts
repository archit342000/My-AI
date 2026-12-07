import { describe, expect, it } from 'vitest';
import { qrMatrix, qrPath } from './qr';

/** Characters one QR version holds in byte mode at error correction M (ISO/IEC 18004), versions 1 to 26. */
const BYTE_CAPACITY_M = [
  14, 26, 42, 62, 84, 106, 122, 152, 180, 213, 251, 287, 331, 362, 412, 450, 504, 560, 624, 666,
  711, 779, 857, 911, 997, 1059,
];

/** The version a text of this length needs, worked out from the table and not from the library. */
function versionFor(length: number): number {
  return BYTE_CAPACITY_M.findIndex((capacity) => capacity >= length) + 1;
}

const text = (n: number) => 'myai://pair?p='.padEnd(n, 'A');

/** Squares of the 7 by 7 finder pattern: dark ring, light ring, dark 3 by 3 centre. */
function isFinder(m: boolean[][], row: number, col: number): boolean {
  for (let r = 0; r < 7; r++)
    for (let c = 0; c < 7; c++) {
      const edge = r === 0 || r === 6 || c === 0 || c === 6;
      const centre = r >= 2 && r <= 4 && c >= 2 && c <= 4;
      if (Boolean(m[row + r]?.[col + c]) !== (edge || centre)) return false;
    }
  return true;
}

describe('qrMatrix', () => {
  it('puts the finder squares at three corners and not the fourth', () => {
    const m = qrMatrix('hello');
    const n = m.length;
    expect(isFinder(m, 0, 0)).toBe(true);
    expect(isFinder(m, 0, n - 7)).toBe(true);
    expect(isFinder(m, n - 7, 0)).toBe(true);
    expect(isFinder(m, n - 7, n - 7)).toBe(false);
  });

  it.each([450, 455, 510, 1000])(
    'encodes %i characters at the version the capacity table gives',
    (n) => {
      const m = qrMatrix(text(n));
      expect(m.length).toBe(4 * versionFor(n) + 17);
      expect(m.every((row) => row.length === m.length)).toBe(true);
    },
  );

  it('refuses an empty string and throws a plain error past capacity', () => {
    expect(() => qrMatrix('')).toThrow('Nothing to encode.');
    expect(() => qrMatrix('A'.repeat(3000))).toThrow('too long');
  });
});

describe('qrPath', () => {
  it('is the same for the same text and differs for another', () => {
    expect(qrPath('myai://pair?p=abc')).toEqual(qrPath('myai://pair?p=abc'));
    expect(qrPath('myai://pair?p=abc').d).not.toBe(qrPath('myai://pair?p=abd').d);
  });

  it('adds the quiet zone to the size and offsets the squares by it', () => {
    const m = qrMatrix('hello');
    const { size, d } = qrPath('hello', 4);
    expect(size).toBe(m.length + 8);
    // The first dark square of the first row is the corner of the top-left finder, at the quiet offset.
    expect(d.startsWith('M4 4h')).toBe(true);
    expect(qrPath('hello', 0).size).toBe(m.length);
  });

  it('draws exactly the dark squares: the area of its rectangles equals the dark count', () => {
    const m = qrMatrix(text(120));
    const dark = m.flat().filter(Boolean).length;
    const runs = [...qrPath(text(120)).d.matchAll(/h(\d+)v1/g)].reduce(
      (sum, r) => sum + Number(r[1]),
      0,
    );
    expect(runs).toBe(dark);
  });
});
