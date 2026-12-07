"""
Row writes of the per-user synced entities that carry per-field stamps (`docs/sync.md`, "rev and tombstones" and "Last-writer-wins"):
user settings and MCP server definitions, skills, personas and memories (one `EntityTable` each).

This is the only place that writes `rev`, `field_ts`, `deleted_at` and the `sync_changes` row of these tables, for both callers: the web
CRUD mixins and the push appliers (`backend/sync/entities.py`). Cursor level, like `sync_log.py`: the caller owns the transaction, no cursor-level
helper commits (only `transaction()`, for web writes, does), and a failure raises. `backend/database` never imports `backend/sync`, so the LWW comparison is the caller's: a device
caller passes the fields `merge_fields` accepted with their stamps, a web caller passes no stamps and every given field wins, stamped
`max(now, stored stamp + 1)` so a later older device `at` still loses. Table and column names come only from the descriptors; every
value is bound and every statement names the caller's `user_id`.

`rev` and the log row move only when a stored value changes, or the row is created, revived or tombstoned; a write of an equal value
moves the field stamp only (narrower than "+1 on every accepted write", as for chat metadata).
"""
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from backend.database.db_layer import make_connection
from backend.user_data.validators import UserDataError

CREATED, CHANGED, UNCHANGED, REVIVED, ENTITY_DELETED, UUID_CONFLICT, NAME_CONFLICT = (
    "created", "changed", "unchanged", "revived", "entity_deleted", "uuid_conflict", "name_conflict")


@dataclass(frozen=True)
class EntityTable:
    """
    One synced entity table.

    `entity` is the name in `sync_changes`; `identity` the column that names a row for one user (`key` or `uuid`); `columns` the
    last-writer-wins data columns; `defaults` what a column not given on creation holds; `revivable` whether a write after a
    tombstone brings the row back (the identity is a key, so a terminal tombstone would make it unusable for ever); `time_column`
    the column the server sets on creation and, with `time_on_change`, on every change (epoch milliseconds, or with `time_seconds`
    epoch seconds as a REAL, as the older `timestamp` columns are); `limit` the `backend.config` attribute that caps the live rows of
    one user, None for no cap.

    Options of the tables that existed before sync (skills, personas, memories), all off for the others: `id_from_uuid` (the table has
    a TEXT `id` key, and a row a device creates gets `id` equal to its uuid); `name_unique` (`exact` or `folded`: a live row's `name`
    is unique per user, folded being case-insensitive and ignoring surrounding spaces; see `name_taken`); `exclusive_flag` (a
    column at most one live row of a user may hold at 1: a write that sets it to 1 clears it on the user's other rows).
    """
    entity: str
    table: str
    identity: str
    columns: Tuple[str, ...]
    time_column: str
    time_on_change: bool
    limit: Optional[str]
    revivable: bool = False
    defaults: Mapping[str, Any] = field(default_factory=dict)
    time_seconds: bool = False
    id_from_uuid: bool = False
    name_unique: Optional[str] = None
    exclusive_flag: Optional[str] = None


TABLES: Dict[str, EntityTable] = {
    "setting": EntityTable("setting", "user_settings", "key", ("value",), "updated_at", True, "USER_SETTINGS_MAX", revivable=True),
    "mcp_server": EntityTable("mcp_server", "mcp_servers", "uuid", ("name", "url", "command", "args", "enabled"), "created_at", False,
                              "USER_MCP_SERVERS_MAX", defaults={"args": "[]", "enabled": 1}),
    "skill": EntityTable("skill", "skills", "uuid", ("name", "description", "instructions"), "timestamp", True, None,
                         defaults={"instructions": ""}, time_seconds=True, id_from_uuid=True, name_unique="exact"),
    "persona": EntityTable("persona", "personas", "uuid",
                           ("name", "content", "is_default", "research_mode", "file_system_mode", "browsing_mode", "git_mode", "code_execution_mode"),
                           "timestamp", True, None,
                           defaults={"is_default": 0, "research_mode": 0, "file_system_mode": 0, "browsing_mode": 0, "git_mode": 0,
                                     "code_execution_mode": 1},
                           time_seconds=True, id_from_uuid=True, name_unique="folded", exclusive_flag="is_default"),
    "memory": EntityTable("memory", "memories", "uuid", ("content", "tag"), "timestamp", True, None, time_seconds=True, id_from_uuid=True),
}


@dataclass
class Write:
    """The result of a write: one of the outcome words above and the row's `rev` (None when no row exists)."""
    outcome: str
    rev: Optional[int] = None


def _time(desc: EntityTable, now_ms: int) -> Any:
    """`now_ms` in the unit of the table's time column."""
    return now_ms / 1000 if desc.time_seconds else now_ms


@contextmanager
def transaction() -> Iterator[sqlite3.Cursor]:
    """A cursor in one `BEGIN IMMEDIATE` transaction for a web write: commit on a clean exit, rollback on any exception, always closed."""
    conn = make_connection()
    try:
        c = conn.cursor()
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            conn.rollback()
            raise
        conn.commit()
    finally:
        conn.close()


def read_row(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str) -> Optional[Dict[str, Any]]:
    """The caller's row in any state (a tombstone included), or None: identity, `rev`, `deleted_at`, `field_ts` text and the data columns."""
    names = (desc.identity, "rev", "deleted_at", "field_ts") + tuple(col for col in desc.columns if col != desc.identity)
    c.execute(f"SELECT {', '.join(names)} FROM {desc.table} WHERE user_id = ? AND {desc.identity} = ?", (user_id, ref))
    row = c.fetchone()
    return dict(zip(names, row)) if row else None


def stamps_of(row: Mapping[str, Any]) -> Dict[str, int]:
    """
    The per-field stamps of a row read by `read_row`: a column name to its accepted time; NULL or empty text gives `{}`.

    Raises:
        UserDataError: `field_ts` is not a JSON object whose values are integers in 0..2**63-1 (a bool, a float or a string is
            not): a row damaged outside this code refuses one item or request, never a whole push.
    """
    raw = row.get("field_ts")
    try:
        stamps = json.loads(raw) if raw else {}
    except (TypeError, ValueError, RecursionError):
        raise UserDataError("invalid") from None
    if not isinstance(stamps, dict) or not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2**63 for v in stamps.values()):
        raise UserDataError("invalid")
    return stamps


def count_live(c: sqlite3.Cursor, desc: EntityTable, user_id: str) -> int:
    """The number of the caller's live rows (the per-user cap counts these)."""
    c.execute(f"SELECT COUNT(*) FROM {desc.table} WHERE user_id = ? AND deleted_at IS NULL", (user_id,))
    return c.fetchone()[0]


def _log(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str, rev: int, now_ms: int, origin_device_id: Optional[str]) -> None:
    c.execute("INSERT INTO sync_changes (user_id, entity, ref, chat_uuid, rev, origin_device_id, changed_at) VALUES (?, ?, ?, NULL, ?, ?, ?)",
              (user_id, desc.entity, ref, rev, origin_device_id, now_ms))


def write_fields(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str, fields: Mapping[str, Any], now_ms: int,
                 origin_device_id: Optional[str] = None, stamps: Optional[Mapping[str, int]] = None, revive: bool = False) -> Write:
    """
    Create or update the caller's row with already validated column values.

    Args:
        fields: Column to database value. A creation needs every column that has no default.
        stamps: Column to the accepted time (device callers, from `merge_fields`); None for a web write, which stamps
            `max(now_ms, stored stamp + 1)` for every given column.
        revive: Whether a tombstoned row of a revivable table may be brought back (web writes always; a device write when
            its clamped `at` is newer than the tombstone). The revived row keeps none of its old values or stamps.

    Raises:
        UserDataError: the row's stored `field_ts` is damaged (`stamps_of`); ValueError: a column that is not a data column.

    Returns:
        `created` (every data column is stamped: one not given with the oldest given stamp, or `now_ms` for a web write), `revived` (rev + 1, one log row), `changed` (a stored value differs: rev + 1, one log row), `unchanged` (stamps
        only, nothing logged) or `entity_deleted` (a tombstone that may not be revived: nothing written). Creating a uuid that belongs to
        another user raises `sqlite3.IntegrityError` (see `write_guarded`).
    """
    cols = tuple(fields)
    if not set(cols) <= set(desc.columns):
        raise ValueError("a column that is not a data column of the table")
    row = read_row(c, desc, user_id, ref)
    reviving = row is not None and row["deleted_at"] is not None and revive and desc.revivable
    if row is not None and row["deleted_at"] is not None and not reviving:
        return Write(ENTITY_DELETED, row["rev"])  # before any stamp is read: a damaged one cannot turn this into a refusal
    stored = stamps_of(row) if row and not reviving else {}  # a revived row drops its old stamps, so a damaged one cannot block it
    new_stamps = {col: (stamps[col] if stamps is not None else min(max(now_ms, int(stored.get(col) or 0) + 1), 2**63 - 1)) for col in cols}
    if row is None or reviving:
        values = {col: fields[col] if col in fields else desc.defaults.get(col) for col in desc.columns}
        base = min(stamps.values()) if stamps else now_ms  # a column not sent keeps its default and takes the oldest given stamp, so it only loses to older writes
        stamp_json = json.dumps({col: (stamps[col] if stamps is not None and col in stamps else base) for col in desc.columns})
        if row is None:
            names = ["user_id", desc.identity, *(["id"] if desc.id_from_uuid else []), *desc.columns, "rev", "field_ts", desc.time_column]
            c.execute(f"INSERT INTO {desc.table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                      (user_id, ref, *([ref] if desc.id_from_uuid else []), *values.values(), 1, stamp_json, _time(desc, now_ms)))
            rev, outcome = 1, CREATED
        else:
            sets = [f"{col} = ?" for col in desc.columns] + ["rev = rev + 1", "deleted_at = NULL", "field_ts = ?", f"{desc.time_column} = ?"]
            c.execute(f"UPDATE {desc.table} SET {', '.join(sets)} WHERE user_id = ? AND {desc.identity} = ?",
                      (*values.values(), stamp_json, _time(desc, now_ms), user_id, ref))
            rev, outcome = row["rev"] + 1, REVIVED
        _log(c, desc, user_id, ref, rev, now_ms, origin_device_id)
        if desc.exclusive_flag and values.get(desc.exclusive_flag) == 1:
            _clear_others(c, desc, user_id, ref, now_ms, origin_device_id)
        return Write(outcome, rev)
    if row["deleted_at"] is not None:
        return Write(ENTITY_DELETED, row["rev"])
    changed = [col for col in cols if row[col] != fields[col]]
    merged = {**stored, **new_stamps}
    if not changed and merged == stored:
        return Write(UNCHANGED, row["rev"])
    sets = [f"{col} = ?" for col in changed] + ["field_ts = ?"]
    args = [fields[col] for col in changed] + [json.dumps(merged)]
    rev = row["rev"]
    if changed:
        rev += 1
        sets.append("rev = rev + 1")
        if desc.time_on_change:
            sets.append(f"{desc.time_column} = ?")
            args.append(_time(desc, now_ms))
    c.execute(f"UPDATE {desc.table} SET {', '.join(sets)} WHERE user_id = ? AND {desc.identity} = ?", (*args, user_id, ref))
    if changed:
        _log(c, desc, user_id, ref, rev, now_ms, origin_device_id)
        if desc.exclusive_flag in changed and fields[desc.exclusive_flag] == 1:
            _clear_others(c, desc, user_id, ref, now_ms, origin_device_id)
    return Write(CHANGED if changed else UNCHANGED, rev)


def write_guarded(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str, fields: Mapping[str, Any], now_ms: int,
                  origin_device_id: Optional[str] = None, stamps: Optional[Mapping[str, int]] = None, revive: bool = False) -> Write:
    """
    `write_fields` inside a `SAVEPOINT`, for one item of a push: creating a uuid that another user owns (the unique index) rolls the
    item back and answers `uuid_conflict` without reading that user's row (a name index violation answers `name_conflict`). Any other error rolls the savepoint back and is raised again,
    so the whole push rolls back (nothing is masked).
    """
    c.execute("SAVEPOINT sync_entity_item")
    try:
        result = write_fields(c, desc, user_id, ref, fields, now_ms, origin_device_id, stamps, revive)
    except sqlite3.IntegrityError as e:
        c.execute("ROLLBACK TO sync_entity_item")
        c.execute("RELEASE sync_entity_item")
        message = str(e)
        if desc.identity == "uuid" and (f"{desc.table}.uuid" in message or (desc.id_from_uuid and f"{desc.table}.id" in message)):
            return Write(UUID_CONFLICT)
        if desc.name_unique and f"{desc.table}.name" in message:  # the unique index backstop of `name_taken`
            return Write(NAME_CONFLICT)
        raise
    except Exception:
        c.execute("ROLLBACK TO sync_entity_item")
        c.execute("RELEASE sync_entity_item")
        raise
    c.execute("RELEASE sync_entity_item")
    return result


def name_taken(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str, name: str) -> bool:
    """
    Whether another live row of the caller (not the one named `ref`) already uses `name`: an exact match (`exact`) or one that
    ignores case and surrounding spaces (`folded`, SQLite's ASCII `LOWER`, as the web check). A tombstoned row never counts.
    """
    if not desc.name_unique:
        raise ValueError("this table has no unique name")
    test = "LOWER(TRIM(name)) = LOWER(TRIM(?))" if desc.name_unique == "folded" else "name = ?"
    c.execute(f"SELECT 1 FROM {desc.table} WHERE user_id = ? AND deleted_at IS NULL AND {desc.identity} IS NOT ? AND {test} LIMIT 1",
              (user_id, ref, name))
    return c.fetchone() is not None


def _clear_others(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str, now_ms: int, origin_device_id: Optional[str]) -> None:
    """
    Set the exclusive flag to 0 on the caller's other live rows that hold it, each as a write of its own: rev + 1, the flag's stamp
    `max(now_ms, stored + 1)` (so a later older device value for it loses), the time column and one log row.

    Raises:
        UserDataError: a sibling's stored `field_ts` is damaged (`stamps_of`).
    """
    flag = desc.exclusive_flag
    c.execute(f"SELECT {desc.identity}, rev, field_ts FROM {desc.table} WHERE user_id = ? AND deleted_at IS NULL AND {flag} = 1 "
              f"AND {desc.identity} IS NOT NULL AND {desc.identity} IS NOT ?", (user_id, ref))
    siblings: List[Tuple[Any, ...]] = c.fetchall()
    for other, rev, raw in siblings:
        stamps = stamps_of({"field_ts": raw})
        stamps[flag] = min(max(now_ms, int(stamps.get(flag) or 0) + 1), 2**63 - 1)
        sets = [f"{flag} = 0", "rev = rev + 1", "field_ts = ?"] + ([f"{desc.time_column} = ?"] if desc.time_on_change else [])
        c.execute(f"UPDATE {desc.table} SET {', '.join(sets)} WHERE user_id = ? AND {desc.identity} = ?",
                  (json.dumps(stamps), *([_time(desc, now_ms)] if desc.time_on_change else []), user_id, other))
        _log(c, desc, user_id, other, rev + 1, now_ms, origin_device_id)


def tombstone(c: sqlite3.Cursor, desc: EntityTable, user_id: str, ref: str, now_ms: int, origin_device_id: Optional[str] = None) -> Optional[int]:
    """
    Tombstone the caller's live row: `deleted_at`, `rev` + 1 and one log row. Returns the new `rev`, or None when the row is unknown or
    already deleted (nothing is written).
    """
    row = read_row(c, desc, user_id, ref)
    if row is None or row["deleted_at"] is not None:
        return None
    sets = ["deleted_at = ?", "rev = rev + 1"] + ([f"{desc.time_column} = ?"] if desc.time_on_change else [])
    c.execute(f"UPDATE {desc.table} SET {', '.join(sets)} WHERE user_id = ? AND {desc.identity} = ?",
              (now_ms, *([_time(desc, now_ms)] if desc.time_on_change else []), user_id, ref))
    _log(c, desc, user_id, ref, row["rev"] + 1, now_ms, origin_device_id)
    return row["rev"] + 1
