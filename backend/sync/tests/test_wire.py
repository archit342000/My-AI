"""Tests for backend.sync.wire: the wire objects match the field tables of `docs/sync-entities.md`, and nothing else leaks."""
import json
import re
from pathlib import Path

import pytest

from backend.sync import wire

DOC = Path(__file__).resolve().parents[3] / "docs" / "sync-entities.md"
_SECTION = re.compile(r"^### (\w+) \(table `(\w+)`\)$", re.M)
_ROW = re.compile(r"^\| `(\w+)` \| .*? \| (.*?) \| .*? \|$", re.M)
JOINED = {"chat_uuid", "ord", "parent_uuid"}


def doc_fields():
    """`{entity: {wire field: column text}}` from the field tables of the doc."""
    text = DOC.read_text(encoding="utf-8")
    sections = list(_SECTION.finditer(text))
    out = {}
    for i, match in enumerate(sections):
        end = sections[i + 1].start() if i + 1 < len(sections) else len(text)
        out[match.group(1)] = dict(_ROW.findall(text[match.end():end].split("### Example change")[0]))
    return out


DOC_FIELDS = doc_fields()
ROWS = {
    "chat": dict(uuid="u", id="c", rev=2, deleted_at=None, history_rev=1, forked_from=None, fork_point=None, timestamp=1765000000.5,
                 title="T", is_custom_title=1, last_model="m", vision_model=None, model_engine="device", max_tokens=10,
                 thinking_budget_tokens=5, enable_thinking=0, temperature=0.5, top_p=1.0, top_k=40, min_p=0.05,
                 presence_penalty=0.0, frequency_penalty=0.0, user_id="LEAK", field_ts="LEAK", message_order_map="LEAK",
                 history_compression="LEAK", persona_snapshot="LEAK"),
    "message": dict(uuid="m", chat_uuid="u", ord=4, rev=1, deleted_at=None, role="user", content="hi", reasoning_content=None,
                    model=None, tool_calls='[{"id": "1"}]', tool_call_id=None, name=None, parent_uuid="p",
                    attachments='[{"file_id": "F", "name": "a.txt", "size": 3, "mime_type": "text/plain", "sha256": "ab"}]',
                    duration_ms=7, status="incomplete", timestamp=1765000000.0, id=4, chat_id="LEAK"),
    "skill": dict(uuid="s", rev=1, deleted_at=None, name="n", description="d", instructions="i", timestamp=1.0, user_id="LEAK",
                  field_ts="LEAK"),
    "persona": dict(uuid="p", rev=1, deleted_at=None, name="n", content="c", is_default=1, research_mode=0, file_system_mode=0,
                    browsing_mode=0, git_mode=0, code_execution_mode=1, timestamp=1.0, user_id="LEAK"),
    "memory": dict(uuid="m", rev=1, deleted_at=None, content="c", tag="t", timestamp=1.0, user_id="LEAK"),
    "setting": dict(key="theme", rev=3, deleted_at=None, value='{"a": [1]}', updated_at=1765000000000, user_id="LEAK",
                    field_ts="LEAK"),
    "mcp_server": dict(uuid="x", rev=1, deleted_at=None, name="n", url="https://x", command=None, args='["a"]', enabled=1,
                       created_at=5, user_id="LEAK", field_ts="LEAK", id=9),
}


def test_the_doc_has_a_table_for_every_entity():
    assert set(DOC_FIELDS) == set(wire.WIRE_COLUMNS) == set(ROWS)


@pytest.mark.parametrize("entity", sorted(ROWS))
def test_wire_keys_equal_the_doc_field_table(entity):
    expected = set(DOC_FIELDS[entity]) | {"entity", "rev", "deleted_at", "key" if entity == "setting" else "uuid"}
    assert set(wire.to_wire(entity, ROWS[entity])) == expected


@pytest.mark.parametrize("entity", sorted(ROWS))
def test_wire_sources_are_the_columns_the_doc_names(entity):
    for name, source, _ in wire.WIRE_COLUMNS[entity]:
        if name in ("entity",) or source in JOINED or name not in DOC_FIELDS[entity]:
            continue
        assert f"`{source}`" in DOC_FIELDS[entity][name], (entity, name, source)


@pytest.mark.parametrize("entity", sorted(ROWS))
def test_nothing_outside_the_table_reaches_the_wire(entity):
    text = json.dumps(wire.to_wire(entity, ROWS[entity]))
    assert "LEAK" not in text
    for column in wire.SELECT_COLUMNS[entity]:
        assert re.fullmatch(r"[a-z_]+", column)
    assert not {"user_id", "field_ts", "message_order_map", "history_compression", "persona_snapshot", "token"} & set(wire.SELECT_COLUMNS[entity])


def test_kinds_are_converted():
    chat = wire.to_wire("chat", ROWS["chat"])
    assert chat["updated_at"] == 1765000000500 and chat["is_custom_title"] is True and chat["enable_thinking"] is False
    message = wire.to_wire("message", ROWS["message"])
    assert message["tool_calls"] == [{"id": "1"}] and message["created_at"] == 1765000000000
    assert message["attachments"] == [{"sha256": "ab", "name": "a.txt", "size": 3, "mime_type": "text/plain"}]
    assert wire.to_wire("setting", ROWS["setting"])["value"] == {"a": [1]}
    assert wire.to_wire("mcp_server", ROWS["mcp_server"])["args"] == ["a"] and wire.to_wire("mcp_server", ROWS["mcp_server"])["enabled"] is True


def test_null_stays_null_and_optional_fields_are_left_out_when_null():
    message = wire.to_wire("message", {**ROWS["message"], "tool_calls": None, "attachments": None, "status": None})
    assert message["tool_calls"] is None and message["attachments"] is None and "status" not in message
    chat = wire.to_wire("chat", {**ROWS["chat"], "model_engine": None, "last_model": None})
    assert "model_engine" not in chat and chat["last_model"] is None
    assert wire.to_wire("setting", {**ROWS["setting"], "value": None})["value"] is None


def test_invalid_json_raises():
    with pytest.raises(ValueError):
        wire.to_wire("message", {**ROWS["message"], "tool_calls": "{not json"})
    # settings and MCP definitions are the exception: a stored value that does not parse is blanked, never raised (`backend/user_data/public.py`)
    assert wire.to_wire("setting", {**ROWS["setting"], "value": "oops"})["value"] is None


def test_a_missing_column_raises_instead_of_being_papered_over():
    row = dict(ROWS["skill"])
    del row["name"]
    with pytest.raises(KeyError):
        wire.to_wire("skill", row)


def test_stub_has_exactly_the_contract_keys():
    entry = {"entity": "message", "ref": "m1", "chat_uuid": "c1", "rev": 4}
    assert wire.stub(entry, 99) == {"entity": "message", "uuid": "m1", "chat_uuid": "c1", "deleted_at": 99, "rev": 5, "purged": True}
    assert wire.stub({"entity": "setting", "ref": "theme", "chat_uuid": None, "rev": 1}, 5) == {
        "entity": "setting", "key": "theme", "deleted_at": 5, "rev": 2, "purged": True}
    assert set(wire.stub({"entity": "skill", "ref": "s", "chat_uuid": None, "rev": 1}, 5)) == {"entity", "uuid", "deleted_at", "rev", "purged"}


def test_attachments_that_are_not_a_list_of_objects_raise():
    for bad in ('{"a": 1}', '["x"]', "5"):
        with pytest.raises(ValueError):
            wire.to_wire("message", {**ROWS["message"], "attachments": bad})


def test_a_null_timestamp_is_zero_milliseconds():
    assert wire.to_wire("skill", {**ROWS["skill"], "timestamp": None})["updated_at"] == 0


def test_poisoned_setting_and_mcp_rows_are_blanked_with_the_exact_key_sets():
    setting = wire.to_wire("setting", {**ROWS["setting"], "key": "password", "value": '"zq-SECRET-1"'})
    assert setting["value"] is None and set(setting) == set(wire.to_wire("setting", ROWS["setting"]))
    nested = wire.to_wire("setting", {**ROWS["setting"], "value": '{"a": [{"token": "zq-SECRET-2"}]}'})
    assert nested["value"] is None
    server = wire.to_wire("mcp_server", {**ROWS["mcp_server"], "url": "https://u:zq-SECRET-3@h/", "command": "npx --token",
                                         "args": '["zq-SECRET-4"]', "name": "n" * 300})
    assert (server["url"], server["command"], server["args"], server["name"], server["enabled"]) == (None, None, [], "", False)
    assert set(server) == set(wire.to_wire("mcp_server", ROWS["mcp_server"]))
    assert "zq-SECRET" not in json.dumps([setting, nested, server])


def test_clean_setting_and_mcp_rows_are_unchanged_by_the_sanitiser():
    assert wire.to_wire("setting", ROWS["setting"])["value"] == json.loads(ROWS["setting"]["value"])
    assert wire.to_wire("mcp_server", ROWS["mcp_server"])["args"] == json.loads(ROWS["mcp_server"]["args"])
