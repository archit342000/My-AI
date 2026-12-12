"""Sync schema migration (MA-118): fresh and previous-schema databases, rerun, failure, concurrency and rollback."""
import hashlib
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

import importlib

init_module = importlib.import_module("backend.database.init_db")
from backend.database.db_layer import make_connection
from backend.database.init_db import (
    ACCESS_TOKEN_DELETIONS_ROLLBACK_STATEMENTS, PROVIDER_ROLLBACK_STATEMENTS, SOURCE_CHAT_ROLLBACK_STATEMENTS, THINKING_ROLLBACK_STATEMENTS, SYNC_COLUMNS, SYNC_NEW_TABLES, SYNC_ROLLBACK_STATEMENTS, SYNC_UUID_TABLES, init_db,
)
from backend.database.tests.legacy_fixture import ADMIN_EMAIL, build_legacy_db
from backend.database.uuid7 import is_uuid7

ROOT = Path(__file__).resolve().parents[3]

# Old columns that earlier migrations (not the sync one) legitimately rewrite on a previous-schema database: the
# turn-anchored repair of chats with a missing or invalid message map, and the owner backfill.
REWRITTEN_BY_EARLIER_STEPS = {("chats", "message_order_map"), ("chats", "last_user_id"), ("chats", "last_assistant_id"),
                              ("messages", "parent_id")}


@pytest.fixture(autouse=True)
def admin_email():
    with patch("backend.config.ADMIN_EMAIL", ADMIN_EMAIL):
        yield


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "chats.db")
    with patch("backend.database.init_db.DB_PATH", path), patch("backend.database.db_layer.DB_PATH", path):
        yield path


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _tables(conn):
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                                       "AND name NOT LIKE 'file_systems_search_%' ORDER BY name")]


def _table_checksums(conn, tables=None, skip=frozenset(), columns_of=None):
    """Per table: (row count, sha256 of every row over `columns_of[table]` or all columns, ordered by rowid)."""
    out = {}
    for table in tables or _tables(conn):
        if table == "file_systems_search":
            continue
        cols = (columns_of or {}).get(table) or [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        cols = [c for c in cols if (table, c) not in skip]
        order = "rowid" if table != "sync_changes" else "seq"
        h = hashlib.sha256()
        rows = conn.execute(f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM {table} ORDER BY {order}').fetchall()
        for row in rows:
            h.update(repr(row).encode())
        out[table] = (len(rows), h.hexdigest())
    return out


def _old_columns(conn):
    return {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in _tables(conn)
            if t != "file_systems_search"}


def _schema(conn):
    return sorted(conn.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
                               "AND name NOT LIKE 'file_systems_search_%'").fetchall())


def assert_migration_preserves(source_path, work_dir):
    """Copy `source_path`, migrate the copy and check nothing of the old data was lost (shared by fixture and real-copy tests)."""
    work = str(Path(work_dir) / "copy.db")
    src = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    old_cols = _old_columns(src)
    before = _table_checksums(src, columns_of=old_cols, skip=REWRITTEN_BY_EARLIER_STEPS | {("*", "user_id")}
                              | {(t, "user_id") for t in old_cols})
    owners_before = {t: dict(src.execute(f"SELECT rowid, user_id FROM {t} WHERE user_id IS NOT NULL"))
                     for t in old_cols if "user_id" in old_cols[t]}
    src.close()
    source_sha = _sha(source_path)
    shutil.copy(source_path, work)

    with patch("backend.database.init_db.DB_PATH", work), patch("backend.database.db_layer.DB_PATH", work):
        init_db()
        conn = make_connection()
        after = _table_checksums(conn, tables=list(before), columns_of=old_cols,
                                 skip=REWRITTEN_BY_EARLIER_STEPS | {(t, "user_id") for t in old_cols})
        assert after == before
        for t, owners in owners_before.items():
            assert dict(conn.execute(f"SELECT rowid, user_id FROM {t} WHERE user_id IS NOT NULL AND rowid IN "
                                     f"({','.join(map(str, owners)) or 'NULL'})")) == owners
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        for table in SYNC_UUID_TABLES:
            uuids = [r[0] for r in conn.execute(f"SELECT uuid FROM {table}")]
            assert all(is_uuid7(u) for u in uuids), table
            assert len(set(uuids)) == len(uuids)
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE rev != 1 OR deleted_at IS NOT NULL").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM chats WHERE history_rev != 1").fetchone()[0] == 0
        live = {
            "chat": conn.execute("SELECT COUNT(*) FROM chats WHERE COALESCE(is_temporary,0)=0").fetchone()[0],
            "message": conn.execute("SELECT COUNT(*) FROM messages m JOIN chats c ON c.id=m.chat_id "
                                    "WHERE COALESCE(c.is_temporary,0)=0").fetchone()[0],
            "skill": conn.execute("SELECT COUNT(*) FROM skills").fetchone()[0],
            "persona": conn.execute("SELECT COUNT(*) FROM personas").fetchone()[0],
            "memory": conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0],
        }
        logged = dict(conn.execute("SELECT entity, COUNT(*) FROM sync_changes GROUP BY entity"))
        assert {k: logged.get(k, 0) for k in live} == live
        assert conn.execute("SELECT COUNT(*) FROM sync_changes WHERE nonce IS NULL OR length(nonce) != 16").fetchone()[0] == 0
        # parents before children in the log
        first_msg = conn.execute("SELECT MIN(seq) FROM sync_changes WHERE entity='message'").fetchone()[0]
        last_chat = conn.execute("SELECT MAX(seq) FROM sync_changes WHERE entity='chat'").fetchone()[0]
        assert first_msg is None or last_chat < first_msg
        snapshot = _table_checksums(conn)
        schema = _schema(conn)
        conn.close()

        init_db()  # rerun is a no-op
        conn = make_connection()
        assert _table_checksums(conn) == snapshot
        assert _schema(conn) == schema
        conn.close()
    assert _sha(source_path) == source_sha  # the source file is never touched
    return work


def test_fixture_copy_keeps_every_row_and_relation(tmp_path):
    source = str(tmp_path / "old.db")
    info = build_legacy_db(source)
    work = assert_migration_preserves(source, tmp_path)
    conn = sqlite3.connect(work)
    assert conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0] == info["counts"]["chats"]
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == info["counts"]["messages"]
    temp_ids = set(info["temporary_chats"])
    assert temp_ids and not conn.execute(
        "SELECT 1 FROM sync_changes s JOIN chats c ON c.uuid = s.ref WHERE s.entity='chat' AND c.id IN (%s)"
        % ",".join("?" * len(temp_ids)), list(temp_ids)).fetchall()
    # ownerless rows went to the admin, the bad timestamps still got a well-formed uuid
    assert conn.execute("SELECT COUNT(*) FROM chats WHERE user_id IS NULL").fetchone()[0] == 0
    conn.close()


@pytest.mark.skipif(not os.environ.get("MYAI_REAL_DB_COPY"), reason="set MYAI_REAL_DB_COPY to a copy made with sqlite3 .backup")
def test_real_database_copy_keeps_every_row_and_relation(tmp_path):
    real = str(tmp_path / "real_copy.db")
    shutil.copy(os.environ["MYAI_REAL_DB_COPY"], real)
    assert_migration_preserves(real, tmp_path)


def test_fresh_database_has_the_sync_schema(db_path):
    init_db()
    conn = make_connection()
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert set(SYNC_NEW_TABLES) <= names
    for table, columns in SYNC_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        assert {c for c, _ in columns} <= have, table
    for table in SYNC_UUID_TABLES:
        assert f"idx_{table}_uuid" in names and f"trg_{table}_sync_uuid" in names
    assert {"idx_skills_user_name_live", "idx_sync_changes_user_seq", "idx_sync_changes_user_ref", "idx_devices_user_id",
            "idx_mcp_servers_uuid", "idx_mcp_servers_user_id"} <= names
    assert conn.execute("SELECT COUNT(*) FROM sync_changes").fetchone()[0] == 0
    conn.close()


def test_triggers_give_rows_from_older_code_a_uuid(db_path):
    init_db()
    conn = make_connection()
    v7 = "01890000-0000-7000-8000-000000000001"
    conn.execute("INSERT INTO chats (id, title, user_id) VALUES (?, 't', 'u')", (v7,))
    conn.execute("INSERT INTO chats (id, title, user_id) VALUES ('legacy-id', 't', 'u')")
    conn.execute("INSERT INTO messages (chat_id, role, content) VALUES ('legacy-id', 'user', 'hi')")
    conn.execute("INSERT INTO personas (id, name) VALUES ('p', 'P')")
    conn.execute("INSERT INTO memories (id, content, tag) VALUES ('m', 'c', 't')")
    conn.execute("INSERT INTO skills (id, name, user_id) VALUES ('s', 'n', 'u')")
    conn.commit()
    assert conn.execute("SELECT uuid FROM chats WHERE id=?", (v7,)).fetchone()[0] == v7
    for table in SYNC_UUID_TABLES:
        value = conn.execute(f"SELECT uuid FROM {table} ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert is_uuid7(value), table
    assert conn.execute("SELECT rev, history_rev FROM chats WHERE id='legacy-id'").fetchone() == (1, 1)
    conn.close()


def test_skill_name_freed_by_a_tombstone_and_blocked_by_a_live_row(db_path):
    init_db()
    conn = make_connection()
    conn.execute("INSERT INTO skills (id, name, user_id) VALUES ('a', 'dup', 'u')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO skills (id, name, user_id) VALUES ('b', 'dup', 'u')")
    conn.execute("UPDATE skills SET deleted_at = 5 WHERE id = 'a'")
    conn.execute("INSERT INTO skills (id, name, user_id) VALUES ('b', 'dup', 'u')")  # the tombstone frees the name
    conn.execute("INSERT INTO skills (id, name) VALUES ('c', 'other')")
    with pytest.raises(sqlite3.IntegrityError):  # ownerless guard still fires against live rows only
        conn.execute("INSERT INTO skills (id, name) VALUES ('d', 'dup')")
    conn.close()


def test_step_11_retry_still_rebuilds_messages_after_the_sync_columns_exist(db_path):
    init_db()
    conn = make_connection()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
    conn.execute("INSERT INTO chats (id, user_id) VALUES ('c', 'u')")
    conn.execute("INSERT INTO messages (chat_id, role, content) VALUES ('c', 'user', 'hi')")
    conn.commit()
    conn.execute("PRAGMA foreign_keys=OFF")
    listing = ", ".join(cols)
    conn.execute("CREATE TABLE messages_x (id INTEGER PRIMARY KEY AUTOINCREMENT, " +
                 ", ".join(f"{c} TEXT" for c in cols if c != "id") + ", FOREIGN KEY(chat_id) REFERENCES chats(id))")
    conn.execute(f"INSERT INTO messages_x ({listing}) SELECT {listing} FROM messages")
    conn.execute("DROP TABLE messages")
    conn.execute("ALTER TABLE messages_x RENAME TO messages")
    conn.commit()
    conn.close()
    init_db()
    conn = make_connection()
    assert "ON DELETE CASCADE" in conn.execute("SELECT sql FROM sqlite_master WHERE name='messages'").fetchone()[0]
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1
    conn.close()


def test_failure_in_the_seed_rolls_back_the_whole_step_and_a_rerun_completes(db_path):
    build_legacy_db(db_path)
    with patch.object(init_module, "_seed_sync_changes", side_effect=sqlite3.OperationalError("boom")):
        with pytest.raises(sqlite3.OperationalError, match="boom"):
            init_db()
    conn = make_connection()
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert not names & set(SYNC_NEW_TABLES)
    for table in ("chats", "messages", "personas", "memories"):
        assert "uuid" not in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    assert not {n for n in names if n.endswith("_sync_uuid") or n.startswith("idx_sync")}
    assert "idx_chats_uuid" not in names
    # the skills rebuild of step 16 is its own committed step: partial unique index in place, no uuid values yet
    assert "idx_skills_user_name_live" in names
    assert conn.execute("SELECT COUNT(*) FROM skills WHERE uuid IS NOT NULL").fetchone()[0] == 0
    conn.close()
    init_db()
    conn = make_connection()
    assert conn.execute("SELECT COUNT(*) FROM sync_changes").fetchone()[0] > 0
    assert conn.execute("SELECT COUNT(*) FROM skills WHERE uuid IS NULL").fetchone()[0] == 0
    conn.close()


def test_bad_timestamps_do_not_stop_startup(db_path):
    build_legacy_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE messages SET timestamp = 'garbage' WHERE id % 7 = 0")
    conn.execute("UPDATE chats SET timestamp = 1e30 WHERE id = 'chat-001'")
    conn.commit()
    conn.close()
    init_db()
    conn = make_connection()
    assert all(is_uuid7(r[0]) for r in conn.execute("SELECT uuid FROM messages"))
    conn.close()


def test_two_starts_at_once_both_finish(db_path):
    build_legacy_db(db_path)
    wal = sqlite3.connect(db_path)  # a live database is already in WAL mode; switching it is not what this test is about
    wal.execute("PRAGMA journal_mode=WAL")
    wal.close()
    errors = []

    def run():
        try:
            init_db()
        except BaseException as e:  # collected and asserted below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    conn = make_connection()
    assert conn.execute("SELECT COUNT(*) FROM sync_changes WHERE entity='chat'").fetchone()[0] == 38
    uuids = [r[0] for r in conn.execute("SELECT uuid FROM messages")]
    assert len(set(uuids)) == len(uuids)
    conn.close()


def test_devices_via_column_is_added_to_an_existing_devices_table_and_defaults_to_pairing(db_path):
    init_db()
    conn = make_connection()
    assert "via" in {r[1] for r in conn.execute("PRAGMA table_info(devices)")}
    conn.execute("DROP INDEX idx_devices_user_id")
    conn.execute("DROP TABLE devices")  # a devices table as the sync release created it, before sign-in enrolment
    conn.execute("CREATE TABLE devices (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, "
                 "token_hash TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL, last_seen_at INTEGER, revoked_at INTEGER)")
    conn.execute("INSERT INTO devices (id, user_id, name, token_hash, created_at) VALUES ('d1', 'u1', 'Old', 'h1', 1)")
    conn.commit()
    conn.close()
    init_db()
    init_db()  # a rerun changes nothing
    conn = make_connection()
    assert conn.execute("SELECT id, via FROM devices").fetchall() == [("d1", "pairing")]
    assert [r[1] for r in conn.execute("PRAGMA table_info(devices)")].count("via") == 1
    assert conn.execute("SELECT access_token_id, access_client_id FROM devices").fetchall() == [(None, None)]
    for statement in SYNC_ROLLBACK_STATEMENTS:  # the documented rollback still runs, with the column in place
        if "devices" in statement:
            conn.execute(statement)
    conn.commit()
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'devices'").fetchone() is None
    conn.close()


def test_rollback_statements_restore_the_previous_schema_and_data(db_path):
    build_legacy_db(db_path)
    legacy = sqlite3.connect(db_path)
    old_cols = _old_columns(legacy)
    legacy_schema = _schema(legacy)
    legacy.close()
    init_db()  # also applies the earlier migrations (owner backfill, repairs), which are not undone
    conn = make_connection()
    conn.commit()
    before = _table_checksums(conn, tables=list(old_cols), columns_of=old_cols)
    for statement in (*ACCESS_TOKEN_DELETIONS_ROLLBACK_STATEMENTS, *THINKING_ROLLBACK_STATEMENTS, *PROVIDER_ROLLBACK_STATEMENTS, *SOURCE_CHAT_ROLLBACK_STATEMENTS, *SYNC_ROLLBACK_STATEMENTS):  # later steps are undone first
        conn.execute(statement)
    conn.commit()
    assert _schema(conn) == legacy_schema
    assert _table_checksums(conn, tables=list(old_cols), columns_of=old_cols) == before
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()
    init_db()  # the next start migrates forward again
    conn = make_connection()
    assert conn.execute("SELECT COUNT(*) FROM sync_changes").fetchone()[0] > 0
    conn.close()


def test_rollback_drops_tombstoned_skills_only(db_path):
    init_db()
    conn = make_connection()
    conn.execute("INSERT INTO skills (id, name, user_id, deleted_at) VALUES ('gone', 'x', 'u', 5)")
    conn.execute("INSERT INTO skills (id, name, user_id) VALUES ('live', 'x', 'u')")
    conn.commit()
    for statement in SYNC_ROLLBACK_STATEMENTS:
        conn.execute(statement)
    conn.commit()
    assert conn.execute("SELECT id FROM skills").fetchall() == [("live",)]
    conn.close()


def test_rollback_statements_are_documented_verbatim_and_only_those():
    text = (ROOT / "docs" / "data.md").read_text(encoding="utf-8")
    block = text.split("### Sync migration and rollback", 1)[1].split("```sql\n", 1)[1].split("\n```", 1)[0]
    assert block == "\n".join(SYNC_ROLLBACK_STATEMENTS)


def test_helpers_decide_as_documented(db_path):
    now = time.time()
    assert init_module._sync_backfill_timestamp(1_700_000_000) == 1_700_000_000
    for bad in (None, "garbage", 1e30, -5, 0, now + 10 * 86400, float("nan")):
        assert abs(init_module._sync_backfill_timestamp(bad) - now) < 5, bad
    init_db()
    conn = make_connection()
    c = conn.cursor()
    assert init_module._has_columns(c, "chats", "uuid", "rev") and not init_module._has_columns(c, "chats", "nope")
    assert not init_module._has_columns(c, "no_such_table", "id")
    assert init_module._skills_need_rebuild(c) is False
    conn.close()
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE skills (id TEXT PRIMARY KEY, name TEXT, user_id TEXT, UNIQUE(user_id, name))")
    assert init_module._skills_need_rebuild(conn.cursor()) is True
    assert "CASE WHEN" in init_module._uuid_trigger_sql("chats") and "CASE WHEN" not in init_module._uuid_trigger_sql("skills")


def test_devices_access_columns_are_added_to_a_devices_table_from_before_per_device_tokens(db_path):
    init_db()
    conn = make_connection()
    conn.execute("DROP INDEX idx_devices_user_id")
    conn.execute("DROP TABLE devices")  # the devices table as email sign-in created it, before per-device Access tokens
    conn.execute("CREATE TABLE devices (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL, "
                 "token_hash TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL, last_seen_at INTEGER, revoked_at INTEGER, "
                 "via TEXT NOT NULL DEFAULT 'pairing')")
    conn.execute("INSERT INTO devices (id, user_id, name, token_hash, created_at, via) VALUES ('d1', 'u1', 'Old', 'h1', 1, 'signin')")
    conn.commit()
    conn.close()
    init_db()
    init_db()  # a rerun changes nothing
    conn = make_connection()
    columns = [r[1] for r in conn.execute("PRAGMA table_info(devices)")]
    assert columns.count("access_token_id") == 1 and columns.count("access_client_id") == 1
    assert conn.execute("SELECT id, via, access_token_id, access_client_id FROM devices").fetchall() == [("d1", "signin", None, None)]
    for statement in SYNC_ROLLBACK_STATEMENTS:  # the documented rollback still runs, with the columns in place
        if "devices" in statement:
            conn.execute(statement)
    conn.commit()
    conn.close()
    init_db()  # a later start recreates the table with both columns
    conn = make_connection()
    columns = [r[1] for r in conn.execute("PRAGMA table_info(devices)")]
    assert {"access_token_id", "access_client_id"} <= set(columns)
    assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 0
    conn.close()
