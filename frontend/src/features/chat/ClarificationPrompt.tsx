import { useState } from 'react';
import { clarificationApi } from '../../api/tools';
import { Markdown } from '../../components/markdown/Markdown';
import {
  Button,
  Modal,
  RadioCards,
  showToast,
  StatusLight,
  Textarea,
} from '@archit342000/console-react';
import type { ClarificationRequest } from '../../lib/clarification';
import { stopTurn } from './send-turn';

const CUSTOM = 'custom';

/**
 * The question a waiting turn has asked, with its options and a free answer. Answering posts it and the turn
 * continues; Cancel stops the turn (after a confirmation: Keep waiting or Stop reply). The prompt hides as soon as the answer is accepted.
 */
export function ClarificationPrompt({
  chatId,
  request,
}: {
  chatId: string;
  request: ClarificationRequest;
}) {
  // The first option is picked to begin with (as drawn); with no options the answer is the free one.
  const [choice, setChoice] = useState(request.options.length > 0 ? '0' : CUSTOM);
  const [custom, setCustom] = useState('');
  const [sending, setSending] = useState(false);
  const [answeredId, setAnsweredId] = useState<string | null>(null);
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  if (answeredId === request.id) return null;

  const answer = choice === CUSTOM ? custom.trim() : (request.options[Number(choice)] ?? '');

  async function confirm() {
    if (!answer) return;
    setSending(true);
    try {
      await clarificationApi.respond(chatId, request.id, answer);
      setAnsweredId(request.id);
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "Couldn't send the answer. Try again.",
        'error',
      );
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="clarify" role="group" aria-live="polite" aria-labelledby="clarify-head">
      <h2 id="clarify-head" className="clarify__head">
        <StatusLight label="The assistant has a question" tone="warn" />
      </h2>
      <div className="clarify__question">
        <Markdown text={request.question} className="message-content raw-text-content" />
      </div>
      {request.options.length > 0 ? (
        <RadioCards
          label="Answer"
          value={choice === CUSTOM ? '' : choice}
          onChange={setChoice}
          options={request.options.map((option, index) => ({
            value: String(index),
            title: option,
          }))}
        />
      ) : null}
      <Textarea
        className="clarify__custom"
        autoGrow
        rows={1}
        aria-label="Custom response"
        placeholder="Custom response…"
        value={custom}
        onFocus={() => setChoice(CUSTOM)}
        onChange={(e) => {
          setCustom(e.target.value);
          setChoice(CUSTOM);
        }}
      />
      <div className="clarify__actions">
        <Button variant="ghost" onClick={() => setConfirmingCancel(true)}>
          Cancel
        </Button>
        <Button
          variant="primary"
          disabled={!answer}
          loading={sending}
          onClick={() => void confirm()}
        >
          Confirm response
        </Button>
      </div>
      {/* The library's ConfirmDialog words its way out "Cancel" and draws it outlined; as drawn it is "Keep waiting", plain. */}
      <Modal
        open={confirmingCancel}
        onClose={() => setConfirmingCancel(false)}
        title="Stop this reply?"
        maxWidth={420}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmingCancel(false)}>
              Keep waiting
            </Button>
            <Button
              variant="danger"
              className="clarify__stop"
              onClick={() => {
                setConfirmingCancel(false);
                void stopTurn();
              }}
            >
              Stop reply
            </Button>
          </>
        }
      >
        <div>The assistant is waiting for your answer. Cancelling stops the reply.</div>
      </Modal>
    </section>
  );
}
