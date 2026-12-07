import os
import shutil
import tempfile
from unittest.mock import patch

import pytest

from backend.database.db_layer import make_connection
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db

SHA = "a" * 64


@pytest.fixture
def db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_blobs.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), \
         patch("backend.database.init_db.DB_PATH", db_path), \
         patch("backend.database.db_wrapper.DB_PATH", db_path), \
         patch("backend.config.ADMIN_EMAIL", ""):
        init_db()
        yield DatabaseWrapper()
    shutil.rmtree(tmp_dir)


def test_first_insert_true_and_row_readable(db):
    assert db.add_attachment_blob("u1", SHA, 5, "text/plain", "blobs/u1/aa/" + SHA) is True
    row = db.get_attachment_blob("u1", SHA)
    assert row["sha256"] == SHA and row["size"] == 5 and row["mime_type"] == "text/plain"
    assert row["storage_path"] == "blobs/u1/aa/" + SHA
    assert isinstance(row["created_at"], int) and row["created_at"] > 1_600_000_000_000


def test_second_insert_false_and_row_unchanged(db):
    db.add_attachment_blob("u1", SHA, 5, "text/plain", "p1")
    first = db.get_attachment_blob("u1", SHA)
    assert db.add_attachment_blob("u1", SHA, 99, "image/png", "p2") is False
    assert db.get_attachment_blob("u1", SHA) == first


def test_other_users_hash_is_a_separate_row(db):
    db.add_attachment_blob("u1", SHA, 5, "text/plain", "p1")
    assert db.get_attachment_blob("u2", SHA) is None
    assert db.add_attachment_blob("u2", SHA, 7, None, "p2") is True
    assert db.get_attachment_blob("u2", SHA)["mime_type"] is None
    assert db.get_attachment_blob("u1", SHA)["size"] == 5


def test_unknown_hash_is_none(db):
    assert db.get_attachment_blob("u1", "b" * 64) is None


def test_errors_are_logged_and_reraised(db, caplog):
    with patch("backend.database.wrapper.blob_ops.make_connection", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            db.add_attachment_blob("u1", SHA, 1, None, "p")
        with pytest.raises(RuntimeError):
            db.get_attachment_blob("u1", SHA)
    assert "add_attachment_blob error: boom" in caplog.text
    assert "get_attachment_blob error: boom" in caplog.text


def test_one_row_per_owner_and_hash(db):
    db.add_attachment_blob("u1", SHA, 1, None, "p")
    db.add_attachment_blob("u1", SHA, 1, None, "p")
    with make_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM attachment_blobs").fetchone()[0] == 1
