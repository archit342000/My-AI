import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import { chatsApi } from '../../api/chats';
import { renderWithProviders } from '../../test/render';
import { useUiStore } from '../../state/ui-store';
import { ChatMenuProvider } from './ChatMenuProvider';
import { SidebarChats } from './RecentChats';

/** Like the phone's drawer: its content exists only while the panel is open, the provider sits above it. */
function DrawerLike() {
  const open = !useUiStore((s) => s.sidebarCollapsed);
  return open ? <SidebarChats /> : null;
}

const tree = (
  <ChatMenuProvider>
    <DrawerLike />
  </ChatMenuProvider>
);

describe('ChatMenuProvider', () => {
  beforeEach(() => {
    vi.spyOn(chatsApi, 'list').mockResolvedValue([
      { id: 'c1', title: 'Written today', workspace_id: null, timestamp: Date.now() / 1000 },
    ] as never);
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue([] as never);
    useUiStore.setState({ sidebarCollapsed: false });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('on a phone the drawer closes when a row opens its menu, and the menu and its dialogs stay', async () => {
    vi.stubGlobal('innerWidth', 390);
    renderWithProviders(tree);
    fireEvent.click(await screen.findByRole('button', { name: 'More for Written today' }));
    // The drawer (and so the row) is gone, the menu is not.
    expect(useUiStore.getState().sidebarCollapsed).toBe(true);
    expect(screen.queryByRole('button', { name: 'More for Written today' })).toBeNull();
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }));
    expect(await screen.findByRole('dialog', { name: 'Rename chat' })).toBeInTheDocument();
  });

  it('on a computer the panel stays open when a menu opens', async () => {
    vi.stubGlobal('innerWidth', 1440);
    renderWithProviders(tree);
    fireEvent.click(await screen.findByRole('button', { name: 'More for Written today' }));
    await screen.findByRole('menuitem', { name: 'Rename' });
    expect(useUiStore.getState().sidebarCollapsed).toBe(false);
  });
});
