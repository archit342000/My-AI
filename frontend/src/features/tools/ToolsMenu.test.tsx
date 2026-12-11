import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import { renderWithProviders } from '../../test/render';
import { ADMIN, USER, signInAs } from '../../test/roles';
import { useModalStore } from '../../state/modal-store';
import { ToolsMenu } from './ToolsMenu';

function openMenu() {
  renderWithProviders(<ToolsMenu onOpenHelp={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: 'AI tools' }));
}

describe('ToolsMenu Commands and skills', () => {
  it('has the row, which closes the menu and opens the commands window', () => {
    const onOpenHelp = vi.fn();
    renderWithProviders(<ToolsMenu onOpenHelp={onOpenHelp} />);
    fireEvent.click(screen.getByRole('button', { name: 'AI tools' }));
    fireEvent.click(screen.getByRole('button', { name: 'Commands and skills' }));
    expect(onOpenHelp).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog', { name: 'AI tools' })).toBeNull();
  });
});

describe('ToolsMenu by role', () => {
  it('a user has no Git Agent toggle and no browser portal button, but keeps the other tools', () => {
    signInAs(USER);
    openMenu();
    expect(screen.queryByText('Git')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Open browser portal' })).toBeNull();
    for (const label of ['Research', 'Browsing', 'Code']) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: 'Code execution history' })).toBeInTheDocument();
  });

  it('the admin has the Git Agent toggle and the browser portal button', () => {
    signInAs(ADMIN);
    openMenu();
    expect(screen.getByText('Git')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open browser portal' })).toBeInTheDocument();
  });
});

describe('ToolsMenu placement', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  /** The wrench sits near the bottom of the screen. */
  function stubWrench() {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(
      () => ({ left: 60, top: 740, width: 40, height: 40, right: 100, bottom: 780 }) as DOMRect,
    );
  }

  it('on a wide screen the panel is a popover 8px above the wrench, whatever its height', () => {
    signInAs(USER);
    stubWrench();
    openMenu();
    const panel = screen.getByRole('dialog', { name: 'AI tools' });
    expect(panel.style.bottom).toBe(`${window.innerHeight - 740 + 8}px`);
    expect(panel.style.width).toBe('300px');
    expect(document.querySelector('.ui-sheet')).toBeNull();
  });

  it('on a phone it is the library sheet, not a popover', () => {
    signInAs(USER);
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
    );
    openMenu();
    const sheet = screen.getByRole('dialog', { name: 'AI tools' });
    expect(sheet.closest('.ui-sheet')).not.toBeNull();
    expect(document.querySelector('.ui-popover')).toBeNull();
    // The switches and the two actions are in it, like on a computer.
    expect(screen.getByText('Research')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Code execution history' })).toBeInTheDocument();
  });

  it('Escape closes it and returns focus to the wrench', () => {
    signInAs(USER);
    stubWrench();
    openMenu();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(document.querySelector('.ui-popover')).toBeNull();
    expect(document.activeElement?.id).toBe('tools-button');
  });

  it('choosing Code execution history closes the menu and asks for that window', () => {
    signInAs(USER);
    openMenu();
    fireEvent.click(screen.getByRole('button', { name: 'Code execution history' }));
    expect(screen.queryByRole('dialog', { name: 'AI tools' })).toBeNull();
    expect(useModalStore.getState().open).toBe('code-history');
  });
});
