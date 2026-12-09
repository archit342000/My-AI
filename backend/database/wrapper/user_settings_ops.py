"""Per-user settings (`user_settings`, `docs/user-data.md`): web reads and writes. The row writes are `sync_entity_tx`; rules are `backend/user_data`."""
from typing import Dict, Optional

from backend import config
from backend.database import sync_entity_tx as tx
from backend.database.db_layer import make_connection
from backend.database.sync_log import now_ms
from backend.user_data import validators

from .base import BaseMixin
from .chat_ops import _require_user_id

_DESC = tx.TABLES["setting"]


class UserSettingsOpsMixin(BaseMixin):
    """
    Mixin for one user's settings. Every method takes `user_id` (empty raises `ValueError`) and touches only that user's rows.

    Reads return the stored JSON text, unparsed and unsanitised: readers show it only through `backend.user_data.public.public_setting`, so no
    caller sees a stored value that did not pass the credential rules. Writes are one `BEGIN IMMEDIATE` transaction each.
    """

    def get_user_settings(self, user_id: str) -> Dict[str, str]:
        """The user's live settings: key to the stored JSON text of its value, ordered by key."""
        _require_user_id(user_id)
        conn = make_connection()
        try:
            rows = conn.execute("SELECT key, value FROM user_settings WHERE user_id = ? AND deleted_at IS NULL ORDER BY key", (user_id,))
            return {key: value for key, value in rows.fetchall()}
        finally:
            conn.close()

    def set_user_setting(self, user_id: str, key: str, value: object, origin_device_id: Optional[str] = None) -> int:
        """
        Set a setting; a deleted key is brought back. A value equal to the stored one changes nothing but its stamp.

        Returns:
            The setting's `rev` after the write.

        Raises:
            UserDataError: the key or value breaks a rule (`validators`), or `USER_SETTINGS_MAX` live settings exist and this adds one.
        """
        _require_user_id(user_id)
        key = validators.validate_setting_key(key)
        text = validators.validate_setting_value(value)
        with tx.transaction() as c:
            row = tx.read_row(c, _DESC, user_id, key)
            if (row is None or row["deleted_at"] is not None) and tx.count_live(c, _DESC, user_id) >= config.USER_SETTINGS_MAX:
                raise validators.UserDataError(validators.LIMIT)
            return tx.write_fields(c, _DESC, user_id, key, {"value": text}, now_ms(), origin_device_id, revive=True).rev

    def delete_user_setting(self, user_id: str, key: str, origin_device_id: Optional[str] = None) -> bool:
        """Tombstone a setting. Returns False when the user has no live setting with this key."""
        _require_user_id(user_id)
        with tx.transaction() as c:
            return tx.tombstone(c, _DESC, user_id, key, now_ms(), origin_device_id) is not None
