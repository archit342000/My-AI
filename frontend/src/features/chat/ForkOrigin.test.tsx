import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { ForkOrigin } from './ForkOrigin';

const show = (forkedFrom: string | null | undefined, forkedFromId: string | null | undefined) =>
  render(
    <MemoryRouter>
      <ForkOrigin forkedFrom={forkedFrom} forkedFromId={forkedFromId} />
    </MemoryRouter>,
  );

describe('ForkOrigin', () => {
  it('links to the original chat by its id', () => {
    show('uuid-1', 'orig 1');
    const link = screen.getByRole('link', { name: 'Forked from the original chat' });
    expect(link.getAttribute('href')).toBe('/chat/orig%201');
  });

  it('says the original was deleted, as plain text, when only forked_from is set', () => {
    show('uuid-1', null);
    expect(screen.getByText('Forked from a chat that was deleted')).toBeTruthy();
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('shows nothing for an ordinary chat', () => {
    const { container } = show(null, null);
    expect(container.textContent).toBe('');
    const again = show(undefined, 'stray-id');
    expect(again.container.textContent).toBe('');
  });
});
