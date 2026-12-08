import base64
import hashlib
import json
import os
import shutil
import tempfile
from unittest.mock import patch

import pytest
from flask import Flask, g

from backend import config
from backend.auth.router import devices_bp
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db

PAIRING = dict(PUBLIC_BASE_URL="https://my-ai.example.com", SYNC_ACCESS_CLIENT_ID="cid.access",
               SYNC_ACCESS_CLIENT_SECRET="the-secret")


@pytest.fixture
def real_db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_router.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), \
         patch("backend.database.init_db.DB_PATH", db_path), \
         patch("backend.database.db_wrapper.DB_PATH", db_path), \
         patch("backend.config.ADMIN_EMAIL", ""):
        init_db()
        wrapper = DatabaseWrapper()
        with patch("backend.auth.router.db", wrapper), patch("backend.auth.devices.db", wrapper):
            yield wrapper
    shutil.rmtree(tmp_dir)


@pytest.fixture
def users(real_db):
    a = real_db.create_user("a@x.io")
    b = real_db.create_user("b@x.io")
    return ({"id": a["id"], "email": a["email"], "role": "user"}, {"id": b["id"], "email": b["email"], "role": "user"})


@pytest.fixture
def app(login_as):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(devices_bp, url_prefix="/api/devices")
    return flask_app


@pytest.fixture
def client(app, users, login_as):
    login_as(app, users[0])
    with patch.multiple(config, **PAIRING):
        yield app.test_client()


def pair(client, name="Pixel 9"):
    return client.post("/api/devices", json={"name": name})


def test_create_returns_the_payload_once_and_stores_only_the_hash(client, real_db, users):
    response = pair(client)
    assert response.status_code == 201
    body = response.get_json()
    token = body["device"]["token"]
    assert body["v"] == 1 and body["base_url"] == "https://my-ai.example.com" and body["name"] == "Pixel 9"
    assert body["access"] == {"client_id": "cid.access", "client_secret": "the-secret"}
    assert token.startswith("mai_dev_") and len(token) == 51
    encoded = body["link"][len("myai://pair?p="):]
    decoded = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert decoded == {k: v for k, v in body.items() if k != "link"}
    stored = real_db.get_device_with_user(hashlib.sha256(token.encode()).hexdigest())
    assert stored["id"] == body["device"]["id"] and stored["user"]["id"] == users[0]["id"]
    listed = client.get("/api/devices").get_data(as_text=True)
    assert token not in listed and "the-secret" not in listed


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": 5}, {"name": "x" * 81}])
def test_blank_or_oversized_name_is_400(client, real_db, body):
    response = client.post("/api/devices", json=body)
    assert response.status_code == 400 and response.get_json()["code"] == "invalid_request"
    assert real_db.list_devices(g_user_id(client)) == []


def g_user_id(client):
    return client.application.config["_TEST_LOGIN_STATE"]["user"]["id"]


def test_a_non_json_body_is_400(client):
    response = client.post("/api/devices", data="x")
    assert response.status_code == 400 and response.get_json()["code"] == "invalid_request"


def test_a_name_that_cannot_be_stored_is_400_not_500(client):
    response = client.post("/api/devices", data='{"name": "\\ud800"}', content_type="application/json")
    assert response.status_code == 400 and response.get_json()["code"] == "invalid_request"


def test_name_is_trimmed(client):
    assert pair(client, "  Pixel  ").get_json()["name"] == "Pixel"


@pytest.mark.parametrize("missing", list(PAIRING))
def test_unset_pairing_config_is_503_and_writes_nothing(client, real_db, missing):
    with patch.object(config, missing, ""):
        response = pair(client)
    assert response.status_code == 503
    body = response.get_json()
    assert body["code"] == "pairing_not_configured" and "PUBLIC_BASE_URL" in body["error"]
    assert real_db.list_devices(g_user_id(client)) == []


def test_list_shows_only_the_callers_devices(client, app, real_db, users, login_as):
    pair(client, "Mine")
    login_as(app, users[1])
    pair(client, "Theirs")
    assert [d["name"] for d in client.get("/api/devices").get_json()] == ["Theirs"]
    login_as(app, users[0])
    listed = client.get("/api/devices").get_json()
    assert [d["name"] for d in listed] == ["Mine"]
    assert set(listed[0]) == {"id", "name", "created_at", "last_seen_at", "revoked_at", "via"}


def test_revoke_own_device_twice_is_200(client, real_db):
    device_id = pair(client).get_json()["device"]["id"]
    assert client.delete(f"/api/devices/{device_id}").get_json() == {"success": True}
    assert client.get("/api/devices").get_json()[0]["revoked_at"] is not None
    assert client.delete(f"/api/devices/{device_id}").status_code == 200


def test_revoking_another_users_or_unknown_device_is_404(client, app, real_db, users, login_as):
    login_as(app, users[1])
    theirs = pair(client, "Theirs").get_json()["device"]["id"]
    login_as(app, users[0])
    assert client.delete(f"/api/devices/{theirs}").status_code == 404
    assert client.delete("/api/devices/missing").status_code == 404
    login_as(app, users[1])
    assert client.get("/api/devices").get_json()[0]["revoked_at"] is None


def test_a_request_as_a_device_is_403_on_all_three_routes(client, app, real_db):
    @app.before_request
    def _as_device():
        g.device = {"id": "d", "name": "phone"}
    assert client.post("/api/devices", json={"name": "x"}).status_code == 403
    assert client.get("/api/devices").status_code == 403
    assert client.delete("/api/devices/anything").status_code == 403
    assert real_db.list_devices(g_user_id(client)) == []


def test_pairing_stores_via_pairing(client, real_db):
    pair(client)
    assert [d["via"] for d in client.get("/api/devices").get_json()] == ["pairing"]
