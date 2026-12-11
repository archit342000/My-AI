import { useEffect, useRef, useState } from 'react';
import {
  Button,
  DeadEnd,
  IconButton,
  isPhoneWidth,
  pushModal,
  Sphere,
  TickRule,
  ToastViewport,
  trapFocus,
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
import { DialogHost } from '../features/settings/DialogHost';
import { useHomeBeneath } from '../hooks/useHomeBeneath';
import { SettingsPage } from '../features/settings/SettingsPage';
import { TemporaryNote } from '../features/composer/TemporaryNote';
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
  const sessionExpired = useUserStore((s) => s.sessionExpired);
  const reloadButton = (
    <Button variant="primary" onClick={() => window.location.reload()}>
      <Icon name="refresh-cw" size={16} />
      Reload
    </Button>
  );
  // On phones the sidebar is a drawer: Escape closes it (through the modal stack, so it stays
  // the top-most layer) and the scrim or the top bar button closes it.
  useEffect(() => {
    // Nothing to trap or close once the session has ended: the drawer is gone with the navigation.
    if (sidebarCollapsed || sessionExpired || !isPhoneWidth()) return undefined;
    const drawer = document.getElementById('sidebar');
    const releaseTrap = drawer ? trapFocus(drawer) : undefined;
    const releaseModal = pushModal(() => useUiStore.getState().setSidebarCollapsed(true));
    return () => {
      releaseModal();
      releaseTrap?.();
    };
  }, [sidebarCollapsed, sessionExpired]);

  return (
    <>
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
          {sidebarCollapsed ? null : (
            <button
              type="button"
              className="sidebar-scrim"
              aria-label="Close the panel"
              onClick={() => useUiStore.getState().setSidebarCollapsed(true)}
            />
          )}
          <Sidebar />
          <main>
            <header className="main-head">
              <OnOpenSphere className="main-head__row">
                <IconButton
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
                  <div className="main-head__actions" ref={setActionsSlot} />
                  <HeaderStatus />
                  <FilesButton />
                </div>
              </OnOpenSphere>
            </header>
            <TickRule className="main-rule" />
            <TemporaryNote />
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
    </>
  );
}
