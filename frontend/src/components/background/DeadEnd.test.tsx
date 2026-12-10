import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { DeadEnd } from './DeadEnd';

afterEach(() => {
  document.documentElement.removeAttribute('data-dim');
});

describe('DeadEnd', () => {
  it('says what happened with a way out, on an open screen', () => {
    const { unmount } = render(
      <DeadEnd
        drawing="gone"
        title="This chat no longer exists."
        actions={<a href="/">Go to Home</a>}
      >
        It may have been deleted, or the link is old.
      </DeadEnd>,
    );
    const screenEl = screen.getByRole('alert');
    expect(screenEl).toHaveTextContent('This chat no longer exists.');
    expect(screenEl).toHaveTextContent('It may have been deleted, or the link is old.');
    expect(screen.getByRole('link', { name: 'Go to Home' })).toBeTruthy();
    // The sphere shows at full strength behind a dead end, and goes back to dimmed afterwards.
    expect(document.documentElement.dataset.dim).toBe('open');
    unmount();
    expect(document.documentElement.dataset.dim).toBe('read');
  });

  it('keeps technical details behind "Show details"', () => {
    render(
      <DeadEnd
        drawing="broke"
        title="Something broke on our side."
        details="TypeError: x is undefined"
      />,
    );
    expect(screen.queryByText('TypeError: x is undefined')).toBeNull();
    const toggle = screen.getByRole('button', { name: 'Show details' });
    fireEvent.click(toggle);
    expect(screen.getByText('TypeError: x is undefined')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Hide details' }));
    expect(screen.queryByText('TypeError: x is undefined')).toBeNull();
  });

  it('offers no details when there are none', () => {
    render(<DeadEnd drawing="not-found" title="This page does not exist." />);
    expect(screen.queryByRole('button', { name: 'Show details' })).toBeNull();
  });
});
