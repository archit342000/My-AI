import { GonePage } from '../../app/DeadEnds';
import { PageActions } from '../../app/PageActions';
import { PageTitle } from '../../app/PageTitle';
import { useEffect, useLayoutEffect, useState } from 'react';
import { useParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../../api/client';
import type { ChatSummary } from '../../api/types';
import { chatsApi, queryKeys } from '../../api/chats';
import { Notice, showToast, Skeleton } from '@archit342000/console-react';
import { toTurns } from '../../lib/chat-model';
import { useStreamStore } from '../../state/stream-store';
import { useUiStore } from '../../state/ui-store';
import { ArtifactDrawer } from '../artifacts/ArtifactDrawer';
import { ChatMenuButton } from './ChatMenuButton';
import { ForkOrigin } from './ForkOrigin';
import { MessageList } from './MessageList';
import { reattachTurn } from './send-turn';
import { useChatDetail } from './useChatQueries';
import { useChatSettings } from './useChatSettings';

/** Header pill with click-to-rename (legacy `#chat-title-display`). */
function ChatTitle({
  chatId,
  title,
  after,
}: {
  chatId: string;
  title: string;
  /** Shown beside the title (where a fork came from). */
  after?: React.ReactNode;
}) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(title);

  async function commit() {
    const next = draft.trim();
    setEditing(false);
    if (!next || next === title) return;
    try {
      await chatsApi.patch(chatId, { title: next });
      await queryClient.invalidateQueries({ queryKey: queryKeys.chat(chatId) });
      await queryClient.invalidateQueries({ queryKey: queryKeys.chats });
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "Couldn't rename the chat. Try again.",
        'error',
      );
    }
  }

  return (
    <div id="chat-title-header" className="chat-title-header">
      <div className="chat-title-row">
        {editing ? (
          <input
            className="chat-title-display chat-title-input"
            autoFocus
            aria-label="Chat title"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => void commit()}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void commit();
              if (e.key === 'Escape') setEditing(false);
            }}
          />
        ) : (
          <div
            id="chat-title-display"
            className="chat-title-display"
            role="button"
            tabIndex={0}
            title="Rename chat"
            onClick={() => {
              setDraft(title);
              setEditing(true);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                setDraft(title);
                setEditing(true);
              }
            }}
          >
            <span className="title-text">{title}</span>
            <span className="header-rename-icon">
              <svg
                width="12"
                height="12"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M17 3a2.828 2.828 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z" />
              </svg>
            </span>
          </div>
        )}
      </div>
      {after}
    </div>
  );
}

/** The shape of a conversation while it loads: what was asked on the right, then the lines of an answer in the order drawn. */
function ChatSkeleton() {
  return (
    <div className="chat-loading" role="status" aria-label="Loading the chat" aria-busy="true">
      <div className="chat-loading__asked">
        <Skeleton />
      </div>
      {['92%', '97%', '64%', '88%', '40%'].map((w) => (
        <Skeleton key={w} width={w} />
      ))}
    </div>
  );
}

/** A chat: its title in the header, the conversation, and the Files panel when it is open. */
export function ChatPage() {
  const { chatId } = useParams();
  const { data, error, isPending, refetch } = useChatDetail(chatId);
  useChatSettings(chatId);
  const queryClient = useQueryClient();
  // While the chat loads, its name is already known from the list: the header says it at once. The list is
  // read from the cache and not watched, so opening a chat never asks the server for the list again.
  const listed = queryClient
    .getQueryData<ChatSummary[]>(queryKeys.chats)
    ?.find((c) => c.id === chatId);
  const streaming = useStreamStore((s) => s.chatId);
  const artifactsOpen = useUiStore((s) => s.artifactsOpen);

  // The header's Files button waits for the chat: a loading chat has the title alone, as drawn.
  useLayoutEffect(() => {
    useUiStore.getState().setChatLoading(isPending);
    return () => useUiStore.getState().setChatLoading(false);
  }, [isPending]);

  // A file request belongs to the chat it was made in: leaving the chat drops it.
  useEffect(() => () => useUiStore.getState().clearRequestedArtifact(), [chatId]);

  // Tell file links in the transcript that a files drawer exists on this page.
  useEffect(() => {
    useUiStore.getState().setFilesAvailable(true);
    return () => useUiStore.getState().setFilesAvailable(false);
  }, []);

  // Reattach to a turn the server is still generating (after reload or navigation).
  useEffect(() => {
    if (chatId && data?.is_running && !streaming) void reattachTurn(queryClient, chatId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chatId, data?.is_running]);

  // The error pages show only when there is nothing to draw: a failed background refetch never
  // replaces a chat that is on screen, and a chat whose turn is running is never reported missing.
  // A 404 means the chat is gone, even if its old data is still cached, unless its own turn is
  // starting (the server creates the chat a moment after the page opens).
  const gone = error instanceof ApiError && error.status === 404;
  const starting = gone && streaming === chatId;
  const notFound = gone && !starting;
  if (!data && (isPending || !error || starting)) {
    return (
      <>
        {listed?.title ? <PageTitle>{listed.title}</PageTitle> : null}
        <ChatSkeleton />
      </>
    );
  }
  if (notFound) return <GonePage what="chat" />;
  if (!data) {
    return (
      <div className="page-problem">
        <Notice tone="bad" actionLabel="Try again" onAction={() => void refetch()}>
          This chat could not be loaded. {error?.message ?? ''}
        </Notice>
      </div>
    );
  }

  const turns = toTurns(data.messages);
  return (
    <>
      <PageTitle>
        <div className="chat-title-bar">
          <ChatTitle
            chatId={data.id}
            title={data.title || 'Untitled chat'}
            after={<ForkOrigin forkedFrom={data.forked_from} forkedFromId={data.forked_from_id} />}
          />
        </div>
      </PageTitle>
      <PageActions>
        <ChatMenuButton chat={data} />
      </PageActions>
      <MessageList
        turns={turns}
        chatId={data.id}
        onChanged={() => void refetch()}
        resumeNeeded={Boolean(data.resume_needed)}
      />
      {artifactsOpen ? <ArtifactDrawer scope={{ chatId: data.id }} /> : null}
    </>
  );
}
