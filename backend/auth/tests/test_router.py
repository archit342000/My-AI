import hashlib
import os
import re
import shutil
import tempfile
from unittest.mock import patch

import pytest
from flask import Flask, g

from backend import config
from backend.auth import rate_limit, signin
from backend.auth.router import devices_bp, signin_bp
from backend.auth.tests.fake_access_tokens import FakeAccessTokens
from backend.database.db_layer import make_connection
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db

ORIGIN = "https://my-ai.example.com"
SIGNIN = dict(PUBLIC_BASE_URL=ORIGIN, CF_ACCOUNT_ID="0123456789abcdef" * 2, CF_ACCESS_API_TOKEN="the-api-token")


@pytest.fixture(autouse=True)
def cloudflare():
    """Every enrolment makes its Access token on this fake (no network)."""
    fake = FakeAccessTokens()
    with patch("backend.auth.access_tokens.get_client", return_value=fake):
        yield fake


@pytest.fixture(autouse=True)
def fresh_state():
    rate_limit.reset_limiters()
    with patch.object(signin, "nonces", signin.NonceStore()):
        yield
    rate_limit.reset_limiters()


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
        with patch("backend.auth.router.db", wrapper), patch("backend.auth.devices.db", wrapper), \
             patch("backend.auth.access_token_cleanup.db", wrapper):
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
    flask_app.register_blueprint(signin_bp, url_prefix="/device-signin")

    @flask_app.before_request
    def _device_of_the_request():
        if flask_app.config.get("_AS_DEVICE"):
            g.device = flask_app.config["_AS_DEVICE"]
    return flask_app


@pytest.fixture
def client(app, users, login_as):
    login_as(app, users[0])
    with patch.multiple(config, **SIGNIN):
        yield app.test_client()


def sign_in(client, name="Pixel 9"):
    """Load the sign-in page, then post its nonce to enrol, as the page script does."""
    page = client.get("/device-signin", query_string={"name": name})
    nonce = re.search(r'data-nonce="([^"]+)"', page.get_data(as_text=True)).group(1)
    return client.post("/api/devices/enroll", json={"nonce": nonce}, headers={"Origin": ORIGIN})


def g_user_id(client):
    return client.application.config["_TEST_LOGIN_STATE"]["user"]["id"]


def as_device(app, device_id="d", name="phone"):
    """Make the following requests of `app` come from a device (the real hook is in app.py); `None` ends it."""
    app.config["_AS_DEVICE"] = {"id": device_id, "name": name} if device_id else None


def test_enrol_returns_the_payload_once_and_stores_only_the_hash(client, real_db, users, cloudflare):
    response = sign_in(client)
    assert response.status_code == 201
    body = response.get_json()
    token = body["device"]["token"]
    (name, access), = cloudflare.created
    assert body["v"] == 1 and body["base_url"] == ORIGIN and body["name"] == "Pixel 9"
    assert body["access"] == {"client_id": access.client_id, "client_secret": access.client_secret}
    assert name == f"my-ai-device-{body['device']['id']}"
    assert token.startswith("mai_dev_") and len(token) == 51 and "link" not in body
    stored = real_db.get_device_with_user(hashlib.sha256(token.encode()).hexdigest())
    assert stored["id"] == body["device"]["id"] and stored["user"]["id"] == users[0]["id"]
    assert stored["access_client_id"] == access.client_id
    listed = client.get("/api/devices").get_data(as_text=True)
    assert token not in listed and access.client_secret not in listed and access.client_id not in listed


def test_post_to_the_collection_is_405_because_nothing_creates_a_device_there(client, real_db):
    assert client.post("/api/devices", json={"name": "Pixel"}).status_code == 405
    assert real_db.list_devices(g_user_id(client)) == []


@pytest.mark.parametrize("query", ["", "?name=", "?name=%20%20%20", "?name=" + "x" * 81])
def test_blank_or_oversized_name_is_an_error_page(client, real_db, query):
    response = client.get("/device-signin" + query)
    assert response.status_code == 400 and 'data-error="invalid_request"' in response.get_data(as_text=True)
    assert real_db.list_devices(g_user_id(client)) == []


def test_name_is_trimmed(client, real_db):
    assert sign_in(client, "  Pixel  ").get_json()["name"] == "Pixel"
    assert [d["name"] for d in real_db.list_devices(g_user_id(client))] == ["Pixel"]


@pytest.mark.parametrize("missing", list(SIGNIN))
def test_unset_signin_config_is_503_and_writes_nothing(client, real_db, missing):
    with patch.object(config, missing, ""):
        response = client.get("/device-signin", query_string={"name": "Pixel"})
    assert response.status_code == 503 and 'data-error="signin_not_configured"' in response.get_data(as_text=True)
    assert real_db.list_devices(g_user_id(client)) == []


def test_list_shows_only_the_callers_devices(client, app, real_db, users, login_as):
    sign_in(client, "Mine")
    login_as(app, users[1])
    sign_in(client, "Theirs")
    assert [d["name"] for d in client.get("/api/devices").get_json()] == ["Theirs"]
    login_as(app, users[0])
    listed = client.get("/api/devices").get_json()
    assert [d["name"] for d in listed] == ["Mine"]
    assert set(listed[0]) == {"id", "name", "created_at", "last_seen_at", "revoked_at", "via"}


def test_revoke_own_device_twice_is_200(client, real_db):
    device_id = sign_in(client).get_json()["device"]["id"]
    with patch("backend.auth.router.log_event") as events:
        assert client.delete(f"/api/devices/{device_id}").get_json() == {"success": True}
    events.assert_called_once_with("device_revoked", {"device_id": device_id, "by": "browser"})
    assert client.get("/api/devices").get_json()[0]["revoked_at"] is not None
    assert client.delete(f"/api/devices/{device_id}").status_code == 200


def test_revoking_another_users_or_unknown_device_is_404(client, app, real_db, users, login_as):
    login_as(app, users[1])
    theirs = sign_in(client, "Theirs").get_json()["device"]["id"]
    login_as(app, users[0])
    assert client.delete(f"/api/devices/{theirs}").status_code == 404
    assert client.delete("/api/devices/missing").status_code == 404
    login_as(app, users[1])
    assert client.get("/api/devices").get_json()[0]["revoked_at"] is None


def test_a_request_as_a_device_is_refused_on_list_delete_enroll_and_post(client, app, real_db):
    as_device(app)
    assert client.post("/api/devices", json={"name": "x"}).status_code == 405
    assert client.get("/api/devices").status_code == 403
    assert client.delete("/api/devices/anything").status_code == 403
    assert client.post("/api/devices/enroll", json={"nonce": "n"}, headers={"Origin": ORIGIN}).status_code == 403
    assert real_db.list_devices(g_user_id(client)) == []


def test_new_devices_are_stored_with_via_signin(client):
    sign_in(client)
    assert [d["via"] for d in client.get("/api/devices").get_json()] == ["signin"]


def test_signout_revokes_the_calling_device_and_nothing_else(client, app, real_db, users):
    own = sign_in(client, "Mine").get_json()["device"]["id"]
    other = sign_in(client, "Other").get_json()["device"]["id"]
    as_device(app, own)
    with patch("backend.auth.router.log_event") as events:
        response = client.post("/api/devices/me/signout")
    assert response.status_code == 200 and response.get_json() == {"success": True}
    events.assert_called_once_with("device_revoked", {"device_id": own, "by": "device"})
    by_id = {d["id"]: d for d in real_db.list_devices(users[0]["id"])}
    assert by_id[own]["revoked_at"] is not None and by_id[other]["revoked_at"] is None


def test_signout_by_a_browser_session_is_403_and_changes_nothing(client, real_db, users):
    sign_in(client)
    assert client.post("/api/devices/me/signout").status_code == 403
    assert client.post("/api/devices/me/signout").get_json() == {"error": "Forbidden"}
    assert [d["revoked_at"] for d in real_db.list_devices(users[0]["id"])] == [None]


def test_the_handler_maps_a_vanished_device_row_to_404_like_delete(  # real auth refuses an unknown token first (401)
        client, app, real_db):
    as_device(app, "not-in-the-database")
    response = client.post("/api/devices/me/signout")
    assert response.status_code == 404 and response.get_json() == {"error": "Device not found"}


def test_the_handler_maps_an_already_revoked_row_to_200_like_delete(  # real auth refuses it first (403, tests/test_app.py)
        client, app, real_db, users):
    device_id = sign_in(client).get_json()["device"]["id"]
    assert client.delete(f"/api/devices/{device_id}").status_code == 200
    as_device(app, device_id)
    assert client.post("/api/devices/me/signout").get_json() == {"success": True}


def test_signout_never_touches_another_users_device(client, app, real_db, users, login_as):
    login_as(app, users[1])
    theirs = sign_in(client, "Theirs").get_json()["device"]["id"]
    login_as(app, users[0])
    as_device(app, theirs)  # a device id that belongs to another user: the caller's user does not own it
    assert client.post("/api/devices/me/signout").status_code == 404
    assert real_db.list_devices(users[1]["id"])[0]["revoked_at"] is None


def test_signout_is_the_only_device_route_open_to_a_device(client, app):
    as_device(app)
    assert client.post("/api/devices/me/signout").status_code == 404  # reached the handler (unknown id), not the 403 hook
    assert client.get("/api/devices").status_code == 403


def test_a_cloudflare_failure_on_enrol_is_503_device_not_added_and_writes_nothing(client, real_db, cloudflare):
    cloudflare.fail_create = True
    response = sign_in(client)
    assert response.status_code == 503
    assert response.get_json() == {"error": "This phone could not be added just now. Try again in a minute.",
                                   "code": "device_not_added"}
    assert real_db.list_devices(g_user_id(client)) == []


def test_a_row_failure_on_enrol_deletes_the_new_token(client, real_db, cloudflare):
    with patch.object(real_db, "create_device", side_effect=RuntimeError("disk full")):
        client.application.testing = False  # an unexpected error is a 500, not a raised exception
        response = sign_in(client)
    assert response.status_code == 500
    assert len(cloudflare.created) == 1 and cloudflare.live_ids() == []
    assert real_db.list_devices(g_user_id(client)) == []


def test_the_error_page_route_is_browser_only(client, app):
    as_device(app)
    assert client.get("/device-signin/error?code=device_not_added").status_code == 403


# --- sign-out deletes the device's own Access service token ---

def _token_of(cloudflare, device_id):
    return next(t.id for name, t in cloudflare.created if name == f"my-ai-device-{device_id}")


def _pending_tokens(real_db):
    with make_connection() as conn:
        return {r[0] for r in conn.execute("SELECT token_id FROM access_token_deletions")}


def test_signing_out_from_the_browser_deletes_only_that_devices_access_token(client, real_db, cloudflare):
    device_id = sign_in(client, "Lost").get_json()["device"]["id"]
    other = sign_in(client, "Kept").get_json()["device"]["id"]
    assert client.delete(f"/api/devices/{device_id}").get_json() == {"success": True}
    assert cloudflare.deleted == [_token_of(cloudflare, device_id)]
    assert cloudflare.live_ids() == [_token_of(cloudflare, other)]
    assert _pending_tokens(real_db) == set()


def test_a_device_signing_itself_out_deletes_its_own_access_token(client, app, real_db, cloudflare):
    own = sign_in(client, "Mine").get_json()["device"]["id"]
    other = sign_in(client, "Other").get_json()["device"]["id"]
    as_device(app, own)
    assert client.post("/api/devices/me/signout").get_json() == {"success": True}
    assert cloudflare.deleted == [_token_of(cloudflare, own)]
    assert cloudflare.live_ids() == [_token_of(cloudflare, other)]


@pytest.mark.parametrize("path", ["browser", "device"])
def test_a_cloudflare_failure_on_sign_out_still_signs_out_and_leaves_a_pending_deletion(
        client, app, real_db, users, cloudflare, path):
    device_id = sign_in(client).get_json()["device"]["id"]
    cloudflare.fail_delete = True
    if path == "browser":
        response = client.delete(f"/api/devices/{device_id}")
    else:
        as_device(app, device_id)
        response = client.post("/api/devices/me/signout")
    assert response.status_code == 200 and response.get_json() == {"success": True}
    assert real_db.list_devices(users[0]["id"])[0]["revoked_at"] is not None
    assert _pending_tokens(real_db) == {_token_of(cloudflare, device_id)}


def test_signing_out_twice_calls_cloudflare_once(client, app, real_db, cloudflare):
    device_id = sign_in(client).get_json()["device"]["id"]
    assert client.delete(f"/api/devices/{device_id}").status_code == 200
    assert client.delete(f"/api/devices/{device_id}").status_code == 200
    as_device(app, device_id)
    assert client.post("/api/devices/me/signout").status_code == 200
    assert cloudflare.deleted == [_token_of(cloudflare, device_id)]


def test_a_device_without_an_access_token_id_is_signed_out_as_before(client, real_db, users, cloudflare):
    device = real_db.create_device(users[0]["id"], "Old phone", "f" * 64, via="pairing")
    assert client.delete(f"/api/devices/{device['id']}").get_json() == {"success": True}
    assert real_db.list_devices(users[0]["id"])[0]["revoked_at"] is not None
    assert cloudflare.deleted == [] and _pending_tokens(real_db) == set()
