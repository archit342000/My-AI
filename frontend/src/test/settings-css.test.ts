import { describe, expect, it } from 'vitest';
import { readSrc } from './source-scan';

/** The settings sheet in one string, with its comments left out. */
const css = readSrc('styles/ds/settings.css').replace(/\/\*[\s\S]*?\*\//g, '');

/** The text between the braces of the first block that starts with `head`. */
function block(head: string): string {
  const start = css.indexOf(head);
  if (start < 0) return '';
  let depth = 0;
  for (let i = css.indexOf('{', start); i < css.length; i += 1) {
    if (css[i] === '{') depth += 1;
    if (css[i] === '}' && --depth === 0) return css.slice(css.indexOf('{', start) + 1, i);
  }
  return '';
}

describe('settings.css', () => {
  it('dims nothing with opacity (rule book 7.1): the sheet has no opacity at all', () => {
    expect(css).not.toMatch(/\bopacity\s*:/);
  });

  it('has no rules for a row of tabs on a phone: it has a list of the parts instead', () => {
    const phone = block('@media (max-width: 599px)');
    expect(phone).toContain('.setpage');
    expect(phone).not.toContain('.set-nav');
  });
});
