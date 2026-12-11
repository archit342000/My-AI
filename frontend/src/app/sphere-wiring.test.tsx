import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { chatsApi } from '../api/chats';
import { renderWithProviders } from '../test/render';
import { RootLayout } from './RootLayout';

// How the app uses the library's sphere: one sphere behind the layout, and a reading strength
// that every screen has unless it says otherwise.

describe('the sphere in the app', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('the layout draws one sphere, with its dots and stars, and no canvas of its own', () => {
    vi.spyOn(chatsApi, 'list').mockResolvedValue([]);
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue([]);
    const { container } = renderWithProviders(<RootLayout />, { route: '/logs', path: '/logs' });
    expect(container.querySelectorAll('.sphere')).toHaveLength(1);
    expect(container.querySelector('.sphere__dots')).not.toBeNull();
    expect(container.querySelector('.sphere__stars')).not.toBeNull();
    expect(container.querySelector('#ambient-bg')).toBeNull();
  });

  it('the page starts as a reading screen, so a screen that says nothing is not shown at open strength', () => {
    // Without it the library follows the scroll position, which is 0 here: open strength everywhere.
    const html = readFileSync(join(__dirname, '../../index.html'), 'utf8');
    expect(/<html[^>]*\sdata-dim="read"/.test(html)).toBe(true);
  });
});
