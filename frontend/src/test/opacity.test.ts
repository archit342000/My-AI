import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

// Nothing is dimmed with opacity (rule book 3.3 and the hand-off): an off control keeps a solid
// look. `opacity: 0` and `opacity: 1` are how a thing appears and goes away; anything between is a
// dimmed control or a pulse, so it is listed here with its reason, and nothing else may add one.

const SHEETS = resolve(__dirname, '../styles/ds');

/** Sheet, the exact line, and why a partial opacity is a movement and not a dimmed control. */
const MOVEMENTS: ReadonlyArray<{ sheet: string; line: string; why: string }> = [
  {
    sheet: 'logs.css',
    line: 'opacity: 0.45;',
    why: 'the log-wait keyframe, a pulse while waiting',
  },
];

describe('opacity in the app sheets', () => {
  it('has no value between 0 and 1 except the movements listed here', () => {
    const found: string[] = [];
    for (const name of readdirSync(SHEETS).filter((f) => f.endsWith('.css'))) {
      readFileSync(join(SHEETS, name), 'utf8')
        .split('\n')
        .forEach((text, i) => {
          for (const m of text.matchAll(/\bopacity:\s*([^;}]+)/g)) {
            const value = Number(m[1]);
            if (value === 0 || value === 1) continue;
            if (MOVEMENTS.some((x) => x.sheet === name && text.trim() === x.line)) continue;
            found.push(`${name}:${i + 1}: ${text.trim()}`);
          }
        });
    }
    expect(found).toEqual([]);
  });

  it('an off message action has the solid off look: the well and muted words', () => {
    const chat = readFileSync(join(SHEETS, 'chat.css'), 'utf8');
    const rule = /\.action-btn:disabled\s*\{([^}]*)\}/.exec(chat)?.[1] ?? '';
    expect(rule).toContain('background: var(--well)');
    expect(rule).toContain('color: var(--muted)');
    expect(rule).not.toContain('opacity');
  });

  it('lists only movements that are still there', () => {
    for (const { sheet, line } of MOVEMENTS) {
      expect(readFileSync(join(SHEETS, sheet), 'utf8')).toContain(line);
    }
  });
});
