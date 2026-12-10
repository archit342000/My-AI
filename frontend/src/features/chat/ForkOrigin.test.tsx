import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { ForkOrigin } from './ForkOrigin';

const Where = () => <div data-testid="where">{useLocation().pathname}</div>;

const show = (forkedFrom: string | null | undefined, forkedFromId: string | null | undefined) =>
  render(
    <MemoryRouter initialEntries={['/chat/fork-1']}>
      <Routes>
        <Route
          path="*"
          element={
            <>
              <ForkOrigin forkedFrom={forkedFrom} forkedFromId={forkedFromId} />
              <Where />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );

describe('ForkOrigin', () => {
  it('says the chat is a fork and why, with a button that opens the original by its id', () => {
    show('uuid-1', 'orig 1');
    const notice = screen.getByRole('status');
    expect(notice).toHaveTextContent(
      "This chat is a fork. Two devices added to the same chat at once, so one device's messages were kept here as a copy.",
    );
    expect(notice).toHaveClass('fork-notice');
    fireEvent.click(screen.getByRole('button', { name: 'Open the original' }));
    expect(screen.getByTestId('where').textContent).toBe('/chat/orig%201');
  });

  it('says the original was deleted, with no button, when only forked_from is set', () => {
    show('uuid-1', null);
    expect(screen.getByRole('status')).toHaveTextContent(
      'This chat is a fork. The chat it was copied from has been deleted.',
    );
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('shows nothing for an ordinary chat', () => {
    show(null, null);
    expect(screen.queryByRole('status')).toBeNull();
    show(undefined, 'stray-id');
    expect(screen.queryByRole('status')).toBeNull();
  });
});
