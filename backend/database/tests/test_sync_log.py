"""Tests for backend.database.sync_log: the one place that bumps rev, stamps field_ts and writes sync_changes."""
import hashlib
import json
import sqlite3

import pytest

from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.uuid7 import is_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query, restamped, rising_clock, row


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def _write(fn):
    """Run `fn(cursor)` in one transaction like a wrapper write."""
    conn = make_connection()
    try:
        c = conn.cursor()
        c.execute("BEGIN IMMEDIATE")
        try:
            result = fn(c)
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def test_synced_columns_exist_in_the_migrated_schema(db):
    for entity, columns in sync_log.SYNCED_COLUMNS.items():
        table = sync_log.ENTITY_TABLE[entity]
        names = {r["name"] for r in query(f"PRAGMA table_info({table})")}
        assert set(columns) <= names, entity
        assert "field_ts" in names


def test_now_ms_is_an_int_in_epoch_milliseconds():
    value = sync_log.now_ms()
    assert isinstance(value, int) and 1_600_000_000_000 < value < 4_000_000_000_000


def test_creation_logs_rev_1_once(db):
    db.ensure_chat_exists("c1", "u1")
    chat = row("chats", "c1")
    assert chat["rev"] == 1
    logged = log_rows("chat", chat["uuid"])
    assert len(logged) == 1 and logged[0]["rev"] == 1 and logged[0]["user_id"] == "u1" and logged[0]["nonce"]


def test_a_changed_column_bumps_rev_once_and_restamps_only_that_field(db):
    db.ensure_chat_exists("c1", "u1")
    created = row("chats", "c1")
    assert set(json.loads(created["field_ts"])) == set(sync_log.SYNCED_COLUMNS["chat"])
    with rising_clock():
        db.update_chat("c1", title="New title")
    chat = row("chats", "c1")
    assert chat["rev"] == 2 and restamped(created, chat) == {"title"}
    assert [r["rev"] for r in log_rows("chat", chat["uuid"])] == [1, 2]


def test_an_equal_rewrite_and_internal_columns_change_nothing(db):
    db.ensure_chat_exists("c1", "u1")
    db.update_chat("c1", title="T")
    before = (row("chats", "c1")["rev"], len(log_rows()))
    db.update_chat("c1", title="T")
    db.update_chat("c1", timestamp=5.0, last_user_id=3, research_state="none")
    assert (row("chats", "c1")["rev"], len(log_rows())) == before


def test_finish_returns_changed_keys_and_logs_one_row_per_row(db):
    for i in (1, 2):
        db.add_preference(f"m{i}", "t", "u1")
    ids = [r["id"] for r in query("SELECT id FROM memories")]
    before_rows = len(log_rows())

    def change(c):
        before = sync_log.snapshot(c, "memory", "user_id = ?", ("u1",))
        c.execute("UPDATE memories SET content = 'x' WHERE user_id = 'u1'")
        return sync_log.finish(c, "memory", before, "user_id = ?", ("u1",))

    assert sorted(_write(change)) == sorted(ids)
    assert len(log_rows()) == before_rows + 2


def test_force_keys_bump_without_a_column_change(db):
    db.ensure_chat_exists("c1", "u1")

    def force(c):
        before = sync_log.snapshot(c, "chat", "id = ?", ("c1",))
        return sync_log.finish(c, "chat", before, "id = ?", ("c1",), force_keys=["c1"])

    before = row("chats", "c1")
    assert _write(force) == ["c1"]
    assert row("chats", "c1")["rev"] == 2 and restamped(before, row("chats", "c1")) == set()


def test_log_messages_and_log_chat_copy_uuid_chat_uuid_user_and_rev_from_the_row(db):
    db.ensure_chat_exists("c1", "u1")
    mid = db.add_message("c1", "user", "hi")
    message, chat = row("messages", mid), row("chats", "c1")
    entry = log_rows("message", message["uuid"])[0]
    assert (entry["chat_uuid"], entry["user_id"], entry["rev"]) == (chat["uuid"], "u1", 1)
    _write(lambda c: sync_log.log_chat(c, ["c1"]))
    assert len(log_rows("chat", chat["uuid"])) == 2


def test_tombstone_messages_bumps_history_once_for_many_and_not_at_all_for_none(db):
    db.ensure_chat_exists("c1", "u1")
    for text in ("a", "b", "c"):
        db.add_message("c1", "user", text)
    base = row("chats", "c1")

    def cut(c):
        count = sync_log.tombstone_messages(c, "chat_id = ?", ("c1",))
        if count:
            sync_log.bump_history(c, "c1")
        return count

    assert _write(cut) == 3
    chat = row("chats", "c1")
    assert (chat["history_rev"], chat["rev"]) == (base["history_rev"] + 1, base["rev"] + 1)
    assert _write(cut) == 0  # a repeat finds no live row
    assert row("chats", "c1")["history_rev"] == chat["history_rev"]
    assert all(m["deleted_at"] and m["rev"] == 2 for m in query("SELECT * FROM messages"))
    assert len(log_rows("message")) == 6  # created x3, tombstoned x3


def test_bump_history_bumps_history_rev_and_chat_rev_and_logs_the_chat(db):
    db.ensure_chat_exists("c1", "u1")
    _write(lambda c: sync_log.bump_history(c, "c1"))
    chat = row("chats", "c1")
    assert (chat["history_rev"], chat["rev"]) == (2, 2)
    assert log_rows("chat", chat["uuid"])[-1]["rev"] == 2


def test_temporary_chat_messages_and_metadata_are_not_logged_but_its_tombstone_is(db):
    db.ensure_chat_exists("t1", "u1")
    db.mark_chat_temporary("t1")
    chat_uuid = row("chats", "t1")["uuid"]
    db.add_message("t1", "user", "secret")
    db.update_chat("t1", title="Renamed")
    assert log_rows("message") == []
    assert [r["rev"] for r in log_rows("chat", chat_uuid)] == [1]  # the creation row from before it was marked
    db.delete_chat("t1")
    assert [r["rev"] for r in log_rows("chat", chat_uuid)] == [1, 3]


def test_a_failing_statement_rolls_back_the_data_and_the_log_row_together(db):
    db.ensure_chat_exists("c1", "u1")
    count = len(log_rows())

    def boom(c):
        before = sync_log.snapshot(c, "chat", "id = ?", ("c1",))
        c.execute("UPDATE chats SET title = 'x' WHERE id = 'c1'")
        sync_log.finish(c, "chat", before, "id = ?", ("c1",))
        c.execute("INSERT INTO nope VALUES (1)")

    with pytest.raises(sqlite3.OperationalError):
        _write(boom)
    assert row("chats", "c1")["rev"] == 1 and len(log_rows()) == count


def test_origin_device_id_is_recorded_when_given(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "x")
    _write(lambda c: sync_log.log_chat(c, ["c1"], origin_device_id="dev1"))
    assert log_rows("chat")[-1]["origin_device_id"] == "dev1"
    assert log_rows("chat")[0]["origin_device_id"] is None


def test_server_made_uuid_is_v7(db):
    db.ensure_chat_exists("c1", "u1")
    assert is_uuid7(row("messages", db.add_message("c1", "user", "x"))["uuid"])


def test_a_created_row_stamps_every_synced_column_so_an_older_device_value_cannot_win(db):
    db.add_skill("s1", "poem", "d", "i", "u1")
    stamps = json.loads(row("skills", "s1")["field_ts"])
    assert set(stamps) == set(sync_log.SYNCED_COLUMNS["skill"]) and len(set(stamps.values())) == 1


def test_log_messages_chunks_more_than_the_in_list_limit(db):
    db.ensure_chat_exists("c1", "u1")
    conn = make_connection()
    conn.executemany("INSERT INTO messages (chat_id, role, content, timestamp) VALUES ('c1', 'user', 'x', 1.0)",
                     [() for _ in range(sync_log._MAX_IN * 2 + 5)])
    conn.commit()
    conn.close()
    ids = [r["id"] for r in query("SELECT id FROM messages")]
    _write(lambda c: sync_log.log_messages(c, ids))
    assert len(log_rows("message")) == len(ids)


def test_a_deleted_chat_bumps_history_rev_with_its_tombstone(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "x")
    db.delete_chat("c1")
    assert row("chats", "c1")["history_rev"] == 2


def test_cursor_check_is_the_first_8_hex_of_sha256_of_seq_and_nonce():
    assert sync_log.cursor_check(57, "00ff00ff00ff00ff") == hashlib.sha256(b"57:00ff00ff00ff00ff").hexdigest()[:8]
    assert sync_log.format_cursor(57, "00ff00ff00ff00ff") == "57." + sync_log.cursor_check(57, "00ff00ff00ff00ff")
    assert sync_log.cursor_check(57, "a") != sync_log.cursor_check(57, "b")
    assert sync_log.cursor_check(57, "a") != sync_log.cursor_check(58, "a")
