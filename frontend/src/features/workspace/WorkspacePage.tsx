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
  useMediaQuery,
  PHONE_QUERY,
  Window,
} from '@archit342000/console-react';
import { useNavigate, useParams } from 'react-router';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { artifactsKey, fetchArtifactList, type Artifact } from '../../api/filesystem';
import { GonePage } from '../../app/DeadEnds';
import { PageActions, PageTitle } from '../../app/PageTitle';
import { apiRequest } from '../../api/client';
import { chatsApi, queryKeys } from '../../api/chats';
import { Icon } from '../../components/icons/Icon';
import { fullDateTime, whenLabel } from '../../lib/format-time';
import { fileSize } from '../../lib/format-size';
import { languageLabel } from '../../lib/labels';
import { workspaceEmoji, workspaceIconName } from '../../lib/workspace-icon';
import { useUiStore } from '../../state/ui-store';
import { fileIconName, isDirectoryEntry } from '../artifacts/artifact-tree';
import { ArtifactPanel } from '../artifacts/ArtifactPanel';
import type { FileBrowserHandle } from '../artifacts/FileBrowser';
import { IconPickerDialog } from '../sidebar/IconPickerDialog';
import { useChatList, useWorkspaceList } from '../chat/useChatQueries';

/** A file row's second line: where it came from and how big it is, as far as the server knows either. */
function fileSub(a: Artifact, chatTitles: Map<string, string>): string {
  const from = a.source_chat_id ? chatTitles.get(a.source_chat_id) : undefined;
  const size = a.file_size === undefined ? '' : fileSize(a.file_size);
  const line = [from ? `From \u201c${from}\u201d` : '', size].filter(Boolean).join(' \u00b7 ');
  return line || (a.language ? languageLabel(a.language) : 'File');
}

/**
 * Workspace page: its icon and name, its chats as rows, and the files the workspace shares
 * (always shown, one Files section).
 */
export function WorkspacePage() {
  const { workspaceId = '' } = useParams();
  const queryClient = useQueryClient();
  const workspaces = useWorkspaceList();
  const chats = useChatList();
  const files = useQuery({
    queryKey: artifactsKey({ workspaceId }),
    queryFn: () => fetchArtifactList({ workspaceId }),
  });
  const workspace = workspaces.data?.find((w) => w.id === workspaceId);
  const chatTitles = new Map((chats.data ?? []).map((c) => [c.id, c.title || 'Untitled chat']));
  const members = (chats.data ?? []).filter((c) => c.workspace_id === workspaceId);
  const [renaming, setRenaming] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [pickingIcon, setPickingIcon] = useState(false);
  const [viewing, setViewing] = useState<{ fileId: string | null } | null>(null);
  const moreButton = useRef<HTMLButtonElement>(null);
  const phone = useMediaQuery(PHONE_QUERY);
  const panel = useRef<FileBrowserHandle>(null);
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
  /** Nothing typed is lost: the file is saved first, and the window stays open if that fails. */
  const closeFiles = async () => {
    if ((await panel.current?.flush()) !== false) setViewing(null);
  };
  const startChat = () => {
    useUiStore.getState().setNewChatWorkspaceId(workspaceId);
    navigate('/');
  };
  // The server's own placeholder folder is not a file.
  const fileList = (files.data?.files ?? []).filter((a) => !isDirectoryEntry(a));
  // Nothing at all in the workspace: the page is the empty state and nothing else.
  const isEmpty =
    !chats.isPending &&
    !chats.isError &&
    !files.isPending &&
    !files.isError &&
    members.length === 0 &&
    fileList.length === 0;

  const more = (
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
            moreButton.current = el;
          }}
        />
      )}
    />
  );

  return (
    <div className="workspace-view">
      <PageTitle>Workspace</PageTitle>
      {isEmpty ? (
        <EmptyState
          className="workspace-empty"
          title="Nothing in this workspace yet"
          description="Chats you start here are kept together, along with the files they make."
          action={
            <Button variant="primary" onClick={startChat}>
              <Icon name="plus" size={16} />
              Start a chat here
            </Button>
          }
        />
      ) : (
        <div className="ws-column">
          <header className="ws-head">
            <button
              type="button"
              className="ws-head__icon"
              aria-label="Change the workspace icon"
              title="Change icon"
              onClick={() => setPickingIcon(true)}
            >
              {workspaceEmoji(workspace.icon) ? (
                <span className="ws-head__emoji">{workspaceEmoji(workspace.icon)}</span>
              ) : (
                <Icon name={headerIcon} size={22} />
              )}
            </button>
            <div className="ws-head__text">
              <h1 className="ws-head__name" title={workspace.name}>
                {workspace.name}
              </h1>
              <p className="ws-head__stats">
                {members.length} {members.length === 1 ? 'chat' : 'chats'}
                {files.data
                  ? ` \u00b7 ${fileList.length} ${fileList.length === 1 ? 'file' : 'files'}`
                  : ''}
              </p>
            </div>
            {!chats.isPending && !chats.isError ? (
              <Button variant="primary" className="ws-head__new" onClick={startChat}>
                <Icon name="plus" size={16} />
                New chat here
              </Button>
            ) : null}
            {phone ? <PageActions>{more}</PageActions> : more}
          </header>

          <section className="ws-block" aria-labelledby="ws-chats-title">
            <h2 id="ws-chats-title" className="sec">
              Chats
            </h2>
            {members.length > 0 ? (
              <Rows look="boxed" label="Chats in this workspace">
                {members.map((c) => {
                  const when = whenLabel(c.timestamp);
                  const count = c.message_count;
                  const day = /^\d\d:\d\d$/.test(when) ? 'Today' : when;
                  const subText = [
                    day,
                    count === undefined ? '' : `${count} ${count === 1 ? 'message' : 'messages'}`,
                  ]
                    .filter(Boolean)
                    .join(' \u00b7 ');
                  return (
                    <Row
                      key={c.id}
                      start={<Icon name="message-square" size={18} />}
                      title={c.title || 'Untitled chat'}
                      sub={
                        subText ? <time title={fullDateTime(c.timestamp)}>{subText}</time> : undefined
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
              <p className="ws-none">No chats here yet.</p>
            )}
          </section>

          <section className="ws-block" aria-labelledby="ws-files-title">
            <h2 id="ws-files-title" className="sec">
              Files
            </h2>
            {fileList.length > 0 ? (
              <Rows look="boxed" label="Files in this workspace">
                {fileList.map((a) => (
                  <Row
                    key={a.id}
                    start={<Icon name={fileIconName(a.title)} size={18} />}
                    title={a.title.split('/').pop() ?? a.title}
                    sub={fileSub(a, chatTitles)}
                    end={<Icon name="chevron-right" size={16} />}
                    onPress={() => setViewing({ fileId: a.id })}
                  />
                ))}
              </Rows>
            ) : files.isPending ? null : files.isError ? (
              <Notice tone="bad" actionLabel="Try again" onAction={() => void files.refetch()}>
                The files here could not be loaded.
              </Notice>
            ) : (
              <p className="ws-none">No files yet.</p>
            )}
          </section>
        </div>
      )}

      <Window
        open={viewing !== null}
        onClose={() => void closeFiles()}
        title={workspace.name}
        maxWidth={960}
        rule="solid"
        hideClose={phone}
        topBar
        onBack={phone ? () => void closeFiles() : undefined}
      >
        <div className="ws-files">
          <ArtifactPanel
            ref={panel}
            scope={{ workspaceId }}
            initialFileId={viewing?.fileId ?? undefined}
          />
        </div>
      </Window>

      <PromptDialog
        open={renaming}
        anchorRef={moreButton}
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
