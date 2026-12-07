"""Settings and MCP definitions end to end: web CRUD, device push and pull over a real temporary database and the real blueprints."""
import json
from unittest.mock import patch

import pytest
from flask import Flask

from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import migrated_db
from backend.mcp_client import get_user_mcp_definitions
from backend.sync import sync_bp
from backend.sync.tests.push_helpers import at, push as push_body
from backend.user_data.router import user_data_bp

A = {"id": "user-a", "email": "a@x.io", "role": "user"}
B = {"id": "user-b", "email": "b@x.io", "role": "user"}
NOW = sync_log.now_ms()


@pytest.fixture
def db():
    with migrated_db() as wrapper, patch("backend.sync.pull.db", wrapper), patch("backend.sync.push.db", wrapper), \
            patch("backend.user_data.router.db", wrapper), patch("backend.mcp_client.db", wrapper):
        yield wrapper


@pytest.fixture
def app(login_as, db):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(sync_bp, url_prefix="/api/sync")
    flask_app.register_blueprint(user_data_bp, url_prefix="/api/user")
    login_as(flask_app, A)
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


def pull(client, **args):
    return client.get("/api/sync/pull", query_string=args).get_json()


def changes(client, entity, **args):
    return {c.get("key") or c["uuid"]: c for c in pull(client, **args)["changes"] if c["entity"] == entity}


def device_push(client, **entities):
    out = client.post("/api/sync/push", json=push_body(entities=entities))
    assert out.status_code == 200, out.get_json()
    return out.get_json()["entities"]


def test_web_writes_appear_in_pull_with_their_rev_and_another_user_sees_nothing(client, login_as, app):
    client.put("/api/user/settings/theme", json={"value": {"mode": "dark"}})
    made = client.post("/api/user/mcp-servers", json={"name": "Tools", "url": "https://h/sse", "args": ["-y"]}).get_json()
    got = pull(client)["changes"]
    assert {c["entity"] for c in got} == {"setting", "mcp_server"}
    setting = changes(client, "setting")["theme"]
    assert (setting["value"], setting["rev"], setting["deleted_at"]) == ({"mode": "dark"}, 1, None)
    server = changes(client, "mcp_server")[made["uuid"]]
    assert (server["name"], server["args"], server["enabled"], server["rev"]) == ("Tools", ["-y"], True, 1)
    assert "field_ts" not in server and "user_id" not in server
    login_as(app, B)
    assert pull(client)["changes"] == []


def test_a_device_push_creates_and_updates_and_a_later_web_edit_wins_over_its_older_at(client):
    ref = new_uuid7()
    out = device_push(client, settings=[{"key": "theme", "fields": {"value": at("dark", NOW)}}],
                      mcp_servers=[{"uuid": ref, "fields": {"name": at("Tools", NOW), "url": at("https://h/", NOW)}}])
    assert out["settings"][0]["rev"] == 1 and out["mcp_servers"][0] == {"ref": ref, "outcome": "accepted", "rev": 1}
    assert changes(client, "setting")["theme"]["value"] == "dark" and changes(client, "mcp_server")[ref]["url"] == "https://h/"
    client.put("/api/user/settings/theme", json={"value": "web"})
    client.patch(f"/api/user/mcp-servers/{ref}", json={"name": "Web name"})
    older = device_push(client, settings=[{"key": "theme", "fields": {"value": at("device", NOW)}}],
                        mcp_servers=[{"uuid": ref, "fields": {"name": at("Device name", NOW + 1)}}])
    assert older["settings"][0]["rev"] == 2 and older["mcp_servers"][0]["rev"] == 2  # all fields lost: accepted with the server rev
    assert changes(client, "setting")["theme"]["value"] == "web" and changes(client, "mcp_server")[ref]["name"] == "Web name"
    newer = device_push(client, mcp_servers=[{"uuid": ref, "fields": {"name": at("Device wins", NOW + 10**9)}}])
    assert newer["mcp_servers"][0]["rev"] == 3  # an `at` far ahead is clamped to now + 5 minutes, which still beats the web edit's stamp
    assert changes(client, "mcp_server")[ref]["name"] == "Device wins"


def test_deletes_from_the_web_and_from_a_device_are_pulled_as_tombstones_and_a_setting_revives(client):
    ref = new_uuid7()
    client.put("/api/user/settings/web", json={"value": 1})
    client.put("/api/user/settings/dev", json={"value": 1})
    made = client.post("/api/user/mcp-servers", json={"name": "n", "url": "https://h/"}).get_json()
    client.delete("/api/user/settings/web")
    client.delete(f"/api/user/mcp-servers/{made['uuid']}")
    device_push(client, settings=[{"key": "dev", "delete": {"at": NOW}}], mcp_servers=[{"uuid": ref, "delete": {"at": NOW}}])
    settings = changes(client, "setting")
    assert [(k, v["rev"], v["deleted_at"] is not None) for k, v in sorted(settings.items())] == [("dev", 2, True), ("web", 2, True)]
    assert changes(client, "mcp_server")[made["uuid"]]["deleted_at"] is not None
    cursor = pull(client)["next_cursor"]
    client.put("/api/user/settings/web", json={"value": "back"})
    revived = changes(client, "setting", cursor=cursor)["web"]
    assert (revived["value"], revived["rev"], revived["deleted_at"]) == ("back", 3, None)


def test_pulling_in_pages_delivers_each_row_once_with_its_latest_rev(client):
    for i in range(3):
        client.put(f"/api/user/settings/k{i}", json={"value": i})
    client.put("/api/user/settings/k0", json={"value": "latest"})
    seen, cursor = {}, None
    while True:
        body = pull(client, limit=1, **({"cursor": cursor} if cursor else {}))
        for c in body["changes"]:
            assert c["key"] not in seen
            seen[c["key"]] = (c["value"], c["rev"])
        cursor = body["next_cursor"]
        if not body["has_more"]:
            break
    assert seen == {"k0": ("latest", 2), "k1": (1, 1), "k2": (2, 1)}


SECRETS = [f"zq-SECRET-{n}" for n in range(91, 99)]


def raw(sql, params=()):
    conn = make_connection()
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def test_the_credential_sweep_poisoned_rows_leave_by_no_reader(client, db):
    """Rows put in the tables directly (as a restore or a hand edit would) never show a secret through pull, REST or the mcp_client read."""
    poisoned = {
        "userinfo": (f"https://u:{SECRETS[0]}@h/", None, "[]"),
        "query key": (f"https://h/?key={SECRETS[1]}", None, "[]"),
        "header arg": ("https://h/", None, json.dumps(["-H", f"X-Api-Key: {SECRETS[2]}"])),
        "flag arg": ("https://h/", None, json.dumps(["-y --token", SECRETS[3]])),
        "command": ("https://h/", f"npx srv --token {SECRETS[4]}", "[]"),
        "split": ("https://h/", "npx srv --token", json.dumps([SECRETS[5]])),
    }
    uuids = {}
    for name, (url, command, args) in poisoned.items():
        uuids[name] = new_uuid7()
        raw("INSERT INTO mcp_servers (uuid, user_id, name, url, command, args, enabled, rev, created_at) VALUES (?, 'user-a', ?, ?, ?, ?, 1, 1, 1)",
            (uuids[name], name, url, command, args))
        raw("INSERT INTO sync_changes (user_id, entity, ref, rev, changed_at) VALUES ('user-a', 'mcp_server', ?, 1, 1)", (uuids[name],))
    for key, value in (("good", "1"), ("my.password", json.dumps(SECRETS[6])), ("nested", json.dumps({"servers": [{"password": SECRETS[7]}]})), ("broken", "{")):
        raw("INSERT INTO user_settings (user_id, key, value, rev, updated_at) VALUES ('user-a', ?, ?, 1, 1)", (key, value))
        raw("INSERT INTO sync_changes (user_id, entity, ref, rev, changed_at) VALUES ('user-a', 'setting', ?, 1, 1)", (key,))
    blank_url = {"url": None, "command": None, "args": [], "enabled": True}
    blank_rest = {"url": "https://h/", "command": None, "args": [], "enabled": True}
    expected = {"userinfo": blank_url, "query key": blank_url, "header arg": blank_rest, "flag arg": blank_rest, "command": blank_rest,
                "split": blank_rest}
    pulled = pull(client)
    rest_servers = client.get("/api/user/mcp-servers").get_json()["servers"]
    rest_settings = client.get("/api/user/settings").get_json()["settings"]
    read = get_user_mcp_definitions("user-a")
    wired_servers = changes(client, "mcp_server")
    for name, uuid in uuids.items():
        for shown in (wired_servers[uuid], next(s for s in rest_servers if s["uuid"] == uuid), next(s for s in read if s["uuid"] == uuid)):
            assert {k: shown[k] for k in blank_url} == expected[name], name
    wired = changes(client, "setting")
    assert (wired["good"]["value"], wired["my.password"]["value"], wired["nested"]["value"], wired["broken"]["value"]) == (1, None, None, None)
    assert rest_settings == {"good": 1}
    everything = json.dumps([pulled, rest_servers, rest_settings, read])
    assert not [s for s in SECRETS if s in everything]
