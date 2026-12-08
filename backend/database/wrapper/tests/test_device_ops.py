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


def test_via_is_stored_listed_and_defaults_to_pairing(db, alice):
    paired = db.create_device(alice["id"], "Paired", sha("a"))
    signed_in = db.create_device(alice["id"], "Signed in", sha("b"), via="signin")
    assert (paired["via"], signed_in["via"]) == ("pairing", "signin")
    assert {d["id"]: d["via"] for d in db.list_devices(alice["id"])} == {paired["id"]: "pairing", signed_in["id"]: "signin"}


def test_an_unknown_via_is_refused_and_nothing_is_stored(db, alice):
    with pytest.raises(ValueError):
        db.create_device(alice["id"], "Odd", sha("a"), via="qr")
    assert db.list_devices(alice["id"]) == []
