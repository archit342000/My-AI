import { useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { chatsApi, queryKeys } from '../../api/chats';
import { Button, Notice, showToast } from '@archit342000/console-react';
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

  // The notice's own action is the outlined button and its dismiss a cross; as drawn, Dismiss is a plain
  // word beside Resume (under the sentence on a phone), so both sit inside its text.
  return (
    <Notice tone="warn" className="resume-notice">
      <div className="resume-notice__body">
        <span className="resume-notice__text">
          This conversation was interrupted. Resume where it left off?
        </span>
        <span className="resume-notice__actions">
          <Button variant="ghost" size="sm" onClick={() => void dismiss()}>
            Dismiss
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void resumeTurn(queryClient, chatId)}
          >
            Resume
          </Button>
        </span>
      </div>
    </Notice>
  );
}
