import { describe, expect, it } from 'vitest';
import { sourcesFigure, sourcesOfCollections, toSourceRows } from './answer-sources';

const web = {
  n: 2,
  kind: 'web' as const,
  title: 'A page',
  locator: 'https://www.example.com/a?b=1',
  detail: null,
};
const file = {
  n: 1,
  kind: 'file' as const,
  title: 'Plan',
  locator: 'notes/plan.md',
  detail: 'lines 10-20',
};

describe('sourcesOfCollections', () => {
  it('reads the sources collection, decoded or as a JSON string', () => {
    expect(sourcesOfCollections([{ collection_type: 'sources', items: [web] }])).toEqual([web]);
    expect(
      sourcesOfCollections([{ collection_type: 'sources', items: JSON.stringify([file]) }]),
    ).toEqual([file]);
  });

  it('is empty without that collection, for junk, and drops entries that are not sources', () => {
    expect(sourcesOfCollections(null)).toEqual([]);
    expect(sourcesOfCollections([{ collection_type: 'research_progress', items: [web] }])).toEqual(
      [],
    );
    expect(sourcesOfCollections([{ collection_type: 'sources', items: '{not json' }])).toEqual([]);
    expect(
      sourcesOfCollections([{ collection_type: 'sources', items: [web, { n: 'x' }, 7] }]),
    ).toEqual([web]);
    // Whatever shape the server sent, a message never takes the chat page down.
    expect(sourcesOfCollections('junk')).toEqual([]);
    expect(sourcesOfCollections({})).toEqual([]);
    expect(sourcesOfCollections([null, 3, 'x'])).toEqual([]);
  });
});

describe('toSourceRows and sourcesFigure', () => {
  it('numbers rows in order, names the host and links a web page, names a file with its lines', () => {
    expect(toSourceRows([web, file])).toEqual([
      { title: 'Plan', where: 'File · notes/plan.md · lines 10-20' },
      { title: 'A page', where: 'Web · example.com', href: 'https://www.example.com/a?b=1' },
    ]);
  });

  it('never links an address that is not http or https', () => {
    const rows = toSourceRows([{ ...web, locator: 'javascript:alert(1)' }]);
    expect(rows[0]?.href).toBeUndefined();
  });

  it('counts web pages and files, singular and plural', () => {
    expect(sourcesFigure([web, file])).toBe('1 web page · 1 file');
    expect(sourcesFigure([web, { ...web, n: 3 }])).toBe('2 web pages');
    expect(sourcesFigure([])).toBe('');
  });
});
