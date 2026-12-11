import { skipToken, useQuery } from '@tanstack/react-query';
import { useMatch } from 'react-router';
import { codeExecApi } from '../../api/filesystem';
import {
  Button,
  EmptyState,
  Notice,
  PHONE_QUERY,
  Skeleton,
  useMediaQuery,
  Window,
} from '@archit342000/console-react';
import { RunCard } from './RunCard';

/** The code runs of the chat that is open, newest first: each folds open to its code and output. */
export function CodeHistoryDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  // The chat on screen, not whichever chat happens to be streaming.
  const id = useMatch('/chat/:chatId')?.params.chatId ?? null;
  const history = useQuery({
    queryKey: ['code-history', id],
    // No chat open (or the window closed): there is nothing to ask for.
    queryFn: open && id !== null ? () => codeExecApi.history(id) : skipToken,
  });
  const runs = history.data ?? [];
  const phone = useMediaQuery(PHONE_QUERY);
  return (
    <Window
      open={open}
      onClose={onClose}
      title="Code run history"
      maxWidth={560}
      hideClose={!phone}
      rule="solid"
      topBar={phone}
      footer={
        phone ? undefined : (
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        )
      }
    >
      <div className="tool-window">
        {id === null ? (
          <EmptyState
            title="Open a chat first"
            description="Runs are listed for the chat that is open."
          />
        ) : history.isError ? (
          <Notice tone="bad" actionLabel="Try again" onAction={() => void history.refetch()}>
            The runs could not be loaded. {history.error.message}
          </Notice>
        ) : history.isPending ? (
          <div className="loglist" role="status" aria-label="Loading the runs">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="code-history__skel" />
            ))}
          </div>
        ) : runs.length === 0 ? (
          <EmptyState
            title="No code has been run yet"
            description="When the AI runs code in this chat, each run is listed here."
          />
        ) : (
          <div className="code-runs">
            {runs.map((run) => (
              <RunCard key={run.id} run={run} />
            ))}
          </div>
        )}
      </div>
    </Window>
  );
}
