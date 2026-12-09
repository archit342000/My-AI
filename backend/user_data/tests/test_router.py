"""Tests for the `/api/user` routes over a real temporary database, as two users and as a signed-in device."""
import io
import json
from unittest.mock import patch

import pytest
from flask import Flask, g

from backend.database.db_layer import make_connection
from backend.database.uuid7 import is_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query
from backend.user_data.router import user_data_bp

A = {"id": "user-a", "email": "a@x.io", "role": "user"}
B = {"id": "user-b", "email": "b@x.io", "role": "user"}
SECRET = "zq-SECRET-77"


@pytest.fixture
def db():
    with migrated_db() as wrapper, patch("backend.user_data.router.db", wrapper):
        yield wrapper


@pytest.fixture
def app(login_as, db):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(user_data_bp, url_prefix="/api/user")
    login_as(flask_app, A)
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


def raw(sql, params=()):
    conn = make_connection()
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def new_server(client, **kw):
    out = client.post("/api/user/mcp-servers", json={"name": "Tools", "url": "https://h/sse", **kw})
    assert out.status_code == 200, out.get_json()
    return out.get_json()


def test_settings_put_get_same_value_delete_and_put_again(client):
    assert client.get("/api/user/settings").get_json() == {"settings": {}}
    out = client.put("/api/user/settings/theme", json={"value": {"mode": "dark"}})
    assert out.status_code == 200 and out.get_json() == {"key": "theme", "value": {"mode": "dark"}}
    assert client.get("/api/user/settings").get_json() == {"settings": {"theme": {"mode": "dark"}}}
    client.put("/api/user/settings/theme", json={"value": {"mode": "dark"}})
    assert len(log_rows("setting")) == 1
    assert client.delete("/api/user/settings/theme").get_json() == {"success": True}
    assert client.get("/api/user/settings").get_json() == {"settings": {}}
    assert client.delete("/api/user/settings/theme").status_code == 404
    assert client.put("/api/user/settings/theme", json={"value": 1}).status_code == 200
    assert client.get("/api/user/settings").get_json() == {"settings": {"theme": 1}}


def test_a_null_value_is_a_setting(client):
    assert client.put("/api/user/settings/x", json={"value": None}).status_code == 200
    assert client.get("/api/user/settings").get_json() == {"settings": {"x": None}}


def test_setting_validation(client):
    credential = {"error": "Credentials cannot be stored here."}
    assert client.put("/api/user/settings/password", json={"value": 1}).get_json() == credential
    assert client.put("/api/user/settings/ok", json={"value": {"a": {"api_key": 1}}}).get_json() == credential
    assert client.put("/api/user/settings/Bad", json={"value": 1}).status_code == 400
    assert client.put("/api/user/settings/ok", json={"val": 1}).status_code == 400
    assert client.put("/api/user/settings/ok", json={"value": 1, "extra": 1}).status_code == 400
    assert client.put("/api/user/settings/ok", json={}).status_code == 400
    big = client.put("/api/user/settings/ok", json={"value": "x" * 70000})
    assert big.status_code == 400 and big.get_json() == {"error": "That value is too large."}
    deep = {"a": 1}
    for _ in range(9):
        deep = {"a": deep}
    assert client.put("/api/user/settings/ok", json={"value": deep}).status_code == 400
    assert query("SELECT * FROM user_settings") == []


def test_an_oversize_body_is_413_and_bad_json_is_400(client):
    huge = json.dumps({"value": "x" * 140000})
    assert client.put("/api/user/settings/ok", data=huge, content_type="application/json").status_code == 413
    assert client.post("/api/user/mcp-servers", data=huge, content_type="application/json").status_code == 413
    assert client.put("/api/user/settings/ok", data="{", content_type="application/json").status_code == 400
    assert client.put("/api/user/settings/ok", data="[1]", content_type="application/json").status_code == 400
    assert query("SELECT * FROM user_settings") == []


def test_mcp_create_list_patch_delete(client):
    made = new_server(client)
    assert is_uuid7(made["uuid"])
    assert made == {"uuid": made["uuid"], "name": "Tools", "url": "https://h/sse", "command": None, "args": [], "enabled": True}
    assert client.get("/api/user/mcp-servers").get_json() == {"servers": [made]}
    patched = client.patch(f"/api/user/mcp-servers/{made['uuid']}", json={"enabled": False, "args": ["-y"]}).get_json()
    assert patched == {**made, "enabled": False, "args": ["-y"]}
    assert client.delete(f"/api/user/mcp-servers/{made['uuid']}").get_json() == {"success": True}
    assert client.get("/api/user/mcp-servers").get_json() == {"servers": []}
    assert client.patch(f"/api/user/mcp-servers/{made['uuid']}", json={"enabled": True}).status_code == 404
    assert client.delete(f"/api/user/mcp-servers/{made['uuid']}").status_code == 404


def test_mcp_with_a_command_only_and_with_neither(client):
    assert client.post("/api/user/mcp-servers", json={"name": "c", "command": "node", "args": ["a.js"]}).get_json()["command"] == "node"
    assert client.post("/api/user/mcp-servers", json={"name": "none"}).status_code == 400
    assert client.post("/api/user/mcp-servers", json={"url": "https://h/"}).status_code == 400


@pytest.mark.parametrize("field", ["headers", "api_key", "env"])
def test_credential_fields_are_refused_and_nothing_is_stored(client, field):
    out = client.post("/api/user/mcp-servers", json={"name": "n", "url": "https://h/", field: {"Authorization": SECRET}})
    assert out.status_code == 400 and out.get_json() == {"error": "Credentials cannot be stored here."}
    assert SECRET not in out.get_data(as_text=True)
    assert query("SELECT * FROM mcp_servers") == [] and log_rows() == []


@pytest.mark.parametrize("url", ["https://u:p@h/", f"https://h/?token={SECRET}", f"https://h/?key={SECRET}"])
def test_urls_with_credentials_are_refused(client, url):
    assert client.post("/api/user/mcp-servers", json={"name": "n", "url": url}).get_json() == {"error": "Credentials cannot be stored here."}


def test_patch_rules(client):
    made = client.post("/api/user/mcp-servers", json={"name": "n", "url": "https://h/", "args": [SECRET]}).get_json()
    path = f"/api/user/mcp-servers/{made['uuid']}"
    assert client.patch(path, json={"url": None}).status_code == 400  # would empty both url and command
    assert client.patch(path, json={"command": "npx srv --token"}).get_json() == {"error": "Credentials cannot be stored here."}
    assert client.patch(path, json={"foo": 1}).status_code == 400
    assert client.patch(path, json={"name": ""}).status_code == 400
    assert client.patch(path, json={}).get_json()["name"] == "n"  # nothing to change: the definition as it is
    assert len(log_rows("mcp_server")) == 1
    assert client.patch(path, json={"name": "m"}).get_json()["name"] == "m"


def test_a_patch_of_an_unrelated_field_works_on_a_row_with_a_poisoned_url(client):
    made = new_server(client)
    raw("UPDATE mcp_servers SET url = ?", (f"https://u:{SECRET}@h/",))
    out = client.patch(f"/api/user/mcp-servers/{made['uuid']}", json={"enabled": False})
    assert out.status_code == 200 and out.get_json()["url"] is None and SECRET not in out.get_data(as_text=True)


def test_another_users_items_are_not_found_and_not_listed(client, login_as, app):
    made = new_server(client)
    client.put("/api/user/settings/theme", json={"value": 1})
    login_as(app, B)
    assert client.get("/api/user/mcp-servers").get_json() == {"servers": []}
    assert client.get("/api/user/settings").get_json() == {"settings": {}}
    assert client.patch(f"/api/user/mcp-servers/{made['uuid']}", json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/user/mcp-servers/{made['uuid']}").status_code == 404
    assert client.delete("/api/user/settings/theme").status_code == 404
    login_as(app, A)
    assert client.get("/api/user/mcp-servers").get_json()["servers"][0]["name"] == "Tools"


def test_the_cap_is_a_400(client):
    with patch("backend.config.USER_MCP_SERVERS_MAX", 1), patch("backend.config.USER_SETTINGS_MAX", 1):
        new_server(client)
        assert client.post("/api/user/mcp-servers", json={"name": "b", "url": "https://h/"}).get_json() == {
            "error": "Too many items. Remove one first."}
        client.put("/api/user/settings/a", json={"value": 1})
        assert client.put("/api/user/settings/b", json={"value": 1}).status_code == 400


def test_poisoned_rows_are_returned_cleaned(client, db):
    made = new_server(client)
    raw("UPDATE mcp_servers SET url = ?, command = ?, args = ?", (f"https://h/?token={SECRET}", f"npx --token {SECRET}", json.dumps(["--password", SECRET])))
    raw("INSERT INTO user_settings (user_id, key, value, rev) VALUES ('user-a', 'good', '1', 1)")
    raw("INSERT INTO user_settings (user_id, key, value, rev) VALUES ('user-a', 'password', '\"x\"', 1)")
    raw("INSERT INTO user_settings (user_id, key, value, rev) VALUES ('user-a', 'nested', ?, 1)", (json.dumps({"servers": [{"password": SECRET}]}),))
    raw("INSERT INTO user_settings (user_id, key, value, rev) VALUES ('user-a', 'broken', '{', 1)")
    servers = client.get("/api/user/mcp-servers")
    assert servers.get_json() == {"servers": [{"uuid": made["uuid"], "name": "Tools", "url": None, "command": None, "args": [], "enabled": True}]}
    settings = client.get("/api/user/settings")
    assert settings.get_json() == {"settings": {"good": 1}}
    assert SECRET not in servers.get_data(as_text=True) + settings.get_data(as_text=True)


def test_a_device_request_records_its_id_on_the_log_rows(app, client):
    @app.before_request
    def _device():
        g.device = {"id": "dev-7"}

    made = new_server(client)
    client.put("/api/user/settings/theme", json={"value": 1})
    client.patch(f"/api/user/mcp-servers/{made['uuid']}", json={"name": "x"})
    client.delete("/api/user/settings/theme")
    client.delete(f"/api/user/mcp-servers/{made['uuid']}")
    assert {r["origin_device_id"] for r in log_rows()} == {"dev-7"} and len(log_rows()) == 5


def test_a_browser_request_records_no_device(client):
    new_server(client)
    assert log_rows()[0]["origin_device_id"] is None


def test_a_database_failure_is_500_with_a_fixed_message_and_a_logged_event(client, db):
    with patch.object(db, "get_user_settings", side_effect=RuntimeError(f"disk {SECRET}")), patch("backend.user_data.router.log_event") as log:
        out = client.get("/api/user/settings")
    assert out.status_code == 500 and out.get_json() == {"error": "Could not save that. Try again."}
    assert SECRET not in out.get_data(as_text=True)
    assert log.call_args.args[0] == "user_data_error" and "RuntimeError" in log.call_args.args[1]["error"]


def test_unknown_paths_and_methods_keep_their_http_errors(client):
    assert client.get("/api/user/nope").status_code == 404
    assert client.post("/api/user/settings").status_code == 405


def test_a_chunked_oversize_body_without_content_length_is_413(client):
    huge = json.dumps({"value": "x" * 140000}).encode()
    out = client.put("/api/user/settings/ok", input_stream=io.BytesIO(huge), content_type="application/json",
                     environ_overrides={"CONTENT_LENGTH": None, "HTTP_TRANSFER_ENCODING": "chunked", "wsgi.input_terminated": True})
    assert out.status_code == 413
