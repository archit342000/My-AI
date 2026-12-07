"""
Sync push (`docs/sync.md`, "Push"): parse the body, answer a replay from the stored response, apply delete blocks, then apply the other
chat blocks and entity items in one transaction and store the response under the `push_id`.

Decisions are `backend/sync/forks.py` (pure); the SQL is `backend/database/sync_push_tx.py`. This module only drives them, in request order.
"""
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.database import db, sync_log
from backend.database.sync_push_tx import PushTransaction
from backend.sync import forks, server_hooks
from backend.sync.errors import SyncRequestError
from backend.sync.push_parse import ENTITY_LISTS, Block, canonical_hash, parse_push

# Entity item appliers by list name: `applier(tx, user_id, device_id, items, now_ms) -> list of item results`, called inside the push
# transaction (a failure rolls the chat blocks back too). Empty here: skills, personas, memories, settings and MCP definitions register
# theirs when their stories land, and until then their items are answered `rejected` / `not_supported`.
ENTITY_APPLIERS: Dict[str, Callable[..., List[Dict[str, Any]]]] = {}


def _replay(stored: Tuple[str, str], digest: str) -> Dict[str, Any]:
    """The stored response of the same request; the same `push_id` with another request is `409 push_id_reuse`."""
    if stored[0] != digest:
        raise SyncRequestError(409, "push_id_reuse", "This push_id was used for a different push.")
    return json.loads(stored[1])


def _rejected(uuid: Any, code: str) -> Dict[str, Any]:
    return {"chat_uuid": uuid, "outcome": forks.REJECTED, "code": code}


def _delete_block(user_id: str, device_id: Optional[str], block: Block, now_ms: int) -> Dict[str, Any]:
    """
    A `deleted` block: delete wins, with no base or rev comparison. A live chat goes through the full web delete (it stops the turn,
    removes files and RAG); that path commits by itself, so deletes are applied before the main transaction and are idempotent.
    """
    if block.rejection:
        return _rejected(block.uuid, block.rejection)
    info = db.lookup_sync_chat(user_id, block.uuid)
    if info["exists"] and (not info["owner_is_caller"] or not info["by_uuid"]):
        return _rejected(block.uuid, "uuid_conflict")
    if not info["exists"]:
        with db.begin_sync_push(user_id, device_id) as tx:
            recorded = tx.record_deleted_chat(block.uuid, now_ms)
        if not recorded:  # a chat with this uuid appeared since the probe: delete wins, so take the live path below
            info = db.lookup_sync_chat(user_id, block.uuid)
            if not info["owner_is_caller"] or not info["by_uuid"]:
                return _rejected(block.uuid, "uuid_conflict")
    if info["exists"] and info["deleted_at"] is None and not server_hooks.delete_chat_fully(info["id"]):
        raise SyncRequestError(409, "turn_active", "A response is still running in this chat. Try again shortly.")
    info = db.lookup_sync_chat(user_id, block.uuid)
    return {"chat_uuid": block.uuid, "outcome": "deleted", "history_rev": info["history_rev"], "head_uuid": None, "accepted": []}


def _apply_block(tx: PushTransaction, block: Block, now_ms: int) -> Dict[str, Any]:
    """Decide and apply one non-delete block inside the transaction; returns its result object."""
    if block.rejection:  # before any read: a malformed uuid must never reach SQL
        return _rejected(block.uuid, block.rejection)
    state = tx.chat_state(block)
    live = state["exists"] and state["owner_is_caller"] and not state["deleted"]
    state["turn_busy"] = bool(live and block.messages and server_hooks.turn_running(state["chat_id"]))
    plan = forks.plan_block(block, state)
    if plan.outcome == forks.REJECTED:
        return _rejected(block.uuid, plan.code)
    if plan.outcome in (forks.CHAT_DELETED, forks.EXISTS_ELSEWHERE):
        applied: Dict[str, Any] = {"outcome": plan.outcome, "accepted": []}
        if plan.moved_to:
            applied["moved_to"] = plan.moved_to
    else:
        applied = tx.apply(plan, block, now_ms)
    history_rev, head_uuid = tx.chat_head(block.uuid)
    result = {"chat_uuid": block.uuid, "outcome": applied.pop("outcome"), "history_rev": history_rev, "head_uuid": head_uuid}
    result.update(applied)
    return result


def _apply_entities(tx: PushTransaction, user_id: str, device_id: Optional[str], parsed_entities: Dict[str, list], now_ms: int) -> Dict[str, list]:
    out: Dict[str, list] = {}
    for name in ENTITY_LISTS:
        items = parsed_entities[name]
        if not items:
            continue
        applier = ENTITY_APPLIERS.get(name)
        if applier:
            out[name] = applier(tx, user_id, device_id, items, now_ms)
        else:
            out[name] = [{"ref": item.get("uuid", item.get("key")), "outcome": "rejected", "reason": "not_supported"} for item in items]
    return out


def handle_push(user_id: str, device_id: Optional[str], body: Any) -> Tuple[Dict[str, Any], bool]:
    """
    Apply one push for `user_id` (a device request passes its `device_id`, recorded on the change-log rows).

    Returns:
        `(response, replayed)`: the push response of `docs/sync.md`, and whether it is the stored response of an earlier identical push.

    Raises:
        SyncRequestError: an unusable envelope (`400`, `413`), `409 push_id_reuse`, or `409 turn_active` for a delete whose turn
            will not stop (nothing but earlier deletes is applied; the device retries the same `push_id`).
    """
    parsed = parse_push(body)
    digest = canonical_hash(body)
    stored = db.get_stored_push(user_id, parsed.push_id)
    if stored:
        return _replay(stored, digest), True
    now_ms = sync_log.now_ms()
    deletes = {i: _delete_block(user_id, device_id, b, now_ms) for i, b in enumerate(parsed.blocks) if b.deleted}
    with db.begin_sync_push(user_id, device_id) as tx:
        stored = tx.stored_push(parsed.push_id)
        if stored:
            return _replay(stored, digest), True
        tx.purge_expired_pushes(now_ms)
        results = [deletes[i] if i in deletes else _apply_block(tx, b, now_ms) for i, b in enumerate(parsed.blocks)]
        response = {"push_id": parsed.push_id, "results": results,
                    "entities": _apply_entities(tx, user_id, device_id, parsed.entities, now_ms), "server_time": now_ms}
        tx.save_push(parsed.push_id, digest, json.dumps(response), now_ms)
    return response, False
