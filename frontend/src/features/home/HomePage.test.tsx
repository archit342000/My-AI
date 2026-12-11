import { afterEach, describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '../../test/render';
import { HomePage } from './HomePage';

describe('HomePage', () => {
  afterEach(() => document.documentElement.removeAttribute('data-dim'));

  it('shows the welcome hero (the composer lives in the layout)', () => {
    renderWithProviders(<HomePage />);
    // The greeting is the library's Greeting component (an h1 with the `ui-greeting` class), not
    // the app's own markup.
    expect(screen.getByRole('heading', { level: 1, name: 'Hello there' })).toHaveClass(
      'ui-greeting',
    );
    expect(screen.getByText('How can I help you today?')).toBeTruthy();
    expect(screen.queryByPlaceholderText('Start a conversation…')).toBeNull();
  });

  it('is an open screen for the sphere, and a reading screen while the settings page lies over it', () => {
    const open = renderWithProviders(<HomePage />);
    expect(document.documentElement.dataset.dim).toBe('open');
    open.unmount();
    // Leaving puts the reading default back (the library hook's clean-up).
    expect(document.documentElement.dataset.dim).toBe('read');
    renderWithProviders(<HomePage />, { route: '/?settings=chat' });
    expect(document.documentElement.dataset.dim).toBe('read');
  });
});
