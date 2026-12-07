"""Tests for `SyncPushOpsMixin`: the transaction entry point and the two reads of sync push."""
import pytest

from backend.database.db_layer import make_connection
from backend.database.sync_push_tx import PushTransaction
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import migrated_db, row


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def test_begin_sync_push_returns_a_transaction_for_the_user(db):
    tx = db.begin_sync_push("u1", "dev")
    assert isinstance(tx, PushTransaction) and (tx.user_id, tx.device_id) == ("u1", "dev")
    with pytest.raises(ValueError):
        db.begin_sync_push("")


def test_get_stored_push_is_per_user_and_takes_no_write_lock(db):
    conn = make_connection()
    conn.execute("INSERT INTO sync_pushes VALUES ('u1', 'p', 'h', '{\"a\": 1}', 5)")
    conn.commit()
    conn.close()
    holder = make_connection()
    holder.execute("BEGIN IMMEDIATE")  # a writer holds the lock: the read must still answer
    try:
        assert db.get_stored_push("u1", "p") == ("h", '{"a": 1}')
        assert db.get_stored_push("u2", "p") is None
        assert db.get_stored_push("u1", "other") is None
    finally:
        holder.rollback()
        holder.close()


def test_lookup_sync_chat_reports_ownership_and_matches_by_uuid_or_id(db):
    db.ensure_chat_exists("c1", "u1")
    uuid = row("chats", "c1")["uuid"]
    mine = db.lookup_sync_chat("u1", uuid)
    assert (mine["exists"], mine["owner_is_caller"], mine["by_uuid"], mine["id"], mine["history_rev"]) == (True, True, True, "c1", 1)
    assert db.lookup_sync_chat("u1", "c1")["by_uuid"] is False
    foreign = db.lookup_sync_chat("u2", uuid)
    assert foreign["exists"] is True and foreign["owner_is_caller"] is False and foreign["id"] is None
    assert db.lookup_sync_chat("u1", new_uuid7())["exists"] is False
