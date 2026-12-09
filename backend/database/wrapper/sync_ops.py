"""The one-snapshot read behind sync pull (`docs/sync.md`, \"Pull\"); all of its SQL lives here."""
import logging
import re
from typing import Dict, Iterable, List, Sequence

from backend.database import sync_log
from backend.database.db_layer import make_connection

logger = logging.getLogger(__name__)

# Table of each synced entity; `_KEY` names the key column when it is not `uuid` (a setting is keyed by `key`, per user).
_TABLE = {"chat": "chats", "message": "messages", "skill": "skills", "persona": "personas", "memory": "memories",
          "setting": "user_settings", "mcp_server": "mcp_servers"}
_KEY = {"setting": "key"}
_IDENTIFIER = re.compile(r"^[a-z_]+$")
_MAX_IN = 500  # refs per IN (...) list, well under SQLite's bound-parameter limit

# A live temporary chat is not synced until it is saved: its creation row stays in the log, so pull leaves it out.
_NOT_TEMPORARY = ("NOT EXISTS (SELECT 1 FROM chats tc WHERE tc.user_id = s.user_id AND tc.is_temporary = 1 AND tc.deleted_at IS NULL "
                  "AND tc.uuid = {ref})")


class CursorInvalid(Exception):
    """The pull cursor is from another history: its seq is above the log head, its row is missing or its check does not match."""


def _columns(entity: str, names: Iterable[str]) -> List[str]:
    """Validate the caller's column names (plain identifiers only, they are put into SQL text)."""
    names = list(names)
    for name in names:
        if not _IDENTIFIER.match(name):
            raise ValueError(f"invalid column name for {entity}: {name!r}")
    return names


class SyncOpsMixin:
    """
    Mixin providing the read behind `GET /api/sync/pull` (`docs/sync.md`, "Pull").

    One call reads a whole page inside one read snapshot, so the log rows and the state they point to are consistent. It
    reads tombstones on purpose (pull delivers them) and only rows of the caller: every statement that reads rows names `user_id`;
    the cursor check reads only `seq` and `nonce` of the global log and returns no row data.
    """

    def get_sync_page(self, user_id: str, after_seq: int, check: str, limit: int, columns: Dict[str, Sequence[str]]) -> dict:
        """
        Read one page of the user's change log and the current state of the rows it names.

        Args:
            user_id: The caller; empty raises ValueError.
            after_seq: The cursor's seq (0 from the start); the page holds log rows with a greater seq.
            check: The cursor's check; verified against the stored row when `after_seq` is above 0.
            limit: Log rows per page.
            columns: Per entity, the source columns to read (plain identifiers). A message also gets `chat_uuid`, `ord`
                and `parent_uuid`. A chat's large internal columns are never read unless named.

        Returns:
            `log` (at most `limit` rows: `seq`, `entity`, `ref`, `chat_uuid`, `rev`, `nonce`, in seq order, only the
            newest row of each entity and ref, none of a live temporary chat), `has_more`, `rows` (`{(entity, ref): row}`
            of the rows that exist for this user, tombstones included), `chats` (`{uuid: row}` of the chats of the page's
            messages that are not rows of the page) and `server_time`.

        Raises:
            CursorInvalid: the cursor does not match this database's log.
        """
        if not user_id:
            raise ValueError("user_id is required")
        cols = {entity: _columns(entity, columns[entity]) for entity in _TABLE}
        conn = make_connection()
        try:
            conn.execute("BEGIN")
            if after_seq > 0:
                self._check_cursor(conn, after_seq, check)
            page = self._read_log(conn, user_id, after_seq, limit)
            has_more = len(page) > limit
            log = page[:limit]
            rows = self._hydrate(conn, user_id, log, cols)
            chats = self._embedded_chats(conn, user_id, log, rows, cols["chat"])
            return {"log": log, "has_more": has_more, "rows": rows, "chats": chats, "server_time": sync_log.now_ms()}
        except Exception as e:
            if not isinstance(e, CursorInvalid):
                logger.error(f"SyncOpsMixin.get_sync_page error: {e}")
            raise
        finally:
            conn.close()

    @staticmethod
    def _check_cursor(conn, after_seq: int, check: str) -> None:
        """Raise CursorInvalid unless a log row `after_seq` exists, is not above the head and has this check."""
        head = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM sync_changes").fetchone()[0]
        row = conn.execute("SELECT nonce FROM sync_changes WHERE seq = ?", (after_seq,)).fetchone()
        if after_seq > head or row is None or sync_log.cursor_check(after_seq, row[0]) != check:
            raise CursorInvalid()

    @staticmethod
    def _read_log(conn, user_id: str, after_seq: int, limit: int) -> list:
        """The newest log row of each (entity, ref) of the user after `after_seq`, skipping live temporary chats; `limit + 1` rows."""
        sql = (
            "SELECT s.seq, s.entity, s.ref, s.chat_uuid, s.rev, s.nonce FROM sync_changes s "
            "WHERE s.user_id = ? AND s.seq > ? "
            "AND NOT EXISTS (SELECT 1 FROM sync_changes n WHERE n.user_id = s.user_id AND n.entity = s.entity "
            "AND n.ref = s.ref AND n.seq > s.seq) "
            f"AND (s.entity != 'chat' OR {_NOT_TEMPORARY.format(ref='s.ref')}) "
            f"AND (s.entity != 'message' OR s.chat_uuid IS NULL OR {_NOT_TEMPORARY.format(ref='s.chat_uuid')}) "
            "ORDER BY s.seq LIMIT ?"
        )
        keys = ("seq", "entity", "ref", "chat_uuid", "rev", "nonce")
        return [dict(zip(keys, r)) for r in conn.execute(sql, (user_id, after_seq, limit + 1)).fetchall()]

    @staticmethod
    def _select(conn, user_id: str, entity: str, cols: List[str], refs: List[str]) -> Dict[str, dict]:
        """Current rows of the user's `entity` named by `refs` (key `uuid`, or `key` for a setting), as `{ref: row}`."""
        table, key = _TABLE[entity], _KEY.get(entity, "uuid")
        out: Dict[str, dict] = {}
        for start in range(0, len(refs), _MAX_IN):
            part = refs[start:start + _MAX_IN]
            marks = ",".join("?" * len(part))
            if entity == "message":
                select = ", ".join(f"m.{c} AS {c}" for c in cols)
                sql = (f"SELECT {select}, c.uuid AS chat_uuid, m.id AS ord, p.uuid AS parent_uuid FROM messages m "
                       "JOIN chats c ON c.id = m.chat_id LEFT JOIN messages p ON p.id = m.parent_id "
                       f"WHERE c.user_id = ? AND m.uuid IN ({marks})")
            else:
                sql = f"SELECT {', '.join(cols)} FROM {table} WHERE user_id = ? AND {key} IN ({marks})"
            cur = conn.execute(sql, (user_id, *part))
            names = [d[0] for d in cur.description]
            for r in cur.fetchall():
                row = dict(zip(names, r))
                out[row[key]] = row
        return out

    def _hydrate(self, conn, user_id: str, log: list, cols: Dict[str, List[str]]) -> dict:
        refs: Dict[str, List[str]] = {}
        for entry in log:
            refs.setdefault(entry["entity"], []).append(entry["ref"])
        rows = {}
        for entity, entity_refs in refs.items():
            if entity not in _TABLE:
                continue  # a log row of an entity this server does not know: nothing to read, it is returned as a stub
            for ref, row in self._select(conn, user_id, entity, cols[entity], entity_refs).items():
                rows[(entity, ref)] = row
        return rows

    def _embedded_chats(self, conn, user_id: str, log: list, rows: dict, chat_cols: List[str]) -> dict:
        """Current rows of the chats of the page's messages that are not themselves rows of the page (pages are self-contained)."""
        page_chats = {entry["ref"] for entry in log if entry["entity"] == "chat"}
        wanted = sorted({row["chat_uuid"] for (entity, _), row in rows.items() if entity == "message"} - page_chats)
        return self._select(conn, user_id, "chat", chat_cols, wanted) if wanted else {}
