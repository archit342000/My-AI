import { useNavigate } from 'react-router';
import { Notice } from '@archit342000/console-react';
import type { Nullable } from '../../api/types';

/**
 * Says a chat is a fork, as the first thing in the conversation: a notice with a button to the
 * original, or without one when the original is gone. Nothing for an ordinary chat.
 */
export function ForkOrigin({
  forkedFrom,
  forkedFromId,
}: {
  forkedFrom: Nullable<string>;
  forkedFromId: Nullable<string>;
}) {
  const navigate = useNavigate();
  if (!forkedFrom) return null;
  if (!forkedFromId) {
    return (
      <Notice tone="info" className="fork-notice">
        <b>This chat is a fork.</b> The chat it was copied from has been deleted.
      </Notice>
    );
  }
  return (
    <Notice
      tone="info"
      className="fork-notice"
      actionLabel="Open the original"
      onAction={() => void navigate(`/chat/${encodeURIComponent(forkedFromId)}`)}
    >
      <b>This chat is a fork.</b>{' '}
      {
        "Two devices added to the same chat at once, so one device's messages were kept here as a copy."
      }
    </Notice>
  );
}
