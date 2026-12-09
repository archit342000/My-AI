import { Link } from 'react-router';
import type { Nullable } from '../../api/types';

/**
 * Where a forked chat came from, shown beside its title: a link to the original, or plain text when
 * the original is gone. Nothing for an ordinary chat.
 */
export function ForkOrigin({
  forkedFrom,
  forkedFromId,
}: {
  forkedFrom: Nullable<string>;
  forkedFromId: Nullable<string>;
}) {
  if (!forkedFrom) return null;
  if (!forkedFromId)
    return <span className="fork-origin">Forked from a chat that was deleted</span>;
  return (
    <Link className="fork-origin" to={`/chat/${encodeURIComponent(forkedFromId)}`}>
      Forked from the original chat
    </Link>
  );
}
