import logging
import time
from typing import Optional

from backend.database.db_layer import make_connection

logger = logging.getLogger(__name__)


class BlobOpsMixin:
    """
    Mixin providing operations for the attachment_blobs table (content-addressed attachment bytes, one row per owner
    and sha256; see `docs/sync-device.md`). Times are epoch milliseconds. Nothing is cached.
    """

    def add_attachment_blob(self, user_id: str, sha256: str, size: int, mime_type: Optional[str],
                            storage_path: str) -> bool:
        """Insert the owner's blob row; returns True when a row was inserted, False when it already existed (kept as is)."""
        now_ms = int(time.time() * 1000)
        try:
            with make_connection() as conn:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO attachment_blobs (user_id, sha256, size, mime_type, storage_path, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, sha256, size, mime_type, storage_path, now_ms),
                )
                conn.commit()
                return cur.rowcount == 1
        except Exception as e:
            logger.error(f"BlobOpsMixin.add_attachment_blob error: {e}")
            raise

    def get_attachment_blob(self, user_id: str, sha256: str) -> Optional[dict]:
        """Return the owner's blob row (`sha256`, `size`, `mime_type`, `storage_path`, `created_at`), or None."""
        try:
            with make_connection() as conn:
                row = conn.execute(
                    "SELECT sha256, size, mime_type, storage_path, created_at FROM attachment_blobs "
                    "WHERE user_id = ? AND sha256 = ?",
                    (user_id, sha256),
                ).fetchone()
        except Exception as e:
            logger.error(f"BlobOpsMixin.get_attachment_blob error: {e}")
            raise
        if not row:
            return None
        return {"sha256": row[0], "size": row[1], "mime_type": row[2], "storage_path": row[3], "created_at": row[4]}
