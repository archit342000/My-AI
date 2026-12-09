"""Entry points of sync push (`docs/sync.md`, "Push"): the write transaction and two small reads; the SQL is in `sync_push_tx.py`."""
from typing import Any, Dict, Optional, Tuple

from backend.database.db_layer import make_connection
from backend.database.sync_push_tx import PushTransaction, lookup_chat


class SyncPushOpsMixin:
    """Mixin for `POST /api/sync/push`: `begin_sync_push` (the transaction), `get_stored_push` and `lookup_sync_chat` (reads)."""

    def begin_sync_push(self, user_id: str, device_id: Optional[str] = None) -> PushTransaction:
        """A `PushTransaction` for `user_id` (use it as a context manager); `device_id` is recorded on the change-log rows."""
        return PushTransaction(user_id, device_id)

    def get_stored_push(self, user_id: str, push_id: str) -> Optional[Tuple[str, str]]:
        """`(request_sha256, response_json)` stored for this user's `push_id`, or None. Takes no write lock."""
        conn = make_connection()
        try:
            row = conn.execute("SELECT request_sha256, response_json FROM sync_pushes WHERE user_id = ? AND push_id = ?",
                               (user_id, push_id)).fetchone()
            return (row[0], row[1]) if row else None
        finally:
            conn.close()

    def lookup_sync_chat(self, user_id: str, chat_uuid: str) -> Dict[str, Any]:
        """
        Ownership probe for a delete block: a chat with this uuid or REST id (any owner). Another user's chat is reported only as
        `exists` with `owner_is_caller` False; see `sync_push_tx.lookup_chat` for the keys.
        """
        conn = make_connection()
        try:
            return lookup_chat(conn.cursor(), user_id, chat_uuid)
        finally:
            conn.close()
