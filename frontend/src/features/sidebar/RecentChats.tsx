import { useRef, useState } from 'react';
import { NavLink, useNavigate } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { chatsApi, queryKeys } from '../../api/chats';
import { showToast, SkeletonLines } from '@archit342000/console-react';
import { useLongPress } from './useLongPress';
import { useOpenChatMenu } from './useOpenChatMenu';
import { useUiStore } from '../../state/ui-store';
import { Icon } from '../../components/icons/Icon';
import { workspaceEmoji, workspaceIconName } from '../../lib/workspace-icon';
import { isWorkspaceExpanded, setWorkspaceExpanded } from '../../lib/workspace-prefs';
import type { ChatSummary, Workspace } from '../../api/types';
import { useChatList, useWorkspaceList } from '../chat/useChatQueries';
import { dayGroup, whenLabel } from '../../lib/format-time';

/** The chat list is grouped by day (rule book 5.3). */
const DAY_GROUPS = [
  { key: 'today', label: 'Today' },
  { key: 'earlier', label: 'Earlier' },
] as const;

/** Sidebar lists: workspaces with their chats, then recent chats outside any workspace. */
export function SidebarChats() {
  const chats = useChatList();
  const workspaces = useWorkspaceList();
  const temporaryChatId = useUiStore((s) => s.temporaryChatId);
  const all = (chats.data ?? []).filter((c) => c.id !== temporaryChatId);
  const loose = all.filter((c) => !c.workspace_id);

  return (
    <>
      {workspaces.data && workspaces.data.length > 0 ? (
        <div id="folders-sidebar-section" className="sidebar-section">
          <div className="sidebar-section-label sec">
            <span className="sidebar-text">Workspaces</span>
          </div>
          <div id="folder-list" className="folder-list">
            {workspaces.data.map((ws) => (
              <WorkspaceFolder
                key={ws.id}
                workspace={ws}
                chats={all.filter((c) => c.workspace_id === ws.id)}
              />
            ))}
          </div>
        </div>
      ) : null}

      <div id="recent-chats-sidebar-section" className="sidebar-section">
        <div id="chat-history-list" className="chat-history-scroll">
          {/* Loading, a problem and "nothing yet" each have their own line: never a blank panel. */}
          {chats.isPending ? (
            <SkeletonLines
              className="side-state sidebar-text"
              label="Loading your chats"
              widths={['70%', '85%', '60%', '78%', '66%']}
            />
          ) : chats.isError ? (
            <div className="side-state sidebar-text" role="alert">
              <p className="ui-hint">Couldn't load your chats.</p>
              <button
                type="button"
                className="ui-button ui-button--ghost ui-button--sm"
                onClick={() => void chats.refetch()}
              >
                Try again
              </button>
            </div>
          ) : all.length === 0 ? (
            <p className="ui-hint side-state sidebar-text">
              No chats yet. Start one and it will appear here.
            </p>
          ) : null}
          {DAY_GROUPS.map(({ key, label }) => {
            const rows = loose.filter((c) => dayGroup(c.timestamp) === key);
            if (rows.length === 0) return null;
            return (
              <div key={key} className="sidebar-list" role="group" aria-label={label}>
                <div className="sidebar-section-label sec">
                  <span className="sidebar-text">{label}</span>
                </div>
                {rows.map((c) => (
                  <ChatLink key={c.id} chat={c} />
                ))}
              </div>
            );
          })}
        </div>
      </div>
    </>
  );
}

/** The workspace's own icon when it names a known one, else the generic grid. */
function WorkspaceFolder({ workspace, chats }: { workspace: Workspace; chats: ChatSummary[] }) {
  const openMenu = useOpenChatMenu();
  const queryClient = useQueryClient();
  const [dragOver, setDragOver] = useState(false);
  const navigate = useNavigate();
  const header = useRef<HTMLDivElement>(null);
  const press = useLongPress((x, y) =>
    openMenu({ kind: 'workspace', workspace }, x, y, header.current),
  );
  const [expanded, setExpanded] = useState(() => isWorkspaceExpanded(workspace.name));
  const iconName = workspaceIconName(workspace.icon);

  function toggle() {
    const next = !expanded;
    setExpanded(next);
    setWorkspaceExpanded(workspace.name, next);
  }

  return (
    <div
      className={`folder-item${expanded ? ' expanded' : ''}`}
      data-workspace-id={workspace.id}
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        const chatId = e.dataTransfer.getData('text/plain');
        if (!chatId) return;
        void chatsApi
          .patch(chatId, { workspace_id: workspace.id })
          .then(() =>
            Promise.all([
              queryClient.invalidateQueries({ queryKey: queryKeys.chats }),
              queryClient.invalidateQueries({ queryKey: queryKeys.workspaces }),
            ]),
          )
          .catch((err) =>
            showToast(
              err instanceof Error ? err.message : 'The chat could not be moved. Try again.',
              'error',
            ),
          );
      }}
    >
      <div
        ref={header}
        className={`folder-header${dragOver ? ' drag-over' : ''}`}
        {...press}
        onClick={() => navigate(`/workspace/${workspace.id}`)}
        onContextMenu={(e) => {
          e.preventDefault();
          openMenu({ kind: 'workspace', workspace }, e.clientX, e.clientY, e.currentTarget);
        }}
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            navigate(`/workspace/${workspace.id}`);
          }
        }}
      >
        <span
          className="folder-chevron-wrapper"
          onClick={(e) => {
            e.stopPropagation();
            toggle();
          }}
        >
          <Icon name="chevron-right" size={14} className="folder-chevron" />
        </span>
        <div className="folder-title">
          {workspaceEmoji(workspace.icon) ? (
            <span className="folder-emoji">{workspaceEmoji(workspace.icon)}</span>
          ) : (
            <Icon name={iconName} size={18} className="folder-icon" />
          )}
          <span className="folder-name">{workspace.name}</span>
        </div>
        <span className="folder-count">{chats.length}</span>
      </div>
      {expanded ? (
        <div className="folder-content">
          {chats.map((c) => (
            <ChatLink key={c.id} chat={c} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function ChatLink({ chat }: { chat: ChatSummary }) {
  const openMenu = useOpenChatMenu();
  const row = useRef<HTMLDivElement>(null);
  const press = useLongPress((x, y) => openMenu({ kind: 'chat', chat }, x, y, row.current));
  const title = chat.title || 'Untitled chat';
  const when = whenLabel(chat.timestamp);
  return (
    <div className="chat-row" ref={row}>
      <NavLink
        draggable
        onDragStart={(e) => e.dataTransfer.setData('text/plain', chat.id)}
        to={`/chat/${chat.id}`}
        {...press}
        onContextMenu={(e) => {
          e.preventDefault();
          openMenu({ kind: 'chat', chat }, e.clientX, e.clientY, row.current);
        }}
        className={({ isActive }) => `chat-list-item${isActive ? ' active' : ''}`}
      >
        <div className="chat-list-item-title">
          <span className="chat-list-item-text">{title}</span>
        </div>
        {when ? <span className="chat-list-item-when dat keep">{when}</span> : null}
      </NavLink>
      <button
        type="button"
        className="chat-row__more ui-icon-button ui-icon-button--sm"
        aria-label={`More for ${title}`}
        aria-haspopup="menu"
        onClick={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          openMenu({ kind: 'chat', chat }, box.left, box.bottom + 4, row.current);
        }}
      >
        <Icon name="more" size={16} />
      </button>
    </div>
  );
}
