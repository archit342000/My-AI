import json
import sqlite3
import os
import logging
import re
import time
import uuid
from backend import config
from backend.database.db_layer import make_connection, DB_PATH
from backend.logging import log_event

logger = logging.getLogger(__name__)

def _abort_savepoint(conn: sqlite3.Connection, savepoint: str) -> None:
    """Roll back and release a savepoint; does nothing when SQLite already ended the transaction (busy, I/O errors)."""
    if conn.in_transaction:
        try:
            conn.execute(f"ROLLBACK TO {savepoint}")
            conn.execute(f"RELEASE {savepoint}")
        except sqlite3.Error:
            conn.rollback()


def _rebuild_table_with_cascade(conn: sqlite3.Connection, table: str, create_sql: str) -> bool:
    """
    Rebuild one table from its new definition, atomically, keeping its rows and indexes.

    Follows SQLite's table-rebuild order inside a savepoint: create `<table>_new`, copy the rows by
    column name, drop the old table, rename the new one, re-create the old table's indexes. Any failure
    rolls the savepoint back, so the original table and its data stay untouched and the next start retries.
    The caller turns foreign keys off around the call.

    Args:
        conn: Connection being migrated, with no open transaction.
        table: Name of the existing table.
        create_sql: Full `CREATE TABLE <table> (...)` definition of the new table.

    Returns:
        True when the table was rebuilt, False when the rebuild failed and was rolled back.
    """
    c = conn.cursor()
    savepoint = f"rebuild_{table}"
    try:
        c.execute(f"SAVEPOINT {savepoint}")
        new_sql = re.sub(r"^\s*CREATE TABLE\s+\w+", f"CREATE TABLE {table}_new", create_sql, count=1)
        c.execute(f"DROP TABLE IF EXISTS {table}_new")
        c.execute(new_sql)
        c.execute(f"PRAGMA table_info({table})")
        old_cols = [r[1] for r in c.fetchall()]
        c.execute(f"PRAGMA table_info({table}_new)")
        new_cols = {r[1] for r in c.fetchall()}
        dropped = [col for col in old_cols if col not in new_cols]
        if dropped:
            raise sqlite3.DatabaseError(f"columns {dropped} are not in the new definition")
        cols = ", ".join(f'"{col}"' for col in old_cols)
        c.execute(f"INSERT INTO {table}_new ({cols}) SELECT {cols} FROM {table}")
        c.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (table,))
        index_sql = [r[0] for r in c.fetchall()]
        c.execute(f"DROP TABLE {table}")
        c.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
        for statement in index_sql:
            c.execute(statement)
        c.execute(f"RELEASE {savepoint}")
        return True
    except sqlite3.Error as e:
        _abort_savepoint(conn, savepoint)
        logger.error(f"MIGRATION: Rebuilding '{table}' failed, original table kept: {e}")
        log_event("db_migration_rebuild_error", {"table": table, "error": type(e).__name__})
        return False


def _repair_leftover_old_tables(conn: sqlite3.Connection, tables) -> None:
    """
    Repair `<table>_old` tables left behind by an earlier failed rebuild (the old rename-first order).

    A missing table gets its `_old` copy renamed back; an empty table is replaced by a non-empty `_old`
    copy; an empty `_old` is dropped. When both hold rows nothing is touched and the situation is logged
    for a manual decision (no user data is dropped).

    Args:
        conn: Connection being migrated, with no open transaction.
        tables: Names of the tables whose `_old` leftovers should be checked.
    """
    c = conn.cursor()

    def exists(name: str) -> bool:
        c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,))
        return c.fetchone() is not None

    def rows(name: str) -> int:
        c.execute(f'SELECT COUNT(*) FROM "{name}"')
        return c.fetchone()[0]

    for table in tables:
        old = f"{table}_old"
        try:
            if not exists(old):
                continue
        except sqlite3.Error as e:
            logger.error(f"MIGRATION: Could not check for leftover '{old}': {e}")
            continue
        savepoint = f"repair_{table}"
        try:
            c.execute(f"SAVEPOINT {savepoint}")
            if not exists(table):
                c.execute(f"ALTER TABLE {old} RENAME TO {table}")
                logger.warning(f"MIGRATION: Restored '{table}' from leftover '{old}'.")
            elif rows(old) == 0:
                c.execute(f"DROP TABLE {old}")
            elif rows(table) == 0:
                c.execute(f"DROP TABLE {table}")
                c.execute(f"ALTER TABLE {old} RENAME TO {table}")
                logger.warning(f"MIGRATION: Restored '{table}' from leftover '{old}' (the new table was empty).")
            else:
                logger.error(f"MIGRATION: Both '{table}' and '{old}' hold rows; left as they are for a manual decision.")
                log_event("db_migration_leftover_old_table_error", {"table": table, "rows_old": rows(old)})
            c.execute(f"RELEASE {savepoint}")
        except sqlite3.Error as e:
            _abort_savepoint(conn, savepoint)
            logger.error(f"MIGRATION: Could not repair leftover '{old}': {e}")
            log_event("db_migration_leftover_old_table_error", {"table": table, "error": type(e).__name__})


# Root tables that carry an owner (`user_id`); every other table inherits ownership through chat_id or workspace_id.
OWNED_TABLES = ("workspaces", "chats", "personas", "skills", "memories")

# Definition of `skills`: names are unique per user among live rows, not globally. The uniqueness is the partial index
# `idx_skills_user_name_live` (see `_create_indexes`), not a table constraint, so a tombstoned skill frees its name.
# Also used to rebuild an older table.
SKILLS_TABLE_SQL = """CREATE TABLE skills (
    id TEXT PRIMARY KEY,
    name TEXT,
    description TEXT,
    instructions TEXT,
    timestamp REAL,
    user_id TEXT DEFAULT NULL,
    uuid TEXT,
    rev INTEGER NOT NULL DEFAULT 1,
    deleted_at INTEGER,
    field_ts TEXT
)"""

# UNIQUE(user_id, name) treats NULL owners as distinct, so with the wrapper not setting owners yet an ownerless skill
# could share a name with any other skill, and the next start's owner backfill would then fail. These triggers reject,
# at write time, any insert or name/owner change that leaves a name shared with another row when either side is
# ownerless (as the old global UNIQUE(name) did). Owned rows of different users may share names. An upsert onto an existing id
# is left to the UPDATE trigger (it fires for a changed name or owner).
_SKILLS_NAME_CLASH = "EXISTS (SELECT 1 FROM skills WHERE name = NEW.name AND id <> NEW.id AND deleted_at IS NULL AND (user_id IS NULL OR NEW.user_id IS NULL))"
SKILLS_NAME_GUARD_SQL = (
    f"""CREATE TRIGGER IF NOT EXISTS trg_skills_unowned_name BEFORE INSERT ON skills
WHEN NOT EXISTS (SELECT 1 FROM skills WHERE id = NEW.id) AND {_SKILLS_NAME_CLASH}
BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed: skills.name'); END""",
    f"""CREATE TRIGGER IF NOT EXISTS trg_skills_unowned_name_update BEFORE UPDATE OF name, user_id ON skills
WHEN {_SKILLS_NAME_CLASH}
BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed: skills.name'); END""",
)


def _skills_name_is_globally_unique(c: sqlite3.Cursor) -> bool:
    """Return True when `skills` still has a unique index on `name` alone (the pre-ownership schema)."""
    c.execute("PRAGMA index_list(skills)")
    for index in c.fetchall():
        if index[2] and not index[4]:  # unique and not partial
            c.execute(f"PRAGMA index_info('{index[1]}')")
            if [col[2] for col in c.fetchall()] == ["name"]:
                return True
    return False


def _skills_need_rebuild(c: sqlite3.Cursor) -> bool:
    """
    Return True when `skills` still has a table-level unique constraint on `name` or on `(user_id, name)`.

    Both are replaced by the partial unique index over live owned rows, so a tombstoned skill does not block its name.
    """
    if _skills_name_is_globally_unique(c):
        return True
    c.execute("PRAGMA index_list(skills)")
    for index in c.fetchall():
        if index[2] and not index[4]:  # unique and not partial
            c.execute(f"PRAGMA index_info('{index[1]}')")
            if [col[2] for col in c.fetchall()] == ["user_id", "name"]:
                return True
    return False


def _assign_owners(conn: sqlite3.Connection, c: sqlite3.Cursor) -> None:
    """
    Give every ownerless root row to the admin and make skill names unique per user.

    Runs on every start. Rows with a NULL `user_id` are assigned to the admin user (`config.ADMIN_EMAIL`).
    If such rows exist and there is no admin, startup stops with a RuntimeError instead of leaving ownerless
    data. Ownerless skills that share a name with another skill also stop startup. `skills` is rebuilt once from SKILLS_TABLE_SQL when it still has a table-level unique on `name` or `(user_id, name)`; a failed
    rebuild also stops startup, since per-user skill names would fail confusingly on the old constraint.

    Args:
        conn: Connection being migrated, with no open transaction after this function's own commit.
        c: Cursor on that connection.

    Raises:
        RuntimeError: ownerless rows exist and there is no admin; ownerless skills share a name with another skill;
            or the `skills` rebuild failed.
    """
    counts = {}
    for table in OWNED_TABLES:
        c.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id IS NULL")
        counts[table] = c.fetchone()[0]
    if any(counts.values()):
        c.execute("SELECT id FROM users WHERE email = ? COLLATE NOCASE AND role = 'admin'", (config.ADMIN_EMAIL,))
        admin = c.fetchone()
        if not admin:
            raise RuntimeError("Ownerless rows exist and no admin user is configured; set ADMIN_EMAIL")
        c.execute(
            "SELECT DISTINCT a.name FROM skills a JOIN skills b ON a.name = b.name AND a.id <> b.id WHERE a.user_id IS NULL"
        )
        clashes = [row[0] for row in c.fetchall()]
        if clashes:
            raise RuntimeError(
                f"Ownerless skills share a name with another skill: {sorted(clashes)}. "
                "Rename or delete the duplicates before starting."
            )
        for table, rows in counts.items():
            if rows:
                c.execute(f"UPDATE {table} SET user_id = ? WHERE user_id IS NULL", (admin[0],))
                log_event("db_migration_owner_backfill", {"table": table, "rows": rows})
    if _skills_need_rebuild(c):
        # The rebuild needs foreign keys off, which only works outside a transaction.
        conn.commit()
        c.execute("PRAGMA foreign_keys=OFF")
        try:
            rebuilt = _rebuild_table_with_cascade(conn, "skills", SKILLS_TABLE_SQL)
        finally:
            if conn.in_transaction:
                conn.rollback()
            c.execute("PRAGMA foreign_keys=ON")
        if not rebuilt:
            raise RuntimeError("Could not rebuild 'skills' with per-user unique names; see the migration log")
        _create_indexes(c)  # the rebuild dropped the old indexes; the partial unique name index must exist right away
    if _has_columns(c, "skills", "deleted_at"):  # the guards name `deleted_at`; step 17 creates them on an older table
        for guard in SKILLS_NAME_GUARD_SQL:  # a rebuild drops triggers with the old table, so (re)create them last
            c.execute(guard)


def _create_indexes(c: sqlite3.Cursor) -> None:
    """
    Create every index of the schema. This is the only place indexes are defined.

    All statements are `IF NOT EXISTS`, so it is safe to call repeatedly. `init_db()` calls it once
    after the tables exist and again after the migrations that rebuild tables (steps 8 and 11):
    dropping a rebuilt table drops its indexes, which would otherwise be missing until the next start.

    Args:
        c: Cursor on the connection `init_db()` is migrating.
    """
    c.execute('CREATE INDEX IF NOT EXISTS idx_messages_chat_id ON messages(chat_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_files_chat_id ON files(chat_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_file_systems_chat_id ON file_systems(chat_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_file_systems_title ON file_systems(title)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_file_system_versions_file_system_id ON file_system_versions(file_system_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_file_system_permissions_file_system_id ON file_system_permissions(file_system_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_memories_tag ON memories(tag)')
    for table in OWNED_TABLES:
        c.execute(f'CREATE INDEX IF NOT EXISTS idx_{table}_user_id ON {table}(user_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_sub_agent_chat_parent ON sub_agent_messages(chat_id, parent_message_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_sub_agent_sequence ON sub_agent_messages(chat_id, parent_message_id, sequence_order)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_collections_chat_parent ON collections(chat_id, parent_message_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_collections_parent_type ON collections(chat_id, parent_message_id, parent_type)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_pending_cb_chat ON pending_callbacks(chat_id, status)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_exec_history_chat ON code_execution_history(chat_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_exec_history_created ON code_execution_history(created_at)')
    _create_sync_indexes(c)


def _has_columns(c: sqlite3.Cursor, table: str, *columns: str) -> bool:
    """Return True when `table` exists and has every one of `columns`."""
    c.execute(f"PRAGMA table_info({table})")
    have = {r[1] for r in c.fetchall()}
    return bool(have) and set(columns) <= have


def _create_sync_indexes(c: sqlite3.Cursor) -> None:
    """
    Create the sync indexes whose table and columns already exist (called from `_create_indexes`).

    `_create_indexes` also runs before the sync columns are added, so each statement is skipped until its columns exist.
    """
    for table in SYNC_UUID_TABLES:
        if _has_columns(c, table, "uuid"):
            c.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_uuid ON {table}(uuid)")
    if _has_columns(c, "skills", "user_id", "name", "deleted_at"):
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_skills_user_name_live ON skills(user_id, name) "
            "WHERE deleted_at IS NULL AND user_id IS NOT NULL"
        )
    if _has_columns(c, "sync_changes", "user_id", "seq", "entity", "ref"):
        c.execute("CREATE INDEX IF NOT EXISTS idx_sync_changes_user_seq ON sync_changes(user_id, seq)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_sync_changes_user_ref ON sync_changes(user_id, entity, ref)")
    if _has_columns(c, "devices", "user_id"):
        c.execute("CREATE INDEX IF NOT EXISTS idx_devices_user_id ON devices(user_id)")
    if _has_columns(c, "mcp_servers", "uuid", "user_id"):
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_mcp_servers_uuid ON mcp_servers(uuid)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_mcp_servers_user_id ON mcp_servers(user_id)")


def _seed_admin(c: sqlite3.Cursor) -> None:
    """
    Seed the admin user from config.ADMIN_EMAIL: insert it, or make an existing row an active admin.
    Idempotent, so it is safe on every start. With ADMIN_EMAIL unset nothing is seeded.
    """
    if not config.ADMIN_EMAIL:
        return
    c.execute("SELECT id FROM users WHERE email = ? COLLATE NOCASE", (config.ADMIN_EMAIL,))
    if c.fetchone():
        c.execute(
            "UPDATE users SET role = 'admin', is_active = 1 WHERE email = ? COLLATE NOCASE",
            (config.ADMIN_EMAIL,),
        )
    else:
        c.execute(
            "INSERT INTO users (id, email, role, is_active, created_at) VALUES (?, ?, 'admin', 1, ?)",
            (uuid.uuid4().hex, config.ADMIN_EMAIL, time.time()),
        )


# ---------------------------------------------------------------------------------------------------------------------
# Sync schema (MA-118). The wire contract is `docs/sync.md`; the column meanings are in `docs/data.md`.
# ---------------------------------------------------------------------------------------------------------------------

# Tables whose rows have a sync identity (`uuid`) and revision. Each also gets `rev`, `deleted_at`.
SYNC_UUID_TABLES = ("chats", "messages", "skills", "personas", "memories")

# Columns added to the existing tables by `_migrate_sync_schema` (name, definition). `messages` has no `field_ts`:
# a message's content is immutable from a device, so it has no last-writer-wins fields.
_SYNC_COMMON_COLUMNS = (("uuid", "TEXT"), ("rev", "INTEGER NOT NULL DEFAULT 1"), ("deleted_at", "INTEGER"))
SYNC_COLUMNS = {
    "chats": _SYNC_COMMON_COLUMNS + (
        ("field_ts", "TEXT"), ("history_rev", "INTEGER NOT NULL DEFAULT 1"), ("forked_from", "TEXT"),
        ("fork_point", "TEXT"), ("model_engine", "TEXT"),
    ),
    "messages": _SYNC_COMMON_COLUMNS + (("status", "TEXT"),),
    "skills": _SYNC_COMMON_COLUMNS + (("field_ts", "TEXT"),),
    "personas": _SYNC_COMMON_COLUMNS + (("field_ts", "TEXT"),),
    "memories": _SYNC_COMMON_COLUMNS + (("field_ts", "TEXT"),),
}

# New tables. All carry `user_id` directly (listed under Ownership in docs/data.md). `sync_changes.nonce` is random per row
# (8 random bytes, hex) and is part of the pull cursor check (docs/sync.md, Cursor).
SYNC_TABLES_SQL = (
    """CREATE TABLE IF NOT EXISTS sync_changes (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    entity TEXT NOT NULL,
    ref TEXT NOT NULL,
    chat_uuid TEXT,
    rev INTEGER NOT NULL,
    origin_device_id TEXT,
    changed_at INTEGER NOT NULL,
    nonce TEXT NOT NULL DEFAULT (lower(hex(randomblob(8))))
)""",
    """CREATE TABLE IF NOT EXISTS sync_pushes (
    user_id TEXT NOT NULL,
    push_id TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, push_id)
)""",
    """CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER,
    revoked_at INTEGER,
    via TEXT NOT NULL DEFAULT 'pairing',
    access_token_id TEXT DEFAULT NULL,
    access_client_id TEXT DEFAULT NULL
)""",
    """CREATE TABLE IF NOT EXISTS user_settings (
    user_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    rev INTEGER NOT NULL DEFAULT 1,
    deleted_at INTEGER,
    field_ts TEXT,
    updated_at INTEGER,
    PRIMARY KEY (user_id, key)
)""",
    """CREATE TABLE IF NOT EXISTS mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid TEXT,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    url TEXT,
    command TEXT,
    args TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    rev INTEGER NOT NULL DEFAULT 1,
    deleted_at INTEGER,
    field_ts TEXT,
    created_at INTEGER
)""",
    """CREATE TABLE IF NOT EXISTS attachment_blobs (
    user_id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    mime_type TEXT,
    storage_path TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, sha256)
)""",
)
DEVICE_ACCESS_COLUMNS = ("access_token_id", "access_client_id")
SYNC_NEW_TABLES = ("sync_changes", "sync_pushes", "devices", "user_settings", "mcp_servers", "attachment_blobs")

# SQL expression for a UUIDv7 made now (48-bit ms timestamp, version 7, variant 10, random rest); no user function
# needed, so rows written by any connection (code that predates the sync stories) still get an identity.
_SQL_UUID7_NOW = (
    "(SELECT substr(t.h, 1, 8) || '-' || substr(t.h, 9, 4) || '-7' || substr(t.r, 1, 3) || '-' || "
    "substr('89ab', (random() & 3) + 1, 1) || substr(t.r, 4, 3) || '-' || substr(t.r, 7, 12) "
    "FROM (SELECT printf('%012x', CAST(strftime('%s','now') AS INTEGER) * 1000 + "
    "CAST(substr(strftime('%f','now'), 4) AS INTEGER)) AS h, lower(hex(randomblob(10))) AS r) AS t)"
)
_SQL_IS_UUID7 = (
    "(length({v}) = 36 AND {v} GLOB '????????-????-7???-[89ab]???-????????????' AND {v} NOT GLOB '*[^0-9a-f-]*')"
)


def _uuid_trigger_sql(table: str) -> str:
    """AFTER INSERT trigger that gives a row with a NULL `uuid` one (a chat whose id is already a UUIDv7 keeps it)."""
    value = _SQL_UUID7_NOW
    if table == "chats":
        value = f"CASE WHEN {_SQL_IS_UUID7.format(v='NEW.id')} THEN NEW.id ELSE {_SQL_UUID7_NOW} END"
    return (
        f"CREATE TRIGGER IF NOT EXISTS trg_{table}_sync_uuid AFTER INSERT ON {table}\n"
        f"WHEN NEW.uuid IS NULL\n"
        f"BEGIN UPDATE {table} SET uuid = {value} WHERE rowid = NEW.rowid; END"
    )


# Rollback of `_migrate_sync_schema`, in dependency order (triggers and indexes first: SQLite refuses to drop a column
# an index or trigger names). Never run automatically; `docs/data.md` repeats it verbatim. Needs SQLite 3.35+
# (`DROP COLUMN`). `skills` is rebuilt back to its previous definition (tombstoned skills are not copied).
SYNC_ROLLBACK_STATEMENTS = (
    *(f"DROP TRIGGER IF EXISTS trg_{t}_sync_uuid;" for t in SYNC_UUID_TABLES),
    "DROP TRIGGER IF EXISTS trg_skills_unowned_name;",
    "DROP TRIGGER IF EXISTS trg_skills_unowned_name_update;",
    *(f"DROP INDEX IF EXISTS idx_{t}_uuid;" for t in SYNC_UUID_TABLES),
    "DROP INDEX IF EXISTS idx_skills_user_name_live;",
    "DROP INDEX IF EXISTS idx_sync_changes_user_seq;",
    "DROP INDEX IF EXISTS idx_sync_changes_user_ref;",
    "DROP INDEX IF EXISTS idx_devices_user_id;",
    "DROP INDEX IF EXISTS idx_mcp_servers_uuid;",
    "DROP INDEX IF EXISTS idx_mcp_servers_user_id;",
    *(f"DROP TABLE IF EXISTS {t};" for t in SYNC_NEW_TABLES),
    *(f"ALTER TABLE {t} DROP COLUMN {col};" for t in ("chats", "messages", "personas", "memories")
      for col, _ in reversed(SYNC_COLUMNS[t])),
    "ALTER TABLE skills RENAME TO skills_sync;",
    "CREATE TABLE skills (\n    id TEXT PRIMARY KEY,\n    name TEXT,\n    description TEXT,\n    instructions TEXT,\n"
    "    timestamp REAL,\n    user_id TEXT DEFAULT NULL,\n    UNIQUE(user_id, name)\n);",
    "INSERT INTO skills (id, name, description, instructions, timestamp, user_id) "
    "SELECT id, name, description, instructions, timestamp, user_id FROM skills_sync WHERE deleted_at IS NULL;",
    "DROP TABLE skills_sync;",
    "CREATE INDEX idx_skills_user_id ON skills(user_id);",
    "CREATE TRIGGER trg_skills_unowned_name BEFORE INSERT ON skills\nWHEN NOT EXISTS (SELECT 1 FROM skills WHERE id = NEW.id) "
    "AND EXISTS (SELECT 1 FROM skills WHERE name = NEW.name AND id <> NEW.id AND (user_id IS NULL OR NEW.user_id IS NULL))\n"
    "BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed: skills.name'); END;",
    "CREATE TRIGGER trg_skills_unowned_name_update BEFORE UPDATE OF name, user_id ON skills\nWHEN EXISTS "
    "(SELECT 1 FROM skills WHERE name = NEW.name AND id <> NEW.id AND (user_id IS NULL OR NEW.user_id IS NULL))\n"
    "BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed: skills.name'); END;",
)


def _sync_backfill_timestamp(value: object) -> float:
    """Return `value` as Unix seconds when it is a plausible timestamp, else now (a bad row must not stop startup)."""
    now = time.time()
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return now
    return ts if 0 < ts <= now + 86400 else now


def _register_sync_functions(conn: sqlite3.Connection) -> None:
    """Register the SQL functions the backfill uses on this connection only."""
    from backend.database.uuid7 import new_uuid7, is_uuid7

    conn.create_function("sync_new_uuid7", 1, lambda ts: new_uuid7(_sync_backfill_timestamp(ts)))
    conn.create_function("sync_is_uuid7", 1, lambda value: 1 if is_uuid7(value) else 0, deterministic=True)


def _seed_sync_changes(c: sqlite3.Cursor) -> None:
    """
    Log one `sync_changes` row for every synced row (tombstones included) that has none yet; a rerun inserts nothing
    unless a write path failed to log a change, in which case the missing row is repaired.

    Order: chats, then their messages by id, then skills, personas, memories (parents before children). Temporary
    chats and their messages are left out until saved. Per-user settings and MCP servers start empty.
    """
    now_ms = int(time.time() * 1000)
    c.execute(
        """INSERT INTO sync_changes (user_id, entity, ref, chat_uuid, rev, changed_at)
           SELECT ch.user_id, 'chat', ch.uuid, NULL, ch.rev, ? FROM chats ch
           WHERE COALESCE(ch.is_temporary, 0) = 0 AND ch.user_id IS NOT NULL AND NOT EXISTS (
               SELECT 1 FROM sync_changes s WHERE s.user_id = ch.user_id AND s.entity = 'chat' AND s.ref = ch.uuid)
           ORDER BY ch.rowid""", (now_ms,))
    c.execute(
        """INSERT INTO sync_changes (user_id, entity, ref, chat_uuid, rev, changed_at)
           SELECT ch.user_id, 'message', m.uuid, ch.uuid, m.rev, ? FROM messages m JOIN chats ch ON ch.id = m.chat_id
           WHERE COALESCE(ch.is_temporary, 0) = 0 AND ch.user_id IS NOT NULL AND NOT EXISTS (
               SELECT 1 FROM sync_changes s WHERE s.user_id = ch.user_id AND s.entity = 'message' AND s.ref = m.uuid)
           ORDER BY m.id""", (now_ms,))
    for entity, table in (("skill", "skills"), ("persona", "personas"), ("memory", "memories")):
        c.execute(
            f"""INSERT INTO sync_changes (user_id, entity, ref, chat_uuid, rev, changed_at)
                SELECT t.user_id, ?, t.uuid, NULL, t.rev, ? FROM {table} t
                WHERE t.user_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM sync_changes s WHERE s.user_id = t.user_id AND s.entity = ? AND s.ref = t.uuid)
                ORDER BY t.rowid""", (entity, now_ms, entity))


def _migrate_sync_schema(conn: sqlite3.Connection, c: sqlite3.Cursor) -> None:
    """
    Add the sync schema: identity, revision and tombstone columns, the change log and the empty sync tables.

    Runs as step 17, after `_assign_owners` (so every row has an owner), inside one `BEGIN IMMEDIATE` transaction: a
    second process (`backend/auth/cli.py` also runs `init_db()`) waits for the lock, then finds the columns present.
    Steps: add missing columns (decided by `PRAGMA table_info` inside the transaction), create the new tables, backfill
    `uuid` with a UUIDv7 made from the row's timestamp (a chat whose id is already a UUIDv7 keeps it), create the sync
    indexes, create the triggers that fill a NULL `uuid` for rows written by older code, and seed `sync_changes`.
    Idempotent. Any failure rolls the whole step back and is re-raised: startup stops instead of running half-migrated.

    Args:
        conn: Connection being migrated, with no open transaction.
        c: Cursor on that connection.
    """
    if conn.in_transaction:
        conn.commit()
    _register_sync_functions(conn)
    c.execute("BEGIN IMMEDIATE")
    try:
        for table, columns in SYNC_COLUMNS.items():
            c.execute(f"PRAGMA table_info({table})")
            have = {r[1] for r in c.fetchall()}
            for name, definition in columns:
                if name not in have:
                    logger.info(f"MIGRATION: Adding '{name}' column to '{table}' table.")
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        for statement in SYNC_TABLES_SQL:
            c.execute(statement)
        if not _has_columns(c, "devices", "via"):  # a devices table created before sign-in enrolment (`docs/data.md`)
            logger.info("MIGRATION: Adding 'via' column to 'devices' table.")
            c.execute("ALTER TABLE devices ADD COLUMN via TEXT NOT NULL DEFAULT 'pairing'")
        # The phone's own Access service token (per-device tokens, `docs/sync-device.md`): its Cloudflare id and its Client ID.
        # Rows created before per-device tokens keep NULL and are refused on the device path.
        for column in DEVICE_ACCESS_COLUMNS:
            if not _has_columns(c, "devices", column):
                logger.info(f"MIGRATION: Adding '{column}' column to 'devices' table.")
                c.execute(f"ALTER TABLE devices ADD COLUMN {column} TEXT DEFAULT NULL")
        for table in SYNC_UUID_TABLES:
            ts = "timestamp" if _has_columns(c, table, "timestamp") else "NULL"  # tables of very old databases may lack it
            if table == "chats":
                c.execute(f"UPDATE chats SET uuid = CASE WHEN sync_is_uuid7(id) THEN id ELSE sync_new_uuid7({ts}) END "
                          "WHERE uuid IS NULL")
            else:
                c.execute(f"UPDATE {table} SET uuid = sync_new_uuid7({ts}) WHERE uuid IS NULL")
        _create_indexes(c)
        for table in SYNC_UUID_TABLES:
            c.execute(_uuid_trigger_sql(table))
        for guard in SKILLS_NAME_GUARD_SQL:
            c.execute(guard)
        _seed_sync_changes(c)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# Rollback of the `anthropic_thinking` columns (added by the `message_cols` and `sub_agent_cols` migrations). Never run
# automatically; `docs/data.md` repeats it verbatim. It deletes the stored signed thinking blocks (they are only replay state).
THINKING_ROLLBACK_STATEMENTS = (
    "ALTER TABLE messages DROP COLUMN anthropic_thinking",
    "ALTER TABLE sub_agent_messages DROP COLUMN anthropic_thinking",
)

# Rollback of `file_systems.source_chat_id`. Never run automatically; `docs/data.md` repeats it verbatim. It deletes only the
# remembered source chat of workspace files.
SOURCE_CHAT_ROLLBACK_STATEMENTS = (
    "ALTER TABLE file_systems DROP COLUMN source_chat_id",
)

# Rollback of `_migrate_provider_schema`. Never run automatically; `docs/data.md` repeats it verbatim. It deletes every
# provider and its stored key.
PROVIDER_ROLLBACK_STATEMENTS = (
    "DROP TABLE IF EXISTS provider_models",
    "DROP TABLE IF EXISTS providers",
)


def _migrate_provider_schema(c: sqlite3.Cursor) -> None:
    """
    Create the model-provider registry tables (step 18, after the sync schema).

    `providers` and `provider_models` are admin-global (no `user_id`) and server-only: they are never part of the sync
    contract. `providers.key_encrypted` holds only a `v1.` token made by `backend/providers/crypto.py`. `kind` is
    validated by the db wrapper, not a CHECK constraint, so a later kind needs no table rebuild. Additive and
    idempotent (`IF NOT EXISTS`); it touches no existing table.

    Args:
        c: Cursor on the connection being migrated.
    """
    c.execute(
        """CREATE TABLE IF NOT EXISTS providers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            kind TEXT NOT NULL,
            base_url TEXT NOT NULL,
            key_encrypted TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS provider_models (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
            model_id TEXT NOT NULL,
            context_window INTEGER,
            capabilities TEXT NOT NULL DEFAULT '{}',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            UNIQUE(provider_id, model_id)
        )"""
    )


# Sign-out's pending Access token deletions (`backend/auth/access_token_cleanup.py`): one row per Cloudflare token id that a
# signed-out device still has, until Cloudflare confirms it is gone. Server-only and global (no `user_id`), never synced.
# `not_before` (epoch ms) is when the row may next be claimed; `claimed_by` names the current owner (`docs/data.md`).
ACCESS_TOKEN_DELETIONS_TABLE_SQL = """CREATE TABLE IF NOT EXISTS access_token_deletions (
    token_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    not_before INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    claimed_by TEXT
)"""

# Rollback of `_migrate_access_token_deletions`. Never run automatically; `docs/data.md` repeats it verbatim. It forgets the
# pending deletions, whose tokens must then be deleted in Cloudflare by hand.
ACCESS_TOKEN_DELETIONS_ROLLBACK_STATEMENTS = (
    "DROP TABLE IF EXISTS access_token_deletions",
)


def _migrate_access_token_deletions(c: sqlite3.Cursor) -> None:
    """
    Create the table of pending Access service-token deletions (step 19, after the provider tables).

    Additive and idempotent (`IF NOT EXISTS`); it touches no existing table.

    Args:
        c: Cursor on the connection being migrated.
    """
    c.execute(ACCESS_TOKEN_DELETIONS_TABLE_SQL)


def init_db():
    """
    Initialize the database schema and perform necessary migrations.
    This ensures all tables and columns exist as expected.
    """
    logger.info(f"Initializing database at {DB_PATH}")
    
    conn = make_connection()
    try:
        c = conn.cursor()
        
        # 0. Pre-Schema Data Migration for renaming canvases tables to file_systems
        try:
            c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='canvases'")
            if c.fetchone():
                c.execute("ALTER TABLE canvases RENAME TO file_systems")
                c.execute("ALTER TABLE canvas_versions RENAME TO file_system_versions")
                c.execute("ALTER TABLE canvas_permissions RENAME TO file_system_permissions")
                c.execute("ALTER TABLE canvas_counters RENAME TO file_system_counters")
                
                # Also rename the legacy columns inside these tables
                try:
                    c.execute("ALTER TABLE file_system_versions RENAME COLUMN canvas_id TO file_system_id")
                except sqlite3.OperationalError: pass
                try:
                    c.execute("ALTER TABLE file_system_permissions RENAME COLUMN canvas_id TO file_system_id")
                except sqlite3.OperationalError: pass
                try:
                    c.execute("ALTER TABLE file_system_counters RENAME COLUMN chat_id TO owner_id")
                except sqlite3.OperationalError: pass
                
                logger.info("MIGRATION: Renamed DB tables and columns from canvas to file_system.")
        except Exception as e:
            logger.error(f"Error renaming DB tables from canvas to file_system: {e}")
        
        # 1. Create Core Tables
        c.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                role TEXT NOT NULL CHECK(role IN ('admin','user')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at REAL
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS workspaces (
                id TEXT PRIMARY KEY,
                name TEXT,
                timestamp REAL,
                icon TEXT DEFAULT NULL,
                user_id TEXT DEFAULT NULL
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS personas (
                id TEXT PRIMARY KEY,
                name TEXT,
                content TEXT,
                is_default INTEGER DEFAULT 0,
                timestamp REAL,
                research_mode INTEGER DEFAULT 0,
                file_system_mode INTEGER DEFAULT 0,
                browsing_mode INTEGER DEFAULT 0,
                git_mode INTEGER DEFAULT 0,
                code_execution_mode INTEGER DEFAULT 1,
                user_id TEXT DEFAULT NULL
            )
        ''')

        c.execute("PRAGMA table_info(personas)")
        persona_cols = [col[1] for col in c.fetchall()]
        if 'research_mode' not in persona_cols:
            logger.info("MIGRATION: Adding 'research_mode' column to 'personas' table.")
            try:
                c.execute("ALTER TABLE personas ADD COLUMN research_mode INTEGER DEFAULT 0")
            except Exception as e:
                logger.error(f"Error adding research_mode column to personas: {e}")
        if 'file_system_mode' not in persona_cols:
            logger.info("MIGRATION: Adding 'file_system_mode' column to 'personas' table.")
            try:
                c.execute("ALTER TABLE personas ADD COLUMN file_system_mode INTEGER DEFAULT 0")
            except Exception as e:
                logger.error(f"Error adding file_system_mode column to personas: {e}")
        if 'browsing_mode' not in persona_cols:
            logger.info("MIGRATION: Adding 'browsing_mode' column to 'personas' table.")
            try:
                c.execute("ALTER TABLE personas ADD COLUMN browsing_mode INTEGER DEFAULT 0")
            except Exception as e:
                logger.error(f"Error adding browsing_mode column to personas: {e}")
        if 'git_mode' not in persona_cols:
            logger.info("MIGRATION: Adding 'git_mode' column to 'personas' table.")
            try:
                c.execute("ALTER TABLE personas ADD COLUMN git_mode INTEGER DEFAULT 0")
            except Exception as e:
                logger.error(f"Error adding git_mode column to personas: {e}")
        if 'code_execution_mode' not in persona_cols:
            logger.info("MIGRATION: Adding 'code_execution_mode' column to 'personas' table.")
            try:
                c.execute("ALTER TABLE personas ADD COLUMN code_execution_mode INTEGER DEFAULT 1")
            except Exception as e:
                logger.error(f"Error adding code_execution_mode column to personas: {e}")

        c.execute('''
            CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY,
                title TEXT,
                timestamp REAL,
                user_preferences INTEGER DEFAULT 0,
                research_mode INTEGER DEFAULT 0,
                is_vision INTEGER DEFAULT 0,
                last_model TEXT,
                vision_model TEXT,
                max_tokens INTEGER DEFAULT 16384,
                thinking_budget_tokens INTEGER DEFAULT 2000,
                is_custom_title INTEGER DEFAULT 0,
                folder TEXT,
                workspace_id TEXT,
                persona_id TEXT,
                research_completed INTEGER DEFAULT 0,
                had_research INTEGER DEFAULT 0,
                file_system_mode INTEGER DEFAULT 0,
                enable_thinking INTEGER DEFAULT 1,
                temperature REAL DEFAULT 1.0,
                top_p REAL DEFAULT 1.0,
                top_k INTEGER DEFAULT 40,
                min_p REAL DEFAULT 0.05,
                presence_penalty REAL DEFAULT 0.0,
                frequency_penalty REAL DEFAULT 0.0,
                last_user_id INTEGER,
                last_assistant_id INTEGER,
                message_order_map TEXT,
                research_state TEXT DEFAULT 'none',
                resume_suppressed INTEGER DEFAULT 0,
                thinking_profile TEXT DEFAULT 'general',
                browsing_session_id TEXT,
                browsing_mode INTEGER DEFAULT 0,
                git_mode INTEGER DEFAULT 0,
                code_execution_mode INTEGER DEFAULT 1,
                persona_snapshot TEXT,
                history_compression TEXT,
                user_id TEXT DEFAULT NULL,
                is_temporary INTEGER DEFAULT 0,
                FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE SET NULL
            )
        ''')
        
        c.execute("PRAGMA table_info(chats)")
        columns = [column[1] for column in c.fetchall()]
        if 'persona_id' not in columns:
            logger.info("MIGRATION: Adding 'persona_id' column to 'chats' table.")
            try:
                c.execute("ALTER TABLE chats ADD COLUMN persona_id TEXT")
            except Exception as e:
                logger.error(f"Error adding persona_id column: {e}")
        if 'git_mode' not in columns:
            logger.info("MIGRATION: Adding 'git_mode' column to 'chats' table.")
            try:
                c.execute("ALTER TABLE chats ADD COLUMN git_mode INTEGER DEFAULT 0")
            except Exception as e:
                logger.error(f"Error adding git_mode column: {e}")

        c.execute('''
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT,
                role TEXT,
                content TEXT,
                timestamp REAL,
                model TEXT,
                tool_calls TEXT,
                tool_call_id TEXT,
                name TEXT,
                parent_id INTEGER,
                parent_type TEXT DEFAULT 'main',
                reasoning_content TEXT,
                attachments TEXT,
                duration_ms INTEGER DEFAULT NULL,
                anthropic_thinking TEXT,
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS file_systems (
                id TEXT,
                chat_id TEXT,
                workspace_id TEXT,
                title TEXT,
                filename TEXT,
                timestamp REAL,
                folder TEXT,
                tags TEXT,
                file_system_type TEXT DEFAULT 'custom',
                current_version INTEGER,
                language TEXT DEFAULT 'markdown',
                navigation_history TEXT DEFAULT '[]',
                navigation_index INTEGER DEFAULT -1,
                source_chat_id TEXT,
                CHECK ((chat_id IS NOT NULL AND workspace_id IS NULL) OR (chat_id IS NULL AND workspace_id IS NOT NULL)),
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE,
                FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
                UNIQUE(id, chat_id, workspace_id)
            )
        ''')
        
        # Migration: Add language column for existing databases
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN language TEXT DEFAULT 'markdown'")
        except sqlite3.OperationalError:
            pass # Column already exists

        c.execute('''
            CREATE TABLE IF NOT EXISTS file_system_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_system_id TEXT,
                chat_id TEXT,
                workspace_id TEXT,
                version_number INTEGER,
                content TEXT,
                author TEXT,
                timestamp REAL,
                comment TEXT,
                FOREIGN KEY(file_system_id, chat_id, workspace_id) REFERENCES file_systems(id, chat_id, workspace_id) ON DELETE CASCADE
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS file_system_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_system_id TEXT,
                chat_id TEXT,
                workspace_id TEXT,
                user_id TEXT,
                permission TEXT DEFAULT 'write',
                timestamp REAL,
                FOREIGN KEY(file_system_id, chat_id, workspace_id) REFERENCES file_systems(id, chat_id, workspace_id) ON DELETE CASCADE
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS files (
                id TEXT PRIMARY KEY,
                chat_id TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                content_text TEXT,
                processing_status TEXT DEFAULT 'pending',
                created_at REAL DEFAULT (strftime('%s', 'now')),
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY,
                content TEXT NOT NULL,
                tag TEXT NOT NULL,
                timestamp REAL DEFAULT (strftime('%s', 'now')),
                user_id TEXT DEFAULT NULL
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS sub_agent_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                parent_message_id TEXT NOT NULL,
                parent_type TEXT DEFAULT 'main',
                agent_name TEXT NOT NULL,
                sequence_order INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT,
                tool_calls TEXT,
                tool_call_id TEXT,
                name TEXT,
                model TEXT,
                reasoning_content TEXT,
                timestamp REAL,
                duration_ms INTEGER DEFAULT NULL,
                anthropic_thinking TEXT,
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
            )
        ''')

        c.execute('''
            CREATE TABLE IF NOT EXISTS collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                parent_message_id TEXT NOT NULL,
                parent_type TEXT NOT NULL DEFAULT 'main',
                collection_type TEXT NOT NULL,
                items TEXT NOT NULL,
                timestamp REAL,
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
            )
        ''')
        # Pending Callbacks (crash-resilient clarification persistence)
        c.execute('''
            CREATE TABLE IF NOT EXISTS pending_callbacks (
                callback_id TEXT PRIMARY KEY,
                chat_id TEXT NOT NULL,
                parent_message_id INTEGER,
                parent_type TEXT DEFAULT 'main',
                tool_name TEXT NOT NULL,
                question TEXT,
                options TEXT,
                status TEXT DEFAULT 'pending',
                response TEXT,
                created_at REAL,
                resolved_at REAL,
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
            )
        ''')

        # Skills table for the Skill Store
        c.execute(SKILLS_TABLE_SQL.replace("CREATE TABLE skills (", "CREATE TABLE IF NOT EXISTS skills (", 1))

        # System Settings table for persistent global configuration
        c.execute('''
            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now'))
            )
        ''')

        # Clipboard table for out-of-band text sharing between agents
        c.execute('''
            CREATE TABLE IF NOT EXISTS clipboard (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                key TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at REAL DEFAULT (strftime('%s', 'now')),
                FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE,
                UNIQUE(chat_id, key)
            )
        ''')

        # Code execution history table for sandboxed execution auditing
        c.execute('''
            CREATE TABLE IF NOT EXISTS code_execution_history (
                id TEXT PRIMARY KEY,
                chat_id TEXT NOT NULL,
                message_id TEXT,
                tool_call_id TEXT,
                language TEXT NOT NULL,
                code TEXT NOT NULL,
                stdin TEXT,
                files_json TEXT,
                stdout TEXT,
                stderr TEXT,
                exit_code INTEGER,
                execution_time_ms INTEGER,
                timed_out INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
            )
        ''')

        # FTS5 search table
        try:
            c.execute('''
                CREATE VIRTUAL TABLE IF NOT EXISTS file_systems_search USING fts5(
                    id,
                    title,
                    content
                )
            ''')
        except sqlite3.OperationalError:
            logger.warning("FTS5 not supported, file_systems search disabled.")

        # 2. Perform Migrations (Column Additions)
        # This is a condensed version of the migrations in legacy storage.py
        
        # Migration: Rename memory_mode to user_preferences if it exists
        try:
            c.execute("ALTER TABLE chats RENAME COLUMN memory_mode TO user_preferences")
        except sqlite3.OperationalError:
            pass # Column already renamed or doesn't exist

        # Migration: Migrate canvas_mode to file_system_mode safely
        try:
            c.execute("SELECT canvas_mode FROM chats LIMIT 1")
            # If we reach here, canvas_mode exists
            try:
                c.execute("SELECT file_system_mode FROM chats LIMIT 1")
                # Both exist: file_system_mode was already added. Copy data over.
                c.execute("UPDATE chats SET file_system_mode = canvas_mode")
                try:
                    c.execute("ALTER TABLE chats DROP COLUMN canvas_mode")
                except sqlite3.OperationalError:
                    pass
            except sqlite3.OperationalError:
                # file_system_mode doesn't exist yet, safe to rename
                c.execute("ALTER TABLE chats RENAME COLUMN canvas_mode TO file_system_mode")
        except sqlite3.OperationalError:
            pass # canvas_mode doesn't exist

        chat_columns = [
            ('is_custom_title', 'INTEGER DEFAULT 0'),
            ('user_preferences', 'INTEGER DEFAULT 0'),
            ('research_mode', 'INTEGER DEFAULT 0'),
            ('is_vision', 'INTEGER DEFAULT 0'),
            ('last_model', 'TEXT'),
            ('vision_model', 'TEXT'),
            ('max_tokens', 'INTEGER DEFAULT 16384'),
            ('thinking_budget_tokens', 'INTEGER DEFAULT 2000'),
            ('folder', 'TEXT'),
            ('research_completed', 'INTEGER DEFAULT 0'),
            ('had_research', 'INTEGER DEFAULT 0'),
            ('file_system_mode', 'INTEGER DEFAULT 0'),
            ('enable_thinking', 'INTEGER DEFAULT 1'),
            ('temperature', 'REAL DEFAULT 1.0'),
            ('top_p', 'REAL DEFAULT 1.0'),
            ('top_k', 'INTEGER DEFAULT 40'),
            ('min_p', 'REAL DEFAULT 0.05'),
            ('presence_penalty', 'REAL DEFAULT 0.0'),
            ('frequency_penalty', 'REAL DEFAULT 0.0'),
            ('last_user_id', 'INTEGER'),
            ('last_assistant_id', 'INTEGER'),
            ('message_order_map', 'TEXT'),
            ('research_state', "TEXT DEFAULT 'none'"),
            ('resume_suppressed', 'INTEGER DEFAULT 0'),
            ('thinking_profile', "TEXT DEFAULT 'general'"),
            ('browsing_session_id', 'TEXT'),
            ('browsing_mode', 'INTEGER DEFAULT 0'),
            ('git_mode', 'INTEGER DEFAULT 0'),
            ('code_execution_mode', 'INTEGER DEFAULT 1'),
            ('persona_snapshot', 'TEXT'),
            ('history_compression', 'TEXT'),
            ('is_temporary', 'INTEGER DEFAULT 0')
        ]
        for col_name, col_def in chat_columns:
            try:
                c.execute(f"ALTER TABLE chats ADD COLUMN {col_name} {col_def}")
            except sqlite3.OperationalError:
                pass

        # FileSystem Migrations
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN file_system_type TEXT DEFAULT 'custom'")
        except sqlite3.OperationalError: pass
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN tags TEXT")
        except sqlite3.OperationalError: pass
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN current_version INTEGER")
        except sqlite3.OperationalError: pass
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN navigation_history TEXT DEFAULT '[]'")
        except sqlite3.OperationalError: pass
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN navigation_index INTEGER DEFAULT -1")
        except sqlite3.OperationalError: pass
        # The chat a workspace file was made from (a chat has no such file of its own; it owns it already).
        try:
            c.execute("ALTER TABLE file_systems ADD COLUMN source_chat_id TEXT")
        except sqlite3.OperationalError: pass

        # Files Migrations
        try:
            c.execute("ALTER TABLE files ADD COLUMN processing_status TEXT DEFAULT 'pending'")
        except sqlite3.OperationalError: pass

        # Message Migrations
        message_cols = [
            ('model', 'TEXT'),
            ('tool_calls', 'TEXT'),
            ('tool_call_id', 'TEXT'),
            ('name', 'TEXT'),
            ('parent_id', 'INTEGER'),
            ('parent_type', "TEXT DEFAULT 'main'"),
            ('reasoning_content', 'TEXT'),
            ('duration_ms', 'INTEGER DEFAULT NULL'),
            ('anthropic_thinking', 'TEXT')
        ]
        for col_name, col_def in message_cols:
            try:
                c.execute(f"ALTER TABLE messages ADD COLUMN {col_name} {col_def}")
            except sqlite3.OperationalError:
                pass

        # Sub-agent Message Migrations
        sub_agent_cols = [
            ('tool_calls', 'TEXT'),
            ('tool_call_id', 'TEXT'),
            ('name', 'TEXT'),
            ('parent_type', "TEXT DEFAULT 'main'"),
            ('reasoning_content', 'TEXT'),
            ('duration_ms', 'INTEGER DEFAULT NULL'),
            ('anthropic_thinking', 'TEXT')
        ]
        for col_name, col_def in sub_agent_cols:
            try:
                c.execute(f"ALTER TABLE sub_agent_messages ADD COLUMN {col_name} {col_def}")
            except sqlite3.OperationalError:
                pass

        # Ownership column on every root table (backfilled by _assign_owners)
        for owned_table in OWNED_TABLES:
            c.execute(f"PRAGMA table_info({owned_table})")
            if "user_id" not in [col[1] for col in c.fetchall()]:
                c.execute(f"ALTER TABLE {owned_table} ADD COLUMN user_id TEXT DEFAULT NULL")

        # 3. Create Indexes
        _create_indexes(c)

        # 4. Data Modernization (Migrate legacy chats to turn-anchored structure)
        try:
            import json
            c.execute("SELECT id, message_order_map FROM chats")
            all_chats = c.fetchall()
            
            for chat_id, raw_map in all_chats:
                needs_repair = False
                modernized_map = []
                
                if not raw_map:
                    needs_repair = True
                else:
                    try:
                        entry_list = json.loads(raw_map)
                        if not isinstance(entry_list, list):
                            needs_repair = True
                        else:
                            for entry in entry_list:
                                if isinstance(entry, int):
                                    modernized_map.append({'type': 'message', 'id': entry})
                                    needs_repair = True
                                else:
                                    modernized_map.append(entry)
                    except:
                        needs_repair = True

                if needs_repair:
                    # Perform Full Turn-Anchored Repair (from _heal_legacy_chat)
                    c.execute("SELECT id, role FROM messages WHERE chat_id = ? ORDER BY id ASC", (chat_id,))
                    messages = c.fetchall()
                    
                    rebuilt_map = []
                    active_anchor = None
                    last_u, last_a = None, None
                    
                    for mid, role in messages:
                        rebuilt_map.append({'type': 'message', 'id': mid})
                        if role == 'user':
                            active_anchor = mid
                            last_u = mid
                        elif role in ('assistant', 'tool'):
                            if active_anchor:
                                c.execute("UPDATE messages SET parent_id = ? WHERE id = ?", (active_anchor, mid))
                            if role == 'assistant':
                                last_a = mid
                    
                    # Merge existing modern entries if map was only partially legacy
                    final_map = modernized_map if modernized_map else rebuilt_map
                    
                    c.execute('''
                        UPDATE chats SET 
                            message_order_map = ?, 
                            last_user_id = ?, 
                            last_assistant_id = ? 
                        WHERE id = ?
                    ''', (json.dumps(final_map), last_u, last_a, chat_id))
                    
            logger.info("Chat history modernization complete.")
        except Exception as mig_e:
            logger.error(f"Chat modernization failed: {mig_e}")

        # 5. Data Migration for Reasoning Content
        try:
            import re
            for table in ['messages', 'sub_agent_messages']:
                c.execute(f"SELECT id, content FROM {table} WHERE content LIKE '%<think>%' AND (reasoning_content IS NULL OR reasoning_content = '')")
                rows = c.fetchall()
                for row_id, content in rows:
                    if not content:
                        continue
                    
                    think_match = re.search(r'<think>(.*?)</think>', content, flags=re.DOTALL)
                    if think_match:
                        reasoning = think_match.group(1).strip()
                        new_content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
                        c.execute(f"UPDATE {table} SET content = ?, reasoning_content = ? WHERE id = ?", (new_content, reasoning, row_id))
            logger.info("Reasoning content migration complete.")
        except Exception as e:
            logger.error(f"Error migrating reasoning content: {e}")

        # 6. Data Migration for parent_type (Backfill)
        try:
            # For sub_agent_messages, backfill parent_type from agent_name
            c.execute("UPDATE sub_agent_messages SET parent_type = agent_name WHERE parent_type IS NULL OR parent_type = ''")
            # For messages, ensure parent_type is 'main' if null
            c.execute("UPDATE messages SET parent_type = 'main' WHERE parent_type IS NULL OR parent_type = ''")
            logger.info("parent_type backfill complete.")
        except Exception as e:
            logger.error(f"Error backfilling parent_type: {e}")

        # 7. Data Migration for True File System (Physical Path = Filename)
        try:
            from backend.file_system.utils import FILE_SYSTEMS_DIR, resolve_owner_and_physical_path, ensure_physical_dir_exists, sanitize_path
            c.execute("SELECT id, chat_id, title, filename, folder FROM file_systems")
            file_systems_rows = c.fetchall()
            for c_id, chat_id, title, old_filename, folder in file_systems_rows:
                if not old_filename: continue
                
                # Determine new standardized relative path (folder/title)
                # If folder is empty, just use title.
                path_parts = []
                if folder:
                    path_parts.append(folder)
                path_parts.append(title or f"file_system_{c_id}.md")
                
                new_relative_path = sanitize_path('/'.join(path_parts))
                
                # If already matches, skip
                if old_filename == new_relative_path:
                    continue

                # Potential source locations
                old_root_path = os.path.join(FILE_SYSTEMS_DIR, old_filename)
                
                _, _, old_nested_path = resolve_owner_and_physical_path(chat_id, old_filename)
                _, _, target_path = resolve_owner_and_physical_path(chat_id, new_relative_path)
                
                source_path = None
                if os.path.exists(old_root_path):
                    source_path = old_root_path
                elif os.path.exists(old_nested_path):
                    source_path = old_nested_path
                
                if source_path:
                    ensure_physical_dir_exists(target_path, is_file_path=True)
                    if source_path != target_path:
                        try:
                            # Handle collision at target
                            final_path = target_path
                            final_rel_path = new_relative_path
                            counter = 1
                            while os.path.exists(final_path) and final_path != source_path:
                                base, ext = os.path.splitext(new_relative_path)
                                final_rel_path = f"{base}_{counter}{ext}"
                                _, _, final_path = resolve_owner_and_physical_path(chat_id, final_rel_path)
                                counter += 1
                            
                            os.rename(source_path, final_path)
                            c.execute("UPDATE file_systems SET filename = ? WHERE id = ? AND chat_id = ?", (final_rel_path, c_id, chat_id))
                        except OSError as e:
                            logger.error(f"Failed to migrate file_system {c_id} to path {new_relative_path}: {e}")
                else:
                    # Update DB even if file is missing
                    c.execute("UPDATE file_systems SET filename = ? WHERE id = ? AND chat_id = ?", (new_relative_path, c_id, chat_id))

            logger.info("True File System migration complete.")
        except Exception as e:
            logger.error(f"Error migrating to True File System: {e}")

        # 8. Data Migration for Workspaces (Schema Evolution)
        try:
            import uuid
            # Ensure workspace_id column exists on chats
            try:
                c.execute("ALTER TABLE chats ADD COLUMN workspace_id TEXT REFERENCES workspaces(id) ON DELETE SET NULL")
            except sqlite3.OperationalError:
                pass # Already exists
            
            # Ensure workspace_id column exists on file_systems and dependent tables
            for tbl in ["file_systems", "file_system_versions", "file_system_permissions"]:
                try:
                    c.execute(f"ALTER TABLE {tbl} ADD COLUMN workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE")
                except sqlite3.OperationalError:
                    pass # Already exists
            
            # Ensure icon column exists on workspaces
            c.execute("PRAGMA table_info(workspaces)")
            workspace_cols = [col[1] for col in c.fetchall()]
            if 'icon' not in workspace_cols:
                logger.info("MIGRATION: Adding 'icon' column to 'workspaces' table.")
                try:
                    c.execute("ALTER TABLE workspaces ADD COLUMN icon TEXT DEFAULT NULL")
                except Exception as e:
                    logger.error(f"Error adding icon column to workspaces: {e}")
            
            # RECREATION MIGRATION: Ensure file_systems has the correct UNIQUE constraint
            # This is necessary because ALTER TABLE cannot modify constraints in SQLite
            c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='file_systems'")
            file_system_sql = c.fetchone()[0]
            if "UNIQUE(id, chat_id, workspace_id)" not in file_system_sql:
                logger.info("MIGRATION: Recreating 'file_systems' table to update UNIQUE constraint...")
                c.execute("ALTER TABLE file_systems RENAME TO file_systems_old")
                c.execute('''
                    CREATE TABLE file_systems (
                        id TEXT,
                        chat_id TEXT,
                        workspace_id TEXT,
                        title TEXT,
                        filename TEXT,
                        timestamp REAL,
                        folder TEXT,
                        tags TEXT,
                        file_system_type TEXT DEFAULT 'custom',
                        current_version INTEGER,
                        language TEXT DEFAULT 'markdown',
                        navigation_history TEXT DEFAULT '[]',
                        navigation_index INTEGER DEFAULT -1,
                        CHECK ((chat_id IS NOT NULL AND workspace_id IS NULL) OR (chat_id IS NULL AND workspace_id IS NOT NULL)),
                        FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE,
                        FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
                        UNIQUE(id, chat_id, workspace_id)
                    )
                ''')
                # Copy data, mapping columns correctly. Use COALESCE for any missing data if needed.
                c.execute('''
                    INSERT INTO file_systems (
                        id, chat_id, workspace_id, title, filename, timestamp, folder, tags, 
                        file_system_type, current_version, language, navigation_history, navigation_index
                    )
                    SELECT 
                        id, chat_id, workspace_id, title, filename, timestamp, folder, tags,
                        COALESCE(file_system_type, 'custom'), current_version, COALESCE(language, 'markdown'),
                        COALESCE(navigation_history, '[]'), COALESCE(navigation_index, -1)
                    FROM file_systems_old
                ''')
                # NOTE: file_systems_old drop is deferred to AFTER dependent tables are rebuilt
                # (see below) to avoid leaving file_system_versions with a broken FK reference
                # during the migration window.
                
                # RECREATION MIGRATION: Also recreate dependent tables to update their foreign keys
                # This is necessary because renaming 'file_systems' to 'file_systems_old' broke these FKs
                for tbl in ["file_system_versions", "file_system_permissions"]:
                    logger.info(f"MIGRATION: Recreating '{tbl}' table to update foreign keys...")
                    c.execute(f"ALTER TABLE {tbl} RENAME TO {tbl}_old")
                    
                    if tbl == "file_system_versions":
                        c.execute('''
                            CREATE TABLE file_system_versions (
                                id INTEGER PRIMARY KEY AUTOINCREMENT,
                                file_system_id TEXT,
                                chat_id TEXT,
                                workspace_id TEXT,
                                version_number INTEGER,
                                content TEXT,
                                author TEXT,
                                timestamp REAL,
                                comment TEXT,
                                FOREIGN KEY(file_system_id, chat_id, workspace_id) REFERENCES file_systems(id, chat_id, workspace_id) ON DELETE CASCADE
                            )
                        ''')
                        c.execute('''
                            INSERT INTO file_system_versions (id, file_system_id, chat_id, workspace_id, version_number, content, author, timestamp, comment)
                            SELECT id, file_system_id, chat_id, workspace_id, version_number, content, author, timestamp, comment FROM file_system_versions_old
                        ''')
                    else: # file_system_permissions
                        c.execute('''
                            CREATE TABLE file_system_permissions (
                                id INTEGER PRIMARY KEY AUTOINCREMENT,
                                file_system_id TEXT,
                                chat_id TEXT,
                                workspace_id TEXT,
                                user_id TEXT,
                                permission TEXT DEFAULT 'write',
                                timestamp REAL,
                                FOREIGN KEY(file_system_id, chat_id, workspace_id) REFERENCES file_systems(id, chat_id, workspace_id) ON DELETE CASCADE
                            )
                        ''')
                        c.execute('''
                            INSERT INTO file_system_permissions (id, file_system_id, chat_id, workspace_id, user_id, permission, timestamp)
                            SELECT id, file_system_id, chat_id, workspace_id, user_id, permission, timestamp FROM file_system_permissions_old
                        ''')
                    
                    try:
                        c.execute(f"DROP TABLE {tbl}_old")
                    except Exception as drop_e:
                        logger.error(f"Failed to drop {tbl}_old: {drop_e}")
                        raise
                
                # Now safe to drop file_systems_old — all dependent tables have been rebuilt
                # and their FKs now point to the new `file_systems` table, not `file_systems_old`.
                try:
                    c.execute("DROP TABLE IF EXISTS file_systems_old")
                except Exception as drop_e:
                    logger.error(f"Failed to drop file_systems_old: {drop_e}")
                    raise
                
                logger.info("MIGRATION: 'file_systems' and dependent tables recreation successful.")
                    
            # Migrate old `chats.folder` values into actual workspaces
            c.execute("SELECT id, folder FROM chats WHERE folder IS NOT NULL AND folder != '' AND workspace_id IS NULL")
            chats_with_folders = c.fetchall()
            
            if chats_with_folders:
                # Group by folder name to ensure unique workspaces
                folder_map = {}
                for chat_id, folder_name in chats_with_folders:
                    if folder_name not in folder_map:
                        folder_map[folder_name] = []
                    folder_map[folder_name].append(chat_id)
                
                import time
                for folder_name, chat_ids in folder_map.items():
                    workspace_id = f"ws_{uuid.uuid4().hex}"
                    c.execute("INSERT INTO workspaces (id, name, timestamp) VALUES (?, ?, ?)", (workspace_id, folder_name, time.time()))
                    for cid in chat_ids:
                        c.execute("UPDATE chats SET workspace_id = ?, folder = NULL WHERE id = ?", (workspace_id, cid))
                
                logger.info(f"Migrated {len(folder_map)} legacy chat folders to native Workspaces.")
                
            # REPAIR MIGRATION: Fix file_system_versions with broken FK to dropped file_systems_old
            # This can happen if a previous migration run was interrupted after DROP file_systems_old
            # but before file_system_versions was recreated. Detected by checking the stored DDL.
            try:
                c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='file_system_versions'")
                cv_row = c.fetchone()
                if cv_row and 'file_systems_old' in cv_row[0]:
                    logger.info("REPAIR MIGRATION: file_system_versions references dropped file_systems_old — recreating...")
                    # Check if a stale file_system_versions_old backup exists from a crashed migration
                    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='file_system_versions_old'")
                    if c.fetchone():
                        c.execute("DROP TABLE file_system_versions_old")
                    c.execute("ALTER TABLE file_system_versions RENAME TO file_system_versions_old")
                    c.execute('''
                        CREATE TABLE file_system_versions (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            file_system_id TEXT,
                            chat_id TEXT,
                            workspace_id TEXT,
                            version_number INTEGER,
                            content TEXT,
                            author TEXT,
                            timestamp REAL,
                            comment TEXT,
                            FOREIGN KEY(file_system_id, chat_id, workspace_id) REFERENCES file_systems(id, chat_id, workspace_id) ON DELETE CASCADE
                        )
                    ''')
                    c.execute('''
                        INSERT INTO file_system_versions (id, file_system_id, chat_id, workspace_id, version_number, content, author, timestamp, comment)
                        SELECT id, file_system_id, chat_id, workspace_id, version_number, content, author, timestamp, comment FROM file_system_versions_old
                    ''')
                    c.execute("DROP TABLE file_system_versions_old")
                    logger.info("REPAIR MIGRATION: file_system_versions successfully repaired.")
            except Exception as e:
                logger.error(f"REPAIR MIGRATION: file_system_versions repair failed: {e}")

            # REPAIR MIGRATION: Fix file_system_permissions with broken FK to dropped file_systems_old
            try:
                c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='file_system_permissions'")
                cp_row = c.fetchone()
                if cp_row and 'file_systems_old' in cp_row[0]:
                    logger.info("REPAIR MIGRATION: file_system_permissions references dropped file_systems_old — recreating...")
                    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='file_system_permissions_old'")
                    if c.fetchone():
                        c.execute("DROP TABLE file_system_permissions_old")
                    c.execute("ALTER TABLE file_system_permissions RENAME TO file_system_permissions_old")
                    c.execute('''
                        CREATE TABLE file_system_permissions (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            file_system_id TEXT,
                            chat_id TEXT,
                            workspace_id TEXT,
                            user_id TEXT,
                            permission TEXT DEFAULT 'write',
                            timestamp REAL,
                            FOREIGN KEY(file_system_id, chat_id, workspace_id) REFERENCES file_systems(id, chat_id, workspace_id) ON DELETE CASCADE
                        )
                    ''')
                    c.execute('''
                        INSERT INTO file_system_permissions (id, file_system_id, chat_id, workspace_id, user_id, permission, timestamp)
                        SELECT id, file_system_id, chat_id, workspace_id, user_id, permission, timestamp FROM file_system_permissions_old
                    ''')
                    c.execute("DROP TABLE file_system_permissions_old")
                    logger.info("REPAIR MIGRATION: file_system_permissions successfully repaired.")
            except Exception as e:
                logger.error(f"REPAIR MIGRATION: file_system_permissions repair failed: {e}")

            # Rename file_system_counters `chat_id` column to `owner_id`
            try:
                c.execute("ALTER TABLE file_system_counters RENAME COLUMN chat_id TO owner_id")
            except sqlite3.OperationalError:
                pass # Already renamed
                
        except Exception as e:
            logger.error(f"Error migrating workspaces schema: {e}")

        # 9. Data Migration for Rebranding canvas_agent to file_system_agent
        try:
            c.execute("UPDATE messages SET parent_type = 'file_system_agent' WHERE parent_type = 'canvas_agent'")
            c.execute("UPDATE sub_agent_messages SET agent_name = 'file_system_agent' WHERE agent_name = 'canvas_agent'")
            c.execute("UPDATE sub_agent_messages SET parent_type = 'file_system_agent' WHERE parent_type = 'canvas_agent'")
            c.execute("UPDATE collections SET parent_type = 'file_system_agent' WHERE parent_type = 'canvas_agent'")
            c.execute("UPDATE pending_callbacks SET parent_type = 'file_system_agent' WHERE parent_type = 'canvas_agent'")
            logger.info("MIGRATION: Rebranded canvas_agent to file_system_agent successfully.")
        except Exception as e:
            logger.error(f"Error migrating canvas_agent to file_system_agent: {e}")

        # 10. Data Migration for renaming canvases tables to file_systems
        try:
            c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='canvases'")
            if c.fetchone():
                c.execute("ALTER TABLE canvases RENAME TO file_systems")
                c.execute("ALTER TABLE canvas_versions RENAME TO file_system_versions")
                c.execute("ALTER TABLE canvas_permissions RENAME TO file_system_permissions")
                c.execute("ALTER TABLE canvas_counters RENAME TO file_system_counters")
                
                # Also rename the legacy columns inside these tables
                try:
                    c.execute("ALTER TABLE file_system_versions RENAME COLUMN canvas_id TO file_system_id")
                    c.execute("ALTER TABLE file_system_permissions RENAME COLUMN canvas_id TO file_system_id")
                    c.execute("ALTER TABLE file_system_counters RENAME COLUMN chat_id TO owner_id")
                except sqlite3.OperationalError:
                    pass # Column might already be renamed
                
                logger.info("MIGRATION: Renamed DB tables and columns from canvas to file_system.")
        except Exception as e:
            logger.error(f"Error renaming DB tables from canvas to file_system: {e}")

        # Remember whether messages already had 'attachments' before migration 11 (which may recreate
        # the table), so the backfill in 11b runs once, when the column is first introduced.
        c.execute("PRAGMA table_info(messages)")
        messages_had_attachments = "attachments" in [r[1] for r in c.fetchall()]

        # 11. Data Migration for adding ON DELETE CASCADE to all dependent tables
        try:
            dependent_tables = {
                'messages': '''
                    CREATE TABLE messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_id TEXT,
                        role TEXT,
                        content TEXT,
                        timestamp REAL,
                        model TEXT,
                        tool_calls TEXT,
                        tool_call_id TEXT,
                        name TEXT,
                        parent_id INTEGER,
                        parent_type TEXT DEFAULT 'main',
                        reasoning_content TEXT,
                        attachments TEXT,
                        duration_ms INTEGER DEFAULT NULL,
                        anthropic_thinking TEXT,
                        uuid TEXT,
                        rev INTEGER NOT NULL DEFAULT 1,
                        deleted_at INTEGER,
                        status TEXT,
                        FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
                    )
                ''',
                'files': '''
                    CREATE TABLE files (
                        id TEXT PRIMARY KEY,
                        chat_id TEXT NOT NULL,
                        original_filename TEXT NOT NULL,
                        stored_filename TEXT NOT NULL,
                        mime_type TEXT NOT NULL,
                        file_size INTEGER NOT NULL,
                        content_text TEXT,
                        processing_status TEXT DEFAULT 'pending',
                        created_at REAL DEFAULT (strftime('%s', 'now')),
                        FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
                    )
                ''',
                'sub_agent_messages': '''
                    CREATE TABLE sub_agent_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_id TEXT NOT NULL,
                        parent_message_id TEXT NOT NULL,
                        parent_type TEXT DEFAULT 'main',
                        agent_name TEXT NOT NULL,
                        sequence_order INTEGER NOT NULL,
                        role TEXT NOT NULL,
                        content TEXT,
                        tool_calls TEXT,
                        tool_call_id TEXT,
                        name TEXT,
                        model TEXT,
                        reasoning_content TEXT,
                        timestamp REAL,
                        duration_ms INTEGER DEFAULT NULL,
                        anthropic_thinking TEXT,
                        FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
                    )
                ''',
                'collections': '''
                    CREATE TABLE collections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_id TEXT NOT NULL,
                        parent_message_id TEXT NOT NULL,
                        parent_type TEXT NOT NULL DEFAULT 'main',
                        collection_type TEXT NOT NULL,
                        items TEXT NOT NULL,
                        timestamp REAL,
                        FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
                    )
                ''',
                'pending_callbacks': '''
                    CREATE TABLE pending_callbacks (
                        callback_id TEXT PRIMARY KEY,
                        chat_id TEXT NOT NULL,
                        parent_message_id INTEGER,
                        parent_type TEXT DEFAULT 'main',
                        tool_name TEXT NOT NULL,
                        question TEXT,
                        options TEXT,
                        status TEXT DEFAULT 'pending',
                        response TEXT,
                        created_at REAL,
                        resolved_at REAL,
                        FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
                    )
                '''
            }

            # Each rebuild is atomic (savepoint) and needs foreign keys off, which only works outside a
            # transaction: commit what the earlier steps did (they are idempotent and mostly DDL, which
            # does not roll back anyway), then switch foreign keys off for this step only.
            conn.commit()
            c.execute("PRAGMA foreign_keys=OFF")
            try:
                _repair_leftover_old_tables(conn, dependent_tables)
                for table_name, create_sql in dependent_tables.items():
                    c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table_name,))
                    row = c.fetchone()
                    if row and "ON DELETE CASCADE" not in row[0]:
                        logger.info(f"MIGRATION: Recreating '{table_name}' table to add ON DELETE CASCADE...")
                        _rebuild_table_with_cascade(conn, table_name, create_sql)
                c.execute("PRAGMA foreign_key_check")
                violations = c.fetchall()
                if violations:
                    logger.error(f"MIGRATION: {len(violations)} foreign key violations found after migration 11")
                    log_event("db_migration_fk_check_error", {"violations": len(violations)})
            finally:
                if conn.in_transaction:  # PRAGMA foreign_keys is ignored inside a transaction
                    conn.rollback()
                c.execute("PRAGMA foreign_keys=ON")

            logger.info("MIGRATION: Dependent tables checked for ON DELETE CASCADE.")
        except Exception as e:
            logger.error(f"Error updating tables with ON DELETE CASCADE: {e}")

        # Rebuilt tables (steps 8 and 11) lost their indexes with the dropped copies: restore them now.
        # Runs even when a rebuild above failed. A table restored from a leftover `_old` also gets its indexes here.
        _create_indexes(c)

        # 11b. Store file references on the user message (messages.attachments) and backfill
        # them from the existing 'files' collections so old chats show their attachments too.
        c.execute("PRAGMA table_info(messages)")
        if "attachments" not in [r[1] for r in c.fetchall()]:
            c.execute("ALTER TABLE messages ADD COLUMN attachments TEXT DEFAULT NULL")
            logger.info("MIGRATION: Added 'attachments' column to messages.")

        if not messages_had_attachments:
            c.execute('''
                SELECT m.id, (
                    SELECT col.items FROM collections col
                    WHERE col.parent_message_id = CAST(m.id AS TEXT)
                      AND col.parent_type = 'main' AND col.collection_type = 'files'
                    ORDER BY col.id LIMIT 1
                )
                FROM messages m
                WHERE m.role = 'user' AND m.attachments IS NULL
            ''')
            backfilled = 0
            for msg_id, items_json in c.fetchall():
                if not items_json:
                    continue
                try:
                    items = json.loads(items_json)
                except ValueError:
                    logger.warning(f"MIGRATION: Skipped attachments backfill for message {msg_id}: files collection is not valid JSON.")
                    continue
                if not isinstance(items, list):
                    logger.warning(f"MIGRATION: Skipped attachments backfill for message {msg_id}: files collection is not a list.")
                    continue
                attachments = [
                    {k: item[k] for k in ("file_id", "name", "size", "mime_type") if k in item}
                    for item in items if isinstance(item, dict)
                ]
                if attachments:
                    c.execute("UPDATE messages SET attachments = ? WHERE id = ?", (json.dumps(attachments), msg_id))
                    backfilled += 1
            if backfilled:
                logger.info(f"MIGRATION: Backfilled attachments for {backfilled} user messages from file collections.")

        # 12. Data Migration for Rebranding file_agent to document_agent
        try:
            c.execute("UPDATE messages SET parent_type = 'document_agent' WHERE parent_type = 'file_agent'")
            c.execute("UPDATE sub_agent_messages SET agent_name = 'document_agent' WHERE agent_name = 'file_agent'")
            c.execute("UPDATE sub_agent_messages SET parent_type = 'document_agent' WHERE parent_type = 'file_agent'")
            c.execute("UPDATE collections SET parent_type = 'document_agent' WHERE parent_type = 'file_agent'")
            c.execute("UPDATE pending_callbacks SET parent_type = 'document_agent' WHERE parent_type = 'file_agent'")
            logger.info("MIGRATION: Rebranded file_agent to document_agent successfully.")
        except Exception as e:
            logger.error(f"Error migrating file_agent to document_agent: {e}")

        # 13. Data Migration for Flattening manage_user_preferences tool calls
        try:
            import json
            # Migrate 'messages' table
            c.execute("SELECT id, chat_id, tool_calls, timestamp, model, parent_id, parent_type FROM messages WHERE tool_calls LIKE '%\"manage_user_preferences\"%'")
            rows = c.fetchall()
            for row in rows:
                msg_id, chat_id, tool_calls_str, timestamp, model, parent_id, parent_type = row
                try:
                    tool_calls = json.loads(tool_calls_str)
                    new_tool_calls = []
                    split_mappings = []  # List of tuples: (original_tc_id, new_tc_id, new_tool_name, description)
                    
                    for tc in tool_calls:
                        if tc.get("function", {}).get("name") == "manage_user_preferences":
                            orig_id = tc.get("id", "call_pref")
                            try:
                                args = json.loads(tc["function"]["arguments"])
                            except Exception:
                                args = {}
                                
                            additions = args.get("additions") or []
                            edits = args.get("edits") or []
                            deletions = args.get("deletions") or []
                            
                            sub_calls_count = 0
                            for idx, add in enumerate(additions):
                                new_id = f"{orig_id}_add_{idx}"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "add_user_preference",
                                        "arguments": json.dumps({"content": add.get("content", ""), "tag": add.get("tag", "preference")})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "add_user_preference", f"Added preference: {add.get('content', '')}"))
                                sub_calls_count += 1
                                
                            for idx, edit in enumerate(edits):
                                new_id = f"{orig_id}_edit_{idx}"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "edit_user_preference",
                                        "arguments": json.dumps({"id": edit.get("id", ""), "content": edit.get("content", ""), "tag": edit.get("tag", "preference")})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "edit_user_preference", f"Updated preference [{edit.get('id', '')[:8]}]: OK"))
                                sub_calls_count += 1
                                
                            for idx, delete_id in enumerate(deletions):
                                new_id = f"{orig_id}_del_{idx}"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "delete_user_preference",
                                        "arguments": json.dumps({"id": delete_id})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "delete_user_preference", f"Deleted preference [{delete_id[:8]}]: OK"))
                                sub_calls_count += 1
                                
                            if sub_calls_count == 0:
                                new_id = f"{orig_id}_add_0"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "add_user_preference",
                                        "arguments": json.dumps({"content": "", "tag": "preference"})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "add_user_preference", "No changes made."))
                        else:
                            new_tool_calls.append(tc)
                            
                    # Update assistant message's tool_calls list
                    c.execute("UPDATE messages SET tool_calls = ? WHERE id = ?", (json.dumps(new_tool_calls), msg_id))
                    
                    # Split tool responses matching split_mappings
                    for orig_id, new_id, new_name, resp_text in split_mappings:
                        c.execute(
                            "SELECT content, model, parent_id, parent_type FROM messages WHERE role = 'tool' AND name = 'manage_user_preferences' AND tool_call_id = ?",
                            (orig_id,)
                        )
                        resp_row = c.fetchone()
                        if resp_row:
                            # Insert a split tool response
                            c.execute(
                                "INSERT INTO messages (chat_id, role, content, timestamp, model, tool_call_id, name, parent_id, parent_type) VALUES (?, 'tool', ?, ?, ?, ?, ?, ?, ?)",
                                (chat_id, resp_text, timestamp + 0.001, resp_row[1], new_id, new_name, parent_id, parent_type)
                            )
                            
                    # Delete the original tool response message
                    c.execute("DELETE FROM messages WHERE role = 'tool' AND name = 'manage_user_preferences' AND tool_call_id = ?", (orig_id,))
                except Exception as ex:
                    logger.error(f"Error migrating message ID {msg_id}: {ex}")
            
            # Migrate 'sub_agent_messages' table (in case sub-agents also called this tool, e.g. through skills or nesting)
            c.execute("SELECT id, chat_id, tool_calls, timestamp, model, parent_message_id, parent_type, agent_name, sequence_order FROM sub_agent_messages WHERE tool_calls LIKE '%\"manage_user_preferences\"%'")
            rows = c.fetchall()
            for row in rows:
                msg_id, chat_id, tool_calls_str, timestamp, model, parent_message_id, parent_type, agent_name, sequence_order = row
                try:
                    tool_calls = json.loads(tool_calls_str)
                    new_tool_calls = []
                    split_mappings = []
                    
                    for tc in tool_calls:
                        if tc.get("function", {}).get("name") == "manage_user_preferences":
                            orig_id = tc.get("id", "call_pref")
                            try:
                                args = json.loads(tc["function"]["arguments"])
                            except Exception:
                                args = {}
                                
                            additions = args.get("additions") or []
                            edits = args.get("edits") or []
                            deletions = args.get("deletions") or []
                            
                            sub_calls_count = 0
                            for idx, add in enumerate(additions):
                                new_id = f"{orig_id}_add_{idx}"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "add_user_preference",
                                        "arguments": json.dumps({"content": add.get("content", ""), "tag": add.get("tag", "preference")})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "add_user_preference", f"Added preference: {add.get('content', '')}"))
                                sub_calls_count += 1
                                
                            for idx, edit in enumerate(edits):
                                new_id = f"{orig_id}_edit_{idx}"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "edit_user_preference",
                                        "arguments": json.dumps({"id": edit.get("id", ""), "content": edit.get("content", ""), "tag": edit.get("tag", "preference")})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "edit_user_preference", f"Updated preference [{edit.get('id', '')[:8]}]: OK"))
                                sub_calls_count += 1
                                
                            for idx, delete_id in enumerate(deletions):
                                new_id = f"{orig_id}_del_{idx}"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "delete_user_preference",
                                        "arguments": json.dumps({"id": delete_id})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "delete_user_preference", f"Deleted preference [{delete_id[:8]}]: OK"))
                                sub_calls_count += 1
                                
                            if sub_calls_count == 0:
                                new_id = f"{orig_id}_add_0"
                                new_tool_calls.append({
                                    "id": new_id,
                                    "type": "function",
                                    "function": {
                                        "name": "add_user_preference",
                                        "arguments": json.dumps({"content": "", "tag": "preference"})
                                    }
                                })
                                split_mappings.append((orig_id, new_id, "add_user_preference", "No changes made."))
                        else:
                            new_tool_calls.append(tc)
                            
                    c.execute("UPDATE sub_agent_messages SET tool_calls = ? WHERE id = ?", (json.dumps(new_tool_calls), msg_id))
                    
                    for orig_id, new_id, new_name, resp_text in split_mappings:
                        c.execute(
                            "SELECT content, model FROM sub_agent_messages WHERE role = 'tool' AND name = 'manage_user_preferences' AND tool_call_id = ?",
                            (orig_id,)
                        )
                        resp_row = c.fetchone()
                        if resp_row:
                            c.execute(
                                "INSERT INTO sub_agent_messages (chat_id, parent_message_id, parent_type, agent_name, sequence_order, role, content, tool_call_id, name, model, timestamp) VALUES (?, ?, ?, ?, ?, 'tool', ?, ?, ?, ?, ?)",
                                (chat_id, parent_message_id, parent_type, agent_name, sequence_order, resp_text, new_id, new_name, resp_row[1], timestamp + 0.001)
                            )
                            
                    c.execute("DELETE FROM sub_agent_messages WHERE role = 'tool' AND name = 'manage_user_preferences' AND tool_call_id = ?", (orig_id,))
                except Exception as ex:
                    logger.error(f"Error migrating sub_agent_message ID {msg_id}: {ex}")
            logger.info("MIGRATION: Successfully migrated manage_user_preferences tool calls in database.")
        except Exception as e:
            logger.error(f"Error migrating manage_user_preferences tool calls: {e}")
        try:
            import json
            for tool_name in ("replace_fs_text", "replace_fs_lines"):
                # Migrate 'messages' table
                c.execute(f"SELECT id, chat_id, tool_calls, timestamp, model, parent_id, parent_type FROM messages WHERE tool_calls LIKE '%\"{tool_name}\"%'")
                rows = c.fetchall()
                for row in rows:
                    msg_id, chat_id, tool_calls_str, timestamp, model, parent_id, parent_type = row
                    try:
                        tool_calls = json.loads(tool_calls_str)
                        new_tool_calls = []
                        split_mappings = []  # (orig_id, new_id, tool_name, new_args)
                        
                        for tc in tool_calls:
                            if tc.get("function", {}).get("name") == tool_name:
                                orig_id = tc.get("id", f"call_{tool_name}")
                                try:
                                    args = json.loads(tc["function"]["arguments"])
                                except Exception:
                                    args = {}
                                
                                if "edits" not in args:
                                    new_tool_calls.append(tc)
                                    continue
                                    
                                path = args.get("path", "")
                                expected_version = args.get("expected_version")
                                try:
                                    expected_version = int(expected_version) if expected_version is not None else 1
                                except Exception:
                                    expected_version = 1
                                    
                                edits = args.get("edits") or []
                                if not isinstance(edits, list):
                                    edits = [edits]
                                
                                if len(edits) == 0:
                                    if tool_name == "replace_fs_text":
                                        edits = [{"target_text": "", "new_content": ""}]
                                    else:
                                        edits = [{"start_line": 1, "end_line": 1, "new_content": ""}]
                                
                                for idx, edit in enumerate(edits):
                                    new_id = orig_id if len(edits) == 1 else f"{orig_id}_edit_{idx}"
                                    if tool_name == "replace_fs_text":
                                        new_args = {
                                            "path": path,
                                            "expected_version": expected_version + idx,
                                            "target_text": edit.get("target_text", ""),
                                            "new_content": edit.get("new_content", ""),
                                        }
                                        if "start_line" in edit:
                                            new_args["start_line"] = edit["start_line"]
                                        if "end_line" in edit:
                                            new_args["end_line"] = edit["end_line"]
                                        if "allow_multiple" in edit:
                                            new_args["allow_multiple"] = edit["allow_multiple"]
                                    else:
                                        new_args = {
                                            "path": path,
                                            "expected_version": expected_version + idx,
                                            "start_line": edit.get("start_line", 1),
                                            "end_line": edit.get("end_line", 1),
                                            "new_content": edit.get("new_content", ""),
                                        }
                                    
                                    new_tool_calls.append({
                                        "id": new_id,
                                        "type": "function",
                                        "function": {
                                            "name": tool_name,
                                            "arguments": json.dumps(new_args)
                                        }
                                    })
                                    split_mappings.append((orig_id, new_id, tool_name, new_args))
                            else:
                                new_tool_calls.append(tc)
                        
                        # Update assistant message's tool_calls list
                        c.execute("UPDATE messages SET tool_calls = ? WHERE id = ?", (json.dumps(new_tool_calls), msg_id))
                        
                        # Migrate tool responses matching split_mappings
                        for idx, (orig_id, new_id, t_name, new_args) in enumerate(split_mappings):
                            c.execute(
                                f"SELECT content, model, parent_id, parent_type FROM messages WHERE role = 'tool' AND name = '{t_name}' AND tool_call_id = ?",
                                (orig_id,)
                            )
                            resp_row = c.fetchone()
                            if resp_row:
                                content_str = resp_row[0]
                                try:
                                    resp_data = json.loads(content_str)
                                except Exception:
                                    resp_data = {}
                                
                                if isinstance(resp_data, dict):
                                    success = resp_data.get("success", True)
                                    diff = resp_data.get("diff", "")
                                    file_system_id = resp_data.get("file_system_id", "")
                                    version_id = resp_data.get("version_id", new_args["expected_version"] + 1)
                                    
                                    new_resp_data = {
                                        "success": success,
                                        "file_system_id": file_system_id,
                                        "version_id": version_id,
                                        "message": "Applied edit." if success else "Failed to apply edit.",
                                        "diff": diff
                                    }
                                    orig_edit_results = resp_data.get("edit_results")
                                    if isinstance(orig_edit_results, list) and idx < len(orig_edit_results):
                                        new_resp_data["edit_results"] = [orig_edit_results[idx]]
                                    else:
                                        new_resp_data["edit_results"] = [{"edit_index": 0, "status": "applied" if success else "failed"}]
                                else:
                                    new_resp_data = {"success": True, "message": "Applied edit."}
                                
                                new_content_str = json.dumps(new_resp_data)
                                
                                if new_id == orig_id:
                                    c.execute(
                                        "UPDATE messages SET content = ? WHERE role = 'tool' AND name = ? AND tool_call_id = ?",
                                        (new_content_str, t_name, orig_id)
                                    )
                                else:
                                    c.execute(
                                        "INSERT INTO messages (chat_id, role, content, timestamp, model, tool_call_id, name, parent_id, parent_type) VALUES (?, 'tool', ?, ?, ?, ?, ?, ?, ?)",
                                        (chat_id, new_content_str, timestamp + 0.001 * (idx + 1), resp_row[1], new_id, t_name, parent_id, parent_type)
                                    )
                        
                        for orig_id, new_id, t_name, _ in split_mappings:
                            if new_id != orig_id:
                                c.execute(f"DELETE FROM messages WHERE role = 'tool' AND name = '{tool_name}' AND tool_call_id = ?", (orig_id,))
                            
                    except Exception as ex:
                        logger.error(f"Error migrating message ID {msg_id} for {tool_name}: {ex}")

                # Migrate 'sub_agent_messages' table
                c.execute(f"SELECT id, chat_id, parent_message_id, parent_type, agent_name, sequence_order, tool_calls, timestamp, model FROM sub_agent_messages WHERE tool_calls LIKE '%\"{tool_name}\"%'")
                rows = c.fetchall()
                for row in rows:
                    msg_id, chat_id, parent_message_id, parent_type, agent_name, sequence_order, tool_calls_str, timestamp, model = row
                    try:
                        tool_calls = json.loads(tool_calls_str)
                        new_tool_calls = []
                        split_mappings = []  # (orig_id, new_id, tool_name, new_args)
                        
                        for tc in tool_calls:
                            if tc.get("function", {}).get("name") == tool_name:
                                orig_id = tc.get("id", f"call_{tool_name}")
                                try:
                                    args = json.loads(tc["function"]["arguments"])
                                except Exception:
                                    args = {}
                                
                                if "edits" not in args:
                                    new_tool_calls.append(tc)
                                    continue
                                    
                                path = args.get("path", "")
                                expected_version = args.get("expected_version")
                                try:
                                    expected_version = int(expected_version) if expected_version is not None else 1
                                except Exception:
                                    expected_version = 1
                                    
                                edits = args.get("edits") or []
                                if not isinstance(edits, list):
                                    edits = [edits]
                                
                                if len(edits) == 0:
                                    if tool_name == "replace_fs_text":
                                        edits = [{"target_text": "", "new_content": ""}]
                                    else:
                                        edits = [{"start_line": 1, "end_line": 1, "new_content": ""}]
                                
                                for idx, edit in enumerate(edits):
                                    new_id = orig_id if len(edits) == 1 else f"{orig_id}_edit_{idx}"
                                    if tool_name == "replace_fs_text":
                                        new_args = {
                                            "path": path,
                                            "expected_version": expected_version + idx,
                                            "target_text": edit.get("target_text", ""),
                                            "new_content": edit.get("new_content", ""),
                                        }
                                        if "start_line" in edit:
                                            new_args["start_line"] = edit["start_line"]
                                        if "end_line" in edit:
                                            new_args["end_line"] = edit["end_line"]
                                        if "allow_multiple" in edit:
                                            new_args["allow_multiple"] = edit["allow_multiple"]
                                    else:
                                        new_args = {
                                            "path": path,
                                            "expected_version": expected_version + idx,
                                            "start_line": edit.get("start_line", 1),
                                            "end_line": edit.get("end_line", 1),
                                            "new_content": edit.get("new_content", ""),
                                        }
                                    
                                    new_tool_calls.append({
                                        "id": new_id,
                                        "type": "function",
                                        "function": {
                                            "name": tool_name,
                                            "arguments": json.dumps(new_args)
                                        }
                                    })
                                    split_mappings.append((orig_id, new_id, tool_name, new_args))
                            else:
                                new_tool_calls.append(tc)
                        
                        # Update sub-agent message's tool_calls list
                        c.execute("UPDATE sub_agent_messages SET tool_calls = ? WHERE id = ?", (json.dumps(new_tool_calls), msg_id))
                        
                        for idx, (orig_id, new_id, t_name, new_args) in enumerate(split_mappings):
                            c.execute(
                                f"SELECT content, model FROM sub_agent_messages WHERE role = 'tool' AND name = '{t_name}' AND tool_call_id = ?",
                                (orig_id,)
                            )
                            resp_row = c.fetchone()
                            if resp_row:
                                content_str = resp_row[0]
                                try:
                                    resp_data = json.loads(content_str)
                                except Exception:
                                    resp_data = {}
                                
                                if isinstance(resp_data, dict):
                                    success = resp_data.get("success", True)
                                    diff = resp_data.get("diff", "")
                                    file_system_id = resp_data.get("file_system_id", "")
                                    version_id = resp_data.get("version_id", new_args["expected_version"] + 1)
                                    
                                    new_resp_data = {
                                        "success": success,
                                        "file_system_id": file_system_id,
                                        "version_id": version_id,
                                        "message": "Applied edit." if success else "Failed to apply edit.",
                                        "diff": diff
                                    }
                                    orig_edit_results = resp_data.get("edit_results")
                                    if isinstance(orig_edit_results, list) and idx < len(orig_edit_results):
                                        new_resp_data["edit_results"] = [orig_edit_results[idx]]
                                    else:
                                        new_resp_data["edit_results"] = [{"edit_index": 0, "status": "applied" if success else "failed"}]
                                else:
                                    new_resp_data = {"success": True, "message": "Applied edit."}
                                
                                new_content_str = json.dumps(new_resp_data)
                                
                                if new_id == orig_id:
                                    c.execute(
                                        "UPDATE sub_agent_messages SET content = ? WHERE role = 'tool' AND name = ? AND tool_call_id = ?",
                                        (new_content_str, t_name, orig_id)
                                    )
                                else:
                                    c.execute(
                                        "INSERT INTO sub_agent_messages (chat_id, parent_message_id, parent_type, agent_name, sequence_order, role, content, tool_call_id, name, model, timestamp) VALUES (?, ?, ?, ?, ?, 'tool', ?, ?, ?, ?, ?)",
                                        (chat_id, parent_message_id, parent_type, agent_name, sequence_order, new_content_str, new_id, t_name, resp_row[1], timestamp + 0.001 * (idx + 1))
                                    )
                        
                        for orig_id, new_id, t_name, _ in split_mappings:
                            if new_id != orig_id:
                                c.execute(f"DELETE FROM sub_agent_messages WHERE role = 'tool' AND name = '{tool_name}' AND tool_call_id = ?", (orig_id,))
                            
                    except Exception as ex:
                        logger.error(f"Error migrating sub_agent_message ID {msg_id} for {tool_name}: {ex}")
            logger.info("MIGRATION: Successfully migrated replace_fs_text and replace_fs_lines tool calls in database.")
        except Exception as e:
            logger.error(f"Error migrating replace_fs_text and replace_fs_lines tool calls: {e}")

        # 14. Drop the unused file_system_counters table. Artifact ids are UUIDs, so nothing reads or writes
        # it any more. Explicit decision (docs/data.md, Migrations rule 4): it held only per-owner sequence
        # numbers, no user data, and artifacts with older numeric ids keep their ids in file_systems.
        c.execute("DROP TABLE IF EXISTS file_system_counters")

        # 15. Seed the admin user from ADMIN_EMAIL (idempotent; see _seed_admin).
        _seed_admin(c)

        # 16. Assign owners to root rows and make skill names unique per user (see _assign_owners).
        _assign_owners(conn, c)

        # 17. Sync schema: identity, revision and tombstone columns, change log and the empty sync tables
        # (see _migrate_sync_schema). Raises on failure, which rolls back everything this step did.
        conn.commit()
        _migrate_sync_schema(conn, c)

        # 18. Model-provider registry tables (see _migrate_provider_schema).
        _migrate_provider_schema(c)

        # 19. Pending Access service-token deletions of signed-out devices (see _migrate_access_token_deletions).
        _migrate_access_token_deletions(c)

        conn.commit()
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        conn.rollback()
        raise
    finally:
        conn.close()
        logger.info("Database initialization complete.")
