/**
 * QR codes drawn as data, not markup. The encoder (`qrcode-generator`) only makes the grid of dark and
 * light squares; the picture is one SVG path built here, so no HTML string is ever injected.
 */
import qrcode from 'qrcode-generator';

/** The squares of a code, `true` for dark: `matrix[row][column]`. Error correction M, byte mode, smallest version that fits. */
export function qrMatrix(text: string): boolean[][] {
  if (text === '') throw new Error('Nothing to encode.');
  const code = qrcode(0, 'M');
  code.addData(text, 'Byte');
  try {
    code.make();
  } catch {
    throw new Error('That text is too long for a QR code.');
  }
  const size = code.getModuleCount();
  return Array.from({ length: size }, (_, row) =>
    Array.from({ length: size }, (_, col) => code.isDark(row, col)),
  );
}

export type QrPath = {
  /** Side of the square picture in squares, quiet zone included: the SVG `viewBox` is `0 0 size size`. */
  size: number;
  /** One path: a rectangle for each run of dark squares in a row. */
  d: string;
};

/** The code for `text` as a single SVG path with a blank border of `quiet` squares (the standard asks for 4). */
export function qrPath(text: string, quiet = 4): QrPath {
  const matrix = qrMatrix(text);
  const parts: string[] = [];
  matrix.forEach((cells, row) => {
    let col = 0;
    while (col < cells.length) {
      if (!cells[col]) {
        col += 1;
        continue;
      }
      const start = col;
      while (col < cells.length && cells[col]) col += 1;
      parts.push(`M${start + quiet} ${row + quiet}h${col - start}v1h-${col - start}z`);
    }
  });
  return { size: matrix.length + quiet * 2, d: parts.join('') };
}
