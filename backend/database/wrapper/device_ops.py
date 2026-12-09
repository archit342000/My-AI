import logging
import time
from typing import Optional

from backend.database.db_layer import make_connection
from backend.database.uuid7 import new_uuid7

logger = logging.getLogger(__name__)

_PUBLIC_COLUMNS = "id, name, created_at, last_seen_at, revoked_at, via"
# `pairing` marks rows created before email-only sign-in: it is only read, never written by the app.
DEVICE_VIA = ("pairing", "signin")
LAST_SEEN_THROTTLE_MS = 60_000


def _row_to_device(row) -> dict:
    return {"id": row[0], "name": row[1], "created_at": row[2], "last_seen_at": row[3], "revoked_at": row[4], "via": row[5]}


class DeviceOpsMixin:
    """
    Mixin providing operations for the devices table (signed-in phones; see `docs/sync-device.md`).

    Only the sha256 of a device token is stored. Times are epoch milliseconds. Nothing is cached, so a revocation is
    seen by the next read.
    """

    def create_device(self, user_id: str, name: str, token_hash: str, via: str = "signin") -> dict:
        """
        Store a new device for `user_id`; returns its public row. Raises sqlite3.IntegrityError for a duplicate hash.

        `via` records how the device was added (`signin` for email sign-in; `pairing` only for rows that predate it) and raises
        ValueError for any other value.
        """
        if via not in DEVICE_VIA:
            raise ValueError(f"via must be one of {DEVICE_VIA}")
        device_id = new_uuid7()
        now_ms = int(time.time() * 1000)
        try:
            with make_connection() as conn:
                conn.execute(
                    "INSERT INTO devices (id, user_id, name, token_hash, created_at, via) VALUES (?, ?, ?, ?, ?, ?)",
                    (device_id, user_id, name, token_hash, now_ms, via),
                )
                conn.commit()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.create_device error: {e}")
            raise
        return {"id": device_id, "name": name, "created_at": now_ms, "last_seen_at": None, "revoked_at": None,
                "via": via}

    def get_device_with_user(self, token_hash: str) -> Optional[dict]:
        """
        Return the device with this token hash and its user in one read, or None.

        The result has `id`, `name`, `revoked_at` and `user` (`id`, `email`, `role`, `is_active`).
        """
        try:
            with make_connection() as conn:
                row = conn.execute(
                    "SELECT d.id, d.name, d.revoked_at, u.id, u.email, u.role, u.is_active "
                    "FROM devices d JOIN users u ON u.id = d.user_id WHERE d.token_hash = ?",
                    (token_hash,),
                ).fetchone()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.get_device_with_user error: {e}")
            raise
        if not row:
            return None
        return {"id": row[0], "name": row[1], "revoked_at": row[2],
                "user": {"id": row[3], "email": row[4], "role": row[5], "is_active": bool(row[6])}}

    def list_devices(self, user_id: str) -> list:
        """Return the user's devices, newest first, without any token or hash."""
        try:
            with make_connection() as conn:
                rows = conn.execute(
                    f"SELECT {_PUBLIC_COLUMNS} FROM devices WHERE user_id = ? ORDER BY created_at DESC, id DESC",
                    (user_id,),
                ).fetchall()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.list_devices error: {e}")
            raise
        return [_row_to_device(r) for r in rows]

    def revoke_device(self, user_id: str, device_id: str) -> str:
        """
        Revoke one of the user's devices.

        Returns:
            `"revoked"`, `"already_revoked"`, or `"not_found"` (unknown id, or another user's device, which stays untouched).
        """
        now_ms = int(time.time() * 1000)
        try:
            with make_connection() as conn:
                cur = conn.execute(
                    "UPDATE devices SET revoked_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                    (now_ms, device_id, user_id),
                )
                conn.commit()
                if cur.rowcount > 0:
                    return "revoked"
                own = conn.execute("SELECT 1 FROM devices WHERE id = ? AND user_id = ?", (device_id, user_id)).fetchone()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.revoke_device error: {e}")
            raise
        return "already_revoked" if own else "not_found"

    def touch_device(self, device_id: str, now_ms: int) -> bool:
        """Set `last_seen_at` when it is null or older than a minute. Returns True when the row was updated."""
        try:
            with make_connection() as conn:
                cur = conn.execute(
                    "UPDATE devices SET last_seen_at = ? WHERE id = ? AND (last_seen_at IS NULL OR last_seen_at <= ?)",
                    (now_ms, device_id, now_ms - LAST_SEEN_THROTTLE_MS),
                )
                conn.commit()
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"DeviceOpsMixin.touch_device error: {e}")
            raise
