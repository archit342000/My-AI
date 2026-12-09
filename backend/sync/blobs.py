"""Content-addressed attachment storage, per owner (`docs/sync-device.md`, "Blobs").

Layout: `<BLOB_STORAGE_PATH>/<user_id>/<sha256[0:2]>/<sha256>`. Blobs are never shared across users, so a repeated
hash reveals nothing about what other users hold. `store_blob` is the only writer.
"""
import hashlib
import os
import re
import tempfile
from typing import BinaryIO, Iterable, Optional, Tuple, Union

from backend import config
from backend.database import db

CHUNK_SIZE = 64 * 1024
DEFAULT_MIME = "application/octet-stream"

_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_USER_ID_RE = re.compile(r"[A-Za-z0-9_-]+")
_MIME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,126}/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,126}")


class BlobTooLarge(Exception):
    """The body is longer than `config.SYNC_BLOB_MAX_BYTES`."""


class HashMismatch(Exception):
    """The body's sha256 differs from the expected one."""


def is_sha256(value: object) -> bool:
    """True for exactly 64 lowercase hex characters."""
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def normalise_mime(content_type: object) -> str:
    """Return the media type of a `Content-Type` value (parameters stripped, lowercased) or `application/octet-stream`."""
    if not isinstance(content_type, str):
        return DEFAULT_MIME
    base = content_type.split(";", 1)[0].strip().lower()
    return base if _MIME_RE.fullmatch(base) else DEFAULT_MIME


def _check_user_id(user_id: object) -> None:
    if not isinstance(user_id, str) or not _USER_ID_RE.fullmatch(user_id):
        raise ValueError("invalid user id for blob storage")


def _check_ids(user_id: object, sha256: object) -> None:
    _check_user_id(user_id)
    if not is_sha256(sha256):
        raise ValueError("invalid sha256")


def blob_path(user_id: str, sha256: str) -> str:
    """Absolute path of the owner's blob; raises ValueError for an unsafe `user_id` or a malformed `sha256`."""
    _check_ids(user_id, sha256)
    return os.path.join(config.BLOB_STORAGE_PATH, user_id, sha256[:2], sha256)


def _relative_path(path: str) -> str:
    return os.path.relpath(path, config.DATA_DIR)


def _chunks(stream: Union[BinaryIO, Iterable[bytes]]) -> Iterable[bytes]:
    if hasattr(stream, "read"):
        while True:
            chunk = stream.read(CHUNK_SIZE)
            if not chunk:
                return
            yield chunk
    else:
        yield from stream


def _fsync_dir(path: str) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def store_blob(user_id: str, stream: Union[BinaryIO, Iterable[bytes]], expected_sha256: Optional[str] = None,
               mime_type: Optional[str] = None) -> Tuple[str, int, bool]:
    """
    Stream `stream` into the owner's content-addressed store.

    The body is hashed and counted as it is written to a temp file under `BLOB_STORAGE_PATH/.tmp`, so a body without
    a length is bounded too. Returns `(sha256, size, created)`; `created` is False when the owner already had this
    hash. Raises `BlobTooLarge`, `HashMismatch` (when `expected_sha256` is given), or `ValueError` for a malformed
    hash or an unsafe `user_id`; on any failure nothing is left behind except, if only the row insert fails, an
    orphan file that the next store of the same hash adopts.
    """
    _check_user_id(user_id)
    if expected_sha256 is not None and not is_sha256(expected_sha256):
        raise ValueError("invalid sha256")
    limit = config.SYNC_BLOB_MAX_BYTES
    tmp_dir = os.path.join(config.BLOB_STORAGE_PATH, ".tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=tmp_dir)
    try:
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(fd, "wb") as out:
            for chunk in _chunks(stream):
                size += len(chunk)
                if size > limit:
                    raise BlobTooLarge()
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        sha256 = digest.hexdigest()
        if expected_sha256 is not None and sha256 != expected_sha256:
            raise HashMismatch()
        final = blob_path(user_id, sha256)
        final_dir = os.path.dirname(final)
        os.makedirs(final_dir, exist_ok=True)
        os.replace(tmp_path, final)
        _fsync_dir(final_dir)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    created = db.add_attachment_blob(user_id, sha256, size, normalise_mime(mime_type), _relative_path(final))
    return sha256, size, created


def get_attachment_blob(user_id: str, sha256: str) -> Optional[dict]:
    """Return the owner's blob row, or None for an unknown hash, another user's hash or a malformed hash."""
    if not is_sha256(sha256):
        return None
    return db.get_attachment_blob(user_id, sha256)
