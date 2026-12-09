import hashlib
import io
import os
import threading
from unittest.mock import patch

import pytest

from backend import config
from backend.database.db_layer import make_connection
from backend.sync import blobs


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tmp_files(data_dir):
    d = os.path.join(data_dir, "blobs", ".tmp")
    return os.listdir(d) if os.path.isdir(d) else []


def test_is_sha256():
    assert blobs.is_sha256("a" * 64)
    assert not blobs.is_sha256("A" * 64)
    assert not blobs.is_sha256("a" * 63)
    assert not blobs.is_sha256("g" * 64)
    assert not blobs.is_sha256(None)
    assert not blobs.is_sha256(b"a" * 64)


def test_blob_path_layout_and_rejects(blob_env):
    s = "ab" + "c" * 62
    assert blobs.blob_path("user-1", s) == os.path.join(config.BLOB_STORAGE_PATH, "user-1", "ab", s)
    for bad in ("", "a/b", "..", "a.b", "../x", None):
        with pytest.raises(ValueError):
            blobs.blob_path(bad, s)
    with pytest.raises(ValueError):
        blobs.blob_path("user-1", "nope")


def test_normalise_mime():
    assert blobs.normalise_mime("text/plain; charset=utf-8") == "text/plain"
    assert blobs.normalise_mime("IMAGE/PNG") == "image/png"
    for junk in (None, "", "garbage", "a/b/c", "text/", "/x", 5, "text/pl ain"):
        assert blobs.normalise_mime(junk) == "application/octet-stream"


def test_store_writes_file_row_and_returns_created(blob_env):
    data_dir, db = blob_env
    body = b"hello world"
    result = blobs.store_blob("user-1", io.BytesIO(body), sha(body), "text/plain; charset=x")
    assert result == (sha(body), len(body), True)
    path = blobs.blob_path("user-1", sha(body))
    assert open(path, "rb").read() == body
    row = db.get_attachment_blob("user-1", sha(body))
    assert row["size"] == len(body) and row["mime_type"] == "text/plain"
    assert row["storage_path"] == os.path.join("blobs", "user-1", sha(body)[:2], sha(body))
    assert tmp_files(data_dir) == []


def test_same_body_again_is_not_created_and_file_identical(blob_env):
    body = b"again"
    blobs.store_blob("u", io.BytesIO(body), sha(body), "text/plain")
    path = blobs.blob_path("u", sha(body))
    before = open(path, "rb").read()
    assert blobs.store_blob("u", io.BytesIO(body), sha(body), "image/png") == (sha(body), 5, False)
    assert open(path, "rb").read() == before


def test_expected_none_computes_hash(blob_env):
    body = b"x" * 10
    assert blobs.store_blob("u", io.BytesIO(body))[0] == sha(body)


def test_wrong_hash_leaves_nothing(blob_env):
    data_dir, db = blob_env
    with pytest.raises(blobs.HashMismatch):
        blobs.store_blob("u", io.BytesIO(b"abc"), "0" * 64, None)
    assert not os.path.exists(os.path.join(data_dir, "blobs", "u"))
    assert tmp_files(data_dir) == []
    with make_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM attachment_blobs").fetchone()[0] == 0


def test_over_limit_raises_and_leaves_nothing(blob_env):
    data_dir, _ = blob_env
    body = b"x" * 1025
    with pytest.raises(blobs.BlobTooLarge):
        blobs.store_blob("u", io.BytesIO(body), sha(body))
    assert not os.path.exists(os.path.join(data_dir, "blobs", "u"))
    assert tmp_files(data_dir) == []


def test_generator_without_length_is_bounded(blob_env):
    data_dir, _ = blob_env

    def gen():
        for _ in range(100):
            yield b"y" * 100

    with pytest.raises(blobs.BlobTooLarge):
        blobs.store_blob("u", gen())
    assert tmp_files(data_dir) == []


def test_exactly_at_limit_is_accepted(blob_env):
    body = b"z" * 1024
    assert blobs.store_blob("u", io.BytesIO(body), sha(body))[1] == 1024


def test_empty_body_is_accepted(blob_env):
    empty = sha(b"")
    assert blobs.store_blob("u", io.BytesIO(b""), empty) == (empty, 0, True)
    assert os.path.getsize(blobs.blob_path("u", empty)) == 0


def test_lost_file_with_row_is_recreated(blob_env):
    body = b"healme"
    blobs.store_blob("u", io.BytesIO(body), sha(body))
    path = blobs.blob_path("u", sha(body))
    os.remove(path)
    assert blobs.store_blob("u", io.BytesIO(body), sha(body))[2] is False
    assert open(path, "rb").read() == body


def test_concurrent_same_body_one_created(blob_env):
    body = b"race" * 100
    results = []

    def run():
        results.append(blobs.store_blob("u", io.BytesIO(body), sha(body))[2])

    threads = [threading.Thread(target=run) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False] * 5 + [True]


def test_malformed_ids_raise_before_touching_files(blob_env):
    data_dir, _ = blob_env
    with pytest.raises(ValueError):
        blobs.store_blob("../evil", io.BytesIO(b"a"))
    with pytest.raises(ValueError):
        blobs.store_blob("a.b", io.BytesIO(b"a"))
    with pytest.raises(ValueError):
        blobs.store_blob("u", io.BytesIO(b"a"), "XYZ")
    assert os.listdir(os.path.join(data_dir, "blobs")) == []


def test_failing_insert_leaves_orphan_and_next_store_succeeds(blob_env):
    _, db = blob_env
    body = b"orphan"
    with patch.object(db, "add_attachment_blob", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError):
            blobs.store_blob("u", io.BytesIO(body), sha(body))
    assert os.path.exists(blobs.blob_path("u", sha(body)))
    assert blobs.store_blob("u", io.BytesIO(body), sha(body))[2] is True


def test_users_are_separate(blob_env):
    body = b"shared bytes"
    assert blobs.store_blob("u1", io.BytesIO(body))[2] is True
    assert blobs.store_blob("u2", io.BytesIO(body))[2] is True
    assert blobs.blob_path("u1", sha(body)) != blobs.blob_path("u2", sha(body))


def test_get_attachment_blob(blob_env):
    body = b"lookup"
    blobs.store_blob("u1", io.BytesIO(body))
    assert blobs.get_attachment_blob("u1", sha(body))["size"] == 6
    assert blobs.get_attachment_blob("u2", sha(body)) is None
    assert blobs.get_attachment_blob("u1", "bad") is None
    assert blobs.get_attachment_blob("u1", "0" * 64) is None
