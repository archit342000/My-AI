import { useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { chatsApi, queryKeys } from '../../api/chats';
import { Notice, showToast } from '@archit342000/console-react';
import { resumeTurn } from './send-turn';

/** Offered under a chat whose last turn was interrupted: continue it, or dismiss for good. */
export function ResumeBanner({ chatId }: { chatId: string }) {
  const queryClient = useQueryClient();
  // The notice cannot switch its cross off, so a press while one is working is ignored here.
  const working = useRef(false);

  async function dismiss() {
    if (working.current) return;
    working.current = true;
    try {
      await chatsApi.patch(chatId, { resume_suppressed: 1 });
      await queryClient.invalidateQueries({ queryKey: queryKeys.chat(chatId) });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Couldn't dismiss this. Try again.", 'error');
    } finally {
      working.current = false;
    }
  }

  // As drawn: Resume is the notice's action and Dismiss a plain word beside it (Dismiss first, Resume last, at the right).
  return (
    <Notice
      tone="warn"
      className="chat-notice chat-notice--resume"
      actionLabel="Resume"
      onAction={() => void resumeTurn(queryClient, chatId)}
      dismissAs="text"
      dismissLabel="Dismiss"
      onDismiss={() => void dismiss()}
    >
      This conversation was interrupted. Resume where it left off?
    </Notice>
  );
}
