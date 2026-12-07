"""Tests for the sync router: `GET /api/sync/pull` end to end on a real temporary database (data made through the real wrappers)."""
from unittest.mock import patch

import pytest
from flask import Flask

from backend.database.wrapper.tests.sync_helpers import migrated_db, row
from backend.database.wrapper.tests.sync_pull_helpers import put_mcp, put_setting, write
from backend.sync import sync_bp

A = {"id": "user-a", "email": "a@x.io", "role": "user"}
B = {"id": "user-b", "email": "b@x.io", "role": "user"}


@pytest.fixture
def db():
    with migrated_db() as wrapper, patch("backend.sync.pull.db", wrapper):
        yield wrapper


@pytest.fixture
def app(login_as):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(sync_bp, url_prefix="/api/sync")
    login_as(flask_app, A)
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


def pull(client, **args):
    return client.get("/api/sync/pull", query_string=args)


def uuid_of(table, key):
    return row(table, key)["uuid"]


def pull_all(client, limit=None, cursor=None):
    """Pull pages until `has_more` is false; returns (pages, last response body)."""
    pages = []
    while True:
        args = {"cursor": cursor} if cursor else {}
        if limit:
            args["limit"] = limit
        body = pull(client, **args).get_json()
        pages.append(body)
        cursor = body["next_cursor"]
        if not body["has_more"]:
            return pages


def seed_everything(db, user=A["id"]):
    db.ensure_chat_exists("c1", user)
    db.add_message("c1", "user", "hello")
    db.add_message("c1", "assistant", "hi", parent_id=row("messages", 1)["id"])
    db.add_skill("s1", "live skill", "d", "i", user)
    db.add_skill("s2", "dead skill", "d", "i", user)
    db.delete_skill("s2", user)
    db.create_persona("persona", "content", user)
    db.add_preference("tea", "food", user)
    put_setting(user, "theme", "dark")
    put_setting(user, "old", 1, rev=2, deleted_at=1765000000000)
    put_mcp(user, "live")
    put_mcp(user, "dead", rev=2, deleted_at=1765000000000)


def test_a_pull_from_the_start_returns_every_entity_with_tombstones_and_a_second_pull_is_empty(db, client):
    seed_everything(db)
    body = pull(client).get_json()
    changes = body["changes"]
    assert {c["entity"] for c in changes} == {"chat", "message", "skill", "persona", "memory", "setting", "mcp_server"}
    assert [c["entity"] for c in changes][:1] == ["chat"]
    by_name = {c.get("name"): c for c in changes if c["entity"] in ("skill", "mcp_server")}
    assert by_name["dead skill"]["deleted_at"] is not None and by_name["live skill"]["deleted_at"] is None
    assert by_name["dead"]["deleted_at"] is not None and by_name["live"]["args"] == ["--flag"]
    settings = {c["key"]: c for c in changes if c["entity"] == "setting"}
    assert settings["theme"]["value"] == "dark" and settings["old"]["deleted_at"] == 1765000000000
    messages = [c for c in changes if c["entity"] == "message"]
    assert [m["ord"] for m in messages] == [1, 2] and messages[1]["parent_uuid"] == messages[0]["uuid"]
    assert body["has_more"] is False and isinstance(body["server_time"], int)
    assert isinstance(body["next_cursor"], str) and "." in body["next_cursor"]
    again = pull(client, cursor=body["next_cursor"]).get_json()
    assert again["changes"] == [] and again["next_cursor"] == body["next_cursor"] and again["has_more"] is False


def test_a_chat_tombstone_and_its_message_tombstones_are_pulled(db, client):
    db.ensure_chat_exists("c1", A["id"])
    db.add_message("c1", "user", "hello")
    first = pull(client).get_json()
    db.delete_chat("c1")
    after = pull(client, cursor=first["next_cursor"]).get_json()
    entities = {c["entity"]: c for c in after["changes"]}
    assert entities["chat"]["deleted_at"] is not None and entities["message"]["deleted_at"] is not None
    assert entities["message"]["content"] == "" and entities["chat"]["rev"] == 2


def test_another_users_data_is_never_returned(db, client, login_as, app):
    seed_everything(db, A["id"])
    db.ensure_chat_exists("cb", B["id"])
    db.add_message("cb", "user", "bob's secret")
    db.add_skill("sb", "bob skill", "d", "i", B["id"])
    put_setting(B["id"], "bobkey", "bobvalue")
    put_mcp(B["id"], "bob mcp")
    mine = pull(client).get_json()
    assert "bob" not in str(mine).lower()
    login_as(app, B)
    theirs = pull(client).get_json()
    assert {c.get("name") or c.get("key") or c.get("title") for c in theirs["changes"]} >= {"bob skill", "bobkey", "bob mcp"}
    assert "live skill" not in str(theirs) and "hello" not in str(theirs)
    for change in theirs["changes"]:
        assert change["uuid" if change["entity"] != "setting" else "key"] not in {c.get("uuid") for c in mine["changes"]}


def test_another_users_cursor_returns_only_the_callers_rows_after_it(db, client, login_as, app):
    db.add_skill("sa", "a", "d", "i", A["id"])
    db.add_skill("sb", "b", "d", "i", B["id"])
    b_cursor = pull(client).get_json()["next_cursor"]  # A's cursor
    login_as(app, B)
    # B using A's cursor gets B's rows after that seq only (the check is the log's, not bound to a user)
    body = pull(client, cursor=b_cursor).get_json()
    assert [c["name"] for c in body["changes"]] == ["b"]
    assert pull(client, cursor="2.00000000").status_code == 409


def test_paging_delivers_every_change_and_applying_pages_in_order_reproduces_the_state(db, client):
    seed_everything(db)
    pages = pull_all(client, limit="2")
    # 11 newest log rows (1 chat, 2 messages, 2 skills, persona, memory, 2 settings, 2 MCP servers) at 2 per page
    assert len(pages) == 6 and [p["has_more"] for p in pages] == [True] * 5 + [False]
    seen = {}
    counts = {}
    for page in pages:
        for change in page["changes"]:
            ident = (change["entity"], change.get("uuid") or change["key"])
            if change["rev"] > seen.get(ident, 0):
                seen[ident] = change["rev"]
            counts[(ident, change["rev"])] = counts.get((ident, change["rev"]), 0) + 1
    full = pull(client).get_json()["changes"]
    assert seen == {(c["entity"], c.get("uuid") or c["key"]): c["rev"] for c in full}
    for (ident, _), n in counts.items():
        assert n == 1 or ident[0] == "chat"


def test_a_row_edited_after_it_was_delivered_arrives_again_with_the_newer_rev(db, client):
    db.add_skill("s1", "one", "d", "i", A["id"])
    db.add_skill("s2", "two", "d", "i", A["id"])
    db.add_skill("s3", "three", "d", "i", A["id"])
    first = pull(client, limit="2").get_json()
    assert [c["name"] for c in first["changes"]] == ["one", "two"]
    db.add_skill("s1", "one edited", "d", "i", A["id"])
    rest = pull_all(client, limit="2", cursor=first["next_cursor"])
    delivered = [c for page in rest for c in page["changes"]]
    assert [(c["name"], c["rev"]) for c in delivered] == [("three", 1), ("one edited", 2)]


def test_a_row_edited_before_it_was_delivered_arrives_once_with_the_newer_rev(db, client):
    db.add_skill("s1", "one", "d", "i", A["id"])
    db.add_skill("s1", "edited", "d", "i", A["id"])
    delivered = [c for page in pull_all(client, limit="1") for c in page["changes"]]
    assert [(c["name"], c["rev"]) for c in delivered] == [("edited", 2)]


def test_a_page_of_messages_is_self_contained_with_its_chat_first(db, client):
    db.ensure_chat_exists("c1", A["id"])
    db.add_message("c1", "user", "q")
    db.add_message("c1", "assistant", "a")
    db.update_chat("c1", title="Renamed")
    first = pull(client, limit="2").get_json()
    assert [c["entity"] for c in first["changes"]] == ["chat", "message", "message"]
    assert first["changes"][0]["title"] == "Renamed" and first["has_more"] is True
    second = pull(client, cursor=first["next_cursor"]).get_json()
    assert [c["entity"] for c in second["changes"]] == ["chat"] and second["changes"][0]["rev"] == first["changes"][0]["rev"]


def test_a_live_temporary_chat_is_absent_and_appears_when_saved(db, client):
    db.ensure_chat_exists("t1", A["id"])
    db.mark_chat_temporary("t1")
    db.add_message("t1", "user", "draft")
    assert pull(client).get_json()["changes"] == []
    db.update_chat("t1", is_temporary=0)
    entities = [c["entity"] for c in pull(client).get_json()["changes"]]
    assert entities == ["chat", "message"]


def test_a_deleted_temporary_chat_is_pulled_as_a_tombstone(db, client):
    db.ensure_chat_exists("t1", A["id"])
    db.mark_chat_temporary("t1")
    db.delete_chat("t1")
    changes = pull(client).get_json()["changes"]
    assert [(c["entity"], c["deleted_at"] is not None) for c in changes] == [("chat", True)]


def test_a_purged_row_is_a_stub(db, client):
    db.add_skill("s1", "one", "d", "i", A["id"])
    uid = uuid_of("skills", "s1")
    write("DELETE FROM skills WHERE id = 's1'")
    change = pull(client).get_json()["changes"][0]
    assert change["uuid"] == uid and change["purged"] is True and change["rev"] == 2 and change["deleted_at"] is not None


@pytest.mark.parametrize("args", [{"cursor": "abc"}, {"cursor": "57"}, {"limit": "x"}, {"limit": "0"}, {"limit": "-1"}, {"limit": ""}])
def test_malformed_input_is_400_invalid_request(db, client, args):
    response = pull(client, **args)
    assert response.status_code == 400 and response.get_json()["code"] == "invalid_request" and response.get_json()["error"]


def test_limit_is_clamped_to_the_maximum(db, client):
    for n in range(3):
        db.add_skill(f"s{n}", f"n{n}", "d", "i", A["id"])
    with patch("backend.config.SYNC_PULL_MAX_LIMIT", 2):
        body = pull(client, limit="9999").get_json()
    assert len(body["changes"]) == 2 and body["has_more"] is True


def test_a_cursor_from_another_history_is_409_cursor_invalid(db, client):
    db.add_skill("s1", "one", "d", "i", A["id"])
    cursor = pull(client).get_json()["next_cursor"]
    seq = cursor.split(".")[0]
    for bad in (f"{seq}.00000000", f"{int(seq) + 50}.{cursor.split('.')[1]}", "0.00000000"):
        response = pull(client, cursor=bad)
        assert response.status_code == 409 and response.get_json()["code"] == "cursor_invalid"
    assert pull(client, cursor=cursor).status_code == 200


def test_a_database_error_is_500_server_error_and_is_logged(db, client):
    with patch("backend.sync.pull.db") as broken, patch("backend.sync.router.log_event") as events:
        broken.get_sync_page.side_effect = RuntimeError("disk on fire /secret/path")
        response = pull(client)
    assert response.status_code == 500
    assert response.get_json() == {"error": "Could not load changes. Try again.", "code": "server_error"}
    assert events.call_args.args[0] == "sync_pull_error" and "disk on fire" in events.call_args.args[1]["error"]


def test_corrupt_json_in_a_column_is_a_500_not_a_masked_value(db, client):
    db.add_skill("s1", "one", "d", "i", A["id"])
    put_setting(A["id"], "bad", 1)
    write("UPDATE user_settings SET value = '{broken' WHERE key = 'bad'")
    response = pull(client)
    assert response.status_code == 500 and response.get_json()["code"] == "server_error"
