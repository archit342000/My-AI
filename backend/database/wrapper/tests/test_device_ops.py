import hashlib
import os
import shutil
import sqlite3
import tempfile
from unittest.mock import patch

import pytest

from backend.database.db_layer import make_connection
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db
from backend.database.uuid7 import is_uuid7

TOKEN = "mai_dev_" + "A" * 43


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture
def db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_devices.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), \
         patch("backend.database.init_db.DB_PATH", db_path), \
         patch("backend.database.db_wrapper.DB_PATH", db_path), \
         patch("backend.config.ADMIN_EMAIL", ""):
        init_db()
        yield DatabaseWrapper()
    shutil.rmtree(tmp_dir)


@pytest.fixture
def alice(db):
    return db.create_user("alice@example.com")


@pytest.fixture
def bob(db):
    return db.create_user("bob@example.com")


def test_only_the_hash_is_stored(db, alice):
    device = db.create_device(alice["id"], "Pixel", sha(TOKEN))
    assert is_uuid7(device["id"])
    assert device["revoked_at"] is None and device["last_seen_at"] is None
    with make_connection() as conn:
        rows = conn.execute("SELECT * FROM devices").fetchall()
    assert len(rows) == 1
    assert rows[0][3] == sha(TOKEN)
    assert not any(isinstance(v, str) and TOKEN in v for v in rows[0])


def test_duplicate_hash_raises(db, alice):
    db.create_device(alice["id"], "One", sha(TOKEN))
    with pytest.raises(sqlite3.IntegrityError):
        db.create_device(alice["id"], "Two", sha(TOKEN))


def test_get_device_with_user(db, alice):
    device = db.create_device(alice["id"], "Pixel", sha(TOKEN))
    found = db.get_device_with_user(sha(TOKEN))
    assert found["id"] == device["id"] and found["revoked_at"] is None
    assert found["user"] == {"id": alice["id"], "email": "alice@example.com", "role": "user", "is_active": True}
    assert db.get_device_with_user(sha("other")) is None
    db.set_user_active("alice@example.com", False)
    assert db.get_device_with_user(sha(TOKEN))["user"]["is_active"] is False


def test_list_is_per_user_newest_first_without_secrets(db, alice, bob):
    with patch("backend.database.wrapper.device_ops.time") as clock:
        clock.time.return_value = 1000.0
        first = db.create_device(alice["id"], "First", sha("a"))
        clock.time.return_value = 2000.0
        second = db.create_device(alice["id"], "Second", sha("b"))
    db.create_device(bob["id"], "Bobs", sha("c"))
    listed = db.list_devices(alice["id"])
    assert [d["id"] for d in listed] == [second["id"], first["id"]]
    assert all(set(d) == {"id", "name", "created_at", "last_seen_at", "revoked_at", "via"} for d in listed)
    assert [d["name"] for d in db.list_devices(bob["id"])] == ["Bobs"]


def test_revoke_outcomes_and_next_read_sees_it(db, alice, bob):
    device = db.create_device(alice["id"], "Pixel", sha(TOKEN))
    assert db.revoke_device(bob["id"], device["id"]) == "not_found"
    assert db.get_device_with_user(sha(TOKEN))["revoked_at"] is None
    assert db.revoke_device(alice["id"], "missing") == "not_found"
    assert db.revoke_device(alice["id"], device["id"]) == "revoked"
    assert db.get_device_with_user(sha(TOKEN))["revoked_at"] is not None
    first_revoked_at = db.list_devices(alice["id"])[0]["revoked_at"]
    assert db.revoke_device(alice["id"], device["id"]) == "already_revoked"
    assert db.list_devices(alice["id"])[0]["revoked_at"] == first_revoked_at


def test_touch_is_throttled(db, alice):
    device = db.create_device(alice["id"], "Pixel", sha(TOKEN))
    assert db.touch_device(device["id"], 1_000_000) is True
    assert db.touch_device(device["id"], 1_030_000) is False
    assert db.list_devices(alice["id"])[0]["last_seen_at"] == 1_000_000
    assert db.touch_device(device["id"], 1_060_000) is True
    assert db.list_devices(alice["id"])[0]["last_seen_at"] == 1_060_000


def test_via_is_stored_listed_and_defaults_to_signin(db, alice):
    legacy = db.create_device(alice["id"], "Legacy", sha("a"), via="pairing")
    signed_in = db.create_device(alice["id"], "Signed in", sha("b"))
    assert (legacy["via"], signed_in["via"]) == ("pairing", "signin")
    assert {d["id"]: d["via"] for d in db.list_devices(alice["id"])} == {legacy["id"]: "pairing", signed_in["id"]: "signin"}


def test_an_unknown_via_is_refused_and_nothing_is_stored(db, alice):
    with pytest.raises(ValueError):
        db.create_device(alice["id"], "Odd", sha("a"), via="qr")
    assert db.list_devices(alice["id"]) == []


def test_access_token_ids_and_a_given_device_id_are_stored(db, alice):
    device = db.create_device(alice["id"], "Pixel", sha(TOKEN), device_id="0193a1b2-c3db-7000-8111-22223333444b",
                              access_token_id="6f1a2b3c-0000-4000-8000-000000000001", access_client_id="abc.access")
    assert device["id"] == "0193a1b2-c3db-7000-8111-22223333444b"
    with make_connection() as conn:
        row = conn.execute("SELECT access_token_id, access_client_id FROM devices WHERE id = ?", (device["id"],)).fetchone()
    assert tuple(row) == ("6f1a2b3c-0000-4000-8000-000000000001", "abc.access")
    assert db.get_device_with_user(sha(TOKEN))["access_client_id"] == "abc.access"
    assert set(db.list_devices(alice["id"])[0]) == {"id", "name", "created_at", "last_seen_at", "revoked_at", "via"}


def test_a_device_without_access_ids_reads_back_none(db, alice):
    device = db.create_device(alice["id"], "Old", sha(TOKEN), via="pairing")
    assert is_uuid7(device["id"])
    assert db.get_device_with_user(sha(TOKEN))["access_client_id"] is None


def test_a_duplicate_device_id_raises(db, alice):
    db.create_device(alice["id"], "One", sha("a"), device_id="same-id")
    with pytest.raises(sqlite3.IntegrityError):
        db.create_device(alice["id"], "Two", sha("b"), device_id="same-id")


# --- pending Access token deletions (sign-out) ---

LEASE = 120_000


def _pending():
    with make_connection() as conn:
        return conn.execute("SELECT token_id, device_id, not_before, attempts, claimed_by FROM access_token_deletions "
                            "ORDER BY created_at, token_id").fetchall()


def _device_with_token(db, user, n=1, name="Pixel"):
    return db.create_device(user["id"], name, sha(f"mai_dev_{n:043d}"), access_token_id=f"tok-{n}",
                            access_client_id=f"client-{n}.access")


def test_revoking_a_device_with_a_token_id_records_it_once(db, alice, bob):
    device = _device_with_token(db, alice)
    assert db.revoke_device(bob["id"], device["id"]) == "not_found"
    assert _pending() == []
    assert db.revoke_device(alice["id"], device["id"]) == "revoked"
    assert [(r[0], r[1], r[2], r[3], r[4]) for r in _pending()] == [("tok-1", device["id"], 0, 0, None)]
    assert db.revoke_device(alice["id"], device["id"]) == "already_revoked"
    assert len(_pending()) == 1


def test_revoking_a_device_without_a_token_id_records_nothing(db, alice):
    device = db.create_device(alice["id"], "Old", sha(TOKEN))
    assert db.revoke_device(alice["id"], device["id"]) == "revoked"
    assert _pending() == []
    assert db.get_device_with_user(sha(TOKEN))["revoked_at"] is not None


def test_a_failed_record_rolls_the_revoke_back(db, alice):
    device = _device_with_token(db, alice)
    with make_connection() as conn:
        conn.execute("ALTER TABLE access_token_deletions RENAME TO moved_away")
        conn.commit()
    with pytest.raises(sqlite3.OperationalError):
        db.revoke_device(alice["id"], device["id"])
    assert db.list_devices(alice["id"])[0]["revoked_at"] is None


def test_revoke_writes_the_device_and_its_record_in_one_begin_immediate_transaction(db, alice):
    device = _device_with_token(db, alice)
    statements = []

    def traced():
        conn = make_connection()
        conn.set_trace_callback(statements.append)
        return conn
    with patch("backend.database.wrapper.device_ops.make_connection", traced):
        assert db.revoke_device(alice["id"], device["id"]) == "revoked"
    writes = [s.split()[0] for s in statements if s.split()[0] in ("BEGIN", "UPDATE", "INSERT", "COMMIT")]
    assert writes == ["BEGIN", "UPDATE", "INSERT", "COMMIT"]
    assert next(s for s in statements if s.startswith("BEGIN")) == "BEGIN IMMEDIATE"


def test_a_row_whose_lease_lapsed_is_claimed_after_rows_that_were_due_before_it(db, alice):
    first, second = _device_with_token(db, alice, 1, "One"), _device_with_token(db, alice, 2, "Two")
    db.revoke_device(alice["id"], first["id"])
    db.revoke_device(alice["id"], second["id"])
    assert db.claim_access_token_deletion(LEASE, now_ms=0)["token_id"] == "tok-1"  # the oldest; its owner then dies
    assert db.claim_access_token_deletion(LEASE, now_ms=LEASE)["token_id"] == "tok-2"
    assert db.claim_access_token_deletion(LEASE, now_ms=LEASE)["token_id"] == "tok-1"


def test_a_claim_is_exclusive_until_its_lease_lapses(db, alice):
    device = _device_with_token(db, alice)
    db.revoke_device(alice["id"], device["id"])
    claim = db.claim_access_token_deletion(LEASE, now_ms=1_000)
    assert claim["token_id"] == "tok-1" and claim["device_id"] == device["id"] and claim["attempts"] == 0
    assert db.claim_access_token_deletion(LEASE, now_ms=1_000 + LEASE - 1) is None
    again = db.claim_access_token_deletion(LEASE, now_ms=1_000 + LEASE)
    assert again["token_id"] == "tok-1" and again["claimed_by"] != claim["claimed_by"]


def test_a_claim_with_the_current_time_twice_gives_the_second_caller_nothing(db, alice):
    device = _device_with_token(db, alice)
    db.revoke_device(alice["id"], device["id"])
    assert db.claim_access_token_deletion(LEASE) is not None
    assert db.claim_access_token_deletion(LEASE) is None


def test_the_device_filter_claims_only_that_devices_record_and_the_oldest_comes_first(db, alice):
    first, second = _device_with_token(db, alice, 1, "One"), _device_with_token(db, alice, 2, "Two")
    db.revoke_device(alice["id"], second["id"])
    db.revoke_device(alice["id"], first["id"])
    with make_connection() as conn:
        conn.execute("UPDATE access_token_deletions SET created_at = CASE token_id WHEN 'tok-2' THEN 1 ELSE 2 END")
        conn.commit()
    assert db.claim_access_token_deletion(LEASE, device_id=first["id"], now_ms=10)["token_id"] == "tok-1"
    assert db.claim_access_token_deletion(LEASE, device_id=first["id"], now_ms=10) is None
    assert db.claim_access_token_deletion(LEASE, now_ms=10)["token_id"] == "tok-2"


def test_finish_removes_the_record_only_for_its_current_claim(db, alice):
    device = _device_with_token(db, alice)
    db.revoke_device(alice["id"], device["id"])
    old = db.claim_access_token_deletion(LEASE, now_ms=0)
    new = db.claim_access_token_deletion(LEASE, now_ms=LEASE)  # the old lease lapsed
    assert db.finish_access_token_deletion("tok-1", old["claimed_by"]) is False
    assert db.release_access_token_deletion("tok-1", old["claimed_by"], 5) is None
    assert _pending()[0][4] == new["claimed_by"] and _pending()[0][3] == 0
    assert db.finish_access_token_deletion("tok-1", new["claimed_by"]) is True
    assert _pending() == [] and db.count_access_token_deletions() == 0


def test_release_counts_an_attempt_and_sets_the_next_due_time(db, alice):
    device = _device_with_token(db, alice)
    db.revoke_device(alice["id"], device["id"])
    claim = db.claim_access_token_deletion(LEASE, now_ms=0)
    assert db.release_access_token_deletion("tok-1", claim["claimed_by"], 300_000) == 1
    assert [(r[2], r[3], r[4]) for r in _pending()] == [(300_000, 1, None)]
    assert db.claim_access_token_deletion(LEASE, now_ms=299_999) is None
    assert db.claim_access_token_deletion(LEASE, now_ms=300_000)["attempts"] == 1
    assert db.count_access_token_deletions() == 1
