import { useLayoutEffect, useRef, useState, type Ref } from 'react';
import { NavLink, useMatch, useNavigate } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { chatsApi, queryKeys } from '../api/chats';
import { discardTemporaryChat, startTemporaryChat } from '../features/chat/temporary-chat';
import { discardNewChatDraft } from '../features/composer/draft-cleanup';
import {
  cx,
  Drawer,
  IconButton,
  PHONE_QUERY,
  Mark,
  PromptDialog,
  showToast,
  Tooltip,
  useMediaQuery,
} from '@archit342000/console-react';
import { Icon } from '../components/icons/Icon';
import { rippleSphere } from '@archit342000/console-sphere';
import { useSidebarResize } from './useSidebarResize';
import { readSidebarCollapsed, useUiStore } from '../state/ui-store';
import { SidebarChats } from '../features/sidebar/RecentChats';
import { useOpenSettings } from '../features/settings/settings-nav';
import { useIsAdmin } from '../state/user-store';

/**
 * The navigation panel (rule book 5.3): the app mark, the three start actions, workspaces and
 * chats, and Settings, System and Logs at the foot. Collapsed, it is a rail of icons with name tags.
 * On a phone the same content is the library's `Drawer`, closed until opened.
 */
export function Sidebar() {
  const collapsedFlag = useUiStore((s) => s.sidebarCollapsed);
  const phone = useMediaQuery(PHONE_QUERY);
  // On a phone the content is a drawer, never the rail.
  const collapsed = collapsedFlag && !phone;
  // Narrowing a window to phone width must not open the drawer by itself (an open panel is not a
  // choice to open the drawer), and leaving phone width gives back what the person chose for the
  // panel (a phone never writes it). A layout effect, so the first frame after a resize never
  // shows the drawer open or the wrong panel.
  const wasPhone = useRef(phone);
  useLayoutEffect(() => {
    if (phone) useUiStore.getState().setSidebarCollapsed(true);
    else if (wasPhone.current)
      useUiStore.setState({ sidebarCollapsed: readSidebarCollapsed(false) });
    wasPhone.current = phone;
  }, [phone]);
  const closeDrawer = () => {
    if (phone) useUiStore.getState().setSidebarCollapsed(true);
  };
  const toggle = useUiStore((s) => s.toggleSidebar);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const openSettings = useOpenSettings();
  const temporaryChatId = useUiStore((s) => s.temporaryChatId);
  const isAdmin = useIsAdmin();
  const aside = useRef<HTMLElement>(null);
  const newWorkspaceRef = useRef<HTMLButtonElement>(null);
  const onHome = useMatch({ path: '/', end: true }) !== null;
  const { resizing, handleProps } = useSidebarResize(aside, phone);

  function toggleTemporary() {
    closeDrawer();
    // Navigate first: the temporary chat is started on the landing page (see shouldDiscardTemporaryChat).
    if (temporaryChatId) {
      void discardTemporaryChat(queryClient);
      navigate('/');
    } else {
      navigate('/');
      startTemporaryChat();
    }
  }
  const [creating, setCreating] = useState(false);

  function newChat() {
    closeDrawer();
    void discardTemporaryChat(queryClient);
    void discardNewChatDraft(queryClient);
    useUiStore.getState().setNewChatWorkspaceId(null);
    navigate('/');
  }

  async function createWorkspace(name: string) {
    setCreating(false);
    if (!name.trim()) return;
    try {
      const ws = await chatsApi.createWorkspace(name.trim());
      await queryClient.invalidateQueries({ queryKey: queryKeys.workspaces });
      navigate(`/workspace/${ws.id}`);
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : 'The workspace could not be created. Try again.',
        'error',
      );
    }
  }

  const body = (
    <>
      <div className="sidebar-header">
        <button
          type="button"
          className="sidebar-brand"
          aria-label="My AI"
          onClick={() => rippleSphere()}
        >
          <Mark app="myai" size={26} />
          <span className="sidebar-text">My AI</span>
        </button>
        {phone ? null : (
          <IconButton
            id="sidebar-toggle"
            icon="panel"
            label={collapsed ? 'Expand the panel' : 'Collapse the panel'}
            aria-expanded={!collapsed}
            onClick={toggle}
          />
        )}
      </div>

      <div className="sidebar-actions">
        <NavRow
          id="new-chat-btn"
          icon="plus"
          label="New chat"
          collapsed={collapsed}
          current={onHome && !temporaryChatId}
          onClick={newChat}
        />
        <NavRow
          id="temp-chat-btn"
          icon="temp-chat"
          label="Temporary chat"
          collapsed={collapsed}
          pressed={Boolean(temporaryChatId)}
          current={Boolean(temporaryChatId)}
          onClick={toggleTemporary}
        />
        {/* The rail has no list, so its one way to a new workspace is here. */}
        {collapsed ? (
          <NavRow
            id="new-folder-btn"
            ref={newWorkspaceRef}
            icon="new-workspace"
            label="New workspace"
            collapsed
            onClick={() => {
              closeDrawer();
              setCreating(true);
            }}
          />
        ) : null}
      </div>

      <div className="sidebar-content">
        <SidebarChats
          newWorkspaceRef={newWorkspaceRef}
          onNewWorkspace={
            collapsed
              ? undefined
              : () => {
                  closeDrawer();
                  setCreating(true);
                }
          }
        />
      </div>

      <div className="sidebar-footer">
        {isAdmin ? <NavRow icon="list" label="Logs" collapsed={collapsed} to="/logs" /> : null}
        <NavRow
          id="settings-trigger"
          icon="sliders"
          label="Settings"
          collapsed={collapsed}
          onClick={() => {
            closeDrawer();
            openSettings('chat');
          }}
        />
      </div>
    </>
  );

  return (
    <>
      {phone ? (
        <Drawer
          open={!collapsedFlag}
          onClose={() => useUiStore.getState().setSidebarCollapsed(true)}
          label="Chats"
          id="sidebar-drawer"
        >
          <div className="sidebar-drawer-body">{body}</div>
        </Drawer>
      ) : (
        <aside
          id="sidebar"
          ref={aside}
          aria-label="Chats"
          className={cx(
            collapsed ? 'sidebar-collapsed' : 'sidebar-expanded',
            resizing && 'resizing',
          )}
        >
          <div className="resize-handle" id="sidebar-resizer" {...handleProps} />
          {body}
        </aside>
      )}
      {/* Outside the panel and the drawer, so it stays when the drawer closes. */}
      <PromptDialog
        open={creating}
        anchorRef={newWorkspaceRef}
        title="New workspace"
        message="Name"
        confirmLabel="Create workspace"
        onCancel={() => setCreating(false)}
        onSubmit={(v) => void createWorkspace(v)}
      />

      <div className="sidebar-footer">
        <FootItem
          id="settings-trigger"
          icon="sliders"
          label="Settings"
          collapsed={collapsed}
          onClick={() => openSettings('list')}
        />
        <FootItem
          id="system-settings-trigger"
          icon="chip"
          label="System"
          collapsed={collapsed}
          onClick={() => openSettings('system')}
        />
        {isAdmin ? <FootItem icon="list" label="Logs" collapsed={collapsed} to="/logs" /> : null}
        {user && !collapsed ? (
          <div
            className="sidebar-user sidebar-text"
            title={`Signed in as ${user.email} (${user.role})`}
          >
            {user.email}
          </div>
        ) : null}
      </div>
    </aside>
  );
}

/**
 * One row of the panel (rule book 5.3): New chat, Temporary chat, Logs, Settings. A link, or a button.
 * The row you are on takes the blue tint. In the rail it shows its name as a tip.
 */
function NavRow({
  id,
  ref,
  icon,
  label,
  collapsed,
  to,
  current,
  pressed,
  className,
  onClick,
}: {
  id?: string;
  ref?: Ref<HTMLButtonElement>;
  icon: 'plus' | 'temp-chat' | 'new-workspace' | 'sliders' | 'list';
  label: string;
  collapsed: boolean;
  to?: string;
  current?: boolean;
  pressed?: boolean;
  className?: string;
  onClick?: () => void;
}) {
  const content = (
    <>
      <Icon name={icon} size={18} />
      <span className="sidebar-text">{label}</span>
    </>
  );
  const item = to ? (
    <NavLink
      to={to}
      id={id}
      aria-label={label}
      className={({ isActive }) => cx('nav-item', isActive && 'active', className)}
    >
      {content}
    </NavLink>
  ) : (
    <button
      type="button"
      id={id}
      ref={ref}
      className={cx('nav-item', current && 'active', className)}
      aria-label={label}
      aria-pressed={pressed}
      aria-current={current ? 'page' : undefined}
      onClick={onClick}
    >
      {content}
    </button>
  );
  return collapsed ? <Tooltip content={label}>{item}</Tooltip> : item;
}
