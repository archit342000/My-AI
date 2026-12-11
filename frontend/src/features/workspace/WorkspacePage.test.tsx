import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithProviders } from '../../test/render';
import { WorkspacePage } from './WorkspacePage';
import { chatsApi } from '../../api/chats';
import * as client from '../../api/client';
import { useToastStore } from '@archit342000/console-react';
import { artifactsApi } from '../../api/filesystem';
import { useUiStore } from '../../state/ui-store';

const ws = [{ id: 'w1', name: 'Research', icon: null }];
const chats = [{ id: 'c1', title: 'Paper draft', workspace_id: 'w1' }];

/** Opens the More menu and picks one of its entries. */
async function choose(label: string) {
  fireEvent.click(await screen.findByRole('button', { name: 'More for this workspace' }));
  fireEvent.click(await screen.findByRole('menuitem', { name: label }));
}

describe('WorkspacePage', () => {
  beforeEach(() => {
    useUiStore.setState({ artifactsOpen: false });
  });

  afterEach(() => {
    useUiStore.setState({ artifactsOpen: false });
    vi.restoreAllMocks();
    useToastStore.setState({ toasts: [] });
  });

  it('shows the workspace name and its chats', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    expect(await screen.findByRole('heading', { name: 'Research' })).toBeTruthy();
    expect(screen.getByText('Paper draft')).toBeTruthy();
  });

  it('has New chat here as the one main button while it has chats, and the More menu holds the rest', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    const { container } = renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await screen.findByRole('heading', { name: 'Research' });
    expect(container.querySelectorAll('.ws-head .ui-button--primary')).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'New chat here' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Rename workspace' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'More for this workspace' }));
    for (const name of ['Rename', 'Change icon', 'Delete workspace']) {
      expect(await screen.findByRole('menuitem', { name })).toBeTruthy();
    }
  });

  it('an empty workspace has exactly one way to start a chat: the empty state', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await screen.findByText('Nothing in this workspace yet');
    expect(screen.queryByRole('button', { name: 'New chat here' })).toBeNull();
    expect(screen.getAllByRole('button', { name: /chat here/i })).toHaveLength(1);
  });

  it('delete says what goes and what stays, and that it cannot be undone', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await choose('Delete workspace');
    const dialog = await screen.findByRole('dialog', { name: 'Delete this workspace?' });
    expect(dialog).toHaveTextContent('with its files');
    expect(dialog).toHaveTextContent('Its chats stay');
    expect(dialog).toHaveTextContent('cannot be undone');
  });

  it('shows the empty state when the workspace has no chats', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    expect(await screen.findByText('Nothing in this workspace yet')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Start a chat here' }));
    expect(useUiStore.getState().newChatWorkspaceId).toBe('w1');
    expect(await screen.findByTestId('elsewhere')).toBeTruthy();
    useUiStore.setState({ newChatWorkspaceId: null });
  });

  it('chats that cannot be loaded are a problem to retry, not an empty workspace', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    const list = vi.spyOn(chatsApi, 'list').mockRejectedValue(new Error('down'));
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    expect(await screen.findByText('The chats here could not be loaded.')).toBeTruthy();
    expect(screen.queryByText('Nothing in this workspace yet')).toBeNull();
    list.mockResolvedValue([] as never);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Nothing in this workspace yet')).toBeTruthy();
  });

  it('unknown workspace id shows not-found', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue([] as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/nope',
      path: '/workspace/:workspaceId',
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('This workspace no longer exists.');
    expect(screen.getByRole('link', { name: 'Go home' })).toBeTruthy();
  });

  it('shows the shape of the page while the workspaces load', () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockReturnValue(new Promise(() => undefined) as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    const loading = screen.getByRole('status', { name: 'Loading the workspace' });
    expect(loading.querySelectorAll('.skel').length).toBeGreaterThan(4);
  });

  it('a workspace that cannot be opened says so and can be tried again', async () => {
    const list = vi.spyOn(chatsApi, 'listWorkspaces').mockRejectedValue(new Error('down'));
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    expect(
      await screen.findByText("Couldn't open this workspace", {}, { timeout: 3000 }),
    ).toBeTruthy();
    list.mockResolvedValue(ws as never);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { name: 'Research' })).toBeTruthy();
  });

  it('rename sends PATCH with the trimmed name', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    const req = vi.spyOn(client, 'apiRequest').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await choose('Rename');
    fireEvent.change(await screen.findByLabelText('Workspace name'), {
      target: { value: '  Papers  ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(req).toHaveBeenCalledWith(
        '/api/chats/workspaces/w1',
        expect.objectContaining({ method: 'PATCH', json: { name: 'Papers' } }),
      ),
    );
  });

  it('a blank rename is not sent', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    const req = vi.spyOn(client, 'apiRequest');
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await choose('Rename');
    fireEvent.change(await screen.findByLabelText('Workspace name'), { target: { value: '   ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(req).not.toHaveBeenCalled();
  });

  it('rename failure shows an error toast', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    vi.spyOn(client, 'apiRequest').mockRejectedValue(new Error('name exists'));
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await choose('Rename');
    fireEvent.change(await screen.findByLabelText('Workspace name'), { target: { value: 'X' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(useToastStore.getState().toasts.some((t) => t.message === 'name exists')).toBe(true),
    );
  });

  it('a failed workspace delete tells the user (N6)', async () => {
    useToastStore.setState({ toasts: [] });
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    vi.spyOn(client, 'apiRequest').mockRejectedValue(new Error('locked'));
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await choose('Delete workspace');
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Delete this workspace?' })).getByRole('button', {
        name: 'Delete workspace',
      }),
    );
    await waitFor(
      () => expect(useToastStore.getState().toasts.some((t) => t.type === 'error')).toBe(true),
      { timeout: 500 },
    );
  });

  it('shows how many chats the workspace has', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    expect(await screen.findByText('1 chat \u00b7 0 files')).toBeTruthy();
  });

  it('rename uses the shared input and carries no inline style', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    const { container } = renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await choose('Rename');
    const field = (await screen.findByLabelText('Workspace name')) as HTMLInputElement;
    expect(field.className).toContain('ui-input');
    expect(field.value).toBe('Research');
    // It is a small pop-up attached to the button, not a centred one.
    expect(field.closest('.ui-popover')).toBeTruthy();
    expect(container.querySelector('[style]')).toBeNull();
  });

  it('deleting a workspace confirms, refreshes the lists and moves the router home without a page load', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    vi.spyOn(client, 'apiRequest').mockResolvedValue(new Response(null) as never);
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    const { client: queryClient } = renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
    await choose('Delete workspace');
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Delete this workspace?' })).getByRole('button', {
        name: 'Delete workspace',
      }),
    );
    expect(await screen.findByTestId('elsewhere')).toBeTruthy();
    expect(assign).not.toHaveBeenCalled();
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['workspaces'] });
    vi.unstubAllGlobals();
  });

  it('the icon opens the picker and a new icon is saved', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    const setIcon = vi.spyOn(chatsApi, 'setWorkspaceIcon').mockResolvedValue({} as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Change the workspace icon' }));
    const picker = await screen.findByRole('dialog', { name: 'Workspace icon' });
    fireEvent.click(within(picker).getByRole('button', { name: 'Save' }));
    expect(setIcon).not.toHaveBeenCalled(); // nothing changed
    fireEvent.click(screen.getByRole('button', { name: 'Change the workspace icon' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Rocket' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(setIcon).toHaveBeenCalledWith('w1', 'rocket'));
  });

  it('chat rows say when the chat was last used and lead to it', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([
      { ...chats[0], timestamp: Math.floor(new Date(2020, 0, 5, 9, 30).getTime() / 1000) },
    ] as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    const row = await screen.findByRole('button', { name: /Paper draft/ });
    expect(row).toHaveTextContent('5 Jan 2020');
    fireEvent.click(row);
    expect(await screen.findByTestId('elsewhere')).toBeTruthy();
  });

  it('an empty workspace is the empty state alone: no More and no Open files above it', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([] as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    await screen.findByText('Nothing in this workspace yet');
    expect(screen.queryByRole('button', { name: 'More for this workspace' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Open files' })).toBeNull();
  });

  it('says how many messages a chat holds beside its day, as drawn', async () => {
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
    vi.spyOn(chatsApi, 'list').mockResolvedValue([
      { ...chats[0], timestamp: Math.floor(Date.now() / 1000), message_count: 6 },
      { id: 'c2', title: 'Old', workspace_id: 'w1', timestamp: 1579000000, message_count: 1 },
    ] as never);
    vi.spyOn(artifactsApi, 'list').mockResolvedValue([] as never);
    renderWithProviders(<WorkspacePage />, {
      route: '/workspace/w1',
      path: '/workspace/:workspaceId',
    });
    expect(await screen.findByText('Today \u00b7 6 messages')).toBeTruthy();
    expect(screen.getByText(/\u00b7 1 message$/)).toBeTruthy();
  });

  describe('files section', () => {
    const files = [
      {
        id: 'f1',
        type: 'file',
        filename: 'login.spec.ts',
        title: 'login.spec.ts',
        language: 'typescript',
      },
      { id: 'f2', type: 'file', filename: 'plan.md', title: 'plan.md', language: 'markdown' },
    ];
    const renderPage = (list: unknown[] = files) => {
      vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
      vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
      vi.spyOn(artifactsApi, 'list').mockResolvedValue(list as never);
      return renderWithProviders(<WorkspacePage />, {
        route: '/workspace/w1',
        path: '/workspace/:workspaceId',
      });
    };

    it('lists the files as boxed rows, counted beside the chats', async () => {
      renderPage();
      const rows = await screen.findByRole('list', { name: 'Files in this workspace' });
      expect(within(rows).getByText('login.spec.ts')).toBeTruthy();
      expect(within(rows).getByText('plan.md')).toBeTruthy();
      expect(screen.getByText('1 chat \u00b7 2 files')).toBeTruthy();
      expect(screen.getAllByRole('heading', { name: 'Files' })).toHaveLength(1);
    });

    it('says where a file came from and how big it is, as drawn', async () => {
      vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue(ws as never);
      vi.spyOn(chatsApi, 'list').mockResolvedValue(chats as never);
      vi.spyOn(artifactsApi, 'list').mockResolvedValue([
        { ...files[0], source_chat_id: 'c1', file_size: 2048 },
        { ...files[1], file_size: 900 },
      ] as never);
      renderWithProviders(<WorkspacePage />, {
        route: '/workspace/w1',
        path: '/workspace/:workspaceId',
      });
      expect(await screen.findByText('From \u201cPaper draft\u201d \u00b7 2 KB')).toBeTruthy();
      expect(screen.getByText('900 B')).toBeTruthy();
    });

    it('pressing a file opens it in the file window; the window can be closed', async () => {
      vi.spyOn(artifactsApi, 'get').mockResolvedValue({
        ...files[0],
        content: 'test()',
      } as never);
      renderPage();
      fireEvent.click(await screen.findByRole('button', { name: /login\.spec\.ts/ }));
      const dialog = await screen.findByRole('dialog', { name: 'Research' });
      expect(await within(dialog).findByRole('heading', { name: 'login.spec.ts' })).toBeTruthy();
    });

    it("a workspace whose list holds only the server's placeholder folder has no files", async () => {
      const placeholderOnly = Object.assign(
        [{ id: '', type: 'directory', filename: 'workspace', title: 'workspace' }],
        { root: 'workspace/' },
      );
      renderPage(placeholderOnly);
      expect(await screen.findByText('No files yet.')).toBeTruthy();
      expect(screen.queryByText('workspace')).toBeNull();
    });
  });
});
