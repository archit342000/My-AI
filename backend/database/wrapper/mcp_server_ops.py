"""Per-user MCP server definitions (`mcp_servers`, `docs/user-data.md`): web reads and writes. The row writes are `sync_entity_tx`; rules are `backend/user_data`."""
from typing import Any, Dict, List, Optional

from backend import config
from backend.database import sync_entity_tx as tx
from backend.database.db_layer import make_connection
from backend.database.sync_log import now_ms
from backend.database.uuid7 import new_uuid7
from backend.user_data import validators

from .base import BaseMixin
from .chat_ops import _require_user_id

_DESC = tx.TABLES["mcp_server"]
_COLUMNS = ("uuid",) + _DESC.columns


def _public(row: Dict[str, Any]) -> Dict[str, Any]:
    """A stored row as the mixin returns it: uuid and the five definition columns, `args` still JSON text."""
    return {col: row[col] for col in _COLUMNS}


def _validated(fields: Dict[str, Any]) -> Dict[str, Any]:
    return {name: validators.validate_mcp_field(name, value) for name, value in fields.items()}


class McpServerOpsMixin(BaseMixin):
    """
    Mixin for one user's MCP server definitions (name, url or command, args, enabled; never a credential).

    Every method takes `user_id` (empty raises `ValueError`) and touches only that user's rows; a foreign or deleted uuid is
    "not found" (None or False). Reads return the stored values, `args` as JSON text, unsanitised: only
    `backend.user_data.public.public_mcp` parses and cleans them. Writes are one `BEGIN IMMEDIATE` transaction each, so two edits of
    one definition serialise and the merged row is the one validated.
    """

    def list_mcp_servers(self, user_id: str) -> List[Dict[str, Any]]:
        """The user's live definitions in creation order, as stored."""
        _require_user_id(user_id)
        conn = make_connection()
        try:
            rows = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM mcp_servers WHERE user_id = ? AND deleted_at IS NULL ORDER BY id",
                                (user_id,)).fetchall()
            return [dict(zip(_COLUMNS, r)) for r in rows]
        finally:
            conn.close()

    def get_mcp_server(self, user_id: str, uuid: str) -> Optional[Dict[str, Any]]:
        """One live definition as stored, or None."""
        _require_user_id(user_id)
        conn = make_connection()
        try:
            c = conn.cursor()
            row = tx.read_row(c, _DESC, user_id, uuid)
            return _public(row) if row and row["deleted_at"] is None else None
        finally:
            conn.close()

    def create_mcp_server(self, user_id: str, fields: Dict[str, Any], origin_device_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Create a definition with a server-made UUIDv7 (`args` defaults to `[]`, `enabled` to true).

        Raises:
            UserDataError: a field breaks a rule, the name is missing, neither `url` nor `command` is set, `command` and `args`
                together hold a credential, or `USER_MCP_SERVERS_MAX` live definitions exist.
        """
        _require_user_id(user_id)
        row = {**_DESC.defaults, "url": None, "command": None, **_validated(fields)}
        validators.validate_mcp_row(row, check_stream=True)
        uuid = new_uuid7()
        with tx.transaction() as c:
            if tx.count_live(c, _DESC, user_id) >= config.USER_MCP_SERVERS_MAX:
                raise validators.UserDataError(validators.LIMIT)
            tx.write_fields(c, _DESC, user_id, uuid, {col: row[col] for col in _DESC.columns}, now_ms(), origin_device_id)
            return _public(tx.read_row(c, _DESC, user_id, uuid))

    def update_mcp_server(self, user_id: str, uuid: str, fields: Dict[str, Any], origin_device_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Change the given fields of a live definition; every one wins over earlier writes. Returns the definition as stored, or None.

        The merged row must still hold a name and a `url` or `command`. The credential rule across `command` and `args` runs only
        when one of them is written, so a stored row that predates the rules still accepts an unrelated edit.

        Raises:
            UserDataError: a field or the merged row breaks a rule.
        """
        _require_user_id(user_id)
        changes = _validated(fields)
        with tx.transaction() as c:
            row = tx.read_row(c, _DESC, user_id, uuid)
            if row is None or row["deleted_at"] is not None:
                return None
            validators.validate_mcp_row({**row, **changes}, check_stream=bool({"command", "args"} & set(changes)))
            if changes:
                tx.write_fields(c, _DESC, user_id, uuid, changes, now_ms(), origin_device_id)
            return _public(tx.read_row(c, _DESC, user_id, uuid))

    def delete_mcp_server(self, user_id: str, uuid: str, origin_device_id: Optional[str] = None) -> bool:
        """Tombstone a definition. Returns False when the user has no live definition with this uuid."""
        _require_user_id(user_id)
        with tx.transaction() as c:
            return tx.tombstone(c, _DESC, user_id, uuid, now_ms(), origin_device_id) is not None
