import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

// Guards the rule that colours, corners, shadows, layers and speeds come only from the shared values
// (@archit342000/console-tokens, from the Console at Rest design system). The app's own sheets are
// checked, and so is the package's styles.css that the controls come from.

const SRC = resolve(__dirname, '..');
const DS = 'styles/ds';
/** Paths are read from src/, so the installed packages and index.html sit one level up. */
const TOKENS = '../node_modules/@archit342000/console-tokens/tokens.css';
const PACKAGE_STYLES = '../node_modules/@archit342000/console-react/dist/styles.css';
const PACKAGES = ['console-tokens', 'console-sphere', 'console-react'];

/** Variables set at run time with style.setProperty (or as an inline custom property), never declared in a sheet. */
const SET_FROM_SCRIPT = new Set([
  '--artifact-width',
  '--composer-h',
  '--fill',
  '--keyboard-offset',
  '--progress',
  '--sidebar-expanded-width',
  '--sidebar-width',
  // Read by the package's styles.css and set by its Sphere, which the app does not mount until MA-142.
  '--sphere-strength',
  '--stars-share',
  '--skel-w',
  '--skel-h',
]);

/**
 * Corner shapes that are not one of the four shared sizes, each with its reason. Small inner pieces
 * (8 and under) are allowed as a class below; anything else needs a line here.
 */
const CORNER_ONE_OFFS: Record<string, string> = {
  'console-react styles.css|12px 0 0 3px':
    'library 1.7.1: left half of a joined field (the control corner, split)',
  'console-react styles.css|0 12px 12px 0':
    'library 1.7.1: right half of a joined field (the control corner, split)',
  'chat.css|14px 14px 14px 3px': "the person's message bubble (reference: .msg-user)",
};

const HEX_COLOUR = /#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b/;
const RAW_COLOUR =
  /#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(/;

function read(path: string): string {
  return readFileSync(join(SRC, path), 'utf8');
}
const withoutComments = (text: string) => text.replace(/\/\*[\s\S]*?\*\//g, '');
const dsSheets = () => readdirSync(join(SRC, DS)).filter((name) => name.endsWith('.css'));
/** Every sheet the style checks cover: the app's own, then the package's controls and pieces. */
const PACKAGE_SHEET = 'console-react styles.css';
const checkedSheets = () => [
  ...dsSheets().map((name) => ({ name, css: read(`${DS}/${name}`) })),
  { name: PACKAGE_SHEET, css: read(PACKAGE_STYLES) },
];

function sourceFiles(dir: string, found: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) sourceFiles(path, found);
    else if (/\.tsx?$/.test(name) && !name.includes('.test.') && !name.includes('.generated.'))
      found.push(path);
  }
  return found;
}

/** Lines holding a hex colour, ignoring comments. */
function hexLines(text: string): string[] {
  return withoutComments(text)
    .split('\n')
    .filter((line) => !line.trim().startsWith('//') && HEX_COLOUR.test(line));
}

/** Every declaration of a property in a sheet, as its value (multi-line values joined). */
function declarations(css: string, property: string): string[] {
  const pattern = new RegExp(`(?:^|[;{\\s])${property}\\s*:\\s*([^;}]+)`, 'g');
  return [...withoutComments(css).matchAll(pattern)].map((m) =>
    (m[1] ?? '').replace(/\s+/g, ' ').trim(),
  );
}

/** A corner value made only of shared sizes, zero, a circle, or what the parent has. */
function sharedCorner(value: string): boolean {
  return /^(?:var\(--r-[a-z]+\)|0|50%|inherit|999px)$/.test(value);
}
/** A small inner piece: every corner 8 or under (chips inside a control, tiny marks). */
function innerCorner(value: string): boolean {
  const parts = value.split(' ');
  return parts.every((p) => /^\d+px$/.test(p) && Number.parseInt(p, 10) <= 8);
}

describe('design tokens', () => {
  it('the three Console at Rest packages are installed at one version, with the shared values', () => {
    const versions = PACKAGES.map((name) => {
      const pkg = JSON.parse(read(`../node_modules/@archit342000/${name}/package.json`)) as {
        version: string;
      };
      return pkg.version;
    });
    expect(new Set(versions).size, versions.join(', ')).toBe(1);
    expect(versions[0]).toMatch(/^\d+\.\d+\.\d+$/);
    expect(read(TOKENS)).toContain('--space-2');
  });

  it("loads the package's values, then its styles, before any of the app's own sheets", () => {
    const main = read('main.tsx');
    const tokens = main.indexOf("'@archit342000/console-tokens/tokens.css'");
    const styles = main.indexOf("'@archit342000/console-react/styles.css'");
    const firstOwn = main.indexOf("'./styles/ds/");
    expect(tokens).toBeGreaterThan(-1);
    expect(styles).toBeGreaterThan(tokens);
    expect(firstOwn).toBeGreaterThan(styles);
  });

  it('<html> carries console-app in the page itself, so it is there before first paint', () => {
    expect(read('../index.html')).toMatch(/<html\b[^>]*\bclass="[^"]*\bconsole-app\b/);
  });

  it("only the app's own sheets and the fonts are left: the shared sheets come from the package", () => {
    expect(readdirSync(join(SRC, 'styles')).sort()).toEqual(['ds', 'fonts.css']);
  });

  it('fonts.css contains no colour', () => {
    expect(hexLines(read('styles/fonts.css'))).toEqual([]);
  });

  it("the app's sheets (styles/ds) and the package's styles contain no raw colour: no hex, rgb(), hsl() or the like", () => {
    for (const { name, css } of checkedSheets()) {
      const lines = withoutComments(css)
        .split('\n')
        .filter((line) => RAW_COLOUR.test(line));
      expect(lines, name).toEqual([]);
    }
  });

  it('no source file contains a hex colour', () => {
    const offenders = sourceFiles(SRC)
      .filter((file) => hexLines(readFileSync(file, 'utf8')).length > 0)
      .map((file) => relative(SRC, file));
    expect(offenders, 'Use a shared value from tokens.css instead').toEqual([]);
  });

  it('the colour checks themselves catch a colour and ignore comments', () => {
    expect(hexLines("const c = '#0B6BCB';")).toHaveLength(1);
    expect(hexLines('a { color: #fff; }')).toHaveLength(1);
    expect(hexLines('/* #0B6BCB in a comment */\n// #fff too\nconst ok = 1;')).toEqual([]);
    expect(RAW_COLOUR.test('box-shadow: 0 1px 2px rgba(20, 25, 40, 0.14);')).toBe(true);
    expect(RAW_COLOUR.test('background: color-mix(in srgb, var(--fg) 8%, transparent);')).toBe(
      false,
    );
  });

  it('corners are one of the shared sizes, a small inner piece, or a listed one-off', () => {
    const offences: string[] = [];
    const used = new Set<string>();
    for (const { name, css } of checkedSheets()) {
      for (const value of declarations(css, 'border-radius')) {
        if (sharedCorner(value) || innerCorner(value)) continue;
        const key = `${name}|${value}`;
        if (key in CORNER_ONE_OFFS) used.add(key);
        else offences.push(key);
      }
    }
    expect(
      offences,
      'Use var(--r-sm|ctl|panel|sheet), or list the one-off with its reason',
    ).toEqual([]);
    // The list may only shrink: an entry nothing uses any more must go.
    expect(Object.keys(CORNER_ONE_OFFS).filter((key) => !used.has(key))).toEqual([]);
  });

  it('shadows come from the shared values (or are a ring drawn in a shared colour)', () => {
    for (const { name, css } of checkedSheets()) {
      const raw = declarations(css, 'box-shadow').filter(
        (value) => value !== 'none' && !value.includes('var(--'),
      );
      expect(raw, name).toEqual([]);
    }
  });

  it('layers use the shared order; a bare number is only the order inside one piece (3 or under)', () => {
    for (const { name, css } of checkedSheets()) {
      const raw = declarations(css, 'z-index').filter(
        (value) => !value.includes('var(--z-') && !/^-?[0-3]$/.test(value),
      );
      expect(raw, name).toEqual([]);
    }
  });

  it('changes use the shared speeds; only a looping animation (a spinner, a pulse) keeps its own period', () => {
    const SECONDS = /(?<![\w-])\d*\.?\d+m?s\b/;
    for (const { name, css } of checkedSheets()) {
      const transitions = [
        ...declarations(css, 'transition'),
        ...declarations(css, 'transition-duration'),
      ].filter((value) => SECONDS.test(value.replace(/var\([^)]*\)/g, '')));
      expect(transitions, `${name}: transitions`).toEqual([]);
      const animations = [
        ...declarations(css, 'animation'),
        ...declarations(css, 'animation-duration'),
      ].filter(
        (value) => SECONDS.test(value.replace(/var\([^)]*\)/g, '')) && !/\binfinite\b/.test(value),
      );
      expect(animations, `${name}: animations that run once`).toEqual([]);
    }
  });

  it('every variable the sheets read is defined in a sheet or set from a script', () => {
    const sheets = [
      read('styles/fonts.css'),
      read(TOKENS),
      ...checkedSheets().map((sheet) => sheet.css),
    ].join('\n');
    const used = new Set([...sheets.matchAll(/var\(\s*(--[a-zA-Z0-9-]+)/g)].map((m) => m[1]));
    const defined = new Set([...sheets.matchAll(/(--[a-zA-Z0-9-]+)\s*:/g)].map((m) => m[1]));
    const missing = [...used].filter(
      (name) => !defined.has(name) && !SET_FROM_SCRIPT.has(name ?? ''),
    );
    expect(missing.sort()).toEqual([]);
  });
});
