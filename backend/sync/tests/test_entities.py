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
    assert set(entities.ENTITY_APPLIERS) == {spec.list_name for spec in entities.SPECS} == {"settings", "mcp_servers"}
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


def test_skills_personas_and_memories_are_still_not_supported(db):
    out = go({"skills": [{"uuid": new_uuid7(), "fields": {}}], "personas": [{"uuid": "p"}], "memories": [{"uuid": "m"}]})
    assert {k: v[0]["reason"] for k, v in out.items()} == {"skills": "not_supported", "personas": "not_supported", "memories": "not_supported"}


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
