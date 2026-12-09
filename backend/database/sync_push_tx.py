"""
The one transaction of a sync push (`docs/sync.md`, "Push"); all SQL of the push lives here.

`PushTransaction` is a context manager over one connection: `BEGIN IMMEDIATE` on enter (SQLite has one writer, so two pushes, or a push
and a web write, are serialised here and every read after the enter sees the state the previous writer left), commit on a clean exit,
rollback on any exception. After a commit it invalidates the caches of every chat it touched. It decides nothing: `backend/sync/forks.py`
plans each block and `backend/sync/push.py` drives. Every statement names the caller's `user_id` (messages through their chat); the
only reads of other users' rows are the ownership probes `chat_state` and `lookup_chat`, which return existence and ownership only.
"""
import json
import sqlite3
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional, Tuple

from backend import config
from backend.database import sync_log
from backend.database.cache_layer import cache_layer
from backend.database.cache_system import cache_system
from backend.database.db_layer import make_connection
from backend.database.uuid7 import new_uuid7

if TYPE_CHECKING:  # `backend.sync` imports this layer, so its types are not imported at run time
    from backend.sync.forks import Plan
    from backend.sync.push_parse import Block

# Outcome names of `backend/sync/forks.py` (strings, so this module needs nothing from `backend.sync`).
CREATED, APPENDED, FORKED = "created", "appended", "forked"
_MAX_IN = 500
# Chat columns a fork takes from its original: the user-editable synced ones (`docs/sync-entities.md`) and the persona prompt.
_FORK_COPIED = ("title", "is_custom_title", "last_model", "vision_model", "model_engine", "max_tokens", "thinking_budget_tokens",
                "enable_thinking", "temperature", "top_p", "top_k", "min_p", "presence_penalty", "frequency_penalty",
                "persona_snapshot", "field_ts")
_MESSAGE_COPIED = ("role", "content", "timestamp", "model", "tool_calls", "tool_call_id", "name", "parent_type", "reasoning_content",
                   "attachments", "duration_ms", "status")
_LWW_COLUMNS = frozenset(sync_log.SYNCED_COLUMNS["chat"])


def _chunks(items: List[Any]) -> Iterable[List[Any]]:
    for start in range(0, len(items), _MAX_IN):
        yield items[start:start + _MAX_IN]


def lookup_chat(c: sqlite3.Cursor, user_id: str, chat_uuid: str) -> Dict[str, Any]:
    """
    Ownership probe on a cursor: does a chat with this uuid, or this REST `id`, exist, and is it the caller's?

    Returns `exists`, `owner_is_caller`, `by_uuid`, `id`, `deleted_at` and `history_rev`; for another user's chat only
    `exists` and `owner_is_caller` (False) are filled, never its row.
    """
    c.execute("SELECT id, uuid, user_id IS ?, deleted_at, history_rev FROM chats WHERE uuid = ? OR id = ? ORDER BY uuid = ? DESC LIMIT 1",
              (user_id, chat_uuid, chat_uuid, chat_uuid))
    row = c.fetchone()
    if row is None:
        return {"exists": False, "owner_is_caller": False, "by_uuid": False, "id": None, "deleted_at": None, "history_rev": None}
    if not row[2]:
        return {"exists": True, "owner_is_caller": False, "by_uuid": row[1] == chat_uuid, "id": None, "deleted_at": None,
                "history_rev": None}
    return {"exists": True, "owner_is_caller": True, "by_uuid": row[1] == chat_uuid, "id": row[0], "deleted_at": row[3],
            "history_rev": row[4]}


class PushTransaction:
    """One push's write transaction; use as `with PushTransaction(user_id, device_id) as tx`."""

    def __init__(self, user_id: str, device_id: Optional[str] = None):
        if not user_id:
            raise ValueError("user_id is required")
        self.user_id = user_id
        self.device_id = device_id
        self.cursor = None
        self._conn = None
        self._touched: Dict[str, Dict[str, Any]] = {}  # chat REST id -> {"created": bool, "keys": set of extra cache keys}
        self._sse: List[Tuple[str, int]] = []
        self._ids: Dict[str, str] = {}  # chat uuid -> REST id of the chats this transaction read or made

    def __enter__(self) -> "PushTransaction":
        self._conn = make_connection()
        try:
            self.cursor = self._conn.cursor()
            self.cursor.execute("BEGIN IMMEDIATE")
        except Exception:
            self._conn.close()
            raise
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()
        if exc_type is None:
            self._invalidate()
        return False

    # -- replay -------------------------------------------------------------------------------------------------------

    def stored_push(self, push_id: str) -> Optional[Tuple[str, str]]:
        """`(request_sha256, response_json)` of an earlier push with this `push_id`, or None."""
        self.cursor.execute("SELECT request_sha256, response_json FROM sync_pushes WHERE user_id = ? AND push_id = ?",
                            (self.user_id, push_id))
        row = self.cursor.fetchone()
        return (row[0], row[1]) if row else None

    def purge_expired_pushes(self, now_ms: int) -> int:
        """Delete this user's `sync_pushes` rows older than `SYNC_PUSH_RETENTION_DAYS`."""
        cutoff = now_ms - config.SYNC_PUSH_RETENTION_DAYS * 86_400_000
        self.cursor.execute("DELETE FROM sync_pushes WHERE user_id = ? AND created_at < ?", (self.user_id, cutoff))
        return self.cursor.rowcount

    def save_push(self, push_id: str, request_sha256: str, response_json: str, now_ms: int) -> None:
        """Store the response under the `push_id`, in the same transaction as the writes."""
        self.cursor.execute(
            "INSERT INTO sync_pushes (user_id, push_id, request_sha256, response_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (self.user_id, push_id, request_sha256, response_json, now_ms))

    # -- reading state --------------------------------------------------------------------------------------------------

    def chat_state(self, block: "Block") -> Dict[str, Any]:
        """The state `forks.plan_block` decides against (see its docstring); `chat_id` is the chat's REST id when it exists."""
        c = self.cursor
        info = lookup_chat(c, self.user_id, block.uuid)
        exists = info["exists"] and info["by_uuid"]
        state: Dict[str, Any] = {
            "exists": exists, "owner_is_caller": info["owner_is_caller"] if exists else False,
            "deleted": info["deleted_at"] is not None, "history_rev": info["history_rev"], "head_uuid": None,
            "id_collision": info["exists"] and not info["by_uuid"], "messages": {}, "elsewhere_chat": {}, "live_known": set(),
            "parent_in_chat": False, "chat_id": info["id"],
        }
        pushed = [m["uuid"] for m in block.messages]
        for part in _chunks(pushed):
            c.execute(f"SELECT m.uuid, ch.uuid, ch.user_id IS ?, m.deleted_at IS NULL FROM messages m JOIN chats ch ON ch.id = m.chat_id "
                      f"WHERE m.uuid IN ({','.join('?' * len(part))})", (self.user_id, *part))
            for uuid, chat_uuid, mine, live in c.fetchall():
                if not mine:
                    state["messages"][uuid] = "foreign"
                elif chat_uuid == block.uuid:
                    state["messages"][uuid] = "known"
                    if live:
                        state["live_known"].add(uuid)
                else:
                    state["messages"][uuid] = "elsewhere"
                    state["elsewhere_chat"][uuid] = chat_uuid
        if exists and state["owner_is_caller"]:
            self._ids[block.uuid] = info["id"]
            c.execute("SELECT uuid FROM messages WHERE chat_id = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1", (info["id"],))
            head = c.fetchone()
            state["head_uuid"] = head[0] if head else None
            if block.parent_uuid is not None:
                c.execute("SELECT 1 FROM messages WHERE uuid = ? AND chat_id = ?", (block.parent_uuid, info["id"]))
                state["parent_in_chat"] = c.fetchone() is not None
        return state

    def chat_head(self, chat_uuid: str) -> Tuple[Optional[int], Optional[str]]:
        """`(history_rev, head_uuid)` of one of the caller's chats as it is now."""
        c = self.cursor
        c.execute("SELECT id, history_rev FROM chats WHERE uuid = ? AND user_id = ?", (chat_uuid, self.user_id))
        row = c.fetchone()
        if row is None:
            return None, None
        return row[1], self._head(row[0])

    def _head(self, chat_id: str) -> Optional[str]:
        self.cursor.execute("SELECT uuid FROM messages WHERE chat_id = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1", (chat_id,))
        row = self.cursor.fetchone()
        return row[0] if row else None

    # -- carrying out a plan --------------------------------------------------------------------------------------------

    def apply(self, plan: "Plan", block: "Block", now_ms: int) -> Dict[str, Any]:
        """
        Carry out the plan of an applicable block (`created`, `update`, `appended`, `forked`) and describe it.

        Returns:
            `outcome` (`update` becomes `appended` when it wrote anything, else `unchanged`), `accepted`, and for a fork `fork`;
            `id` for a created chat.
        """
        if plan.outcome == CREATED:
            return self._create(plan, block, now_ms)
        if plan.outcome == FORKED:
            return self._fork(plan, block, now_ms)
        return self._update(plan, block, now_ms)

    def _create(self, plan: "Plan", block: "Block", now_ms: int) -> Dict[str, Any]:
        c = self.cursor
        c.execute("INSERT INTO chats (id, uuid, user_id, title, timestamp, enable_thinking) VALUES (?, ?, ?, 'New Conversation', ?, 1)",
                  (block.uuid, block.uuid, self.user_id, now_ms / 1000))
        self._ids[block.uuid] = block.uuid
        self._touch(block.uuid, created=True)
        self._apply_meta(block.uuid, plan.meta, now_ms, bump=False)
        sync_log.log_chat(c, [block.uuid], origin_device_id=self.device_id)
        accepted = self._append(block.uuid, plan.new_messages, now_ms)
        return {"outcome": CREATED, "accepted": accepted, "id": block.uuid}

    def _update(self, plan: "Plan", block: "Block", now_ms: int) -> Dict[str, Any]:
        c = self.cursor
        chat_id = self._ids[block.uuid]
        self._touch(chat_id)
        wrote = False
        tombstoned: List[int] = []
        if plan.truncate:
            parent_id = 0
            if plan.parent_uuid is not None:
                c.execute("SELECT id FROM messages WHERE uuid = ? AND chat_id = ?", (plan.parent_uuid, chat_id))
                parent_id = c.fetchone()[0]
            known = list(plan.known_uuids)
            where = "chat_id = ? AND id > ?" + (f" AND uuid NOT IN ({','.join('?' * len(known))})" if known else "")
            tombstoned += self._tombstone(chat_id, where, (chat_id, parent_id, *known))
        for part in _chunks(plan.tombstones):
            tombstoned += self._tombstone(chat_id, f"chat_id = ? AND uuid IN ({','.join('?' * len(part))})", (chat_id, *part))
        if tombstoned:
            sync_log.bump_history(c, chat_id, self.device_id)
            self._after_tombstone(chat_id, tombstoned)
            wrote = True
        if self._apply_meta(chat_id, plan.meta, now_ms, bump=True):
            sync_log.log_chat(c, [chat_id], origin_device_id=self.device_id)
            wrote = True
        accepted = self._append(chat_id, plan.new_messages, now_ms)
        outcome = APPENDED if (wrote or accepted or plan.outcome == APPENDED) else "unchanged"
        return {"outcome": outcome, "accepted": accepted}

    def _tombstone(self, chat_id: str, where: str, params: tuple) -> List[int]:
        """Tombstone the live messages matching `where`; returns their ids."""
        c = self.cursor
        c.execute(f"SELECT id FROM messages WHERE deleted_at IS NULL AND ({where})", params)
        ids = [r[0] for r in c.fetchall()]
        if ids:
            sync_log.tombstone_messages(c, where, params, origin_device_id=self.device_id)
        return ids

    def _after_tombstone(self, chat_id: str, ids: List[int]) -> None:
        """Keep the chat's derived state as `delete_message` keeps it: order map, pointers, sub-agent rows, compression, research."""
        c = self.cursor
        gone = set(ids)
        for part in _chunks(ids):
            marks = ",".join("?" * len(part))
            c.execute(f"SELECT DISTINCT parent_type, parent_message_id FROM sub_agent_messages WHERE chat_id = ? AND parent_message_id IN ({marks})",
                      (chat_id, *part))
            for parent_type, parent_id in c.fetchall():
                self._touch(chat_id, key=("messages", f"chat:{chat_id}:{parent_type}:{parent_id}"))
            c.execute(f"DELETE FROM sub_agent_messages WHERE chat_id = ? AND parent_message_id IN ({marks})", (chat_id, *part))
            c.execute(f"SELECT DISTINCT parent_message_id FROM collections WHERE chat_id = ? AND parent_message_id IN ({marks})", (chat_id, *part))
            for (parent_id,) in c.fetchall():
                self._touch(chat_id, key=("collections", f"chat:{chat_id}:p_{parent_id}"))
            c.execute(f"DELETE FROM collections WHERE chat_id = ? AND parent_message_id IN ({marks})", (chat_id, *part))
        self._sse += [(chat_id, mid) for mid in ids]
        self._touch(chat_id, key=("collections", f"chat:{chat_id}"))
        self._touch(chat_id, key=("sub_agent_messages", f"chat:{chat_id}:all"))
        c.execute("SELECT history_compression, message_order_map FROM chats WHERE id = ?", (chat_id,))
        compression, raw_map = c.fetchone()
        if compression:
            boundary = json.loads(compression).get("boundary_message_id")  # a corrupt column raises: the push rolls back (500)
            if boundary is not None and min(ids) <= boundary:
                c.execute("UPDATE chats SET history_compression = NULL WHERE id = ?", (chat_id,))
        order = self._load_order(raw_map)
        kept = [e for e in order if not (isinstance(e, dict) and (
            (e.get("type") == "message" and e.get("id") in gone) or
            (e.get("type") in ("sse", "sub_agent", "collection") and e.get("parent_id") in gone)))]
        c.execute("UPDATE chats SET message_order_map = ? WHERE id = ?", (json.dumps(kept), chat_id))
        self._set_pointers(chat_id)
        c.execute("UPDATE chats SET research_state = 'none' WHERE id = ? AND research_state = 'ongoing'", (chat_id,))

    @staticmethod
    def _load_order(raw: Optional[str]) -> list:
        order = json.loads(raw) if raw else []  # a corrupt column raises: the push rolls back (500), nothing is masked
        if not isinstance(order, list):
            raise ValueError("message_order_map is not a list")
        return order

    def _set_pointers(self, chat_id: str) -> None:
        c = self.cursor
        pointers = []
        for role in ("user", "assistant"):
            c.execute("SELECT id FROM messages WHERE chat_id = ? AND role = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1", (chat_id, role))
            row = c.fetchone()
            pointers.append(row[0] if row else None)
        c.execute("UPDATE chats SET last_user_id = ?, last_assistant_id = ? WHERE id = ?", (*pointers, chat_id))

    def _insert_message(self, chat_id: str, values: Dict[str, Any]) -> int:
        c = self.cursor
        c.execute(
            "INSERT INTO messages (chat_id, role, content, timestamp, model, tool_calls, tool_call_id, name, parent_id, parent_type, "
            "reasoning_content, attachments, duration_ms, uuid, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chat_id, values["role"], values["content"], values["timestamp"], values["model"], values["tool_calls"],
             values["tool_call_id"], values["name"], values.get("parent_id"), values.get("parent_type", "main"),
             values["reasoning_content"], values["attachments"], values["duration_ms"], values["uuid"], values["status"]))
        return c.lastrowid

    def _append(self, chat_id: str, messages: List[Dict[str, Any]], now_ms: int) -> List[Dict[str, Any]]:
        """Insert pushed messages in order, log them and keep the derived chat state as `add_message` does."""
        if not messages:
            return []
        c = self.cursor
        ids = [self._insert_message(chat_id, m) for m in messages]
        sync_log.log_messages(c, ids, origin_device_id=self.device_id)
        self._extend_state(chat_id, [(i, m["role"]) for i, m in zip(ids, messages)], min(messages[-1]["timestamp"], now_ms / 1000))
        return [{"uuid": m["uuid"], "ord": i, "rev": 1} for i, m in zip(ids, messages)]

    def _extend_state(self, chat_id: str, added: List[Tuple[int, str]], timestamp: float) -> None:
        c = self.cursor
        c.execute("SELECT last_user_id, last_assistant_id, message_order_map FROM chats WHERE id = ?", (chat_id,))
        last_user, last_assistant, raw = c.fetchone()
        order = self._load_order(raw)
        for mid, role in added:
            order.append({"type": "message", "id": mid})
            if role == "user":
                last_user = mid
            elif role == "assistant":
                last_assistant = mid
        c.execute("UPDATE chats SET last_user_id = ?, last_assistant_id = ?, message_order_map = ?, timestamp = MAX(COALESCE(timestamp, 0), ?) WHERE id = ?",
                  (last_user, last_assistant, json.dumps(order), timestamp, chat_id))

    def _apply_meta(self, chat_id: str, meta: Dict[str, Tuple[Any, int]], now_ms: int, bump: bool) -> bool:
        """
        Merge `meta` last-writer-wins (`lww.merge_fields`). Returns True when a stored value changed, in which case `bump` also
        raises the chat's `rev` (the caller logs it); a field whose value is equal only moves its stamp.
        """
        if not meta:
            return False
        c = self.cursor
        columns = sorted(meta)
        if not set(columns) <= _LWW_COLUMNS:
            raise ValueError("meta names a column that is not last-writer-wins")
        c.execute(f"SELECT field_ts, {', '.join(columns)} FROM chats WHERE id = ?", (chat_id,))
        row = c.fetchone()
        stamps = json.loads(row[0]) if row[0] else {}
        from backend.sync.lww import merge_fields  # lazy: `backend.sync` imports this layer
        accepted = merge_fields(stamps, meta, now_ms, config.SYNC_CLOCK_SKEW_MS)
        if not accepted:
            return False
        current = dict(zip(columns, row[1:]))
        changed = any(current[col] != value for col, (value, _) in accepted.items())
        stamps.update({col: at for col, (_, at) in accepted.items()})
        sets = [f"{col} = ?" for col in accepted] + ["field_ts = ?"]
        args = [value for value, _ in accepted.values()] + [json.dumps(stamps)]
        if changed and bump:
            sets.append("rev = rev + 1")
        c.execute(f"UPDATE chats SET {', '.join(sets)} WHERE id = ?", (*args, chat_id))
        return changed

    def _fork(self, plan: "Plan", block: "Block", now_ms: int) -> Dict[str, Any]:
        c = self.cursor
        original = self._ids[block.uuid]
        fork_id = new_uuid7()
        attach_id, fork_point = None, None
        if plan.attach_uuid is not None:
            c.execute("SELECT id, deleted_at FROM messages WHERE uuid = ? AND chat_id = ?", (plan.attach_uuid, original))
            attach_id, deleted_at = c.fetchone()
            if deleted_at is not None:
                c.execute("SELECT id FROM messages WHERE chat_id = ? AND id < ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1",
                          (original, attach_id))
                row = c.fetchone()
                attach_id = row[0] if row else None
            if attach_id is not None:
                c.execute("SELECT uuid FROM messages WHERE id = ?", (attach_id,))
                fork_point = c.fetchone()[0]
        c.execute(f"INSERT INTO chats (id, uuid, user_id, timestamp, forked_from, fork_point, {', '.join(_FORK_COPIED)}) "
                  f"SELECT ?, ?, user_id, ?, uuid, ?, {', '.join(_FORK_COPIED)} FROM chats WHERE id = ?",
                  (fork_id, fork_id, now_ms / 1000, fork_point, original))
        self._touch(fork_id, created=True)
        self._apply_meta(fork_id, plan.meta, now_ms, bump=False)
        sync_log.log_chat(c, [fork_id], origin_device_id=self.device_id)
        prefix, copied = [], []
        if attach_id is not None:
            c.execute(f"SELECT id, uuid, parent_id, {', '.join(_MESSAGE_COPIED)} FROM messages "
                      "WHERE chat_id = ? AND deleted_at IS NULL AND id <= ? ORDER BY id", (original, attach_id))
            remap: Dict[int, int] = {}
            for row in c.fetchall():
                if row[1] in plan.exclude:
                    continue
                values = dict(zip(_MESSAGE_COPIED, row[3:]))
                values.update(uuid=new_uuid7(), parent_id=remap.get(row[2]))
                new_id = self._insert_message(fork_id, values)
                remap[row[0]] = new_id
                copied.append((new_id, values["role"]))
                prefix.append({"from": row[1], "to": values["uuid"]})
            if copied:
                sync_log.log_messages(c, [i for i, _ in copied], origin_device_id=self.device_id)
        c.execute("UPDATE chats SET message_order_map = ? WHERE id = ?", (json.dumps([{"type": "message", "id": i} for i, _ in copied]), fork_id))
        self._set_pointers(fork_id)
        accepted = self._append(fork_id, plan.new_messages, now_ms)
        c.execute("SELECT history_rev FROM chats WHERE id = ?", (fork_id,))
        history_rev = c.fetchone()[0]
        fork = {"uuid": fork_id, "id": fork_id, "forked_from": block.uuid, "fork_point": fork_point, "head_uuid": self._head(fork_id),
                "history_rev": history_rev, "prefix": prefix}
        return {"outcome": FORKED, "accepted": accepted, "fork": fork}

    def record_deleted_chat(self, chat_uuid: str, now_ms: int) -> bool:
        """
        Record a tombstoned chat for a uuid the server never saw (`docs/sync.md`, "Push", delete on an unknown chat), so later
        blocks for it are `chat_deleted`. Writes nothing when a chat with this uuid or id exists. Returns whether it wrote.
        """
        c = self.cursor
        if lookup_chat(c, self.user_id, chat_uuid)["exists"]:
            return False
        c.execute("INSERT INTO chats (id, uuid, user_id, title, timestamp, deleted_at) VALUES (?, ?, ?, '', ?, ?)",
                  (chat_uuid, chat_uuid, self.user_id, now_ms / 1000, now_ms))
        sync_log.log_chat(c, [chat_uuid], origin_device_id=self.device_id)
        self._touch(chat_uuid, created=True)
        return True

    # -- caches ---------------------------------------------------------------------------------------------------------------

    def _touch(self, chat_id: str, created: bool = False, key: Optional[Tuple[str, str]] = None) -> None:
        entry = self._touched.setdefault(chat_id, {"created": False, "keys": set()})
        entry["created"] = entry["created"] or created
        if key:
            entry["keys"].add(key)

    def _invalidate(self) -> None:
        """After a commit: drop the cached reads of every chat the push wrote, as the single-write wrapper methods do."""
        for chat_id, entry in self._touched.items():
            cache_layer.invalidate("messages", f"chat:{chat_id}")
            cache_layer.invalidate("chats", chat_id)
            cache_layer.invalidate("chats_full", chat_id)
            for table, key in entry["keys"]:
                cache_layer.invalidate(table, key)
            if entry["created"]:
                cache_layer.invalidate("workspaces")
        for chat_id, message_id in self._sse:
            cache_system.delete_sse_chunks(chat_id, parent_message_id=message_id)
