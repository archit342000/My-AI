import { useRef, useState } from 'react';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  IconButton,
  Menu,
  Notice,
  PromptDialog,
  Row,
  Rows,
  showToast,
  Skeleton,
  TickRule,
} from '@archit342000/console-react';
import { useNavigate, useParams } from 'react-router';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { GonePage } from '../../app/DeadEnds';
import { PageTitle } from '../../app/PageTitle';
import { apiRequest } from '../../api/client';
import { chatsApi, queryKeys } from '../../api/chats';
import { Icon } from '../../components/icons/Icon';
import { fullDateTime, whenLabel } from '../../lib/format-time';
import { workspaceEmoji, workspaceIconName } from '../../lib/workspace-icon';
import { useUiStore } from '../../state/ui-store';
import { ArtifactPanel } from '../artifacts/ArtifactPanel';
import { IconPickerDialog } from '../sidebar/IconPickerDialog';
import { useChatList, useWorkspaceList } from '../chat/useChatQueries';

/**
 * Workspace page: its icon and name, its chats as rows, and the files the workspace shares
 * (always shown, one Files section).
 */
export function WorkspacePage() {
  const { workspaceId = '' } = useParams();
  const queryClient = useQueryClient();
  const workspaces = useWorkspaceList();
  const chats = useChatList();
  const workspace = workspaces.data?.find((w) => w.id === workspaceId);
  const members = (chats.data ?? []).filter((c) => c.workspace_id === workspaceId);
  const [renaming, setRenaming] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [pickingIcon, setPickingIcon] = useState(false);
  const renameButton = useRef<HTMLButtonElement>(null);
  const navigate = useNavigate();

  const rename = useMutation({
    mutationFn: (value: string) =>
      apiRequest(`/api/chats/workspaces/${encodeURIComponent(workspaceId)}`, {
        method: 'PATCH',
        json: { name: value },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.workspaces }),
    onError: (e) =>
      showToast(
        e instanceof Error ? e.message : 'The workspace could not be renamed. Try again.',
        'error',
      ),
  });

  const setIcon = useMutation({
    mutationFn: (icon: string | null) => chatsApi.setWorkspaceIcon(workspaceId, icon),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.workspaces }),
    onError: (e) =>
      showToast(
        e instanceof Error ? e.message : 'The icon could not be changed. Try again.',
        'error',
      ),
  });

  const remove = useMutation({
    mutationFn: () =>
      apiRequest(`/api/chats/workspaces/${encodeURIComponent(workspaceId)}`, { method: 'DELETE' }),
    onSuccess: async () => {
      showToast('Workspace deleted', 'success');
      // Leave first: refreshing the list while still here would flash "no longer exists".
      navigate('/', { replace: true });
      await queryClient.invalidateQueries({ queryKey: queryKeys.workspaces });
      await queryClient.invalidateQueries({ queryKey: queryKeys.chats });
    },
    onError: (e) =>
      showToast(
        e instanceof Error ? e.message : 'The workspace could not be deleted. Try again.',
        'error',
      ),
  });

  if (!workspace) {
    if (workspaces.isPending) {
      return (
        <div
          className="workspace-view"
          role="status"
          aria-label="Loading the workspace"
          aria-busy="true"
        >
          <Skeleton width="38%" height="28px" />
          <div className="workspace-chat-grid">
            {[0, 1, 2].map((i) => (
              <div key={i} className="workspace-chat-card workspace-chat-card--placeholder">
                <Skeleton width="40%" />
                <Skeleton width="82%" height="16px" />
              </div>
            ))}
          </div>
          <Skeleton width="100%" height="260px" />
        </div>
      );
    }
    if (workspaces.isError) {
      return (
        <EmptyState
          className="page-problem"
          drawing="broke"
          title="Couldn't open this workspace"
          description="Something went wrong on the way. Your chats and files are safe."
          action={
            <Button variant="quiet" onClick={() => void workspaces.refetch()}>
              Try again
            </Button>
          }
        />
      );
    }
    return <GonePage what="workspace" />;
  }

  const headerIcon = workspaceIconName(workspace.icon);
  const startChat = () => {
    useUiStore.getState().setNewChatWorkspaceId(workspaceId);
    navigate('/');
  };
  return (
    <div className="workspace-view">
      <PageTitle>Workspace</PageTitle>
      <header className="ws-head">
        <button
          type="button"
          className="ui-icon-button ws-head__icon"
          aria-label="Change the workspace icon"
          title="Change icon"
          onClick={() => setPickingIcon(true)}
        >
          {workspaceEmoji(workspace.icon) ? (
            <span className="ws-head__emoji">{workspaceEmoji(workspace.icon)}</span>
          ) : (
            <Icon name={headerIcon} size={24} />
          )}
        </button>
        <div className="ws-head__text">
          <h1 className="ws-head__name" title={workspace.name}>
            {workspace.name}
          </h1>
          <p className="dat keep ws-head__stats">
            {members.length} {members.length === 1 ? 'chat' : 'chats'}
          </p>
        </div>
        <Menu
          label="This workspace"
          items={[
            { id: 'rename', label: 'Rename', icon: 'edit', onSelect: () => setRenaming(true) },
            {
              id: 'icon',
              label: 'Change icon',
              icon: 'grid',
              onSelect: () => setPickingIcon(true),
            },
            { type: 'separator', id: 'sep' },
            {
              id: 'delete',
              label: 'Delete workspace',
              icon: 'trash',
              danger: true,
              onSelect: () => setConfirming(true),
            },
          ]}
          trigger={(props) => (
            <IconButton
              icon="more"
              label="More for this workspace"
              {...props}
              ref={(el) => {
                props.ref.current = el;
                renameButton.current = el;
              }}
            />
          )}
        />
        {members.length > 0 ? (
          <Button variant="primary" className="ws-head__new" onClick={startChat}>
            <Icon name="plus" size={16} />
            New chat here
          </Button>
        ) : null}
      </header>

      <section className="ws-block" aria-labelledby="ws-chats-title">
        <div className="block-head">
          <h2 id="ws-chats-title" className="sec">
            Chats
          </h2>
          <TickRule />
        </div>
        {members.length > 0 ? (
          <Rows look="boxed" label="Chats in this workspace">
            {members.map((c) => {
              const when = whenLabel(c.timestamp);
              return (
                <Row
                  key={c.id}
                  start={<Icon name="message-square" size={18} />}
                  title={c.title || 'Untitled chat'}
                  sub={
                    when ? (
                      <time title={fullDateTime(c.timestamp)}>
                        {/^\d\d:\d\d$/.test(when) ? `Today · ${when}` : when}
                      </time>
                    ) : undefined
                  }
                  end={<Icon name="chevron-right" size={16} />}
                  onPress={() => navigate(`/chat/${c.id}`)}
                />
              );
            })}
          </Rows>
        ) : chats.isPending ? null : chats.isError ? (
          <Notice tone="bad" actionLabel="Try again" onAction={() => void chats.refetch()}>
            The chats here could not be loaded.
          </Notice>
        ) : (
          <EmptyState
            className="workspace-empty"
            title="Nothing in this workspace yet"
            description="Chats you start here are kept together, along with the files they make."
            action={
              <Button variant="primary" onClick={startChat}>
                Start a chat here
              </Button>
            }
          />
        )}
      </section>

      <section className="ws-block" aria-labelledby="ws-files-title">
        <div className="block-head">
          <h2 id="ws-files-title" className="sec">
            Files
          </h2>
          <TickRule />
        </div>
        <div className="artifact-inline">
          <ArtifactPanel scope={{ workspaceId }} />
        </div>
      </section>

      <PromptDialog
        open={renaming}
        anchorRef={renameButton}
        title="Rename workspace"
        message="Workspace name"
        initialValue={workspace.name}
        onCancel={() => setRenaming(false)}
        onSubmit={(value) => {
          const next = value.trim();
          setRenaming(false);
          if (next && next !== workspace.name) rename.mutate(next);
        }}
      />
      <IconPickerDialog
        open={pickingIcon}
        current={workspace.icon}
        onCancel={() => setPickingIcon(false)}
        onPick={(icon) => {
          setPickingIcon(false);
          if ((icon ?? null) !== (workspace.icon ?? null)) setIcon.mutate(icon);
        }}
      />
      <ConfirmDialog
        open={confirming}
        title="Delete this workspace?"
        message={`"${workspace.name}" will be deleted with its files. Its chats stay, outside any workspace. This cannot be undone.`}
        confirmLabel="Delete workspace"
        danger
        onCancel={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false);
          remove.mutate();
        }}
      />
    </div>
  );
}
