"""
Validation of a push body (`docs/sync.md`, "Push"): pure functions that do no database access.

`parse_push` separates two kinds of problem. An unusable envelope (not an object, a missing or non-v7 `push_id`, a count over a limit,
a repeated uuid) raises `SyncRequestError`: the whole push is refused before anything is written. A problem inside one chat block
(a bad uuid, a field of the wrong type, an unknown `meta` field, an oversized field) only marks that block `rejected` with a code; the
other blocks still apply.
"""
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from backend import config
from backend.database.uuid7 import is_uuid7
from backend.sync.wire import WIRE_COLUMNS
from backend.sync.errors import SyncRequestError, payload_too_large

ENTITY_LISTS = ("skills", "personas", "memories", "settings", "mcp_servers")
# Chat `meta` fields a device may send (`docs/sync-entities.md`, "chat", Sync column LWW): wire name to (column, type).
_META_KINDS = {
    "title": "str", "is_custom_title": "bool", "last_model": "str_or_null", "vision_model": "str_or_null", "model_engine": "engine",
    "max_tokens": "int", "thinking_budget_tokens": "int", "enable_thinking": "bool", "temperature": "number", "top_p": "number",
    "top_k": "int", "min_p": "number", "presence_penalty": "number", "frequency_penalty": "number",
}
# The column of each name comes from the wire table (`wire.py`), so a rename there reaches push; the value kind is push's own.
_CHAT_COLUMN = {wire: source for wire, source, _ in WIRE_COLUMNS["chat"]}
META_FIELDS: Dict[str, Tuple[str, str]] = {name: (_CHAT_COLUMN[name], kind) for name, kind in _META_KINDS.items()}
_ROLES = ("user", "assistant", "tool")
_STATUSES = ("complete", "incomplete", "failed")
_ENGINES = ("my_ai", "device")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MESSAGE_TEXT_FIELDS = ("reasoning_content", "model", "tool_call_id", "name")


class BlockRejected(Exception):
    """A chat block that cannot be applied; `code` is the per-block code of the push result."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Block:
    """One parsed chat block. `rejection` is set when the block must not be applied; its other fields are then unreliable."""
    uuid: Any
    deleted: bool = False
    base: Optional[Dict[str, Any]] = None
    parent_uuid: Optional[str] = None
    messages: List[Dict[str, Any]] = field(default_factory=list)
    tombstones: List[str] = field(default_factory=list)
    meta: Dict[str, Tuple[Any, int]] = field(default_factory=dict)  # column -> (value, at)
    rejection: Optional[str] = None


@dataclass
class ParsedPush:
    push_id: str
    blocks: List[Block]
    entities: Dict[str, List[Dict[str, Any]]]


def canonical_hash(body: Any) -> str:
    """sha256 of the canonical JSON of the body (sorted keys, compact), so a client that re-serialises the same push still replays."""
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))  # ASCII escapes: a lone surrogate cannot break the encoding
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _bad_request(message: str = "The push is not valid.") -> SyncRequestError:
    return SyncRequestError(400, "invalid_request", message)


def _is_int(value: Any) -> bool:
    """A JSON integer that fits SQLite's signed 64-bit INTEGER (a bigger one would fail at the write)."""
    return isinstance(value, int) and not isinstance(value, bool) and -(2**63) <= value < 2**63


def _too_big(text: str) -> bool:
    """Whether `text` is over the field limit in UTF-8 bytes; a string that cannot be encoded (a lone surrogate) rejects the block."""
    try:
        return len(text.encode("utf-8")) > config.SYNC_MESSAGE_MAX_BYTES
    except UnicodeEncodeError:
        raise BlockRejected("invalid_request") from None


def _convert_meta_value(kind: str, value: Any) -> Any:
    """The column value of a `meta` field, or raise `BlockRejected`."""
    ok = {
        "str": isinstance(value, str), "str_or_null": value is None or isinstance(value, str), "bool": isinstance(value, bool),
        "int": _is_int(value),
        "number": (isinstance(value, float) and math.isfinite(value)) or _is_int(value),  # _is_int first: no float() of a huge int
        "engine": value in _ENGINES,
    }[kind]
    if not ok:
        raise BlockRejected("invalid_request")
    if isinstance(value, str) and _too_big(value):
        raise BlockRejected("field_too_large")
    return int(value) if kind == "bool" else value


def _parse_meta(raw: Any) -> Dict[str, Tuple[Any, int]]:
    if not isinstance(raw, dict):
        raise BlockRejected("invalid_request")
    meta: Dict[str, Tuple[Any, int]] = {}
    for name, item in raw.items():
        if name not in META_FIELDS:
            raise BlockRejected("invalid_request")
        if not isinstance(item, dict) or "v" not in item or not _is_int(item.get("at")) or item["at"] < 0:
            raise BlockRejected("invalid_request")
        column, kind = META_FIELDS[name]
        meta[column] = (_convert_meta_value(kind, item["v"]), item["at"])
    return meta


def _dump(value: Any) -> str:
    """JSON text of a pushed list; NaN and Infinity are not JSON, so a value holding them rejects the block."""
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=False)
    except ValueError:
        raise BlockRejected("invalid_request") from None


def _parse_attachments(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(a, dict) and isinstance(a.get("sha256"), str)
                                            and _SHA256.fullmatch(a["sha256"]) for a in raw):
        raise BlockRejected("invalid_request")
    return _dump(raw) if raw else None


def _parse_message(raw: Any) -> Dict[str, Any]:
    """The column values of one pushed message, or raise `BlockRejected`."""
    if not isinstance(raw, dict) or raw.get("role") not in _ROLES or not isinstance(raw.get("content"), str):
        raise BlockRejected("invalid_request")
    created = raw.get("created_at")
    if not _is_int(created) or created < 0:
        raise BlockRejected("invalid_request")
    for name in _MESSAGE_TEXT_FIELDS:
        if raw.get(name) is not None and not isinstance(raw[name], str):
            raise BlockRejected("invalid_request")
    duration = raw.get("duration_ms")
    if duration is not None and (not _is_int(duration) or duration < 0):
        raise BlockRejected("invalid_request")
    status = raw.get("status")
    if status is not None and status not in _STATUSES:
        raise BlockRejected("invalid_request")
    tool_calls = raw.get("tool_calls")
    if tool_calls is not None and not isinstance(tool_calls, list):
        raise BlockRejected("invalid_request")
    texts = [raw["content"]] + [raw[n] for n in _MESSAGE_TEXT_FIELDS if raw.get(n) is not None]
    tool_calls_json = _dump(tool_calls) if tool_calls is not None else None
    attachments_json = _parse_attachments(raw.get("attachments"))
    texts += [t for t in (tool_calls_json, attachments_json) if t is not None]  # each measured as stored: UTF-8 bytes of its JSON
    if any(_too_big(t) for t in texts):
        raise BlockRejected("field_too_large")
    return {
        "uuid": raw["uuid"], "role": raw["role"], "content": raw["content"], "reasoning_content": raw.get("reasoning_content"),
        "model": raw.get("model"), "tool_calls": tool_calls_json, "tool_call_id": raw.get("tool_call_id"),
        "name": raw.get("name") or "", "attachments": attachments_json, "duration_ms": duration,
        "status": status, "timestamp": created / 1000,
    }


def _parse_block(raw: Dict[str, Any]) -> Block:
    block = Block(uuid=raw.get("uuid"), deleted=raw.get("deleted") is True)
    try:
        if not is_uuid7(block.uuid):
            raise BlockRejected("invalid_uuid")
        if block.deleted:
            return block  # `base` and the other fields of a delete block are ignored
        messages = raw.get("messages", [])
        tombstones = raw.get("tombstones", [])
        if not isinstance(messages, list) or not isinstance(tombstones, list):
            raise BlockRejected("invalid_request")
        if not all(isinstance(m, dict) for m in messages):
            raise BlockRejected("invalid_request")
        if any(not is_uuid7(m.get("uuid")) for m in messages):
            raise BlockRejected("invalid_uuid")
        if not all(is_uuid7(t) for t in tombstones):
            raise BlockRejected("invalid_uuid")
        parent = raw.get("parent_uuid")
        if parent is not None and not is_uuid7(parent):
            raise BlockRejected("invalid_uuid")
        base = raw.get("base")
        if base is not None:
            if not isinstance(base, dict) or "head_uuid" not in base or not _is_int(base.get("history_rev")):
                raise BlockRejected("invalid_request")
            head = base["head_uuid"]
            if head is not None and not is_uuid7(head):
                raise BlockRejected("invalid_uuid")
            base = {"head_uuid": head, "history_rev": base["history_rev"]}
        block.base, block.parent_uuid, block.tombstones = base, parent, list(tombstones)
        block.meta = _parse_meta(raw.get("meta", {}))
        block.messages = [_parse_message(m) for m in messages]
    except BlockRejected as rejection:
        block.rejection = rejection.code
    return block


def _entity_ref(item: Dict[str, Any]) -> Optional[str]:
    ref = item.get("uuid", item.get("key"))
    return ref if isinstance(ref, str) else None


def parse_push(body: Any) -> ParsedPush:
    """
    Validate the envelope and parse every chat block.

    Raises:
        SyncRequestError: `400 invalid_request` for an unusable envelope, `413 payload_too_large` for a count over a limit.
    """
    if not isinstance(body, dict) or not is_uuid7(body.get("push_id")):
        raise _bad_request("The push needs a valid push_id.")
    chats, entities = body.get("chats", []), body.get("entities", {})
    if not isinstance(chats, list) or not isinstance(entities, dict):
        raise _bad_request()
    if len(chats) > config.SYNC_PUSH_MAX_CHATS:
        raise payload_too_large()
    if not all(isinstance(raw, dict) for raw in chats):
        raise _bad_request()
    message_count = sum(len(raw["messages"]) for raw in chats if isinstance(raw.get("messages"), list))
    if message_count > config.SYNC_PUSH_MAX_MESSAGES:
        raise payload_too_large()
    items: Dict[str, List[Dict[str, Any]]] = {}
    for name in ENTITY_LISTS:
        listed = entities.get(name, [])
        if not isinstance(listed, list) or not all(isinstance(item, dict) for item in listed):
            raise _bad_request()
        items[name] = listed
    if sum(len(v) for v in items.values()) > config.SYNC_PUSH_MAX_ENTITIES:
        raise payload_too_large()
    seen_chats, seen_messages, seen_refs = set(), set(), set()
    for raw in chats:
        chat_uuid = raw.get("uuid")
        if isinstance(chat_uuid, str):
            if chat_uuid in seen_chats:
                raise _bad_request("A chat appears twice in the push.")
            seen_chats.add(chat_uuid)
        for message in raw.get("messages", []) if raw.get("deleted") is not True and isinstance(raw.get("messages"), list) else []:
            uuid = message.get("uuid") if isinstance(message, dict) else None
            if isinstance(uuid, str):
                if uuid in seen_messages:
                    raise _bad_request("A message appears twice in the push.")
                seen_messages.add(uuid)
    for name, listed in items.items():
        for item in listed:
            ref = _entity_ref(item)
            if ref is not None:
                if (name, ref) in seen_refs:
                    raise _bad_request("An item appears twice in the push.")
                seen_refs.add((name, ref))
    return ParsedPush(push_id=body["push_id"], blocks=[_parse_block(raw) for raw in chats], entities=items)
