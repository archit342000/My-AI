import { useRef, useState, type ReactNode } from 'react';
import { useMatch, useNavigate } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { chatsApi, queryKeys } from '../../api/chats';
import {
  ConfirmDialog,
  isPhoneWidth,
  Menu,
  type MenuEntry,
  PromptDialog,
  showToast,
} from '@archit342000/console-react';
import { IconPickerDialog } from './IconPickerDialog';
import { useUiStore } from '../../state/ui-store';
import { workspaceIconName } from '../../lib/workspace-icon';
import { useChatList, useWorkspaceList } from '../chat/useChatQueries';
import { stopIfStreaming } from '../chat/send-turn';
import { ChatMenuCtx, type Target } from './chat-menu-context';

/** The least width of the chat menu; the header's button places the menu by it. */
export const CHAT_MENU_WIDTH = 248;

type Pending = { op: 'rename' | 'delete' | 'icon' | 'move-new'; target: Target } | null;

/**
 * Owns the menu of a chat or a workspace and every dialog it leads to (rename, move, icon, delete).
 * It sits above the navigation panel and the page, so the dialogs stay mounted when the phone's
 * navigation drawer closes (the drawer renders nothing while it is shut).
 */
export function ChatMenuProvider({ children }: { children: ReactNode }) {
  const chats = useChatList();
  const workspaces = useWorkspaceList();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  // The chat on screen, read when a slow delete finishes rather than when it was asked for.
  const openChatId = useRef<string | undefined>(undefined);
  openChatId.current = useMatch('/chat/:chatId')?.params.chatId;
  const [menu, setMenu] = useState<{ target: Target; x: number; y: number } | null>(null);
  const [pending, setPending] = useState<Pending>(null);
  // The row whose menu was opened: the rename and new-workspace pop-ups attach to it.
  const anchorRef = useRef<HTMLElement | null>(null);

  /**
   * Runs a change and refreshes what shows it, whether it went through or stopped halfway (a new
   * workspace may exist though the move after it failed). `false` after a failure, toasted.
   */
  async function run(action: () => Promise<unknown>, failure: string, chatId?: string) {
    let done = true;
    try {
      await action();
    } catch (err) {
      done = false;
      showToast(err instanceof Error ? err.message : failure, 'error');
    }
    await queryClient.invalidateQueries({ queryKey: queryKeys.chats });
    await queryClient.invalidateQueries({ queryKey: queryKeys.workspaces });
    // The open chat's own page (its title, its workspace) reads the chat itself, not the list.
    if (chatId) await queryClient.invalidateQueries({ queryKey: queryKeys.chat(chatId) });
    return done;
  }

  function menuItems(target: Target): MenuEntry[] {
    if (target.kind === 'chat') {
      const { chat } = target;
      const destinations: MenuEntry[] = (workspaces.data ?? [])
        .filter((w) => w.id !== chat.workspace_id)
        .map((w) => ({
          id: `move-${w.id}`,
          type: 'item' as const,
          label: w.name,
          icon: workspaceIconName(w.icon),
          onSelect: () =>
            void run(
              () => chatsApi.patch(chat.id, { workspace_id: w.id }),
              'The chat could not be moved. Try again.',
              chat.id,
            ),
        }));
      const submenu: MenuEntry[] = [...destinations];
      if (chat.workspace_id) {
        if (submenu.length) submenu.push({ type: 'separator', id: 'move-sep' });
        submenu.push({
          id: 'move-none',
          type: 'item',
          label: 'Remove from workspace',
          icon: 'close',
          onSelect: () =>
            void run(
              () => chatsApi.patch(chat.id, { workspace_id: null }),
              'The chat could not be moved. Try again.',
              chat.id,
            ),
        });
      }
      const moveToWorkspace: MenuEntry = {
        type: 'submenu',
        id: 'move',
        label: 'Move to a workspace',
        icon: 'folder',
        searchable: (workspaces.data ?? []).length > 8,
        items: submenu,
      };
      // The order of the design's reference: rename, move, a rule, and the destructive one last.
      return [
        {
          id: 'rename',
          label: 'Rename',
          icon: 'edit',
          onSelect: () => setPending({ op: 'rename', target }),
        },
        ...(submenu.length ? [moveToWorkspace] : []),
        {
          id: 'move-new',
          label: 'Move to a new workspace',
          icon: 'plus',
          onSelect: () => setPending({ op: 'move-new', target }),
        },
        { type: 'separator', id: 'sep-danger' },
        {
          id: 'delete',
          label: 'Delete',
          icon: 'trash',
          danger: true,
          onSelect: () => setPending({ op: 'delete', target }),
        },
      ];
    }
    const { workspace } = target;
    return [
      {
        id: 'rename',
        label: 'Rename',
        icon: 'edit',
        onSelect: () => setPending({ op: 'rename', target }),
      },
      {
        id: 'icon',
        label: 'Change icon',
        icon: 'grid',
        onSelect: () => setPending({ op: 'icon', target }),
      },
      { type: 'separator', id: 'sep-actions' },
      {
        id: 'uncategorize',
        label: 'Move all chats out',
        icon: 'close',
        onSelect: () =>
          void run(
            async () => {
              for (const c of (chats.data ?? []).filter((x) => x.workspace_id === workspace.id))
                await chatsApi.patch(c.id, { workspace_id: null });
            },
            'The chats could not be moved out. Try again.',
            openChatId.current,
          ),
      },
      { type: 'separator', id: 'sep-danger' },
      {
        id: 'delete',
        label: 'Delete',
        icon: 'trash',
        danger: true,
        onSelect: () => setPending({ op: 'delete', target }),
      },
    ];
  }

  function targetName(t: Target): string {
    return t.kind === 'chat' ? t.chat.title || 'Untitled chat' : t.workspace.name;
  }

  async function confirmDelete(t: Target) {
    if (t.kind === 'chat') {
      // A chat that is generating is stopped first (the server's delete does not stop its turn).
      const deleted = await run(async () => {
        await stopIfStreaming(t.chat.id, Boolean(t.chat.is_running));
        return chatsApi.remove(t.chat.id);
      }, 'It could not be deleted. Try again.');
      // The chat is gone, so its own query is not refreshed (it would only ask for a 404).
      // Only a chat that is gone gives way to Home, and only if it is still the one on screen.
      if (deleted && openChatId.current === t.chat.id) {
        navigate('/', { replace: true });
      }
    } else {
      await run(
        () => chatsApi.deleteWorkspace(t.workspace.id),
        'It could not be deleted. Try again.',
        // Its chats move out of it, the open one too.
        openChatId.current,
      );
    }
  }

  async function submitRename(t: Target, value: string) {
    const name = value.trim();
    if (!name || name === targetName(t)) return;
    if (t.kind === 'chat')
      await run(
        () => chatsApi.patch(t.chat.id, { title: name }),
        'The name could not be changed. Try again.',
        t.chat.id,
      );
    else
      await run(
        () => chatsApi.renameWorkspace(t.workspace.id, name),
        'The name could not be changed. Try again.',
      );
  }

  return (
    <ChatMenuCtx.Provider
      value={(target, x, y, from) => {
        anchorRef.current = from;
        // The phone's drawer traps focus and would pull Tab back from the menu, so it closes first.
        if (isPhoneWidth()) useUiStore.getState().setSidebarCollapsed(true);
        setMenu({ target, x, y });
      }}
    >
      {children}
      <Menu
        label={menu ? targetName(menu.target) : 'Chat actions'}
        point={menu ? { x: menu.x, y: menu.y } : null}
        items={menu ? menuItems(menu.target) : []}
        minWidth={CHAT_MENU_WIDTH}
        onClose={() => setMenu(null)}
      />
      <PromptDialog
        open={pending?.op === 'rename'}
        anchorRef={anchorRef}
        title={pending?.target.kind === 'workspace' ? 'Rename workspace' : 'Rename chat'}
        message="Name"
        initialValue={pending ? targetName(pending.target) : ''}
        confirmLabel="Rename"
        onCancel={() => setPending(null)}
        onSubmit={(v) => {
          const t = pending?.target;
          setPending(null);
          if (t) void submitRename(t, v);
        }}
      />
      <PromptDialog
        open={pending?.op === 'move-new'}
        anchorRef={anchorRef}
        title="Move to a new workspace"
        message="Name of the new workspace"
        confirmLabel="Create and move"
        onCancel={() => setPending(null)}
        onSubmit={(v) => {
          const t = pending?.target;
          setPending(null);
          if (t?.kind === 'chat' && v.trim()) {
            void run(
              async () => {
                const ws = await chatsApi.createWorkspace(v.trim());
                await chatsApi.patch(t.chat.id, { workspace_id: ws.id });
              },
              'The chat could not be moved. Try again.',
              t.chat.id,
            );
          }
        }}
      />
      <IconPickerDialog
        open={pending?.op === 'icon'}
        current={pending?.target.kind === 'workspace' ? pending.target.workspace.icon : null}
        onCancel={() => setPending(null)}
        onPick={(icon) => {
          const t = pending?.target;
          setPending(null);
          if (t?.kind === 'workspace')
            void run(
              () => chatsApi.setWorkspaceIcon(t.workspace.id, icon),
              'The icon could not be changed. Try again.',
            );
        }}
      />
      <ConfirmDialog
        open={pending?.op === 'delete'}
        title={
          pending?.target.kind === 'workspace' ? 'Delete this workspace?' : 'Delete this chat?'
        }
        message={
          pending?.target.kind === 'workspace'
            ? `“${pending ? targetName(pending.target) : ''}” will be deleted. Its chats are kept and move out of the workspace.`
            : `“${pending ? targetName(pending.target) : ''}” will be deleted, with its messages and files. This cannot be undone.`
        }
        confirmLabel={pending?.target.kind === 'workspace' ? 'Delete workspace' : 'Delete chat'}
        danger
        onCancel={() => setPending(null)}
        onConfirm={() => {
          const t = pending?.target;
          setPending(null);
          if (t) void confirmDelete(t);
        }}
      />
    </ChatMenuCtx.Provider>
  );
}
