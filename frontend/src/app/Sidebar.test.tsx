import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { useLocation } from 'react-router';
import { renderWithProviders } from '../test/render';
import { Sidebar } from './Sidebar';
import { useUiStore } from '../state/ui-store';
import { useModalStore } from '../state/modal-store';
import { chatsApi } from '../api/chats';
import { useToastStore } from '@archit342000/console-react';
import { ADMIN, USER, signInAs } from '../test/roles';
import * as filesApi from '../api/files';
import { useAttachmentStore } from '../state/attachment-store';
import { subscribeSphere } from '@archit342000/console-sphere';

/** Shows the current pathname so tests can assert navigation. */
function LocationProbe() {
  const loc = useLocation();
  return (
    <>
      <div data-testid="location">{loc.pathname}</div>
      <div data-testid="search">{loc.pathname + loc.search}</div>
    </>
  );
}

const stagedFile = (key: string, fileId: string) => ({
  key,
  name: key,
  size: 1,
  mimeType: 'text/plain',
  file: new File(['x'], key),
  chatId: key,
  status: 'ready' as const,
  progress: 1,
  uploaded: { file_id: fileId, name: key, size: 1, mime_type: 'text/plain' },
  error: null,
});

const withProbe = (
  <>
    <Sidebar />
    <LocationProbe />
  </>
);

describe('Sidebar', () => {
  beforeEach(() => {
    vi.spyOn(chatsApi, 'list').mockResolvedValue([]);
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue([]);
    useUiStore.setState({ sidebarCollapsed: false });
    useModalStore.setState({ open: null });
  });
  afterEach(() => vi.restoreAllMocks());

  it('the collapse button flips the collapsed flag', () => {
    renderWithProviders(<Sidebar />);
    fireEvent.click(screen.getByRole('button', { name: 'Collapse the panel' }));
    expect(useUiStore.getState().sidebarCollapsed).toBe(true);
  });

  it('Settings opens the settings page over the page that is open (System is a part of it)', () => {
    renderWithProviders(withProbe, { route: '/chat/c1', path: '/*' });
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    expect(screen.getByTestId('search').textContent).toBe('/chat/c1?settings=chat');
    // As drawn, the panel has no System row and no account line.
    expect(screen.queryByRole('button', { name: 'System' })).toBeNull();
  });

  it('New chat navigates to the home route', () => {
    renderWithProviders(withProbe, { route: '/chat/c1', path: '/*' });
    fireEvent.click(screen.getByRole('button', { name: 'New chat' }));
    expect(screen.getByTestId('location').textContent).toBe('/');
  });

  it('Logs is an in-app link: clicking it moves the router, not the page, and marks it current', () => {
    signInAs(ADMIN);
    renderWithProviders(withProbe, { route: '/', path: '/*' });
    const link = screen.getByRole('link', { name: 'Logs' });
    const notPrevented = fireEvent.click(link);
    expect(notPrevented).toBe(false); // the router handled it (default prevented): no document load
    expect(screen.getByTestId('location').textContent).toBe('/logs');
    expect(screen.getByRole('link', { name: 'Logs' }).getAttribute('aria-current')).toBe('page');
  });

  it('the New chat row is the place you are on at Home, and the Temporary chat row once one is on', () => {
    renderWithProviders(withProbe, { route: '/', path: '/*' });
    expect(screen.getByRole('button', { name: 'New chat' }).getAttribute('aria-current')).toBe(
      'page',
    );
    expect(
      screen.getByRole('button', { name: 'Temporary chat' }).getAttribute('aria-current'),
    ).toBe(null);
  });

  it('New chat throws away the files staged for the unsent new chat, and gives the next one a fresh id', async () => {
    vi.spyOn(chatsApi, 'list').mockResolvedValue([]);
    const del = vi.spyOn(filesApi, 'deleteFile').mockResolvedValue(undefined);
    const draft = useAttachmentStore.getState().draftChatId;
    useAttachmentStore.getState().add(draft, [stagedFile(draft, 'f1')]);
    renderWithProviders(withProbe, { route: '/', path: '/*' });
    fireEvent.click(screen.getByRole('button', { name: 'New chat' }));
    await waitFor(() => expect(del).toHaveBeenCalledWith('f1', {}));
    expect(useAttachmentStore.getState().draftChatId).not.toBe(draft);
  });

  it('links to the logs page', () => {
    renderWithProviders(<Sidebar />);
    expect(screen.getByRole('link', { name: 'Logs' }).getAttribute('href')).toBe('/logs');
  });

  it('New workspace opens the name prompt and creates, then opens, the workspace (F1)', async () => {
    const create = vi
      .spyOn(chatsApi, 'createWorkspace')
      .mockResolvedValue({ id: 'ws-1', name: 'Work' } as never);
    renderWithProviders(withProbe, { route: '/', path: '/*' });
    fireEvent.click(screen.getByRole('button', { name: 'New workspace' }));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Work' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create workspace' }));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/workspace/ws-1'));
    expect(create).toHaveBeenCalledWith('Work');
  });

  it('a rejected workspace create shows the server message and stays put (F1)', async () => {
    useToastStore.setState({ toasts: [] });
    vi.spyOn(chatsApi, 'createWorkspace').mockRejectedValue(new Error('name exists'));
    renderWithProviders(withProbe, { route: '/', path: '/*' });
    fireEvent.click(screen.getByRole('button', { name: 'New workspace' }));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Work' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create workspace' }));
    await waitFor(() =>
      expect(useToastStore.getState().toasts.some((t) => t.message === 'name exists')).toBe(true),
    );
    expect(screen.getByTestId('location').textContent).toBe('/');
  });

  it('Temporary chat starts a temporary chat on the landing page (F2)', () => {
    useUiStore.setState({ temporaryChatId: null });
    renderWithProviders(withProbe, { route: '/chat/c1', path: '/*' });
    fireEvent.click(screen.getByRole('button', { name: 'Temporary chat' }));
    expect(screen.getByTestId('location').textContent).toBe('/');
    expect(useUiStore.getState().temporaryChatId).not.toBeNull();
  });
});

describe('Sidebar by role', () => {
  beforeEach(() => {
    vi.spyOn(chatsApi, 'list').mockResolvedValue([]);
    vi.spyOn(chatsApi, 'listWorkspaces').mockResolvedValue([]);
    useUiStore.setState({ sidebarCollapsed: false });
  });
  afterEach(() => vi.restoreAllMocks());

  it('shows no account line: who is signed in is part of Settings, System', () => {
    signInAs(USER);
    renderWithProviders(<Sidebar />);
    expect(screen.queryByText('user@test.io')).toBeNull();
  });

  it('a user has no Logs link, in the full or the collapsed sidebar', () => {
    signInAs(USER);
    const { unmount } = renderWithProviders(<Sidebar />);
    expect(screen.queryByRole('link', { name: 'Logs' })).toBeNull();
    unmount();
    useUiStore.setState({ sidebarCollapsed: true });
    renderWithProviders(<Sidebar />);
    expect(screen.queryByRole('link', { name: 'Logs' })).toBeNull();
  });

  it('the admin has the Logs link', () => {
    signInAs(ADMIN);
    renderWithProviders(<Sidebar />);
    expect(screen.getByRole('link', { name: 'Logs' })).toBeInTheDocument();
  });

  it("the app's mark is the library's, beside the name, and says nothing itself", () => {
    renderWithProviders(withProbe);
    const brand = screen.getByRole('button', { name: 'My AI' });
    const mark = brand.querySelector('svg.ui-app-mark');
    expect(mark).not.toBeNull();
    expect(mark).toHaveAttribute('aria-hidden', 'true');
    expect(mark).toHaveAttribute('width', '26');
    expect(brand.querySelectorAll('svg')).toHaveLength(1);
  });

  it('pressing the app mark sends a ripple through the sphere', () => {
    const seen: string[] = [];
    const off = subscribeSphere((signal) => seen.push(signal.type));
    renderWithProviders(withProbe);
    fireEvent.click(screen.getByRole('button', { name: 'My AI' }));
    off();
    expect(seen).toContain('ripple');
  });

  it('collapsed, it is a rail: the same actions by name, no user line', () => {
    signInAs(ADMIN);
    useUiStore.setState({ sidebarCollapsed: true });
    renderWithProviders(withProbe);
    expect(screen.getByRole('button', { name: 'Expand the panel' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    for (const name of ['New chat', 'Temporary chat', 'New workspace', 'Settings']) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument();
    }
    expect(screen.queryByText('admin@test.io')).toBeNull();
  });

  describe('on a phone', () => {
    const phoneMatches = (query: string) => ({
      matches: query === '(max-width: 599px)',
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    });
    beforeEach(() => {
      vi.stubGlobal('matchMedia', phoneMatches);
    });
    afterEach(() => {
      vi.unstubAllGlobals();
      localStorage.removeItem('my_ai_sidebar_collapsed');
    });

    it('the Settings button opens the list of parts', () => {
      useUiStore.setState({ sidebarCollapsed: true });
      renderWithProviders(withProbe, { route: '/chat/c1', path: '/*' });
      act(() => useUiStore.setState({ sidebarCollapsed: false })); // as the header menu button does
      fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
      expect(screen.getByTestId('search').textContent).toBe('/chat/c1?settings=list');
    });

    it('the navigation is the library drawer: nothing while it is shut, a dialog named Chats when open', () => {
      useUiStore.setState({ sidebarCollapsed: true });
      const shut = renderWithProviders(<Sidebar />);
      expect(screen.queryByRole('dialog', { name: 'Chats' })).toBeNull();
      expect(shut.container.querySelector('#sidebar')).toBeNull();
      shut.unmount();
      renderWithProviders(<Sidebar />);
      act(() => useUiStore.setState({ sidebarCollapsed: false })); // as the header menu button does
      const drawer = screen.getByRole('dialog', { name: 'Chats' });
      expect(drawer).toContainElement(screen.getByRole('button', { name: 'New chat' }));
      // The rail's collapse button belongs to a tablet and a computer.
      expect(screen.queryByRole('button', { name: 'Collapse the panel' })).toBeNull();
    });

    it('a panel the person left open on a computer is given back when the window leaves phone width', () => {
      localStorage.setItem('my_ai_sidebar_collapsed', '0');
      let phoneNow = true;
      const listeners = new Set<() => void>();
      vi.stubGlobal('matchMedia', (query: string) => ({
        get matches() {
          return phoneNow && query === '(max-width: 599px)';
        },
        media: query,
        addEventListener: (_: string, cb: () => void) => listeners.add(cb),
        removeEventListener: (_: string, cb: () => void) => listeners.delete(cb),
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
        onchange: null,
      }));
      vi.stubGlobal('innerWidth', 390);
      useUiStore.setState({ sidebarCollapsed: false });
      renderWithProviders(<Sidebar />);
      expect(useUiStore.getState().sidebarCollapsed).toBe(true); // a phone: closed
      // and the stored choice is untouched
      expect(localStorage.getItem('my_ai_sidebar_collapsed')).toBe('0');
      vi.stubGlobal('innerWidth', 1440);
      phoneNow = false;
      act(() => listeners.forEach((cb) => cb()));
      expect(useUiStore.getState().sidebarCollapsed).toBe(false); // back on a computer: as stored
      localStorage.removeItem('my_ai_sidebar_collapsed');
    });

    it('narrowing a window with the panel open to phone width does not open the drawer', () => {
      let phoneNow = false;
      const listeners = new Set<() => void>();
      vi.stubGlobal('innerWidth', 1440);
      vi.stubGlobal('matchMedia', (query: string) => ({
        get matches() {
          return phoneNow && query === '(max-width: 599px)';
        },
        media: query,
        addEventListener: (_: string, cb: () => void) => listeners.add(cb),
        removeEventListener: (_: string, cb: () => void) => listeners.delete(cb),
        addListener: () => undefined,
        removeListener: () => undefined,
        dispatchEvent: () => false,
        onchange: null,
      }));
      useUiStore.setState({ sidebarCollapsed: false });
      renderWithProviders(<Sidebar />);
      expect(screen.queryByRole('dialog', { name: 'Chats' })).toBeNull(); // a computer: the panel
      vi.stubGlobal('innerWidth', 390);
      phoneNow = true;
      act(() => listeners.forEach((cb) => cb()));
      expect(useUiStore.getState().sidebarCollapsed).toBe(true);
      expect(screen.queryByRole('dialog', { name: 'Chats' })).toBeNull(); // not opened by itself
    });

    it('a panel that was open on a computer does not open the drawer on a phone-width mount', () => {
      useUiStore.setState({ sidebarCollapsed: false });
      renderWithProviders(<Sidebar />);
      expect(useUiStore.getState().sidebarCollapsed).toBe(true);
      expect(screen.queryByRole('dialog', { name: 'Chats' })).toBeNull();
    });

    it('Escape closes the drawer, and so does choosing New chat', () => {
      useUiStore.setState({ sidebarCollapsed: true });
      renderWithProviders(withProbe, { route: '/chat/c1', path: '/*' });
      act(() => useUiStore.setState({ sidebarCollapsed: false }));
      act(() => {
        fireEvent.keyDown(document, { key: 'Escape' });
      });
      expect(useUiStore.getState().sidebarCollapsed).toBe(true);
      act(() => useUiStore.setState({ sidebarCollapsed: false }));
      fireEvent.click(screen.getByRole('button', { name: 'New chat' }));
      expect(useUiStore.getState().sidebarCollapsed).toBe(true);
    });

    it('New workspace closes the drawer and its name prompt stays', () => {
      useUiStore.setState({ sidebarCollapsed: true });
      renderWithProviders(withProbe, { route: '/', path: '/*' });
      act(() => useUiStore.setState({ sidebarCollapsed: false }));
      fireEvent.click(screen.getByRole('button', { name: 'New workspace' }));
      expect(useUiStore.getState().sidebarCollapsed).toBe(true);
      expect(screen.getByRole('textbox')).toBeInTheDocument();
    });
  });
});
