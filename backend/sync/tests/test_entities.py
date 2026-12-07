"""Tests for `backend/sync/entities.py`: the settings and MCP appliers through `handle_push` over a real temporary database."""
import json
import sqlite3
from unittest.mock import patch

import pytest

from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.sync_entity_tx import TABLES
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query
from backend.sync import entities, push as push_module, wire
from backend.sync.push import handle_push
from backend.sync.tests.push_helpers import at, block, msg, push

U, V = "user-u", "user-v"
NOW = 1_765_000_000_000


@pytest.fixture
def db():
    with migrated_db() as wrapper, patch("backend.sync.push.db", wrapper), patch("backend.sync.push.sync_log.now_ms", return_value=NOW):
        yield wrapper


def go(entities_body, user=U, device=None, **kw):
    return handle_push(user, device, push(entities=entities_body, **kw))[0]["entities"]


def setting(key="theme", value="dark", when=NOW + 1000):
    return {"key": key, "fields": {"value": at(value, when)}}


def server(ref=None, when=NOW + 1000, **fields):
    values = {"name": "Tools", "url": "https://h/sse", **fields}
    return {"uuid": ref or new_uuid7(), "fields": {name: at(v, when) for name, v in values.items()}}


def srow(user=U, key="theme"):
    return query("SELECT * FROM user_settings WHERE user_id = ? AND key = ?", (user, key))[0]


def mrow(ref, user=U):
    return query("SELECT * FROM mcp_servers WHERE user_id = ? AND uuid = ?", (user, ref))[0]


def one(list_name, item, **kw):
    return go({list_name: [item]}, **kw)[list_name][0]


# --- the registry ---------------------------------------------------------------------------------------------------------------

def test_the_registry_is_built_from_the_specs_and_push_uses_it():
    assert set(entities.ENTITY_APPLIERS) == {spec.list_name for spec in entities.SPECS} == {"settings", "mcp_servers", "skills", "personas", "memories"}
    assert push_module.ENTITY_APPLIERS is entities.ENTITY_APPLIERS
    assert all(spec.list_name in push_module.ENTITY_LISTS and spec.entity in TABLES for spec in entities.SPECS)


def test_every_spec_field_is_a_wire_field_of_its_entity():
    for spec in entities.SPECS:
        wire_columns = {name: source for name, source, _ in wire.WIRE_COLUMNS[spec.entity]}
        for name, (column, _) in spec.fields.items():
            assert wire_columns[name] == column, (spec.entity, name)
        assert spec.identity in wire_columns
        assert set(spec.fields) | {spec.identity} <= set(wire_columns)


def test_a_spec_appended_to_the_tuple_gets_an_applier():
    extra = entities.EntitySpec("settings", "setting", "key", {}, required=())
    assert callable(entities.make_applier(extra))


def test_every_envelope_list_has_an_applier():
    assert set(entities.ENTITY_APPLIERS) == set(push_module.ENTITY_LISTS)


def test_a_list_without_an_applier_is_not_supported(db):
    applier = {name: fn for name, fn in entities.ENTITY_APPLIERS.items() if name != "skills"}
    with patch.object(push_module, "ENTITY_APPLIERS", applier):
        out = go({"skills": [{"uuid": new_uuid7(), "fields": {}}], "memories": [memory_item()]})
    assert out["skills"][0]["reason"] == "not_supported" and out["memories"][0]["outcome"] == "accepted"


# --- settings -------------------------------------------------------------------------------------------------------------------

def test_a_setting_is_created_then_updated_with_a_newer_at_and_ignored_with_an_older(db):
    assert one("settings", setting()) == {"ref": "theme", "outcome": "accepted", "rev": 1}
    assert one("settings", setting(value="light", when=NOW + 2000)) == {"ref": "theme", "outcome": "accepted", "rev": 2}
    assert srow()["value"] == '"light"'
    older = one("settings", setting(value="old", when=NOW + 500))  # all fields lose: accepted with the server's rev
    assert older == {"ref": "theme", "outcome": "accepted", "rev": 2} and srow()["value"] == '"light"'
    tie = one("settings", setting(value="tie", when=NOW + 2000))
    assert tie["rev"] == 2 and srow()["value"] == '"light"'
    assert len(log_rows("setting")) == 2


def test_a_future_at_is_clamped_so_it_cannot_freeze_the_field(db):
    one("settings", setting(when=NOW + 10**12))
    assert json.loads(srow()["field_ts"]) == {"value": NOW + 300000}
    assert one("settings", setting(value="later", when=NOW + 300001))["outcome"] == "accepted"
    assert srow()["value"] == '"dark"'  # clamped to the same ceiling: a tie keeps the server value


def test_an_equal_value_moves_the_stamp_only(db):
    one("settings", setting())
    out = one("settings", setting(when=NOW + 5000))
    assert out["rev"] == 1 and len(log_rows("setting")) == 1 and json.loads(srow()["field_ts"]) == {"value": NOW + 5000}


def test_a_replay_with_a_new_push_id_changes_nothing(db):
    item = setting()
    go({"settings": [item]})
    before = (query("SELECT * FROM user_settings"), len(log_rows()))
    assert one("settings", item)["rev"] == 1
    assert (query("SELECT * FROM user_settings"), len(log_rows())) == before


def test_a_delete_wins_and_a_repeat_or_unknown_key_is_tombstoned_with_no_write(db):
    one("settings", setting())
    assert one("settings", {"key": "theme", "delete": {"at": 1}}) == {"ref": "theme", "outcome": "tombstoned", "rev": 2}
    assert srow()["deleted_at"] == NOW
    assert one("settings", {"key": "theme", "delete": {"at": NOW + 9}}) == {"ref": "theme", "outcome": "tombstoned", "rev": 2}
    assert one("settings", {"key": "nope", "delete": {"at": 1}}) == {"ref": "nope", "outcome": "tombstoned"}
    assert len(log_rows("setting")) == 2


def test_a_tombstoned_setting_is_revived_by_a_newer_at_and_ignored_by_an_older(db):
    one("settings", setting(value="old", when=NOW + 100))
    one("settings", {"key": "theme", "delete": {"at": 1}})  # server clock at delete time is NOW
    older = one("settings", setting(value="stale", when=NOW - 5))
    assert older == {"ref": "theme", "outcome": "ignored", "rev": 2, "reason": "entity_deleted"} and srow()["deleted_at"] == NOW
    tie = one("settings", setting(value="tie", when=NOW))
    assert tie["reason"] == "entity_deleted"
    revived = one("settings", setting(value="new", when=NOW + 1))
    assert revived == {"ref": "theme", "outcome": "accepted", "rev": 3}
    row = srow()
    assert (row["value"], row["deleted_at"], json.loads(row["field_ts"])) == ('"new"', None, {"value": NOW + 1})
    assert [r["rev"] for r in log_rows("setting")] == [1, 2, 3]


def test_setting_items_that_are_invalid_are_rejected_and_nothing_is_written(db):
    bad = [
        {"key": "Bad Key", "fields": {"value": at(1, NOW)}}, {"key": "password", "fields": {"value": at(1, NOW)}},
        {"key": 5, "fields": {}}, {"fields": {"value": at(1, NOW)}},
        {"key": "a1", "fields": {"value": at({"password": 1}, NOW)}}, {"key": "a2", "fields": {"value": at([{"api_key": 1}], NOW)}},
        {"key": "a3", "fields": {"value": at("x" * 70000, NOW)}}, {"key": "a4", "fields": {"other": at(1, NOW)}},
        {"key": "a5", "fields": {"value": {"v": 1}}}, {"key": "a6", "fields": {"value": at(1, -1)}}, {"key": "a7", "fields": []},
        {"key": "a8", "fields": {"value": at(1, NOW)}, "delete": {"at": 1}}, {"key": "a9"}, {"key": "b1", "delete": {}},
        {"key": "b2", "fields": {}},
    ]
    out = go({"settings": bad})["settings"]
    assert [r["outcome"] for r in out] == ["rejected"] * len(bad)
    assert out[6]["code"] == "field_too_large" and {r["code"] for i, r in enumerate(out) if i != 6} == {"invalid_request"}
    assert [r["ref"] for r in out][:5] == ["Bad Key", "password", None, None, "a1"]
    assert query("SELECT * FROM user_settings") == [] and log_rows() == []


def test_a_bad_item_does_not_stop_the_others(db):
    out = go({"settings": [setting("a"), {"key": "BAD", "fields": {}}, setting("b")]})["settings"]
    assert [r["outcome"] for r in out] == ["accepted", "rejected", "accepted"]
    assert {r["key"] for r in query("SELECT key FROM user_settings")} == {"a", "b"}


def test_a_setting_over_the_cap_is_rejected_but_an_update_and_a_delete_still_work(db):
    with patch("backend.config.USER_SETTINGS_MAX", 1):
        assert one("settings", setting("a"))["outcome"] == "accepted"
        assert one("settings", setting("b")) == {"ref": "b", "outcome": "rejected", "code": "invalid_request"}
        assert one("settings", setting("a", "x", NOW + 5000))["rev"] == 2
        assert one("settings", {"key": "a", "delete": {"at": 1}})["outcome"] == "tombstoned"
        assert one("settings", setting("b"))["outcome"] == "accepted"


def test_two_users_have_separate_settings_with_one_key(db):
    one("settings", setting(value="u"))
    one("settings", setting(value="v"), user=V)
    one("settings", {"key": "theme", "delete": {"at": 1}}, user=V)
    assert srow(U)["value"] == '"u"' and srow(U)["deleted_at"] is None and srow(V)["deleted_at"] == NOW


# --- MCP definitions ------------------------------------------------------------------------------------------------------------

def test_an_mcp_definition_is_created_and_updated_field_by_field(db):
    ref = new_uuid7()
    assert one("mcp_servers", server(ref)) == {"ref": ref, "outcome": "accepted", "rev": 1}
    row = mrow(ref)
    assert (row["name"], row["url"], row["args"], row["enabled"], row["command"]) == ("Tools", "https://h/sse", "[]", 1, None)
    newer = {"uuid": ref, "fields": {"name": at("New", NOW + 2000), "enabled": at(False, NOW + 2000), "args": at(["-y"], NOW + 2000)}}
    mixed = {"uuid": ref, "fields": {"url": at("https://old/", NOW + 100), "command": at("node", NOW + 1500)}}
    assert one("mcp_servers", newer)["rev"] == 2
    assert one("mcp_servers", mixed)["rev"] == 3  # url lost to the earlier stamp, command (stamped with the creation time) is beaten by a later at
    row = mrow(ref)
    assert (row["name"], row["enabled"], row["args"], row["url"], row["command"]) == ("New", 0, '["-y"]', "https://h/sse", "node")
    assert [r["rev"] for r in log_rows("mcp_server")] == [1, 2, 3]


def test_the_device_id_lands_on_the_log_rows(db):
    ref = new_uuid7()
    one("mcp_servers", server(ref), device="dev-9")
    one("settings", setting(), device="dev-9")
    one("mcp_servers", {"uuid": ref, "delete": {"at": 1}}, device="dev-9")
    assert {r["origin_device_id"] for r in log_rows()} == {"dev-9"} and len(log_rows()) == 3


def test_a_delete_wins_over_a_newer_concurrent_edit_and_an_mcp_tombstone_is_final(db):
    ref = new_uuid7()
    one("mcp_servers", server(ref))
    assert one("mcp_servers", {"uuid": ref, "delete": {"at": 1}}) == {"ref": ref, "outcome": "tombstoned", "rev": 2}
    out = one("mcp_servers", server(ref, when=NOW + 10**6))
    assert out == {"ref": ref, "outcome": "ignored", "rev": 2, "reason": "entity_deleted"}
    assert mrow(ref)["deleted_at"] == NOW and mrow(ref)["name"] == "Tools"
    assert one("mcp_servers", {"uuid": new_uuid7(), "delete": {"at": 1}})["outcome"] == "tombstoned"


def test_mcp_items_that_are_invalid_are_rejected(db):
    cases = {
        "bad uuid": ({"uuid": "x", "fields": {}}, "invalid_request"),
        "uppercase uuid": ({"uuid": new_uuid7().upper(), "fields": {}}, "invalid_request"),
        "unknown field": (server(foo=1), "invalid_request"),
        "headers": (server(headers={"Authorization": "x"}), "invalid_request"),
        "api_key": (server(api_key="x"), "invalid_request"),
        "env": (server(env={"A": "b"}), "invalid_request"),
        "userinfo": (server(url="https://u:p@h/"), "invalid_request"),
        "query token": (server(url="https://h/?token=x"), "invalid_request"),
        "arg flag": (server(args=["--token=x"]), "invalid_request"),
        "command": (server(command="npx srv --api-key=x"), "invalid_request"),
        "wrong type": (server(args="x"), "invalid_request"),
        "enabled not bool": (server(enabled=1), "invalid_request"),
        "no name": ({"uuid": new_uuid7(), "fields": {"url": at("https://h/", NOW)}}, "invalid_request"),
        "neither url nor command": ({"uuid": new_uuid7(), "fields": {"name": at("n", NOW)}}, "invalid_request"),
        "empty fields": ({"uuid": new_uuid7(), "fields": {}}, "invalid_request"),
        "huge command": (server(command="a" * 2000), "field_too_large"),
        "too many args": (server(args=["a"] * 60), "field_too_large"),
        "stream across command and args": (server(command="npx srv --token", args=["zq-SECRET"]), "invalid_request"),
    }
    out = go({"mcp_servers": [item for item, _ in cases.values()]})["mcp_servers"]
    assert {name: r["code"] for name, r in zip(cases, out)} == {name: code for name, (_, code) in cases.items()}
    assert all(r["outcome"] == "rejected" for r in out)
    assert query("SELECT * FROM mcp_servers") == [] and log_rows() == []


def test_a_push_that_would_empty_both_url_and_command_is_rejected_and_the_row_kept(db):
    ref = new_uuid7()
    one("mcp_servers", server(ref))
    out = one("mcp_servers", {"uuid": ref, "fields": {"url": at(None, NOW + 5000)}})
    assert out == {"ref": ref, "outcome": "rejected", "code": "invalid_request"} and mrow(ref)["url"] == "https://h/sse"


def test_a_stored_poisoned_row_still_takes_an_unrelated_field_but_not_a_credential_pair(db):
    ref = new_uuid7()
    one("mcp_servers", server(ref))
    conn = make_connection()
    conn.execute("UPDATE mcp_servers SET url = 'https://u:p@h/', args = '[\"zq-SECRET-95\"]'")
    conn.commit()
    conn.close()
    assert one("mcp_servers", {"uuid": ref, "fields": {"enabled": at(False, NOW + 5000)}})["outcome"] == "accepted"
    assert mrow(ref)["enabled"] == 0
    out = one("mcp_servers", {"uuid": ref, "fields": {"command": at("npx srv --token", NOW + 6000)}})
    assert out["outcome"] == "rejected"
    assert one("mcp_servers", {"uuid": ref, "fields": {"command": at("npx srv", NOW + 6000), "args": at(["--password"], NOW + 6000)}})["outcome"] == "rejected"


def test_an_mcp_creation_over_the_cap_is_rejected_and_the_rest_of_the_push_applies(db):
    with patch("backend.config.USER_MCP_SERVERS_MAX", 1):
        out = go({"mcp_servers": [server(), server(), {"uuid": new_uuid7(), "delete": {"at": 1}}], "settings": [setting()]})
    assert [r["outcome"] for r in out["mcp_servers"]] == ["accepted", "rejected", "tombstoned"] and out["mcp_servers"][1]["code"] == "invalid_request"
    assert out["settings"][0]["outcome"] == "accepted"


def test_a_uuid_owned_by_another_user_is_uuid_conflict_and_the_rest_of_the_push_is_intact(db):
    taken = new_uuid7()
    one("mcp_servers", server(taken, ), user=V)
    mine = new_uuid7()
    out = go({"mcp_servers": [server(mine), server(taken), server()], "settings": [setting()]})
    assert [r["outcome"] for r in out["mcp_servers"]] == ["accepted", "rejected", "accepted"]
    assert out["mcp_servers"][1] == {"ref": taken, "outcome": "rejected", "code": "uuid_conflict"}
    assert mrow(taken, V)["name"] == "Tools" and query("SELECT COUNT(*) AS n FROM mcp_servers WHERE uuid = ?", (taken,))[0]["n"] == 1
    assert srow()["value"] == '"dark"'


def test_an_integrity_error_that_is_not_the_uuid_unique_violation_rolls_the_push_back(db):
    real = sync_log.now_ms
    chat = new_uuid7()
    original = entities.etx.write_fields

    def failing(c, desc, user_id, ref, fields, *a, **kw):
        c.execute("INSERT INTO mcp_servers (uuid, user_id, name) VALUES (?, ?, NULL)", (new_uuid7(), user_id))  # NOT NULL fails
        return original(c, desc, user_id, ref, fields, *a, **kw)

    with patch.object(entities.etx, "write_fields", failing), pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
        handle_push(U, None, push(block(chat, [msg()]), entities={"mcp_servers": [server()]}))
    assert query("SELECT * FROM chats") == [] and query("SELECT * FROM mcp_servers") == [] and real is not None


def test_a_failure_in_the_applier_rolls_back_the_chat_blocks_of_the_same_push(db):
    chat = new_uuid7()
    with patch.object(entities.etx, "write_guarded", side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
        handle_push(U, None, push(block(chat, [msg()]), entities={"settings": [setting()]}))
    assert query("SELECT * FROM chats WHERE uuid = ?", (chat,)) == [] and log_rows() == []


def test_chat_blocks_and_entity_items_apply_in_one_push(db):
    chat = new_uuid7()
    response, _ = handle_push(U, "dev-1", push(block(chat, [msg()]), entities={"settings": [setting()], "mcp_servers": [server()]}))
    assert response["results"][0]["outcome"] == "created"
    assert [len(response["entities"][k]) for k in ("settings", "mcp_servers")] == [1, 1]


def test_the_response_is_stored_and_replayed_under_the_push_id(db):
    body = push(entities={"settings": [setting()]})
    first, replayed = handle_push(U, None, body)
    second, again = handle_push(U, None, body)
    assert (replayed, again, first == second, len(log_rows())) == (False, True, True, 1)


def test_a_lone_surrogate_rejects_the_item_not_the_push(db):
    out = go({"mcp_servers": [server(name="\ud800"), server()], "settings": [setting(value="\ud800")]})
    assert [r["outcome"] for r in out["mcp_servers"]] == ["rejected", "accepted"] and out["mcp_servers"][0]["code"] == "invalid_request"
    assert out["settings"][0]["code"] == "invalid_request"


def test_a_stored_row_with_damaged_args_rejects_only_the_item_that_needs_them(db):
    ref = new_uuid7()
    one("mcp_servers", server(ref))
    conn = make_connection()
    conn.execute("UPDATE mcp_servers SET args = '[oops'")
    conn.commit()
    conn.close()
    out = go({"mcp_servers": [{"uuid": ref, "fields": {"command": at("node", NOW + 5000)}}], "settings": [setting()]})
    assert out["mcp_servers"][0] == {"ref": ref, "outcome": "rejected", "code": "invalid_request"} and out["settings"][0]["outcome"] == "accepted"
    assert one("mcp_servers", {"uuid": ref, "fields": {"enabled": at(False, NOW + 6000)}})["outcome"] == "accepted"


def test_a_stored_row_with_a_damaged_field_ts_rejects_the_item_not_the_push(db):
    ref = new_uuid7()
    one("mcp_servers", server(ref))
    conn = make_connection()
    conn.execute("UPDATE mcp_servers SET field_ts = '[1]'")
    conn.commit()
    conn.close()
    out = go({"mcp_servers": [{"uuid": ref, "fields": {"name": at("x", NOW + 9000)}}], "settings": [setting()]})
    assert out["mcp_servers"][0] == {"ref": ref, "outcome": "rejected", "code": "invalid_request"} and out["settings"][0]["outcome"] == "accepted"


def test_a_before_write_hook_may_answer_the_item(db):
    answered = {}

    def hook(c, user_id, ref, row):
        answered["row"] = row
        return {"ref": ref, "outcome": "ignored", "reason": "name_conflict"}

    spec = entities.EntitySpec("mcp_servers", "mcp_server", "uuid", entities.SPECS[1].fields, required=("name",),
                               validate_row=entities.SPECS[1].validate_row, before_write=hook)
    ref = new_uuid7()
    with patch.dict(push_module.ENTITY_APPLIERS, {"mcp_servers": entities.make_applier(spec)}):
        out = one("mcp_servers", server(ref))
    assert out == {"ref": ref, "outcome": "ignored", "reason": "name_conflict"} and answered["row"]["name"] == "Tools"
    assert query("SELECT * FROM mcp_servers") == []


# --- skills, personas and memories ------------------------------------------------------------------------------------------------

def item(ref=None, when=NOW + 1000, **fields):
    return {"uuid": ref or new_uuid7(), "fields": {name: at(v, when) for name, v in fields.items()}}


def skill_item(ref=None, when=NOW + 1000, **fields):
    return item(ref, when, **{"name": "code-review", "description": "Reviews code", "instructions": "Be kind.", **fields})


def persona_item(ref=None, when=NOW + 1000, **fields):
    return item(ref, when, **{"name": "Aria", "content": "You are Aria.", **fields})


def memory_item(ref=None, when=NOW + 1000, **fields):
    return item(ref, when, **{"content": "Likes tea", "tag": "food", **fields})


def trow(table, ref, user=U):
    return query(f"SELECT * FROM {table} WHERE user_id = ? AND uuid = ?", (user, ref))[0]


def test_the_new_specs_equal_the_wire_and_the_synced_columns():
    for spec in entities.SPECS:
        if spec.entity not in ("skill", "persona", "memory"):
            continue
        wire_names = {name for name, _, _ in wire.WIRE_COLUMNS[spec.entity]}
        assert set(spec.fields) <= wire_names
        assert {col for col, _ in spec.fields.values()} == set(sync_log.SYNCED_COLUMNS[spec.entity]) == set(TABLES[spec.entity].columns)
        assert set(spec.required) <= set(spec.fields)


def test_every_spec_list_is_an_envelope_list():
    assert {spec.list_name for spec in entities.SPECS} <= set(push_module.ENTITY_LISTS)


@pytest.mark.parametrize("list_name,make,table", [("skills", skill_item, "skills"), ("personas", persona_item, "personas"),
                                                  ("memories", memory_item, "memories")])
def test_create_update_and_delete_of_each_entity(db, list_name, make, table):
    ref = new_uuid7()
    assert one(list_name, make(ref)) == {"ref": ref, "outcome": "accepted", "rev": 1}
    row = trow(table, ref)
    assert (row["id"], row["rev"], row["timestamp"]) == (ref, 1, (NOW) / 1000)
    column = {"skills": "description", "personas": "content", "memories": "content"}[list_name]
    assert one(list_name, item(ref, NOW + 2000, **{column: "new"}))["rev"] == 2 and trow(table, ref)[column] == "new"
    assert one(list_name, item(ref, NOW + 500, **{column: "older"}))["rev"] == 2 and trow(table, ref)[column] == "new"  # older loses
    assert one(list_name, item(ref, NOW + 2000, **{column: "tie"}))["rev"] == 2 and trow(table, ref)[column] == "new"  # a tie keeps the server
    assert one(list_name, {"uuid": ref, "delete": {"at": 1}}) == {"ref": ref, "outcome": "tombstoned", "rev": 3}
    assert trow(table, ref)["deleted_at"] == NOW
    assert one(list_name, {"uuid": ref, "delete": {"at": NOW + 99}}) == {"ref": ref, "outcome": "tombstoned", "rev": 3}
    assert one(list_name, {"uuid": new_uuid7(), "delete": {"at": 1}})["outcome"] == "tombstoned"
    assert [r["rev"] for r in log_rows(table[:-1] if table != "memories" else "memory", ref)] == [1, 2, 3]


@pytest.mark.parametrize("list_name,make,table", [("skills", skill_item, "skills"), ("personas", persona_item, "personas"),
                                                  ("memories", memory_item, "memories")])
def test_a_tombstone_is_terminal_and_replays_change_nothing(db, list_name, make, table):
    ref = new_uuid7()
    body = make(ref)
    one(list_name, body)
    before = (query(f"SELECT * FROM {table}"), len(log_rows()))
    assert one(list_name, body)["rev"] == 1 and (query(f"SELECT * FROM {table}"), len(log_rows())) == before  # a replay
    one(list_name, {"uuid": ref, "delete": {"at": 1}})
    out = one(list_name, make(ref, NOW + 9999))
    assert out == {"ref": ref, "outcome": "ignored", "rev": 2, "reason": "entity_deleted"}
    assert trow(table, ref)["deleted_at"] == NOW


def test_two_fields_in_one_item_where_one_wins_and_one_loses(db):
    ref = new_uuid7()
    one("skills", skill_item(ref, NOW + 1000))
    mixed = {"uuid": ref, "fields": {"description": at("won", NOW + 2000), "instructions": at("lost", NOW + 500)}}
    assert one("skills", mixed)["rev"] == 2
    row = trow("skills", ref)
    assert (row["description"], row["instructions"]) == ("won", "Be kind.")


def test_a_future_at_is_clamped_for_a_memory(db):
    ref = new_uuid7()
    one("memories", memory_item(ref, NOW + 10**12))
    assert json.loads(trow("memories", ref)["field_ts"]) == {"content": NOW + 300000, "tag": NOW + 300000}


def test_a_device_edit_loses_to_a_newer_web_edit_and_wins_over_an_older_one(db):
    ref = new_uuid7()
    one("memories", memory_item(ref, NOW + 1000))
    conn = make_connection()  # a web edit: a changed value, stamped by the web path
    conn.execute("UPDATE memories SET tag = 'web', rev = rev + 1, field_ts = ? WHERE uuid = ?", (json.dumps({"content": NOW + 1000, "tag": NOW + 5000}), ref))
    conn.commit()
    conn.close()
    assert one("memories", item(ref, NOW + 4000, tag="device"))["rev"] == 2 and trow("memories", ref)["tag"] == "web"
    assert one("memories", item(ref, NOW + 6000, tag="device"))["rev"] == 3 and trow("memories", ref)["tag"] == "device"


BAD = [
    ("skills", {"uuid": "not-a-uuid", "fields": {}}, "invalid_request"),
    ("skills", {"fields": {}}, "invalid_request"),
    ("skills", {**skill_item(), "delete": {"at": 1}}, "invalid_request"),
    ("skills", {"uuid": new_uuid7(), "fields": {"bundle": at("x", NOW)}}, "invalid_request"),
    ("skills", {"uuid": new_uuid7(), "fields": {"files": at(["a"], NOW)}}, "invalid_request"),
    ("skills", skill_item(name="my skill"), "invalid_request"),
    ("skills", skill_item(name="a/b"), "invalid_request"),
    ("skills", skill_item(name=5), "invalid_request"),
    ("skills", skill_item(description=" "), "invalid_request"),
    ("skills", {"uuid": new_uuid7(), "fields": {"name": at("only-name", NOW)}}, "invalid_request"),  # a create misses the description
    ("skills", skill_item(instructions="x" * 262145), "field_too_large"),
    ("skills", skill_item(name="n" * 201), "field_too_large"),
    ("personas", persona_item(is_default=2), "invalid_request"),
    ("personas", persona_item(research_mode="1"), "invalid_request"),
    ("personas", {"uuid": new_uuid7(), "fields": {"name": at("Only", NOW)}}, "invalid_request"),
    ("memories", memory_item(tag=""), "invalid_request"),
    ("memories", {"uuid": new_uuid7(), "fields": {"content": at("c", NOW)}}, "invalid_request"),
    ("memories", memory_item(content="é" * 131073), "field_too_large"),
]


@pytest.mark.parametrize("list_name,body,code", BAD)
def test_an_invalid_item_is_rejected_with_nothing_written_and_the_others_apply(db, list_name, body, code):
    good = memory_item()
    out = go({list_name: [body], "memories": [good]} if list_name != "memories" else {"memories": [body, good]})
    result = out[list_name][0]
    assert result["outcome"] == "rejected" and result["code"] == code
    assert out["memories"][-1]["outcome"] == "accepted"
    assert query("SELECT COUNT(*) AS n FROM skills")[0]["n"] == 0 and query("SELECT COUNT(*) AS n FROM personas")[0]["n"] == 0
    assert query("SELECT COUNT(*) AS n FROM memories")[0]["n"] == 1


def test_a_stored_legacy_row_still_accepts_a_push_of_an_unrelated_field(db):
    ref, skill_ref = new_uuid7(), new_uuid7()
    conn = make_connection()
    conn.execute("INSERT INTO memories (id, content, tag, timestamp, user_id, uuid) VALUES (?, 'c', '', 1.0, ?, ?)", (ref, U, ref))
    conn.execute("INSERT INTO skills (id, name, description, instructions, timestamp, user_id, uuid) VALUES ('s1', 'my skill', 'd', 'i', 1.0, ?, ?)", (U, skill_ref))
    conn.commit()
    conn.close()
    assert one("memories", item(ref, NOW, content="new"))["outcome"] == "accepted"
    assert trow("memories", ref)["tag"] == "" and trow("memories", ref)["content"] == "new"
    assert one("skills", item(skill_ref, NOW, description="d2"))["outcome"] == "accepted"
    assert trow("skills", skill_ref)["name"] == "my skill"


def test_a_legacy_row_of_the_same_user_is_updated_not_duplicated(db):
    conn = make_connection()
    conn.execute("INSERT INTO skills (id, name, description, instructions, timestamp, user_id) VALUES ('legacy-id', 'old', 'd', 'i', 1.0, ?)", (U,))
    conn.commit()
    conn.close()
    ref = query("SELECT uuid FROM skills WHERE id = 'legacy-id'")[0]["uuid"]
    assert ref is not None
    assert one("skills", item(ref, NOW, name="renamed"))["outcome"] == "accepted"
    rows = query("SELECT id, name FROM skills")
    assert rows == [{"id": "legacy-id", "name": "renamed"}]


def test_a_skill_name_clash_is_ignored_and_the_rest_of_the_push_applies(db):
    one("skills", skill_item())
    clash, fine = skill_item(), skill_item(name="other")
    out = go({"skills": [clash, fine]})["skills"]
    assert out[0] == {"ref": clash["uuid"], "outcome": "ignored", "reason": "name_conflict"}
    assert out[1]["outcome"] == "accepted"
    assert query("SELECT COUNT(*) AS n FROM skills WHERE uuid = ?", (clash["uuid"],))[0]["n"] == 0
    assert len(log_rows("skill")) == 2


def test_renaming_a_skill_into_a_taken_name_is_ignored_with_the_stored_rev(db):
    a, b = new_uuid7(), new_uuid7()
    one("skills", skill_item(a))
    one("skills", skill_item(b, name="second"))
    out = one("skills", item(b, NOW + 5000, name="code-review"))
    assert out == {"ref": b, "outcome": "ignored", "rev": 1, "reason": "name_conflict"}
    assert trow("skills", b)["name"] == "second" and trow("skills", b)["rev"] == 1
    assert one("skills", item(b, NOW + 5000, description="d2"))["rev"] == 2


def test_a_skill_name_is_free_again_after_a_tombstone_and_case_variants_are_distinct(db):
    a = new_uuid7()
    one("skills", skill_item(a))
    assert one("skills", skill_item(name="Code-Review"))["outcome"] == "accepted"
    one("skills", {"uuid": a, "delete": {"at": 1}})
    assert one("skills", skill_item())["outcome"] == "accepted"


def test_skill_names_are_per_user(db):
    one("skills", skill_item())
    assert one("skills", skill_item(), user=V)["outcome"] == "accepted"


def test_persona_names_clash_folded_but_a_case_only_rename_of_its_own_is_accepted(db):
    a = new_uuid7()
    one("personas", persona_item(a))
    for variant in ("aria", "ARIA", " Aria "):
        out = one("personas", persona_item(name=variant))
        assert out["outcome"] == "ignored" and out["reason"] == "name_conflict", variant
    assert one("personas", item(a, NOW + 5000, name="ARIA"))["outcome"] == "accepted" and trow("personas", a)["name"] == "ARIA"
    assert one("personas", persona_item(), user=V)["outcome"] == "accepted"
    one("personas", {"uuid": a, "delete": {"at": 1}})
    assert one("personas", persona_item(name="aria"))["outcome"] == "accepted"


def test_a_pushed_default_clears_the_other_default_in_the_same_push_and_logs_both(db):
    a, b = new_uuid7(), new_uuid7()
    one("personas", persona_item(a, is_default=True), device="dev-1")
    out = one("personas", persona_item(b, name="Bo", is_default=True), device="dev-2")
    assert out["outcome"] == "accepted"
    assert (trow("personas", a)["is_default"], trow("personas", a)["rev"], trow("personas", b)["is_default"]) == (0, 2, 1)
    assert [r["origin_device_id"] for r in log_rows("persona", a)] == ["dev-1", "dev-2"]
    # the cleared persona's older device value for the flag now loses
    assert one("personas", item(a, NOW + 500, is_default=True))["rev"] == 2 and trow("personas", a)["is_default"] == 0


def test_a_default_that_is_rejected_ignored_or_a_uuid_conflict_leaves_the_current_default(db):
    current, taken = new_uuid7(), new_uuid7()
    one("personas", persona_item(current, is_default=True))
    one("personas", persona_item(taken, name="Taken"), user=V)
    # ignored (name clash), rejected (invalid flag next to a good default), uuid conflict (another user's uuid)
    assert one("personas", persona_item(name="aria", is_default=True))["reason"] == "name_conflict"
    assert one("personas", persona_item(name="Zed", is_default=True, git_mode=7))["code"] == "invalid_request"
    assert one("personas", persona_item(taken, name="Mine", is_default=True))["code"] == "uuid_conflict"
    assert trow("personas", current)["is_default"] == 1 and trow("personas", current)["rev"] == 1
    assert trow("personas", taken, V)["name"] == "Taken"


def test_an_older_default_loses_and_clears_nothing(db):
    a, b = new_uuid7(), new_uuid7()
    one("personas", persona_item(a, is_default=True))
    one("personas", persona_item(b, name="Bo", when=NOW + 5000))
    one("personas", item(b, NOW + 100, is_default=True))  # older than b's stamp: loses
    assert (trow("personas", a)["is_default"], trow("personas", b)["is_default"]) == (1, 0)


def test_persona_flags_are_independent_and_git_mode_syncs(db):
    ref = new_uuid7()
    one("personas", persona_item(ref, research_mode=True, file_system_mode=True, browsing_mode=1, git_mode=True, code_execution_mode=False))
    row = trow("personas", ref)
    assert [row[k] for k in ("research_mode", "file_system_mode", "browsing_mode", "git_mode", "code_execution_mode")] == [1, 1, 1, 1, 0]


def test_persona_defaults_for_omitted_fields(db):
    ref = new_uuid7()
    one("personas", persona_item(ref))
    row = trow("personas", ref)
    assert [row[k] for k in ("is_default", "research_mode", "file_system_mode", "browsing_mode", "git_mode", "code_execution_mode")] == [0, 0, 0, 0, 0, 1]


def test_a_uuid_owned_by_another_user_is_a_uuid_conflict_and_leaves_their_row(db):
    for list_name, make, table, column in (("skills", skill_item, "skills", "name"), ("personas", persona_item, "personas", "name"),
                                           ("memories", memory_item, "memories", "tag")):
        ref = new_uuid7()
        one(list_name, make(ref), user=V)
        out = one(list_name, make(ref, NOW + 5000, **{column: "mine"}))
        assert out == {"ref": ref, "outcome": "rejected", "code": "uuid_conflict"}, list_name
        assert trow(table, ref, V)[column] != "mine"
        assert query(f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?", (U,))[0]["n"] == 0


def test_a_failure_in_an_applier_rolls_back_the_chat_blocks_of_the_same_push(db):
    chat = new_uuid7()
    boom = RuntimeError("boom")
    with patch("backend.sync.entities.etx.write_guarded", side_effect=boom), pytest.raises(RuntimeError):
        handle_push(U, None, push(block(chat, [msg()]), entities={"memories": [memory_item()]}))
    assert query("SELECT * FROM chats") == [] and query("SELECT * FROM memories") == []


def test_a_non_uuid_integrity_error_propagates_and_rolls_the_push_back(db):
    with patch("backend.sync.entities.etx.write_guarded", side_effect=sqlite3.IntegrityError("NOT NULL constraint failed: memories.content")):
        with pytest.raises(sqlite3.IntegrityError):
            go({"memories": [memory_item()]})
    assert query("SELECT * FROM memories") == []


def test_the_device_id_lands_on_the_log_rows_of_the_new_entities(db):
    one("skills", skill_item(), device="dev-3")
    one("memories", memory_item(), device="dev-3")
    assert {r["origin_device_id"] for r in log_rows("skill") + log_rows("memory")} == {"dev-3"}


def test_a_skill_over_the_configured_limits_is_too_large_and_the_limit_is_configuration(db):
    with patch("backend.config.USER_CONTENT_TEXT_MAX_BYTES", 5), patch("backend.config.USER_CONTENT_NAME_MAX_CHARS", 3):
        assert one("skills", skill_item(name="abcd"))["code"] == "field_too_large"
        assert one("skills", skill_item(name="abc", description="12345", instructions=""))["outcome"] == "accepted"
        assert one("skills", skill_item(name="abd", description="123456"))["code"] == "field_too_large"


def test_settings_and_mcp_applier_behaviour_is_unchanged_next_to_the_new_ones(db):
    out = go({"settings": [setting()], "skills": [skill_item()], "mcp_servers": [server()], "memories": [memory_item()]})
    assert {k: v[0]["outcome"] for k, v in out.items()} == {"settings": "accepted", "skills": "accepted", "mcp_servers": "accepted", "memories": "accepted"}


def test_a_damaged_sibling_stamp_rejects_the_default_item_and_the_rest_of_the_push_applies(db):
    sibling = new_uuid7()
    one("personas", persona_item(sibling, is_default=True))
    conn = make_connection()
    conn.execute("UPDATE personas SET field_ts = '[1]' WHERE uuid = ?", (sibling,))
    conn.commit()
    conn.close()
    out = go({"personas": [persona_item(name="Bo", is_default=True)], "memories": [memory_item()]})
    assert out["personas"][0]["outcome"] == "rejected" and out["personas"][0]["code"] == "invalid_request"
    assert out["memories"][0]["outcome"] == "accepted"
    assert trow("personas", sibling)["is_default"] == 1
