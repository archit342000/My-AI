"""Tests for `backend/sync/push_parse.py`: envelope errors raise, block problems mark the block."""
import json
import uuid as uuid_module

import pytest

from backend import config
from backend.database.uuid7 import new_uuid7
from backend.sync.errors import SyncRequestError
from backend.sync.push_parse import META_FIELDS, canonical_hash, parse_push
from backend.sync.tests.push_helpers import at, block, msg, push
from backend.sync.wire import WIRE_COLUMNS

# The chat fields `docs/sync-entities.md` marks LWW (written out here so a change to the doc or the code must touch this test).
DOC_LWW_CHAT_FIELDS = [
    "title", "is_custom_title", "last_model", "vision_model", "model_engine", "max_tokens", "thinking_budget_tokens",
    "enable_thinking", "temperature", "top_p", "top_k", "min_p", "presence_penalty", "frequency_penalty",
]


def envelope_error(body):
    with pytest.raises(SyncRequestError) as e:
        parse_push(body)
    return e.value.status, e.value.code


def only_block(*blocks, **kw):
    return parse_push(push(*blocks, **kw)).blocks[0]


def test_meta_fields_match_the_doc_and_the_wire_table():
    assert sorted(META_FIELDS) == sorted(DOC_LWW_CHAT_FIELDS)
    wire_names = {wire: source for wire, source, _ in WIRE_COLUMNS["chat"]}
    for name, (column, _) in META_FIELDS.items():
        assert wire_names[name] == column


def test_valid_push_parses_a_block():
    first = msg(role="assistant", content="é", tool_calls=[{"id": "1"}], status="incomplete", duration_ms=5)
    parsed = parse_push(push(block(messages=[first], meta={"title": at("T", 5), "enable_thinking": at(True, 6)})))
    b = parsed.blocks[0]
    assert b.rejection is None and not b.deleted
    assert b.messages[0]["tool_calls"] == json.dumps([{"id": "1"}]) and b.messages[0]["timestamp"] == 1_765_000_000
    assert b.meta == {"title": ("T", 5), "enable_thinking": (1, 6)}
    assert set(parsed.entities) == {"skills", "personas", "memories", "settings", "mcp_servers"}


@pytest.mark.parametrize("body", [None, [], "x", {}, {"push_id": "nope"}, {"push_id": str(uuid_module.uuid4())}])
def test_bad_push_id_or_body_is_400(body):
    assert envelope_error(body) == (400, "invalid_request")


@pytest.mark.parametrize("extra", [{"chats": {}}, {"chats": ["x"]}, {"entities": []}, {"entities": {"skills": "x"}},
                                   {"entities": {"skills": ["x"]}}])
def test_wrong_envelope_types_are_400(extra):
    assert envelope_error({"push_id": new_uuid7(), **extra}) == (400, "invalid_request")


def test_count_limits_at_the_limit_and_one_over(monkeypatch):
    monkeypatch.setattr(config, "SYNC_PUSH_MAX_CHATS", 2)
    monkeypatch.setattr(config, "SYNC_PUSH_MAX_MESSAGES", 3)
    monkeypatch.setattr(config, "SYNC_PUSH_MAX_ENTITIES", 2)
    parse_push(push(block(), block()))
    assert envelope_error(push(block(), block(), block())) == (413, "payload_too_large")
    parse_push(push(block(messages=[msg(), msg()]), block(messages=[msg()])))
    assert envelope_error(push(block(messages=[msg(), msg()]), block(messages=[msg(), msg()]))) == (413, "payload_too_large")
    items = [{"uuid": new_uuid7()}, {"uuid": new_uuid7()}]
    parse_push(push(entities={"skills": items}))
    assert envelope_error(push(entities={"skills": items, "memories": [{"uuid": new_uuid7()}]})) == (413, "payload_too_large")


def test_duplicates_are_400():
    same = new_uuid7()
    assert envelope_error(push(block(same), block(same))) == (400, "invalid_request")
    dup = new_uuid7()
    assert envelope_error(push(block(messages=[msg(dup)]), block(messages=[msg(dup)]))) == (400, "invalid_request")
    assert envelope_error(push(block(messages=[msg(dup), msg(dup)]))) == (400, "invalid_request")
    item = new_uuid7()
    assert envelope_error(push(entities={"skills": [{"uuid": item}, {"uuid": item}]})) == (400, "invalid_request")
    assert envelope_error(push(entities={"settings": [{"key": "a"}, {"key": "a"}]})) == (400, "invalid_request")


def test_a_message_repeated_inside_a_deleted_block_is_ignored():
    dup = new_uuid7()
    parse_push(push(block(deleted=True, messages=[msg(dup), msg(dup)]), block(messages=[msg(dup)])))


@pytest.mark.parametrize("make, code", [
    (lambda: block("not-a-uuid"), "invalid_uuid"),
    (lambda: block(messages=[msg("0193a1b2-c3d4-4e5f-8a6b-7c8d9e0f1a2b")]), "invalid_uuid"),
    (lambda: block(parent_uuid="x"), "invalid_uuid"),
    (lambda: block(base={"head_uuid": "x", "history_rev": 1}), "invalid_uuid"),
    (lambda: block(base={"history_rev": 1}), "invalid_request"),
    (lambda: block(base={"head_uuid": None, "history_rev": "1"}), "invalid_request"),
    (lambda: block(base="x"), "invalid_request"),
    (lambda: block(meta={"workspace_id": at("w", 1)}), "invalid_request"),  # not an LWW field
    (lambda: block(meta={"rev": at(3, 1)}), "invalid_request"),
    (lambda: block(meta={"title": {"v": "x"}}), "invalid_request"),
    (lambda: block(meta={"title": at("x", -1)}), "invalid_request"),
    (lambda: block(meta={"title": at("x", True)}), "invalid_request"),
    (lambda: block(meta={"title": at(5, 1)}), "invalid_request"),
    (lambda: block(meta={"max_tokens": at(True, 1)}), "invalid_request"),
    (lambda: block(meta={"model_engine": at("other", 1)}), "invalid_request"),
    (lambda: {**block(), "meta": []}, "invalid_request"),
    (lambda: block(messages=[msg(role="system")]), "invalid_request"),
    (lambda: block(messages=[msg(content=5)]), "invalid_request"),
    (lambda: block(messages=[msg(created_at=-1)]), "invalid_request"),
    (lambda: block(messages=[msg(status="odd")]), "invalid_request"),
    (lambda: block(messages=[msg(tool_calls="x")]), "invalid_request"),
    (lambda: block(messages=[msg(attachments=[{"sha256": "abc"}])]), "invalid_request"),
    (lambda: block(messages=[msg(attachments="x")]), "invalid_request"),
    (lambda: block(messages=[msg(model=5)]), "invalid_request"),
    (lambda: block(messages=[msg(duration_ms=-1)]), "invalid_request"),
    (lambda: block(messages=["x"]), "invalid_request"),
    (lambda: block(meta={"temperature": at(float("nan"), 1)}), "invalid_request"),
    (lambda: block(meta={"top_p": at(float("inf"), 1)}), "invalid_request"),
    (lambda: block(tombstones=[5]), "invalid_uuid"),
    (lambda: block(meta={"temperature": at(10**400, 1)}), "invalid_request"),
    (lambda: block(tombstones=["not-a-uuid"]), "invalid_uuid"),
    (lambda: block(tombstones=[new_uuid7() + "\n"]), "invalid_uuid"),
    (lambda: block(messages=[msg(new_uuid7() + "\n")]), "invalid_uuid"),
    (lambda: block(parent_uuid=new_uuid7() + "\n"), "invalid_uuid"),
    (lambda: block(new_uuid7() + "\n"), "invalid_uuid"),
    (lambda: block(messages=[msg(tool_calls=[{"a": "\ud800"}])]), "invalid_request"),
    (lambda: block(messages=[msg(attachments=[{"sha256": "a" * 64, "name": "\ud800"}])]), "invalid_request"),
    (lambda: block(messages=[msg(content="\ud800x")]), "invalid_request"),
    (lambda: block(meta={"title": at("\udc00", 1)}), "invalid_request"),
    (lambda: block(messages=[msg(duration_ms=2**70)]), "invalid_request"),
    (lambda: block(messages=[msg(created_at=2**70)]), "invalid_request"),
    (lambda: block(meta={"max_tokens": at(2**70, 1)}), "invalid_request"),
    (lambda: block(meta={"temperature": at(2**70, 1)}), "invalid_request"),
    (lambda: block(meta={"title": at("x", 2**70)}), "invalid_request"),
    (lambda: block(base={"head_uuid": None, "history_rev": 2**70}), "invalid_request"),
    (lambda: block(messages=[msg(tool_calls=[{"a": float("nan")}])]), "invalid_request"),
    (lambda: block(messages=[msg(attachments=[{"sha256": "a" * 64, "size": float("inf")}])]), "invalid_request"),
    (lambda: {**block(), "tombstones": "x"}, "invalid_request"),
])
def test_block_problems_reject_only_the_block(make, code):
    good = block()
    parsed = parse_push(push(make(), good))
    assert parsed.blocks[0].rejection == code
    assert parsed.blocks[1].rejection is None


def test_content_size_is_measured_in_utf8_bytes(monkeypatch):
    monkeypatch.setattr(config, "SYNC_MESSAGE_MAX_BYTES", 4)
    assert only_block(block(messages=[msg(content="abcd")])).rejection is None
    assert only_block(block(messages=[msg(content="abcde")])).rejection == "field_too_large"
    assert only_block(block(messages=[msg(content="éé")])).rejection is None       # 4 bytes
    assert only_block(block(messages=[msg(content="ééé")])).rejection == "field_too_large"  # 6 bytes, 3 characters
    assert only_block(block(messages=[msg(reasoning_content="x" * 5)])).rejection == "field_too_large"
    assert only_block(block(meta={"title": at("x" * 5, 1)})).rejection == "field_too_large"


def test_one_mebibyte_default_boundary(monkeypatch):
    monkeypatch.setattr(config, "SYNC_MESSAGE_MAX_BYTES", 1024 * 1024)  # the documented default, whatever the environment says
    assert only_block(block(messages=[msg(content="x" * 1024 * 1024)])).rejection is None
    assert only_block(block(messages=[msg(content="x" * (1024 * 1024 + 1))])).rejection == "field_too_large"


def test_deleted_block_ignores_other_fields_but_needs_a_uuid():
    assert only_block({"uuid": new_uuid7(), "deleted": True, "base": "garbage", "messages": "garbage"}).deleted is True
    assert only_block({"uuid": "x", "deleted": True}).rejection == "invalid_uuid"
    assert only_block(block(deleted=False, messages=[msg()])).deleted is False  # `deleted: false` is an ordinary block


def test_valid_attachments_are_kept_as_json():
    sha = "a" * 64
    parsed = only_block(block(messages=[msg(attachments=[{"sha256": sha, "name": "n", "size": 1, "mime_type": "text/plain"}])]))
    assert json.loads(parsed.messages[0]["attachments"])[0]["sha256"] == sha
    assert only_block(block(messages=[msg(attachments=[])])).messages[0]["attachments"] is None


def test_canonical_hash_ignores_key_order_and_sees_a_changed_value():
    a = {"push_id": "p", "chats": [{"b": 1, "a": 2}]}
    b = {"chats": [{"a": 2, "b": 1}], "push_id": "p"}
    assert canonical_hash(a) == canonical_hash(b)
    assert canonical_hash(a) != canonical_hash({"push_id": "p", "chats": [{"b": 1, "a": 3}]})


def test_canonical_hash_does_not_fail_on_a_lone_surrogate():
    assert len(canonical_hash({"content": "\ud800"})) == 64


def test_tool_calls_and_attachments_are_measured_as_stored_utf8(monkeypatch):
    monkeypatch.setattr(config, "SYNC_MESSAGE_MAX_BYTES", 40)
    sha = "a" * 64
    assert only_block(block(messages=[msg(tool_calls=[{"a": "é" * 8}])])).rejection is None  # 8 characters, 16 bytes, not escaped
    assert only_block(block(messages=[msg(tool_calls=[{"a": "x" * 40}])])).rejection == "field_too_large"
    assert only_block(block(messages=[msg(attachments=[{"sha256": sha, "name": "n" * 40}])])).rejection == "field_too_large"
