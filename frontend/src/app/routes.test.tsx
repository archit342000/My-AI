import { render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RouteError } from './DeadEnds';
import { router } from './routes';

describe('router', () => {
  const root = router.routes[0]!;
  const paths = (root.children ?? []).map((r) => r.path);

  it('registers the app routes under the root layout', () => {
    expect(paths).toEqual(
      expect.arrayContaining(['/', '/chat/:chatId', '/workspace/:workspaceId', '/logs']),
    );
  });

  it('exposes the dev-only UI route only when the dev flag is on', () => {
    expect(paths.includes('/dev/ui')).toBe(import.meta.env.DEV);
  });

  it('has a catch-all route for unknown pages (F7)', () => {
    expect(paths).toContain('*');
  });
});

describe('the screen that replaces the layout when a page fails', () => {
  afterEach(() => document.documentElement.removeAttribute('data-dim'));

  it('draws its own sphere at open strength (the layout is gone with its sphere)', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    document.documentElement.dataset.dim = 'read';
    function Boom(): never {
      throw new Error('boom');
    }
    const failing = createMemoryRouter([
      { path: '/', element: <Boom />, errorElement: <RouteError /> },
    ]);
    const { container } = render(<RouterProvider router={failing} />);
    return vi.waitFor(() => {
      const dots = container.querySelector('.sphere__dots') as HTMLElement;
      expect(dots.style.getPropertyValue('--sphere-strength')).toBe('1');
    });
  });
});
