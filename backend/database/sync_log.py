"""
Sync bookkeeping for writes to the synced tables (`docs/sync.md`, "rev and tombstones" and "Change log and cursor").

Every wrapper write to `chats`, `messages`, `skills`, `personas` or `memories` logs its change through these functions on the
write's own cursor, inside its transaction: the data, the `rev` bump, the `field_ts` stamps and the `sync_changes` row commit or
roll back together. Nothing here commits, opens a transaction or catches an error; a failing log write raises.

Two ways to write:
- Field writes (an upsert or UPDATE of synced columns): `snapshot` before, `finish` after. Only a row whose synced columns
  changed (or that was created) is bumped and logged.
- Tombstones: `tombstone` marks live rows deleted, bumps `rev` and logs them.
`history_rev` of a chat is bumped by `bump_history`, once per operation that changes its live message set other than by
an append.
"""
import hashlib
import sqlite3
import time
from typing import Iterable, Optional

# Table of each synced entity (the `entity` value of `sync_changes`).
ENTITY_TABLE = {"chat": "chats", "message": "messages", "skill": "skills", "persona": "personas", "memory": "memories"}

# Synced columns written by a web edit: the wire fields of `docs/sync-entities.md` that map to a server column and are
# not `server` or `imm` there. A write that changes one bumps `rev` and stamps `field_ts[column]`. Server-internal columns
# (`timestamp`, pointers, `message_order_map`, `research_state`, modes, ...) are not listed: writing them logs nothing.
SYNCED_COLUMNS = {
    "chat": (
        "title", "is_custom_title", "last_model", "vision_model", "model_engine", "max_tokens", "thinking_budget_tokens",
        "enable_thinking", "temperature", "top_p", "top_k", "min_p", "presence_penalty", "frequency_penalty",
    ),
    "skill": ("name", "description", "instructions"),
    "persona": (
        "name", "content", "is_default", "research_mode", "file_system_mode", "browsing_mode", "git_mode",
        "code_execution_mode",
    ),
    "memory": ("content", "tag"),
}

_MAX_IN = 500  # ids per IN (...) list, well under SQLite's bound-parameter limit


class ChatDeleted(ValueError):
    """A write named a deleted (tombstoned) chat; a tombstoned chat takes no write and its id is never reused."""


class DuplicateMessageUuid(Exception):
    """A message uuid that already exists (it is unique across the table, tombstones included)."""


def now_ms() -> int:
    """Current time in epoch milliseconds."""
    return int(time.time() * 1000)


def cursor_check(seq: int, nonce: str) -> str:
    """The `check` half of a pull cursor: the first 8 hex characters of sha256 of `<seq>:<nonce>` (`docs/sync.md`, "Change log and cursor")."""
    return hashlib.sha256(f"{seq}:{nonce}".encode()).hexdigest()[:8]


def format_cursor(seq: int, nonce: str) -> str:
    """The opaque pull cursor of a log row: `<seq>.<check>`."""
    return f"{seq}.{cursor_check(seq, nonce)}"


def _select_sql(entity: str, where_sql: str, rev_add: int, tombstone: bool) -> str:
    """The `SELECT` that builds the `sync_changes` rows of the rows of `entity` matching `where_sql` (unqualified columns)."""
    table = ENTITY_TABLE[entity]
    rows = f"t.rowid IN (SELECT rowid FROM {table} WHERE {where_sql})"
    if entity == "message":
        # messages carry neither the owner nor the chat uuid: join to the chat. Messages of a temporary chat are not synced.
        return (f"SELECT ch.user_id, 'message', t.uuid, ch.uuid, t.rev + {int(rev_add)} FROM messages t "
                f"JOIN chats ch ON ch.id = t.chat_id WHERE {rows} AND ch.user_id IS NOT NULL AND t.uuid IS NOT NULL "
                f"AND COALESCE(ch.is_temporary, 0) = 0 ORDER BY t.rowid")
    temp = "" if entity != "chat" else ("" if tombstone else " AND COALESCE(t.is_temporary, 0) = 0")
    return (f"SELECT t.user_id, '{entity}', t.uuid, NULL, t.rev + {int(rev_add)} FROM {table} t "
            f"WHERE {rows} AND t.user_id IS NOT NULL AND t.uuid IS NOT NULL{temp} ORDER BY t.rowid")


def _log(c: sqlite3.Cursor, entity: str, where_sql: str, params: tuple, rev_add: int = 0, tombstone: bool = False,
         origin_device_id: Optional[str] = None) -> None:
    """Insert one `sync_changes` row for each row of `entity` matching `where_sql`. `nonce` has a column default."""
    c.execute(
        "INSERT INTO sync_changes (user_id, entity, ref, chat_uuid, rev, origin_device_id, changed_at) "
        f"SELECT s.*, ?, ? FROM ({_select_sql(entity, where_sql, rev_add, tombstone)}) AS s",
        (origin_device_id, now_ms(), *params),  # the two placeholders of the outer SELECT come first in the text
    )


def _log_ids(c: sqlite3.Cursor, entity: str, ids: Iterable, rev_add: int = 0, tombstone: bool = False,
             origin_device_id: Optional[str] = None) -> None:
    ids = list(ids)
    for start in range(0, len(ids), _MAX_IN):
        part = ids[start:start + _MAX_IN]
        _log(c, entity, f"id IN ({','.join('?' * len(part))})", tuple(part), rev_add, tombstone, origin_device_id)


def log_messages(c: sqlite3.Cursor, ids: Iterable[int], origin_device_id: Optional[str] = None) -> None:
    """Log the current state (uuid, rev, chat uuid, owner) of messages, in id order; messages of a temporary chat are skipped."""
    _log_ids(c, "message", sorted(ids), origin_device_id=origin_device_id)


def log_live_messages(c: sqlite3.Cursor, chat_id: str, origin_device_id: Optional[str] = None) -> None:
    """Log every live message of a chat in id order (a temporary chat was saved: its messages were not logged until now)."""
    _log(c, "message", "chat_id = ? AND deleted_at IS NULL", (chat_id,), origin_device_id=origin_device_id)


def log_chat(c: sqlite3.Cursor, chat_ids: Iterable[str], origin_device_id: Optional[str] = None) -> None:
    """Log the current state of chats. A temporary chat is skipped (only its tombstone is logged, by `tombstone`)."""
    _log_ids(c, "chat", chat_ids, origin_device_id=origin_device_id)


def _read(c: sqlite3.Cursor, entity: str, where_sql: str, params: tuple, keys: Iterable = ()) -> dict:
    """Live rows of `entity` matching `where_sql` or named by `keys`: `{id: tuple of synced column values}`."""
    cols = SYNCED_COLUMNS[entity]
    keys = list(keys)
    sql = f"SELECT id, {', '.join(cols)} FROM {ENTITY_TABLE[entity]} WHERE deleted_at IS NULL AND (({where_sql})"
    if keys:
        sql += f" OR id IN ({','.join('?' * len(keys))})"
    c.execute(sql + ")", (*params, *keys))
    return {row[0]: tuple(row[1:]) for row in c.fetchall()}


def snapshot(c: sqlite3.Cursor, entity: str, where_sql: str, params: tuple = ()) -> dict:
    """
    Read the synced columns of the live rows a write is about to touch. `where_sql` must name the owner or the key, never
    a column the write changes, so the same rows match after the write. Returns `{id: values}` for `finish`.
    """
    return _read(c, entity, where_sql, params)


def finish(c: sqlite3.Cursor, entity: str, before: dict, where_sql: str, params: tuple = (), force_keys: Iterable = (),
           origin_device_id: Optional[str] = None) -> list:
    """
    Bump and log after a field write, from the `snapshot` taken before it.

    A row that appeared is a creation (rev stays 1, every synced column is stamped in `field_ts` with the creation time so
    an older device value cannot overwrite it, one log row). A row whose synced columns differ gets `rev + 1`, a
    `field_ts` stamp for each changed column, and one log row. A key in `force_keys` is bumped and logged even when no
    synced column changed (a temporary chat that was saved). An unchanged row writes nothing.

    Returns:
        The ids of the rows that were created, changed or forced.
    """
    force = set(force_keys)
    cols = SYNCED_COLUMNS[entity]
    table = ENTITY_TABLE[entity]
    after = _read(c, entity, where_sql, params, keys=before)
    stamp = now_ms()
    touched = []
    for key, values in after.items():
        if key not in before:
            c.execute(f"UPDATE {table} SET field_ts = json_set(COALESCE(field_ts, '{{}}'), "
                      + ", ".join("?, ?" for _ in cols) + ") WHERE id = ?",
                      (*[v for col in cols for v in (f"$.{col}", stamp)], key))
            touched.append(key)
            continue
        changed = [col for col, old, new in zip(cols, before[key], values) if old != new]
        if not changed and key not in force:
            continue
        sets, args = ["rev = rev + 1"], []
        if changed:
            sets.append("field_ts = json_set(COALESCE(field_ts, '{}'), " + ", ".join("?, ?" for _ in changed) + ")")
            for col in changed:
                args += [f"$.{col}", stamp]
        c.execute(f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", (*args, key))
        touched.append(key)
    if touched:
        _log_ids(c, entity, touched, origin_device_id=origin_device_id)
    return touched


def tombstone(c: sqlite3.Cursor, entity: str, where_sql: str, params: tuple = (), set_sql: str = "",
              origin_device_id: Optional[str] = None) -> int:
    """
    Tombstone the live rows of `entity` matching `where_sql` (unqualified columns): log them at `rev + 1`, then set
    `deleted_at` and `rev = rev + 1`. `set_sql` adds assignments (for example blanking a deleted chat's content).

    Returns:
        The number of rows tombstoned. Rows already tombstoned are never touched, so a repeat changes nothing.
    """
    table = ENTITY_TABLE[entity]
    live = f"({where_sql}) AND deleted_at IS NULL"
    _log(c, entity, live, params, rev_add=1, tombstone=True, origin_device_id=origin_device_id)
    c.execute(f"UPDATE {table} SET deleted_at = ?, rev = rev + 1{', ' + set_sql if set_sql else ''} WHERE {live}",
              (now_ms(), *params))
    return c.rowcount


def tombstone_messages(c: sqlite3.Cursor, where_sql: str, params: tuple = (), blank: bool = False,
                       origin_device_id: Optional[str] = None) -> int:
    """
    Tombstone live messages matching `where_sql` (unqualified `messages` columns). `blank` also erases the content of
    the rows (used when a whole chat is deleted). The caller bumps the chat's `history_rev` with `bump_history`, once.
    """
    erase = "content = '', reasoning_content = NULL, tool_calls = NULL, attachments = NULL" if blank else ""
    return tombstone(c, "message", where_sql, params, erase, origin_device_id)


def bump_history(c: sqlite3.Cursor, chat_id: str, origin_device_id: Optional[str] = None) -> None:
    """Bump the chat's `history_rev` and `rev` once and log the chat, so a device re-reads `history_rev` from the pull."""
    c.execute("UPDATE chats SET history_rev = history_rev + 1, rev = rev + 1 WHERE id = ? AND deleted_at IS NULL", (chat_id,))
    if c.rowcount:
        log_chat(c, [chat_id], origin_device_id=origin_device_id)
