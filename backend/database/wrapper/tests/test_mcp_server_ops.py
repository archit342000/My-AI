import json
import threading
from unittest.mock import patch

import pytest

from backend.database.uuid7 import is_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query
from backend.user_data.validators import UserDataError

U, V = "user-u", "user-v"


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def make(db, user=U, **kw):
    return db.create_mcp_server(user, {"name": "Tools", "url": "https://h/sse", **kw})


def reason(call):
    with pytest.raises(UserDataError) as e:
        call()
    return e.value.reason


def test_create_read_update_delete_round_trip_with_log_rows(db):
    made = make(db)
    assert is_uuid7(made["uuid"])
    assert made == {"uuid": made["uuid"], "name": "Tools", "url": "https://h/sse", "command": None, "args": "[]", "enabled": 1}
    assert db.list_mcp_servers(U) == [made] and db.get_mcp_server(U, made["uuid"]) == made
    updated = db.update_mcp_server(U, made["uuid"], {"name": "Renamed", "args": ["-y"], "enabled": False})
    assert updated["name"] == "Renamed" and updated["args"] == '["-y"]' and updated["enabled"] == 0
    assert db.delete_mcp_server(U, made["uuid"]) is True
    assert db.list_mcp_servers(U) == [] and db.get_mcp_server(U, made["uuid"]) is None
    assert [r["rev"] for r in log_rows("mcp_server", made["uuid"])] == [1, 2, 3]


def test_the_list_keeps_creation_order_and_excludes_tombstones(db):
    make(db, name="a")
    b = make(db, name="b")
    make(db, name="c")
    db.delete_mcp_server(U, b["uuid"])
    assert [s["name"] for s in db.list_mcp_servers(U)] == ["a", "c"]


def test_create_validates_every_field_and_the_row(db):
    assert reason(lambda: db.create_mcp_server(U, {"url": "https://h/"})) == "invalid"  # no name
    assert reason(lambda: db.create_mcp_server(U, {"name": "n"})) == "invalid"  # neither url nor command
    assert reason(lambda: db.create_mcp_server(U, {"name": "n", "headers": {}})) == "credential"
    assert reason(lambda: db.create_mcp_server(U, {"name": "n", "url": "https://u:p@h/"})) == "credential"
    assert reason(lambda: db.create_mcp_server(U, {"name": "n", "foo": 1})) == "unknown_field"
    assert reason(lambda: db.create_mcp_server(U, {"name": "n", "command": "npx srv --token", "args": ["zq-SECRET"]})) == "credential"
    assert reason(lambda: db.create_mcp_server(U, {"name": "n", "command": "npx srv", "args": ["--token abc"]})) == "credential"
    assert query("SELECT * FROM mcp_servers") == [] and log_rows() == []
    assert make(db, name="both", command="node")["command"] == "node"  # both url and command allowed
    assert db.create_mcp_server(U, {"name": "cmd", "command": "node"})["url"] is None


def test_update_cannot_empty_both_url_and_command_and_leaves_row_and_log_unchanged(db):
    made = make(db)
    before = query("SELECT * FROM mcp_servers")
    assert reason(lambda: db.update_mcp_server(U, made["uuid"], {"url": None})) == "invalid"
    assert query("SELECT * FROM mcp_servers") == before and len(log_rows("mcp_server")) == 1


def test_update_checks_the_merged_command_and_args_together(db):
    made = db.create_mcp_server(U, {"name": "n", "command": "npx srv", "args": ["zq-ok"]})
    assert reason(lambda: db.update_mcp_server(U, made["uuid"], {"command": "npx srv --token"})) == "credential"
    assert reason(lambda: db.update_mcp_server(U, made["uuid"], {"args": ["--password", "x"]})) == "credential"
    assert db.update_mcp_server(U, made["uuid"], {"enabled": False})["enabled"] == 0


def test_a_stored_row_that_predates_the_rules_still_accepts_an_unrelated_edit(db):
    made = make(db)
    conn = __import__("backend.database.db_layer", fromlist=["x"]).make_connection()
    conn.execute("UPDATE mcp_servers SET url = 'https://u:p@h/', command = 'npx --token', args = '[\"x\"]'")
    conn.commit()
    conn.close()
    assert db.update_mcp_server(U, made["uuid"], {"enabled": False})["enabled"] == 0
    assert reason(lambda: db.update_mcp_server(U, made["uuid"], {"args": ["y"]})) == "credential"


def test_a_foreign_or_deleted_uuid_is_none_or_false(db):
    made = make(db)
    assert db.update_mcp_server(V, made["uuid"], {"name": "x"}) is None
    assert db.delete_mcp_server(V, made["uuid"]) is False and db.get_mcp_server(V, made["uuid"]) is None
    assert db.list_mcp_servers(V) == []
    db.delete_mcp_server(U, made["uuid"])
    assert db.update_mcp_server(U, made["uuid"], {"name": "x"}) is None
    assert db.delete_mcp_server(U, made["uuid"]) is False
    assert db.get_mcp_server(U, "nope") is None


def test_the_cap_refuses_a_create_but_allows_update_and_delete(db):
    with patch("backend.config.USER_MCP_SERVERS_MAX", 2):
        a, b = make(db, name="a"), make(db, name="b")
        assert reason(lambda: make(db, name="c")) == "limit"
        assert db.update_mcp_server(U, a["uuid"], {"name": "a2"})["name"] == "a2"
        assert make(db, user=V, name="v")["name"] == "v"
        assert db.delete_mcp_server(U, b["uuid"]) is True
        assert make(db, name="c")["name"] == "c"


def test_a_user_id_is_required(db):
    for call in (lambda: db.list_mcp_servers(""), lambda: db.get_mcp_server(None, "x"), lambda: db.create_mcp_server("", {}),
                 lambda: db.update_mcp_server("", "x", {}), lambda: db.delete_mcp_server("", "x")):
        with pytest.raises(ValueError):
            call()


def test_two_threads_updating_different_fields_both_land(db):
    made = make(db)
    barrier = threading.Barrier(2)
    errors = []

    def work(fields):
        try:
            barrier.wait()
            db.update_mcp_server(U, made["uuid"], fields)
        except Exception as e:  # pragma: no cover - reported by the assertion below
            errors.append(e)

    threads = [threading.Thread(target=work, args=(f,)) for f in ({"name": "N"}, {"enabled": False})]
    [t.start() for t in threads]
    [t.join() for t in threads]
    row = db.get_mcp_server(U, made["uuid"])
    assert errors == [] and (row["name"], row["enabled"]) == ("N", 0)
    assert query("SELECT rev FROM mcp_servers")[0]["rev"] == 3


def test_web_edits_stamp_every_written_field_and_the_device_id_is_recorded(db):
    made = db.create_mcp_server(U, {"name": "n", "url": "https://h/"}, origin_device_id="dev-1")
    db.update_mcp_server(U, made["uuid"], {"command": "node"}, origin_device_id="dev-2")
    stamps = json.loads(query("SELECT field_ts FROM mcp_servers")[0]["field_ts"])
    assert set(stamps) == {"name", "url", "args", "enabled", "command"}
    assert [r["origin_device_id"] for r in log_rows("mcp_server")] == ["dev-1", "dev-2"]


def test_a_row_with_damaged_args_is_refused_on_a_command_edit_and_takes_an_unrelated_one(db):
    made = make(db)
    conn = __import__("backend.database.db_layer", fromlist=["x"]).make_connection()
    conn.execute("UPDATE mcp_servers SET args = '[oops'")
    conn.commit()
    conn.close()
    assert reason(lambda: db.update_mcp_server(U, made["uuid"], {"command": "node"})) == "invalid"
    assert db.update_mcp_server(U, made["uuid"], {"enabled": False})["enabled"] == 0
