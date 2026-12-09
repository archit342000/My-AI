"""
The decision of a push block (`docs/sync.md`, "Push" and "Fork"): pure functions over plain dicts, no database access.

`plan_block` takes a parsed block and the chat's state as the transaction read it, and returns what to do. It decides against the
state BEFORE the block changes anything. `backend/database/sync_push_tx.py` carries the plan out; `backend/sync/push.py` drives both.

`state` keys: `exists`, `owner_is_caller`, `deleted`, `id_collision` (another chat already has the block's uuid as its REST id),
`history_rev`, `head_uuid` (last live message), `messages` (pushed message uuid to `known`, `elsewhere` or `foreign` when it exists;
absent means new), `live_known` (the known uuids that are not tombstoned), `elsewhere_chat` (pushed message uuid to the uuid of the chat holding it), `parent_in_chat`
(`parent_uuid` is a message of this chat, live or not) and `turn_busy` (a turn runs or is claimed on the chat).
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from backend.sync.push_parse import Block

CREATED, APPENDED, FORKED, UPDATE = "created", "appended", "forked", "update"
REJECTED, CHAT_DELETED, EXISTS_ELSEWHERE = "rejected", "chat_deleted", "exists_elsewhere"


@dataclass
class Plan:
    """What to do for one block. `outcome` `update` is an existing chat with no new messages: applied, then `appended` or `unchanged`."""
    outcome: str
    code: Optional[str] = None
    moved_to: Optional[str] = None
    new_messages: List[Dict[str, Any]] = field(default_factory=list)
    truncate: bool = False  # tombstone the live messages after `parent_uuid` that are not known pushed messages first
    parent_uuid: Optional[str] = None
    known_uuids: Tuple[str, ...] = ()
    tombstones: List[str] = field(default_factory=list)
    meta: Dict[str, Tuple[Any, int]] = field(default_factory=dict)
    attach_uuid: Optional[str] = None  # fork only: the message the fork attaches to (its fork point, or the nearest live one before)
    exclude: Tuple[str, ...] = ()  # fork only: uuids left out of the copied prefix


def _rejected(code: str) -> Plan:
    return Plan(REJECTED, code=code)


def plan_block(block: Block, state: Dict[str, Any]) -> Plan:
    """The plan for one non-delete block, following the numbered order of `docs/sync.md`, "Push", "Per block"."""
    if block.rejection:
        return _rejected(block.rejection)
    kinds = state.get("messages", {})
    pushed = [m["uuid"] for m in block.messages]
    if state.get("id_collision") or (state["exists"] and not state["owner_is_caller"]) or \
            any(kinds.get(u) == "foreign" for u in pushed):
        return _rejected("uuid_conflict")
    elsewhere = next((u for u in pushed if kinds.get(u) == "elsewhere"), None)
    if not state["exists"]:
        if elsewhere:
            return Plan(EXISTS_ELSEWHERE, moved_to=state["elsewhere_chat"][elsewhere])
        return Plan(CREATED, new_messages=block.messages, tombstones=block.tombstones, meta=block.meta)
    if block.parent_uuid is not None and not state["parent_in_chat"]:
        return _rejected("invalid_request")  # validation (step 1) comes before classification (step 2)
    known = [u for u in pushed if kinds.get(u) == "known"]
    new = [m for m in block.messages if kinds.get(m["uuid"]) != "known"]
    first_new = next((i for i, u in enumerate(pushed) if kinds.get(u) not in ("known", "elsewhere")), len(pushed))
    if any(kinds.get(u) == "known" for u in pushed[first_new:]):
        return _rejected("invalid_request")  # known pushed messages must precede new ones
    if state["deleted"]:
        return Plan(CHAT_DELETED)
    if elsewhere:
        return Plan(EXISTS_ELSEWHERE, moved_to=state["elsewhere_chat"][elsewhere])
    if not new:
        return Plan(UPDATE, tombstones=block.tombstones, meta=block.meta)
    if known:
        live = [u for u in known if u in state["live_known"]]
        clean = bool(live) and state["head_uuid"] == live[-1]  # the live head must be the last LIVE known pushed message
    else:
        base = block.base
        clean = base is not None and base["head_uuid"] == state["head_uuid"] and base["history_rev"] == state["history_rev"]
    if clean and not state["turn_busy"]:
        return Plan(APPENDED, new_messages=new, truncate=block.parent_uuid != state["head_uuid"], parent_uuid=block.parent_uuid,
                    known_uuids=tuple(known), tombstones=block.tombstones, meta=block.meta)
    return Plan(FORKED, new_messages=new, attach_uuid=known[-1] if known else block.parent_uuid, exclude=tuple(block.tombstones),
                meta=block.meta)
