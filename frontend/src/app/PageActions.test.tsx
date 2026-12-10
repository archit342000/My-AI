import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { PageActions } from './PageActions';
import { PageActionsSlot } from './page-header-context';

describe('PageActions', () => {
  it('renders in place when there is no app header', () => {
    render(
      <div data-testid="here">
        <PageActions>
          <button type="button">Menu</button>
        </PageActions>
      </div>,
    );
    expect(screen.getByTestId('here')).toContainElement(
      screen.getByRole('button', { name: 'Menu' }),
    );
  });

  it('renders nothing while the header place is not mounted yet', () => {
    render(
      <PageActionsSlot.Provider value={null}>
        <PageActions>
          <button type="button">Menu</button>
        </PageActions>
      </PageActionsSlot.Provider>,
    );
    expect(screen.queryByRole('button', { name: 'Menu' })).toBeNull();
  });

  it('puts the buttons in the header place', () => {
    const slot = document.createElement('div');
    document.body.append(slot);
    render(
      <PageActionsSlot.Provider value={slot}>
        <PageActions>
          <button type="button">Menu</button>
        </PageActions>
      </PageActionsSlot.Provider>,
    );
    expect(slot).toContainElement(screen.getByRole('button', { name: 'Menu' }));
    slot.remove();
  });
});
