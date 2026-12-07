import hashlib
import os
from unittest.mock import patch

import pytest

from backend.files import blob_link
from backend.sync import blobs


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def env(blob_env, tmp_path, user_a):
    """Blob env plus a file store holding `doc.bin` for chat `c1`, and the current user set to user_a."""
    from backend.auth.context import user_context
    store = tmp_path / "files"
    store.mkdir()
    (store / "stored1").write_bytes(b"file one")
    (tmp_path / "outside").write_bytes(b"secret outside the store")
    files = {
        "f1": {"id": "f1", "chat_id": "c1", "stored_filename": "stored1", "mime_type": "text/plain"},
        "f2": {"id": "f2", "chat_id": "c2", "stored_filename": "stored1", "mime_type": "text/plain"},
        "gone": {"id": "gone", "chat_id": "c1", "stored_filename": "nope", "mime_type": "text/plain"},
        "evil": {"id": "evil", "chat_id": "c1", "stored_filename": "../outside", "mime_type": "text/plain"},
    }
    with patch("backend.config.FILE_STORAGE_PATH", str(store)), \
         patch("backend.files.blob_link.db.get_file", side_effect=lambda fid: files.get(fid)), \
         user_context(user_a):
        yield blob_env[1], store


def entry(file_id):
    return {"file_id": file_id, "name": "a.txt", "size": 8, "mime_type": "text/plain"}


def test_attachment_of_this_chat_gains_sha256_and_blob(env, user_a):
    db, _ = env
    result = blob_link.add_sha256([entry("f1")], "c1")
    assert result == [{**entry("f1"), "sha256": sha(b"file one")}]
    assert db.get_attachment_blob(user_a["id"], sha(b"file one"))["size"] == 8
    with open(blobs.blob_path(user_a["id"], sha(b"file one")), "rb") as f:
        assert f.read() == b"file one"


def test_input_list_is_not_mutated(env):
    original = [entry("f1")]
    blob_link.add_sha256(original, "c1")
    assert original == [entry("f1")]


@pytest.mark.parametrize("file_id", ["f2", "unknown"])
def test_foreign_chat_or_unknown_file_is_unchanged(env, file_id):
    with patch("backend.files.blob_link.log_event") as log:
        assert blob_link.add_sha256([entry(file_id)], "c1") == [entry(file_id)]
    log.assert_not_called()


@pytest.mark.parametrize("file_id", ["gone", "evil"])
def test_missing_or_escaping_stored_file_is_unchanged_and_logged(env, file_id):
    with patch("backend.files.blob_link.log_event") as log:
        assert blob_link.add_sha256([entry(file_id)], "c1") == [entry(file_id)]
    assert log.call_args.args[0] == "sync_blob_link_error"
    assert log.call_args.args[1]["file_id"] == file_id


def test_oversize_file_is_unchanged(env):
    with patch("backend.config.SYNC_BLOB_MAX_BYTES", 4), patch("backend.files.blob_link.log_event") as log:
        assert blob_link.add_sha256([entry("f1")], "c1") == [entry("f1")]
    log.assert_not_called()


def test_one_failing_entry_does_not_affect_others(env):
    with patch("backend.files.blob_link.log_event") as log:
        result = blob_link.add_sha256([entry("gone"), entry("f1"), {"name": "no id"}, "junk"], "c1")
    assert result[0] == entry("gone")
    assert result[1]["sha256"] == sha(b"file one")
    assert result[2:] == [{"name": "no id"}, "junk"]
    assert log.call_count == 1


def test_second_call_adds_no_second_row(env):
    from backend.database.db_layer import make_connection
    blob_link.add_sha256([entry("f1")], "c1")
    blob_link.add_sha256([entry("f1")], "c1")
    with make_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM attachment_blobs").fetchone()[0] == 1


def test_no_attachments_or_no_user_returns_input(env):
    assert blob_link.add_sha256(None, "c1") is None
    assert blob_link.add_sha256([], "c1") == []
    with patch("backend.files.blob_link.current_user_id", return_value=None):
        assert blob_link.add_sha256([entry("f1")], "c1") == [entry("f1")]
