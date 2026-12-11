import { useEffect, useRef, useState } from 'react';
import {
  Button,
  DeadEnd,
  IconButton,
  isPhoneWidth,
  PHONE_QUERY,
  useMediaQuery,
  Sphere,
  TickRule,
  ToastViewport,
} from '@archit342000/console-react';
import { useQueryClient } from '@tanstack/react-query';
import { discardTemporaryChat, shouldDiscardTemporaryChat } from '../features/chat/temporary-chat';
import { Outlet, useLocation } from 'react-router';
import { Icon } from '../components/icons/Icon';
import { usePlatformClass } from '../hooks/usePlatformClass';
import { useThemeSync } from '../hooks/useThemeSync';
import { useModalStore } from '../state/modal-store';
import { useUiStore } from '../state/ui-store';
import { useUserStore } from '../state/user-store';
import { discardNewChatDraft } from '../features/composer/draft-cleanup';
import { useDraftCleanup } from '../features/composer/useDraftCleanup';
import { FilesButton } from './FilesButton';
import { HeaderStatus } from './HeaderStatus';
import { OnOpenSphere } from './OnOpenSphere';
import { PageActionsSlot, PageTitleSlot } from './page-header-context';
import { Sidebar } from './Sidebar';
import { ChatMenuProvider } from '../features/sidebar/ChatMenuProvider';
import { DialogHost } from '../features/settings/DialogHost';
import { useHomeBeneath } from '../hooks/useHomeBeneath';
import { SettingsPage } from '../features/settings/SettingsPage';
import { sectionFromSearch } from '../features/settings/settings-nav';
import { Composer } from '../features/composer/Composer';

/** App frame: animated background, sidebar, routed main area, toasts. */
export function RootLayout() {
  const themeMode = useUiStore((s) => s.themeMode);
  const glassMode = useUiStore((s) => s.glassMode);
  useThemeSync(themeMode, glassMode);
  usePlatformClass();
  // The place in the header where the open page puts its title.
  const [titleSlot, setTitleSlot] = useState<HTMLElement | null>(null);
  const [actionsSlot, setActionsSlot] = useState<HTMLElement | null>(null);
  const phone = useMediaQuery(PHONE_QUERY);
  const queryClient = useQueryClient();
  // Unsent files are deleted when the page closes, whichever route is open.
  useDraftCleanup();
  const location = useLocation();
  const path = location.pathname;
  useHomeBeneath();
  const previousPath = useRef(path);
  // Leaving the landing page abandons a temporary chat. Keyed on the path only, so starting a chat
  // (which changes the id) never discards it.
  useEffect(() => {
    const hasTemporary = useUiStore.getState().temporaryChatId !== null;
    if (shouldDiscardTemporaryChat(previousPath.current, path, hasTemporary)) {
      void discardTemporaryChat(queryClient);
    }
    // Files staged for a new chat that was never sent are abandoned when the user leaves the landing page.
    // (A send clears them first, so starting a chat never gets here with files.)
    if (previousPath.current === '/' && path !== '/') void discardNewChatDraft(queryClient);
    previousPath.current = path;
  }, [path, queryClient]);
  // On phones the sidebar overlays the page, so close it after navigating.
  useEffect(() => {
    if (isPhoneWidth()) useUiStore.getState().setSidebarCollapsed(true);
  }, [path]);
  // A dialog opened from the drawer covers the page, so the drawer closes (phone widths only).
  const settingsOpen = sectionFromSearch(location.search) !== null;
  const dialogOpen = useModalStore((s) => s.open !== null) || settingsOpen;
  useEffect(() => {
    if (dialogOpen && isPhoneWidth()) useUiStore.getState().setSidebarCollapsed(true);
  }, [dialogOpen]);
  const sidebarCollapsed = useUiStore((s) => s.sidebarCollapsed);
  const temporaryChatId = useUiStore((s) => s.temporaryChatId);
  // On the greeting the status light stands above the words. In the header it shows only where the drawings
  // have it: a chat and a temporary chat on the computer. A phone's top bar has none (the thought box and
  // the message box say what is going on), nor do the workspace, logs, file and dead-end screens.
  const onChat = path.startsWith('/chat/') || (path === '/' && temporaryChatId !== null);
  const lightInHeader = onChat && !phone;
  const sessionExpired = useUserStore((s) => s.sessionExpired);
  // The phone's drawer gives focus back to what opened it, but that is this menu button, which is
  // hidden while the drawer is open. So once the drawer has closed, focus goes to the button,
  // unless it already moved on to something the close opened (a dialog, a menu).
  const menuButton = useRef<HTMLButtonElement>(null);
  const drawerWasOpen = useRef(false);
  useEffect(() => {
    const open = !sidebarCollapsed;
    if (drawerWasOpen.current && !open && isPhoneWidth()) {
      const active = document.activeElement;
      if (!active || active === document.body) menuButton.current?.focus();
    }
    drawerWasOpen.current = open;
  }, [sidebarCollapsed]);

  const reloadButton = (
    <Button variant="primary" onClick={() => window.location.reload()}>
      <Icon name="refresh-cw" size={16} />
      Reload
    </Button>
  );

  return (
    <ChatMenuProvider>
      <Sphere />
      {sessionExpired ? (
        // Nothing in the navigation can be used any more, so only the way on is shown.
        <div id="app-root" className="session-ended">
          <DeadEnd quiet drawing="offline" title="Your session has expired." actions={reloadButton}>
            Reload to sign in again. Nothing you typed has been sent.
          </DeadEnd>
        </div>
      ) : (
        <div id="app-root">
          <Sidebar />
          <main>
            <header className="main-head">
              <OnOpenSphere className="main-head__row">
                <IconButton
                  ref={menuButton}
                  className="mobile-topbar"
                  icon="menu"
                  label={sidebarCollapsed ? 'Open the panel' : 'Close the panel'}
                  tooltip={false}
                  aria-expanded={!sidebarCollapsed}
                  hidden={!sidebarCollapsed}
                  onClick={() => useUiStore.getState().toggleSidebar()}
                />
                <div className="main-title" ref={setTitleSlot} />
                <div className="main-head__right">
                  {lightInHeader ? <HeaderStatus /> : null}
                  <FilesButton />
                  <div className="main-head__actions" ref={setActionsSlot} />
                </div>
              </OnOpenSphere>
            </header>
            <TickRule className="main-rule" />
            <PageTitleSlot.Provider value={titleSlot}>
              <PageActionsSlot.Provider value={actionsSlot}>
                <Outlet />
              </PageActionsSlot.Provider>
            </PageTitleSlot.Provider>
            {/* One composer for the landing page and chats, so a route change never remounts it. */}
            {path === '/' || path.startsWith('/chat/') ? <Composer /> : null}
            {/* Settings lie over the page: what is underneath stays as it was (a chat keeps its own values). */}
            {settingsOpen ? <SettingsPage /> : null}
          </main>
        </div>
      )}
      <DialogHost />
      <ToastViewport />
    </ChatMenuProvider>
  );
}
