"""
Push appliers of the entities that carry per-field stamps (`docs/sync.md`, "Push" and "Last-writer-wins"), built from one
`EntitySpec` each: settings, MCP server definitions, skills, personas and memories. The registry `ENTITY_APPLIERS` is made from `SPECS`, so
an entity story appends a spec here and a descriptor to `backend/database/sync_entity_tx.py` `TABLES`.

An applier runs inside the push transaction, item by item. An invalid item is `rejected` with a code and nothing of it is written; the
other items still apply. A database error propagates and rolls the whole push back, like every other write of the push. The row writes
are `sync_entity_tx` (the web CRUD calls it too); the decisions are here: the device's fields merge last-writer-wins by `at`, a delete
wins, a revivable tombstone comes back only for an `at` newer than the tombstone.
"""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from backend import config
from backend.database import sync_entity_tx as etx
from backend.database.uuid7 import is_uuid7
from backend.sync.lww import merge_fields
from backend.user_data import content_validators as cv, validators


@dataclass(frozen=True)
class EntitySpec:
    """
    One entity's push contract.

    `list_name` is the list in the push envelope, `entity` the key of `sync_entity_tx.TABLES`, `identity` `uuid` or `key`; `fields` maps a
    wire field to `(column, validator)`, the validator returning the database value or raising `UserDataError`; `required` are the columns
    a creation (or revival) must carry; `validate_row(row, check_stream)` runs the cross-field rules on the resulting row (`check_stream`
    is False when no field that the rules read was written); `before_write(cursor, user_id, ref, row)` may answer an item itself (a rule
    such as a unique skill name returns an `ignored` result) by returning a result dict, else None.
    """
    list_name: str
    entity: str
    identity: str
    fields: Mapping[str, Tuple[str, Callable[[Any], Any]]]
    required: Tuple[str, ...]
    validate_row: Optional[Callable[[Dict[str, Any], bool], None]] = None
    stream_columns: Tuple[str, ...] = ()
    before_write: Optional[Callable[..., Optional[Dict[str, Any]]]] = None


class _Rejected(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _is_int(value: Any) -> bool:
    """A JSON integer that fits SQLite's signed 64-bit INTEGER."""
    return isinstance(value, int) and not isinstance(value, bool) and -(2**63) <= value < 2**63


def _code(e: validators.UserDataError) -> str:
    return "field_too_large" if e.reason == validators.TOO_LARGE else "invalid_request"


def _mcp_field(name: str) -> Tuple[str, Callable[[Any], Any]]:
    return name, lambda value: validators.validate_mcp_field(name, value)


def _field(validate: Callable[[str, Any], Any], name: str) -> Tuple[str, Callable[[Any], Any]]:
    return name, lambda value: validate(name, value)


def _unique_name(desc: etx.EntityTable) -> Callable[..., Optional[Dict[str, Any]]]:
    """
    The `before_write` rule of a table whose live names are unique per user: a new row, or a rename (the resulting name differs from the
    stored one), onto a name another live row holds is `ignored` `name_conflict` with nothing written (the client renames and pushes
    again). A write that leaves the name alone never checks it, so a legacy row that already clashes still takes other edits.
    """
    def rule(c: Any, user_id: str, ref: str, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        stored = etx.read_row(c, desc, user_id, ref)
        live = stored is not None and stored["deleted_at"] is None
        if live and stored["name"] == row["name"]:
            return None
        if etx.name_taken(c, desc, user_id, ref, row["name"]):
            return _result(ref, "ignored", stored["rev"] if stored else None, reason="name_conflict")
        return None
    return rule


SPECS: Tuple[EntitySpec, ...] = (
    EntitySpec("settings", "setting", "key", {"value": ("value", validators.validate_setting_value)}, required=("value",)),
    EntitySpec("mcp_servers", "mcp_server", "uuid", {name: _mcp_field(name) for name in validators.MCP_FIELDS}, required=("name",),
               validate_row=validators.validate_mcp_row, stream_columns=("command", "args")),
    EntitySpec("skills", "skill", "uuid", {name: _field(cv.validate_skill_field, name) for name in cv.SKILL_FIELDS}, required=cv.SKILL_REQUIRED,
               before_write=_unique_name(etx.TABLES["skill"])),
    EntitySpec("personas", "persona", "uuid", {name: _field(cv.validate_persona_field, name) for name in cv.PERSONA_FIELDS},
               required=cv.PERSONA_REQUIRED, before_write=_unique_name(etx.TABLES["persona"])),
    EntitySpec("memories", "memory", "uuid", {name: _field(cv.validate_memory_field, name) for name in cv.MEMORY_FIELDS}, required=cv.MEMORY_REQUIRED),
)


def _identity(spec: EntitySpec, item: Dict[str, Any]) -> str:
    ref = item.get(spec.identity)
    if spec.identity == "uuid":
        if not is_uuid7(ref):
            raise _Rejected("invalid_request")
        return ref
    try:
        return validators.validate_setting_key(ref)
    except validators.UserDataError:
        raise _Rejected("invalid_request") from None


def _incoming(spec: EntitySpec, raw: Any) -> Dict[str, Tuple[Any, int]]:
    """Column to `(database value, at)` of an item's `fields`; the first invalid field rejects the item."""
    if not isinstance(raw, dict):
        raise _Rejected("invalid_request")
    out: Dict[str, Tuple[Any, int]] = {}
    for name, entry in raw.items():
        if name not in spec.fields or not isinstance(entry, dict) or "v" not in entry or not _is_int(entry.get("at")) or entry["at"] < 0:
            raise _Rejected("invalid_request")
        column, validate = spec.fields[name]
        try:
            out[column] = (validate(entry["v"]), entry["at"])
        except validators.UserDataError as e:
            raise _Rejected(_code(e)) from None
    return out


def _result(ref: str, outcome: str, rev: Optional[int] = None, **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ref": ref, "outcome": outcome}
    if rev is not None:
        out["rev"] = rev
    out.update(extra)
    return out


def _delete(desc: etx.EntityTable, c: Any, user_id: str, device_id: Optional[str], ref: str, raw: Any, now_ms: int) -> Dict[str, Any]:
    """A delete wins whatever its `at`; an unknown or already deleted item is `tombstoned` with nothing written."""
    if not isinstance(raw, dict) or not _is_int(raw.get("at")) or raw["at"] < 0:
        raise _Rejected("invalid_request")
    rev = etx.tombstone(c, desc, user_id, ref, now_ms, device_id)
    if rev is None:
        row = etx.read_row(c, desc, user_id, ref)
        rev = row["rev"] if row else None
    return _result(ref, "tombstoned", rev)


def _write(spec: EntitySpec, desc: etx.EntityTable, c: Any, user_id: str, device_id: Optional[str], ref: str, incoming: Dict[str, Tuple[Any, int]],
           now_ms: int) -> Dict[str, Any]:
    row = etx.read_row(c, desc, user_id, ref)
    deleted = row is not None and row["deleted_at"] is not None
    if deleted and not desc.revivable:
        return _result(ref, "ignored", row["rev"], reason="entity_deleted")
    stored = {} if row is None or deleted else etx.stamps_of(row)
    accepted = merge_fields(stored, incoming, now_ms, config.SYNC_CLOCK_SKEW_MS)
    if deleted:  # a revival needs an `at` newer than the tombstone
        accepted = {col: (v, at) for col, (v, at) in accepted.items() if at > row["deleted_at"]}
        if not accepted:
            return _result(ref, "ignored", row["rev"], reason="entity_deleted")
    if row is not None and not deleted and not accepted:
        return _result(ref, "accepted", row["rev"])  # every field lost: the device learns the winner through pull
    fields = {col: v for col, (v, _) in accepted.items()}
    creating = row is None or deleted
    if creating:
        if not set(spec.required) <= set(fields):
            raise _Rejected("invalid_request")
        if desc.limit and etx.count_live(c, desc, user_id) >= getattr(config, desc.limit):
            raise _Rejected("invalid_request")
        resulting = {**{col: None for col in desc.columns}, **desc.defaults, **fields}
    else:
        resulting = {**row, **fields}
    if spec.validate_row:
        try:
            spec.validate_row(resulting, creating or bool(set(spec.stream_columns) & set(fields)))
        except validators.UserDataError as e:
            raise _Rejected(_code(e)) from None
    if spec.before_write:
        answered = spec.before_write(c, user_id, ref, resulting)
        if answered is not None:
            return answered
    stamps = {col: at for col, (_, at) in accepted.items()}
    written = etx.write_guarded(c, desc, user_id, ref, fields, now_ms, device_id, stamps, revive=deleted)
    if written.outcome == etx.UUID_CONFLICT:
        raise _Rejected("uuid_conflict")
    if written.outcome == etx.NAME_CONFLICT:  # unreachable behind the `before_write` check inside one transaction; answered, never masked
        return _result(ref, "ignored", reason="name_conflict")
    if written.outcome == etx.ENTITY_DELETED:  # unreachable inside one transaction; answered rather than assumed
        return _result(ref, "ignored", written.rev, reason="entity_deleted")
    return _result(ref, "accepted", written.rev)


def _apply_item(spec: EntitySpec, desc: etx.EntityTable, c: Any, user_id: str, device_id: Optional[str], item: Dict[str, Any], now_ms: int) -> Dict[str, Any]:
    raw_ref = item.get(spec.identity)
    shown = raw_ref if isinstance(raw_ref, str) else None
    try:
        ref = _identity(spec, item)
        if ("fields" in item) == ("delete" in item):  # both, or neither
            raise _Rejected("invalid_request")
        if "delete" in item:
            return _delete(desc, c, user_id, device_id, ref, item["delete"], now_ms)
        return _write(spec, desc, c, user_id, device_id, ref, _incoming(spec, item["fields"]), now_ms)
    except _Rejected as rejected:
        return {"ref": shown, "outcome": "rejected", "code": rejected.code}
    except validators.UserDataError as e:  # a stored row damaged outside this code (`field_ts`): refuse this item, not the push
        return {"ref": shown, "outcome": "rejected", "code": _code(e)}


def make_applier(spec: EntitySpec) -> Callable[..., List[Dict[str, Any]]]:
    """The `(tx, user_id, device_id, items, now_ms) -> item results` function of `push.ENTITY_APPLIERS` for `spec`."""
    desc = etx.TABLES[spec.entity]

    def applier(tx: Any, user_id: str, device_id: Optional[str], items: List[Dict[str, Any]], now_ms: int) -> List[Dict[str, Any]]:
        return [_apply_item(spec, desc, tx.cursor, user_id, device_id, item, now_ms) for item in items]

    applier.__name__ = f"apply_{spec.list_name}"
    return applier


ENTITY_APPLIERS: Dict[str, Callable[..., List[Dict[str, Any]]]] = {spec.list_name: make_applier(spec) for spec in SPECS}
