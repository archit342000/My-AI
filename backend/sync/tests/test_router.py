"""Tests for the sync router: `GET /api/sync/pull` end to end on a real temporary database (data made through the real wrappers)."""
import json
import threading
from unittest.mock import patch

import pytest
from flask import Flask, g
from werkzeug.exceptions import RequestEntityTooLarge

from backend.database.wrapper.tests.sync_helpers import migrated_db, row
from backend.database.wrapper.tests.sync_pull_helpers import put_mcp, put_setting, write
from backend import config
from backend.database import sync_log
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, query
from backend.sync import sync_bp
from backend.sync.tests.push_helpers import at, block, msg, push as push_body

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
    chat_id = "c-corrupt"
    db.ensure_chat_exists(chat_id, A["id"])
    db.add_message(chat_id, "assistant", "hi")
    write("UPDATE messages SET tool_calls = '{broken' WHERE chat_id = ?", (chat_id,))
    response = pull(client)
    assert response.status_code == 500 and response.get_json()["code"] == "server_error"


def test_a_corrupt_setting_is_pulled_blank_not_a_500(db, client):
    """The one exception to the rule above: settings and MCP definitions are blanked on read so one bad row cannot stop a sync."""
    put_setting(A["id"], "bad", 1)
    write("UPDATE user_settings SET value = '{broken' WHERE key = 'bad'")
    response = pull(client)
    assert response.status_code == 200
    assert [(c["key"], c["value"]) for c in response.get_json()["changes"]] == [("bad", None)]


# --- POST /api/sync/push ---------------------------------------------------------------------------------------------

@pytest.fixture
def pdb(db):
    """The pull database fixture with push patched onto it too; deletes go through the wrapper (no turn to stop)."""
    def fake_delete(chat_id):
        db.delete_chat(chat_id)
        return True

    with patch("backend.sync.push.db", db), patch("backend.sync.push.server_hooks.delete_chat_fully", side_effect=fake_delete), \
            patch("backend.sync.push.server_hooks.turn_running", return_value=False):
        yield db


def post(client, body, **kw):
    return client.post("/api/sync/push", json=body, **kw)


def seed_chat(db, user=A["id"], chat_id="c1", count=2):
    db.ensure_chat_exists(chat_id, user)
    for i in range(count):
        db.add_message(chat_id, "user" if i % 2 == 0 else "assistant", f"m{i}")
    return row("chats", chat_id)["uuid"], [m["uuid"] for m in query_messages(chat_id)]


def query_messages(chat_id):
    return query("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))


def counts():
    return len(log_rows()), query("SELECT count(*) AS n FROM messages")[0]["n"], query("SELECT count(*) AS n FROM chats")[0]["n"]


def test_a_push_on_the_current_head_appends_and_the_web_and_pull_see_it(pdb, client):
    chat, uuids = seed_chat(pdb)
    new = msg(role="assistant", content="from the phone")
    response = post(client, push_body(block(chat, [new], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[-1])))
    assert response.status_code == 200 and response.get_json()["results"][0]["outcome"] == "appended"
    assert [m["content"] for m in pdb.get_messages("c1")][-1] == "from the phone"
    pulled = [c for c in pull(client).get_json()["changes"] if c["entity"] == "message"]
    assert pulled[-1]["uuid"] == new["uuid"] and pulled[-1]["chat_uuid"] == chat


def test_a_push_after_a_web_edit_forks_with_the_shared_prefix(pdb, client):
    chat, uuids = seed_chat(pdb, count=3)
    pdb.delete_message("c1", row("messages", 3)["id"])  # a history change elsewhere
    new = msg()
    out = post(client, push_body(block(chat, [new], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[1]))).get_json()
    result = out["results"][0]
    assert result["outcome"] == "forked" and result["fork"]["forked_from"] == chat and result["fork"]["fork_point"] == uuids[1]
    fork_id = result["fork"]["id"]
    assert [m["content"] for m in pdb.get_messages(fork_id)] == ["m0", "m1", "hi"]
    assert [m["content"] for m in pdb.get_messages("c1")] == ["m0", "m1"]  # the original is untouched by the push
    fork = [c for c in pull(client).get_json()["changes"] if c["entity"] == "chat" and c["uuid"] == fork_id][0]
    assert fork["forked_from"] == chat and fork["fork_point"] == uuids[1]


def test_the_same_body_twice_changes_nothing_and_sets_the_replay_header(pdb, client):
    body = push_body(block(new_uuid7(), [msg()]))
    first = post(client, body)
    assert first.status_code == 200 and "Idempotent-Replay" not in first.headers
    before = counts()
    second = post(client, body)
    assert second.get_json() == first.get_json() and second.headers["Idempotent-Replay"] == "true" and counts() == before
    changed = {**body, "chats": [{**body["chats"][0], "meta": {"title": at("x", 1)}}]}
    reuse = post(client, changed)
    assert reuse.status_code == 409 and reuse.get_json()["code"] == "push_id_reuse"


def test_metadata_is_last_writer_wins_and_never_forks(pdb, client):
    chat, uuids = seed_chat(pdb)
    far = sync_log.now_ms() + 1000  # inside the clock skew, so it is not clamped and a tie is exact
    stale = {"head_uuid": "0193a1b2-c3d5-7000-9111-222233334444", "history_rev": 99}  # a stale base would fork a block with messages
    assert post(client, push_body(block(chat, [], base=stale, meta={"title": at("old", 1)}))).get_json()["results"][0]["outcome"] == "unchanged"
    assert row("chats", "c1")["title"] != "old"
    out = post(client, push_body(block(chat, [], base=stale, meta={"title": at("new", far), "temperature": at(0.3, far)}))).get_json()
    assert out["results"][0]["outcome"] == "appended" and row("chats", "c1")["title"] == "new" and row("chats", "c1")["temperature"] == 0.3
    assert post(client, push_body(block(chat, [], base=stale, meta={"title": at("tie", far)}))).get_json()["results"][0]["outcome"] == "unchanged"
    assert row("chats", "c1")["title"] == "new" and counts()[2] == 1  # no fork chat was made
    mixed = post(client, push_body(block(chat, [msg()], base=stale, meta={"title": at("on the fork", 10**14)}))).get_json()["results"][0]
    assert mixed["outcome"] == "forked" and row("chats", mixed["fork"]["id"])["title"] == "on the fork" and row("chats", "c1")["title"] == "new"


def test_model_engine_is_a_last_writer_wins_chat_field_and_status_is_stored(pdb, client):
    chat = new_uuid7()
    assistant = msg(role="assistant", status="incomplete")
    far = sync_log.now_ms() + 1000
    post(client, push_body(block(chat, [msg(), assistant], meta={"model_engine": at("device", far)})))
    assert row("chats", chat)["model_engine"] == "device"
    stored = query("SELECT status FROM messages WHERE uuid = ?", (assistant["uuid"],))[0]
    assert stored["status"] == "incomplete"
    older = post(client, push_body(block(chat, [], meta={"model_engine": at("my_ai", far - 1)}))).get_json()["results"][0]
    assert older["outcome"] == "unchanged" and row("chats", chat)["model_engine"] == "device"
    newer = post(client, push_body(block(chat, [], meta={"model_engine": at("my_ai", far + 1)}))).get_json()["results"][0]
    assert newer["outcome"] == "appended" and row("chats", chat)["model_engine"] == "my_ai"
    pulled = {c["uuid"]: c for c in pull(client).get_json()["changes"]}
    assert pulled[assistant["uuid"]]["status"] == "incomplete"


def test_two_pushes_to_one_chat_from_two_threads_one_appends_one_forks(pdb, app):
    chat, uuids = seed_chat(pdb)
    base = {"head_uuid": uuids[-1], "history_rev": 1}
    barrier, outcomes = threading.Barrier(2), []

    def worker():
        barrier.wait()
        response = app.test_client().post("/api/sync/push", json=push_body(block(chat, [msg()], base=base, parent_uuid=uuids[-1])))
        outcomes.append(response.get_json()["results"][0]["outcome"])

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes) == ["appended", "forked"]


def test_delete_wins_a_later_push_is_chat_deleted_and_pull_returns_the_tombstone(pdb, client):
    chat, uuids = seed_chat(pdb)
    pdb.add_message("c1", "assistant", "changed remotely")
    out = post(client, push_body({"uuid": chat, "deleted": True})).get_json()["results"][0]
    assert out["outcome"] == "deleted"
    later = post(client, push_body(block(chat, [msg()], base=None, parent_uuid=uuids[0]))).get_json()["results"][0]
    assert later["outcome"] == "chat_deleted"
    tombstone = [c for c in pull(client).get_json()["changes"] if c["entity"] == "chat" and c["uuid"] == chat][0]
    assert tombstone["deleted_at"] is not None


def test_another_users_chat_or_message_uuid_is_rejected_with_nothing_written(pdb, client):
    theirs, their_messages = seed_chat(pdb, B["id"], "cb")
    before = counts()
    out = post(client, push_body(block(theirs, [msg()]), block(new_uuid7(), [msg(their_messages[0])]))).get_json()["results"]
    assert [(r["outcome"], r["code"]) for r in out] == [("rejected", "uuid_conflict")] * 2
    assert all(set(r) == {"chat_uuid", "outcome", "code"} for r in out) and counts() == before


def test_over_limit_bad_json_and_bad_push_id_are_4xx_with_a_code(pdb, client, app, monkeypatch):
    monkeypatch.setattr(config, "SYNC_PUSH_MAX_BODY_BYTES", 2000)
    big = push_body(block(new_uuid7(), [msg(content="x" * 5000)]))
    for kwargs in ({"json": big}, {"data": json.dumps(big), "content_type": "application/json",
                                    "environ_overrides": {"wsgi.input_terminated": True, "CONTENT_LENGTH": ""}}):
        response = client.post("/api/sync/push", **kwargs)
        assert response.status_code == 413 and response.get_json()["code"] == "payload_too_large"
    monkeypatch.setattr(config, "SYNC_PUSH_MAX_BODY_BYTES", 10**9)
    with patch("backend.sync.router.read_json_object", side_effect=RequestEntityTooLarge()):  # the app-wide limit is never the 500 path
        response = client.post("/api/sync/push", json=big)
    assert response.status_code == 413 and response.get_json()["code"] == "payload_too_large"
    bad = client.post("/api/sync/push", data="{not json", content_type="application/json")
    assert bad.status_code == 400 and bad.get_json()["code"] == "invalid_request"
    assert post(client, {"push_id": "0193a1b2-c3d8-4000-8111-222233334447", "chats": []}).get_json()["code"] == "invalid_request"
    too_many = push_body(*[block(new_uuid7()) for _ in range(config.SYNC_PUSH_MAX_CHATS + 1)])
    monkeypatch.setattr(config, "SYNC_PUSH_MAX_BODY_BYTES", 8 * 1024 * 1024)
    assert post(client, too_many).status_code == 413


def test_an_injected_database_failure_is_500_stores_nothing_and_the_replay_succeeds(pdb, client):
    body = push_body(block(new_uuid7(), [msg()]))
    before = counts()
    with patch("backend.database.sync_push_tx.PushTransaction.save_push", side_effect=RuntimeError("disk on fire /secret")), \
            patch("backend.sync.router.log_event") as events:
        response = post(client, body)
    assert response.status_code == 500 and response.get_json() == {"error": "Could not apply the push. Try again.", "code": "server_error"}
    assert "disk on fire" in events.call_args.args[1]["error"] and counts() == before
    assert query("SELECT 1 FROM sync_pushes") == []
    ok = post(client, body)
    assert ok.status_code == 200 and "Idempotent-Replay" not in ok.headers and counts()[1] == before[1] + 1


def test_a_turn_active_delete_is_409_and_the_same_push_id_can_be_retried(pdb, client):
    chat, _ = seed_chat(pdb)
    body = push_body({"uuid": chat, "deleted": True})
    with patch("backend.sync.push.server_hooks.delete_chat_fully", return_value=False):
        response = post(client, body)
    assert response.status_code == 409 and response.get_json()["code"] == "turn_active"
    assert post(client, body).get_json()["results"][0]["outcome"] == "deleted"


def test_a_device_request_records_its_device_id_on_the_log_rows(pdb, app, client):
    @app.before_request
    def _device():
        g.device = {"id": "dev-7", "name": "phone"}

    chat = new_uuid7()
    post(client, push_body(block(chat, [msg()])))
    assert {r["origin_device_id"] for r in log_rows()} == {"dev-7"}
