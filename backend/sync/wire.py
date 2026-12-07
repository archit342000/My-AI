"""
The wire objects of pull (`docs/sync-entities.md`): the one table that names every wire field and the server column it comes from.

Nothing outside `WIRE_COLUMNS` reaches the wire, so a column added to a table later (an owner, a `field_ts`, a credential, an
internal pointer) is not sent until it is listed here and in the doc.
"""
import json
from typing import Any, Callable, Dict, List, Tuple

from backend.user_data.public import public_mcp, public_setting

# kinds: plain (as stored), bool (0/1 to false/true), ms (seconds as REAL to epoch milliseconds), json (a JSON text column, parsed),
# optional (plain, but the field is left out when null: the doc says "absent means ..."), attachments (a JSON list cut to its
# wire fields, `file_id` stays internal).
_COMMON = (("rev", "rev", "plain"), ("deleted_at", "deleted_at", "plain"))
_UUID = (("uuid", "uuid", "plain"),)

WIRE_COLUMNS: Dict[str, Tuple[Tuple[str, str, str], ...]] = {
    "chat": _UUID + (("id", "id", "plain"),) + _COMMON + (
        ("history_rev", "history_rev", "plain"), ("forked_from", "forked_from", "plain"), ("fork_point", "fork_point", "plain"),
        ("updated_at", "timestamp", "ms"), ("title", "title", "plain"), ("is_custom_title", "is_custom_title", "bool"),
        ("last_model", "last_model", "plain"), ("vision_model", "vision_model", "plain"),
        ("model_engine", "model_engine", "optional"), ("max_tokens", "max_tokens", "plain"),
        ("thinking_budget_tokens", "thinking_budget_tokens", "plain"), ("enable_thinking", "enable_thinking", "bool"),
        ("temperature", "temperature", "plain"), ("top_p", "top_p", "plain"), ("top_k", "top_k", "plain"),
        ("min_p", "min_p", "plain"), ("presence_penalty", "presence_penalty", "plain"),
        ("frequency_penalty", "frequency_penalty", "plain"),
    ),
    "message": _UUID + (("chat_uuid", "chat_uuid", "plain"), ("ord", "ord", "plain")) + _COMMON + (
        ("role", "role", "plain"), ("content", "content", "plain"), ("reasoning_content", "reasoning_content", "plain"),
        ("model", "model", "plain"), ("tool_calls", "tool_calls", "json"), ("tool_call_id", "tool_call_id", "plain"),
        ("name", "name", "plain"), ("parent_uuid", "parent_uuid", "plain"), ("attachments", "attachments", "attachments"),
        ("duration_ms", "duration_ms", "plain"), ("status", "status", "optional"), ("created_at", "timestamp", "ms"),
    ),
    "skill": _UUID + _COMMON + (
        ("name", "name", "plain"), ("description", "description", "plain"), ("instructions", "instructions", "plain"),
        ("updated_at", "timestamp", "ms"),
    ),
    "persona": _UUID + _COMMON + (
        ("name", "name", "plain"), ("content", "content", "plain"), ("is_default", "is_default", "bool"),
        ("research_mode", "research_mode", "bool"), ("file_system_mode", "file_system_mode", "bool"),
        ("browsing_mode", "browsing_mode", "bool"), ("git_mode", "git_mode", "bool"),
        ("code_execution_mode", "code_execution_mode", "bool"), ("updated_at", "timestamp", "ms"),
    ),
    "memory": _UUID + _COMMON + (
        ("content", "content", "plain"), ("tag", "tag", "plain"), ("updated_at", "timestamp", "ms"),
    ),
    "setting": (("key", "key", "plain"),) + _COMMON + (("value", "value", "json"), ("updated_at", "updated_at", "plain")),
    "mcp_server": _UUID + _COMMON + (
        ("name", "name", "plain"), ("url", "url", "plain"), ("command", "command", "plain"), ("args", "args", "json"),
        ("enabled", "enabled", "bool"), ("created_at", "created_at", "plain"),
    ),
}

# Columns the page query adds itself to a message (joins), so they are not read from the table.
_JOINED = {"message": {"chat_uuid", "ord", "parent_uuid"}}

# Source columns to read per entity: exactly what the wire needs, never a large internal column.
SELECT_COLUMNS: Dict[str, List[str]] = {
    entity: list(dict.fromkeys(src for _, src, _ in fields if src not in _JOINED.get(entity, ())))
    for entity, fields in WIRE_COLUMNS.items()
}

_ATTACHMENT_FIELDS = ("sha256", "name", "size", "mime_type")


def _json(value: Any) -> Any:
    """Parse a JSON text column; null stays null. Invalid JSON raises: the app writes these columns itself, so it is a defect to show."""
    return None if value is None else json.loads(value)


def _attachments(value: Any) -> Any:
    items = _json(value)
    if items is None:
        return None
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError("attachments is not a list of objects")
    return [{k: item[k] for k in _ATTACHMENT_FIELDS if k in item} for item in items]


def _convert(kind: str, value: Any) -> Any:
    if kind == "bool":
        return None if value is None else bool(value)
    if kind == "ms":
        return 0 if value is None else int(round(float(value) * 1000))
    if kind == "json":
        return _json(value)
    if kind == "attachments":
        return _attachments(value)
    return value


def _clean_setting(row: Dict[str, Any]) -> Dict[str, Any]:
    clean, value = public_setting(row["key"], row["value"])
    return {**row, "value": json.dumps(value) if clean else None}


def _clean_mcp(row: Dict[str, Any]) -> Dict[str, Any]:
    shown = public_mcp(row)
    return {**row, "name": shown["name"], "url": shown["url"], "command": shown["command"], "args": json.dumps(shown["args"]),
            "enabled": int(shown["enabled"])}


# Rows that carry no credential by rule are blanked, never repaired, before they are shown: a setting whose key or value breaks the
# rules goes out with a null value, an MCP definition field that breaks them goes out empty (`backend/user_data/public.py`). Run on the
# raw row, before the JSON columns are parsed, so unparsable text never raises here.
SANITIZERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {"setting": _clean_setting, "mcp_server": _clean_mcp}


def to_wire(entity: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """The wire object of a row of `entity` (`entity` first, then the fields of `WIRE_COLUMNS`); other row keys are ignored."""
    if entity in SANITIZERS:
        row = SANITIZERS[entity](row)
    out: Dict[str, Any] = {"entity": entity}
    for wire, source, kind in WIRE_COLUMNS[entity]:
        value = row[source]
        if kind == "optional" and value is None:
            continue
        out[wire] = _convert(kind, value)
    return out


def stub(entry: Dict[str, Any], server_time: int) -> Dict[str, Any]:
    """The tombstone stub of a log row whose entity row no longer exists (`docs/sync.md`, "Pull"): `rev` is the logged rev + 1."""
    out: Dict[str, Any] = {"entity": entry["entity"]}
    out["key" if entry["entity"] == "setting" else "uuid"] = entry["ref"]
    if entry["entity"] == "message":
        out["chat_uuid"] = entry["chat_uuid"]
    out.update({"deleted_at": server_time, "rev": entry["rev"] + 1, "purged": True})
    return out
