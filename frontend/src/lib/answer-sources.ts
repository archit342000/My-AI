import type { AnswerSource, StoredCollection } from '../api/types';

/** The row the library's `Sources` fold draws for one source. */
export interface SourceRow {
  title: string;
  /** Where it lives: "Web · example.com", "File · notes/plan.md · lines 10-20". */
  where: string;
  /** A link, for a web page only. */
  href?: string;
}

function isSource(value: unknown): value is AnswerSource {
  if (typeof value !== 'object' || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.n === 'number' &&
    (v.kind === 'web' || v.kind === 'file') &&
    typeof v.title === 'string' &&
    typeof v.locator === 'string'
  );
}

/**
 * The sources an answer cited, from a message's stored collections: none when there is no such
 * collection, and none for a value of any other shape (a message never takes the chat page down).
 */
export function sourcesOfCollections(collections: unknown): AnswerSource[] {
  if (!Array.isArray(collections)) return [];
  const found = (collections as unknown[]).find(
    (c): c is StoredCollection =>
      typeof c === 'object' && c !== null && (c as StoredCollection).collection_type === 'sources',
  );
  if (!found) return [];
  let items: unknown = found.items;
  if (typeof items === 'string') {
    try {
      items = JSON.parse(items);
    } catch {
      // The one deliberate fallback: a message's sources are display only, and a malformed record
      // must not take the page down.
      return [];
    }
  }
  return Array.isArray(items) ? items.filter(isSource) : [];
}

function hostOf(address: string): { host: string; href?: string } {
  try {
    const url = new URL(address);
    if (url.protocol === 'http:' || url.protocol === 'https:') {
      return { host: url.hostname.replace(/^www\./, ''), href: url.href };
    }
  } catch {
    // Not an address: shown as it is, without a link.
  }
  return { host: address };
}

/** Rows for the `Sources` fold, in the order the answer numbers them. */
export function toSourceRows(sources: AnswerSource[]): SourceRow[] {
  return [...sources]
    .sort((a, b) => a.n - b.n)
    .map((s) => {
      if (s.kind === 'web') {
        const { host, href } = hostOf(s.locator);
        return { title: s.title, where: `Web · ${host}`, href };
      }
      return {
        title: s.title,
        where: `File · ${s.locator}${s.detail ? ` · ${s.detail}` : ''}`,
      };
    });
}

/** "2 web pages · 1 file", for the fold's head. */
export function sourcesFigure(sources: AnswerSource[]): string {
  const web = sources.filter((s) => s.kind === 'web').length;
  const files = sources.length - web;
  const parts: string[] = [];
  if (web) parts.push(`${web} ${web === 1 ? 'web page' : 'web pages'}`);
  if (files) parts.push(`${files} ${files === 1 ? 'file' : 'files'}`);
  return parts.join(' · ');
}
