"""
Sync pull (`docs/sync.md`, "Pull"): parse the cursor and limit, read one page and shape it into the response.

The server keeps no cursor state: the cursor is `<seq>.<check>` of the last log row of the previous page, held by the client.
"""
import re
from typing import Optional, Tuple

from backend import config
from backend.database import db, sync_log
from backend.database.wrapper.sync_ops import CursorInvalid
from backend.sync import wire
from backend.sync.errors import SyncRequestError

_CURSOR = re.compile(r"([0-9]{1,18})\.([0-9a-f]{8})")
_DIGITS = re.compile(r"[0-9]+")
_MAX_DIGITS = 18  # a longer digit string is above any limit: it is clamped without converting it


def parse_cursor(raw: Optional[str]) -> Tuple[int, Optional[str]]:
    """
    Split the request cursor into `(seq, check)`; no cursor, `""` and `"0"` mean from the start, `(0, None)`.

    Raises:
        SyncRequestError: `400 invalid_request` for a malformed cursor; `409 cursor_invalid` for `0.<check>` (no row 0 exists).
    """
    if raw is None or raw in ("", "0"):
        return 0, None
    match = _CURSOR.fullmatch(raw)  # fullmatch with ASCII classes: no trailing newline, no other digits
    if not match:
        raise SyncRequestError(400, "invalid_request", "The cursor is not valid. Pull again from the start.")
    seq = int(match.group(1))
    if seq == 0:
        raise SyncRequestError(409, "cursor_invalid", "The cursor is from another history. Pull again from the start.")
    return seq, match.group(2)


def parse_limit(raw: Optional[str]) -> int:
    """The page size: the default when absent, clamped to the maximum; not a positive integer is `400 invalid_request`."""
    maximum = max(1, config.SYNC_PULL_MAX_LIMIT)  # a zero or negative setting must not make a page empty with has_more true
    if raw is None:
        return min(max(1, config.SYNC_PULL_DEFAULT_LIMIT), maximum)
    if not _DIGITS.fullmatch(raw):
        raise SyncRequestError(400, "invalid_request", "limit must be a positive whole number.")
    if len(raw) > _MAX_DIGITS:
        return maximum
    value = int(raw)
    if value == 0:
        raise SyncRequestError(400, "invalid_request", "limit must be a positive whole number.")
    return min(value, maximum)


def _changes(page: dict) -> list:
    """Wire objects of a page: chat objects first (the page's chats in seq order, then the chats of its messages), then the rest in seq order."""
    log, rows, server_time = page["log"], page["rows"], page["server_time"]

    def build(entry):
        row = rows.get((entry["entity"], entry["ref"]))
        return wire.to_wire(entry["entity"], row) if row else wire.stub(entry, server_time)

    chats = [build(e) for e in log if e["entity"] == "chat"]
    embedded = []
    seen = set()
    for entry in log:
        if entry["entity"] != "message":
            continue
        row = rows.get(("message", entry["ref"]))
        chat = page["chats"].get(row["chat_uuid"]) if row else None
        if chat is not None and chat["uuid"] not in seen:
            seen.add(chat["uuid"])
            embedded.append(wire.to_wire("chat", chat))
    others = [build(e) for e in log if e["entity"] != "chat"]
    return chats + embedded + others


def build_pull_response(user_id: str, cursor_raw: Optional[str], limit_raw: Optional[str]) -> dict:
    """
    The pull response for `user_id`: `changes`, `next_cursor`, `has_more`, `server_time`.

    Raises:
        SyncRequestError: a malformed cursor or limit (400 `invalid_request`), or a cursor from another history (409 `cursor_invalid`).
    """
    after_seq, check = parse_cursor(cursor_raw)
    limit = parse_limit(limit_raw)
    try:
        page = db.get_sync_page(user_id, after_seq, check, limit, wire.SELECT_COLUMNS)
    except CursorInvalid:
        raise SyncRequestError(409, "cursor_invalid", "The cursor is from another history. Pull again from the start.") from None
    log = page["log"]
    if log:
        next_cursor = sync_log.format_cursor(log[-1]["seq"], log[-1]["nonce"])
    else:
        next_cursor = "0" if after_seq == 0 else f"{after_seq}.{check}"
    return {"changes": _changes(page), "next_cursor": next_cursor, "has_more": page["has_more"], "server_time": page["server_time"]}
