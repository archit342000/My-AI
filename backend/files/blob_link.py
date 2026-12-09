"""Link web-uploaded files to sync blobs: add the file's sha256 to the message attachment entries that reference it."""
import logging
import os
from typing import List, Optional

from backend import config
from backend.auth.context import current_user_id
from backend.database import db
from backend.logging import error_detail, log_event
from backend.sync import blobs

logger = logging.getLogger(__name__)


def _stored_path(file_meta: dict) -> Optional[str]:
    """Absolute path of an uploaded file, or None when its stored name would leave `FILE_STORAGE_PATH`."""
    root = os.path.realpath(config.FILE_STORAGE_PATH)
    path = os.path.realpath(os.path.join(root, str(file_meta.get("stored_filename") or "")))
    return path if os.path.dirname(path) == root else None


def _link(user_id: str, file_meta: dict) -> Optional[str]:
    """Copy the uploaded file into the owner's blob store and return its sha256, or None when it is too large."""
    path = _stored_path(file_meta)
    if path is None:
        raise ValueError("stored file name is outside the file store")
    if os.path.getsize(path) > config.SYNC_BLOB_MAX_BYTES:
        return None
    with open(path, "rb") as stream:
        sha256, _size, _created = blobs.store_blob(user_id, stream, None, file_meta.get("mime_type"))
    return sha256


def add_sha256(attachments: Optional[List[dict]], chat_id: str) -> Optional[List[dict]]:
    """
    Return a copy of `attachments` where each entry whose `file_id` is a file of `chat_id` carries its `sha256`.

    The file's bytes are stored for the current user (see `backend.sync.blobs`) so a signed-in device can fetch them by
    hash. An entry for another chat's or an unknown file, for a file over `SYNC_BLOB_MAX_BYTES`, or whose link
    fails is returned unchanged; a failure is logged as `sync_blob_link_error` and never raised, because a chat turn
    must not fail for a sync convenience.
    """
    user_id = current_user_id()
    if not attachments or not user_id:
        return attachments
    linked = []
    for entry in attachments:
        file_id = entry.get("file_id") if isinstance(entry, dict) else None
        if file_id:
            try:
                file_meta = db.get_file(file_id)
                if file_meta and file_meta.get("chat_id") == chat_id:
                    sha256 = _link(user_id, file_meta)
                    if sha256:
                        entry = {**entry, "sha256": sha256}
            except Exception as e:
                log_event("sync_blob_link_error", {"file_id": file_id, "error": error_detail(e)})
        linked.append(entry)
    return linked
