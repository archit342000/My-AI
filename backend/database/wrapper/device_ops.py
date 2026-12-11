import logging
import time
import uuid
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

    def create_device(self, user_id: str, name: str, token_hash: str, via: str = "signin", *,
                      device_id: Optional[str] = None, access_token_id: Optional[str] = None,
                      access_client_id: Optional[str] = None) -> dict:
        """
        Store a new device for `user_id`; returns its public row. Raises sqlite3.IntegrityError for a duplicate hash or id.

        `via` records how the device was added (`signin` for email sign-in; `pairing` only for rows that predate it) and raises
        ValueError for any other value. `device_id` is a new UUIDv7 unless the caller made one (sign-in names the device's
        Access service token after it first); `access_token_id` and `access_client_id` are that token's Cloudflare id and
        Client ID (neither is secret; both stay NULL for rows created before per-device tokens).
        """
        if via not in DEVICE_VIA:
            raise ValueError(f"via must be one of {DEVICE_VIA}")
        device_id = device_id or new_uuid7()
        now_ms = int(time.time() * 1000)
        try:
            with make_connection() as conn:
                conn.execute(
                    "INSERT INTO devices (id, user_id, name, token_hash, created_at, via, access_token_id, access_client_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (device_id, user_id, name, token_hash, now_ms, via, access_token_id, access_client_id),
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

        The result has `id`, `name`, `revoked_at`, `access_client_id` (the Client ID of the device's own Access service
        token, or None) and `user` (`id`, `email`, `role`, `is_active`).
        """
        try:
            with make_connection() as conn:
                row = conn.execute(
                    "SELECT d.id, d.name, d.revoked_at, u.id, u.email, u.role, u.is_active, d.access_client_id "
                    "FROM devices d JOIN users u ON u.id = d.user_id WHERE d.token_hash = ?",
                    (token_hash,),
                ).fetchone()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.get_device_with_user error: {e}")
            raise
        if not row:
            return None
        return {"id": row[0], "name": row[1], "revoked_at": row[2], "access_client_id": row[7],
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
        Revoke one of the user's devices and, in the same transaction, record its Access service token for deletion.

        When the device has a Cloudflare token id (`access_token_id`), revoking it adds that id to `access_token_deletions`,
        so the token id is never lost between the revoke and its deletion (`backend/auth/access_token_cleanup.py`). If that
        insert fails, the revoke is rolled back too and the error is raised: the device stays signed in rather than signed
        out with its token forgotten.

        Returns:
            `"revoked"`, `"already_revoked"`, or `"not_found"` (unknown id, or another user's device, which stays untouched).
        """
        now_ms = int(time.time() * 1000)
        try:
            with make_connection() as conn:  # the connection's context rolls both statements back on an error
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    "UPDATE devices SET revoked_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                    (now_ms, device_id, user_id),
                )
                revoked = cur.rowcount > 0
                if revoked:
                    conn.execute(
                        "INSERT OR IGNORE INTO access_token_deletions (token_id, device_id, created_at) "
                        "SELECT access_token_id, id, ? FROM devices WHERE id = ? AND access_token_id IS NOT NULL",
                        (now_ms, device_id),
                    )
                conn.commit()
                if revoked:
                    return "revoked"
                own = conn.execute("SELECT 1 FROM devices WHERE id = ? AND user_id = ?", (device_id, user_id)).fetchone()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.revoke_device error: {e}")
            raise
        return "already_revoked" if own else "not_found"

    def claim_access_token_deletion(self, lease_ms: int, device_id: Optional[str] = None,
                                    now_ms: Optional[int] = None) -> Optional[dict]:
        """
        Claim the pending Access token deletion that has been due longest (of `device_id` only, when given) for `lease_ms`.

        One `UPDATE` sets a fresh `claimed_by` and moves `not_before` to the end of the lease, so whatever thread or process
        claims a row holds it alone until the lease ends; a lease that lapses (its owner died) makes the row due again.
        Rows are taken by `not_before` first, so a row whose lease lapsed waits behind rows that were due before it and
        cannot hold back the others.

        Args:
            lease_ms: how long the claim holds the row.
            device_id: only this device's row (the sign-out path); None for any due row (the retry).
            now_ms: the current time in epoch ms; None reads the clock.

        Returns:
            `{"token_id", "device_id", "attempts", "claimed_by"}` of the claimed row, or None when nothing is due.
        """
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        claim = uuid.uuid4().hex
        due = "not_before <= ?" + (" AND device_id = ?" if device_id is not None else "")
        due_args = (now_ms,) + ((device_id,) if device_id is not None else ())
        try:
            with make_connection() as conn:
                conn.execute(
                    "UPDATE access_token_deletions SET claimed_by = ?, not_before = ? WHERE token_id = ("
                    f"SELECT token_id FROM access_token_deletions WHERE {due} ORDER BY not_before, created_at, token_id LIMIT 1)",
                    (claim, now_ms + lease_ms) + due_args,
                )
                conn.commit()
                row = conn.execute(
                    "SELECT token_id, device_id, attempts FROM access_token_deletions WHERE claimed_by = ?", (claim,)
                ).fetchone()
        except Exception as e:
            logger.error(f"DeviceOpsMixin.claim_access_token_deletion error: {e}")
            raise
        if not row:
            return None
        return {"token_id": row[0], "device_id": row[1], "attempts": row[2], "claimed_by": claim}

    def finish_access_token_deletion(self, token_id: str, claimed_by: str) -> bool:
        """Remove a deletion Cloudflare confirmed, only while `claimed_by` still holds it. Returns True when removed."""
        try:
            with make_connection() as conn:
                cur = conn.execute("DELETE FROM access_token_deletions WHERE token_id = ? AND claimed_by = ?",
                                   (token_id, claimed_by))
                conn.commit()
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"DeviceOpsMixin.finish_access_token_deletion error: {e}")
            raise

    def release_access_token_deletion(self, token_id: str, claimed_by: str, not_before_ms: int) -> Optional[int]:
        """
        Give back a deletion that failed, only while `claimed_by` still holds it: one more attempt, due at `not_before_ms`.

        Args:
            token_id: the token's Cloudflare id.
            claimed_by: the claim returned by `claim_access_token_deletion`.
            not_before_ms: when the row may be claimed again (epoch ms).

        Returns:
            The new attempt count, or None when the claim was no longer held (nothing changed).
        """
        try:
            with make_connection() as conn:
                cur = conn.execute(
                    "UPDATE access_token_deletions SET claimed_by = NULL, not_before = ?, attempts = attempts + 1 "
                    "WHERE token_id = ? AND claimed_by = ?",
                    (not_before_ms, token_id, claimed_by),
                )
                conn.commit()
                if cur.rowcount == 0:
                    return None
                return conn.execute("SELECT attempts FROM access_token_deletions WHERE token_id = ?", (token_id,)).fetchone()[0]
        except Exception as e:
            logger.error(f"DeviceOpsMixin.release_access_token_deletion error: {e}")
            raise

    def count_access_token_deletions(self) -> int:
        """The number of Access token deletions still pending."""
        try:
            with make_connection() as conn:
                return conn.execute("SELECT COUNT(*) FROM access_token_deletions").fetchone()[0]
        except Exception as e:
            logger.error(f"DeviceOpsMixin.count_access_token_deletions error: {e}")
            raise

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
