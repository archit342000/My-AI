import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import { chatsApi, queryKeys } from '../../api/chats';
import type { ChatSummary } from '../../api/types';
import { renderWithProviders } from '../../test/render';
import { ChatMenuProvider } from '../sidebar/ChatMenuProvider';
import { SidebarChats } from '../sidebar/RecentChats';
import { ChatMenuButton } from './ChatMenuButton';

const chat: ChatSummary = {
  id: 'c1',
  title: 'Written today',
  workspace_id: null,
  timestamp: Date.now() / 1000,
};

/** The labels of the open menu's items, in order. */
const itemLabels = () => screen.getAllByRole('menuitem').map((el) => el.textContent?.trim());

describe('the chat menu from the header and from the list', () => {
  beforeEach(() => {
    vi.spyOn(chatsApi, 'list').mockResolvedValue([chat]);
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue([]);
  });
  afterEach(() => vi.restoreAllMocks());

  it('has the same items in the same order, Delete last', async () => {
    renderWithProviders(
      <ChatMenuProvider>
        <ChatMenuButton chat={chat} />
        <SidebarChats />
      </ChatMenuProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'More for this chat' }));
    await screen.findByRole('menuitem', { name: 'Rename' });
    const fromHeader = itemLabels();
    fireEvent.keyDown(document, { key: 'Escape' });
    fireEvent.click(await screen.findByRole('button', { name: 'More for Written today' }));
    await screen.findByRole('menuitem', { name: 'Rename' });
    expect(itemLabels()).toEqual(fromHeader);
    expect(fromHeader[0]).toBe('Rename');
    expect(fromHeader.at(-1)).toBe('Delete');
    // Delete is the red one.
    expect(screen.getByRole('menuitem', { name: 'Delete' }).className).toContain('--danger');
  });

  it('Delete from the header asks first, saying what goes and that it cannot be undone', async () => {
    const remove = vi.spyOn(chatsApi, 'remove').mockResolvedValue(undefined as never);
    renderWithProviders(
      <ChatMenuProvider>
        <ChatMenuButton chat={chat} />
      </ChatMenuProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'More for this chat' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog', { name: 'Delete this chat?' });
    expect(dialog.textContent).toContain(
      '“Written today” will be deleted, with its messages and files. This cannot be undone.',
    );
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Delete chat' }));
    await vi.waitFor(() => expect(remove).toHaveBeenCalledWith('c1'));
  });

  it('Delete from the open chat goes Home when it went through, and stays when it failed', async () => {
    const remove = vi.spyOn(chatsApi, 'remove').mockRejectedValueOnce(new Error('It broke'));
    const { client } = renderWithProviders(
      <ChatMenuProvider>
        <ChatMenuButton chat={chat} />
      </ChatMenuProvider>,
      { route: '/chat/c1', path: '/chat/:chatId' },
    );
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    const deleteIt = async () => {
      fireEvent.click(screen.getByRole('button', { name: 'More for this chat' }));
      fireEvent.click(await screen.findByRole('menuitem', { name: 'Delete' }));
      fireEvent.click(await screen.findByRole('button', { name: 'Delete chat' }));
    };
    await deleteIt();
    await vi.waitFor(() => expect(remove).toHaveBeenCalledTimes(1));
    // Once the failure has been handled (the lists refreshed) the chat is still there, and so is
    // the person.
    await vi.waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.chats }));
    expect(screen.queryByTestId('elsewhere')).toBeNull();
    remove.mockResolvedValueOnce(undefined as never);
    await deleteIt();
    expect(await screen.findByTestId('elsewhere')).toBeTruthy();
  });

  it('Rename from the header refreshes the open chat, not only the list', async () => {
    vi.spyOn(chatsApi, 'patch').mockResolvedValue(undefined as never);
    const { client } = renderWithProviders(
      <ChatMenuProvider>
        <ChatMenuButton chat={chat} />
      </ChatMenuProvider>,
    );
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(screen.getByRole('button', { name: 'More for this chat' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }));
    const field = await screen.findByRole('textbox', { name: 'Name' });
    fireEvent.change(field, { target: { value: 'A new name' } });
    fireEvent.submit(field.closest('form') ?? field);
    await vi.waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.chat('c1') }),
    );
  });

  it('a change that fails still refreshes the lists, so what did change is shown', async () => {
    vi.spyOn(chatsApi, 'patch').mockRejectedValue(new Error('It broke'));
    const { client } = renderWithProviders(
      <ChatMenuProvider>
        <ChatMenuButton chat={chat} />
      </ChatMenuProvider>,
    );
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(screen.getByRole('button', { name: 'More for this chat' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }));
    const field = await screen.findByRole('textbox', { name: 'Name' });
    fireEvent.change(field, { target: { value: 'A new name' } });
    fireEvent.submit(field.closest('form') ?? field);
    await vi.waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.chats }));
  });

  it('Moving the open chat from the header refreshes the open chat', async () => {
    vi.mocked(chatsApi.listWorkspaces).mockResolvedValue([
      { id: 'w1', name: 'Work', icon: 'folder', timestamp: 1 },
    ]);
    const patch = vi.spyOn(chatsApi, 'patch').mockResolvedValue(undefined as never);
    const { client } = renderWithProviders(
      <ChatMenuProvider>
        <ChatMenuButton chat={chat} />
      </ChatMenuProvider>,
    );
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(screen.getByRole('button', { name: 'More for this chat' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: /Move to a workspace/ }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Work' }));
    await vi.waitFor(() => expect(patch).toHaveBeenCalledWith('c1', { workspace_id: 'w1' }));
    await vi.waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.chat('c1') }),
    );
  });
});
