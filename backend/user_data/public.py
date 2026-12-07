"""
What a reader may show of a stored setting or MCP definition (`docs/user-data.md`, "Credentials"): the single place that parses the
stored JSON text of `value` and `args`. It blanks, never repairs: a field that fails its write rule or has the wrong type is replaced
by its empty form, so a row that got into the database another way (a restore, a hand edit, an older release) cannot leak a credential
through the REST routes, pull or `get_user_mcp_definitions`. It never raises. Each blanking is logged with the table, the MCP row's
uuid and a reason word, never stored text and never a setting key (device-chosen text).
"""
import json
from typing import Any, Dict, List, Optional, Tuple

from backend.logging import log_event
from backend.user_data import credentials, validators

_EVENT = "user_data_sanitized_error"


def _blank(table: str, ref: Optional[str], reason: str) -> None:
    log_event(_EVENT, {"table": table, "ref": ref, "reason": reason})


def public_setting(key: Any, value_text: Any) -> Tuple[bool, Any]:
    """
    `(True, value)` for a clean stored setting, `(False, None)` when it must read as blank: a credential-named key, text that does
    not parse (`ValueError`, `TypeError` or `RecursionError`), a value nested deeper than 8, or a credential-named key anywhere inside it.
    Whole-value blanking: no key is removed from a value.
    """
    try:
        validators.validate_setting_key(key)
    except validators.UserDataError:
        _blank("user_settings", None, "key")
        return False, None
    try:
        value = json.loads(value_text)
        validators.validate_setting_value(value)
    except (TypeError, ValueError, RecursionError, validators.UserDataError):
        _blank("user_settings", None, "value")
        return False, None
    return True, value


def _field(name: str, value: Any, uuid: Optional[str], empty: Any) -> Any:
    """The field as its write rule normalises it (trimmed, empty text null), or `empty` when it breaks the rule."""
    try:
        return validators.validate_mcp_field(name, value)
    except validators.UserDataError:
        _blank("mcp_servers", uuid, name)
        return empty


def public_mcp(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    The public definition of a stored `mcp_servers` row: `uuid`, `name`, `url`, `command`, `args`, `enabled`.

    A wrong-typed or rule-breaking field reads empty (`url` and `command` null, `args` `[]`, `name` `""` with `enabled` false);
    `args` is parsed here from its stored text. The token-stream rule also runs over `command` and `args` together, and a hit
    empties both.
    """
    uuid = row.get("uuid")
    name = _field("name", row.get("name"), uuid, "")
    url = _field("url", row.get("url"), uuid, None)
    command = _field("command", row.get("command"), uuid, None)
    args: List[str] = []
    parsed: Any = []
    try:
        parsed = validators.stored_args(row)
        if _field("args", parsed, uuid, None) is not None:
            args = parsed
    except (TypeError, ValueError, RecursionError):
        _blank("mcp_servers", uuid, "args")
    if credentials.scan_tokens(row.get("command"), parsed if isinstance(parsed, list) else []):  # the stored values, not the blanked
        _blank("mcp_servers", uuid, "stream")
        command, args = None, []
    return {"uuid": uuid, "name": name, "url": url, "command": command, "args": args,
            "enabled": bool(name) and row.get("enabled") in (0, 1) and bool(row.get("enabled"))}
