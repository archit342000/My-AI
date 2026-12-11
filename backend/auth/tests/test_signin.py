import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask, g

from backend import config
from backend.auth import devices, rate_limit, signin
from backend.auth.rate_limit import FixedWindowLimiter
from backend.auth.router import devices_bp, signin_bp
from backend.auth.tests.fake_access_tokens import FakeAccessTokens
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db

ORIGIN = "https://my-ai.example.com"
SIGNIN = dict(PUBLIC_BASE_URL=ORIGIN, CF_ACCOUNT_ID="0123456789abcdef" * 2, CF_ACCESS_API_TOKEN="the-api-token-value")
NOT_ADDED = "This phone could not be added just now. Try again in a minute."


@pytest.fixture
def real_db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_signin.db")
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
def clock():
    return SimpleNamespace(now=1000.0)


@pytest.fixture(autouse=True)
def cloudflare():
    """Every enrolment makes its Access token on this fake (no network)."""
    fake = FakeAccessTokens()
    with patch("backend.auth.access_tokens.get_client", return_value=fake):
        yield fake


@pytest.fixture(autouse=True)
def fresh_state(clock):
    rate_limit.reset_limiters()
    with patch.object(signin, "nonces", signin.NonceStore(clock=lambda: clock.now)):
        yield
    rate_limit.reset_limiters()


@pytest.fixture
def events():
    with patch("backend.auth.router.log_event") as router_events, patch("backend.auth.devices.log_event") as device_events:
        yield router_events, device_events


@pytest.fixture
def app(login_as):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(devices_bp, url_prefix="/api/devices")
    flask_app.register_blueprint(signin_bp, url_prefix="/device-signin")
    return flask_app


@pytest.fixture
def client(app, users, login_as):
    login_as(app, users[0])
    with patch.multiple(config, **SIGNIN):
        yield app.test_client()


def open_page(client, name="Pixel 9"):
    return client.get("/device-signin", query_string={"name": name})


def nonce_of(response):
    return re.search(r'data-nonce="([^"]+)"', response.get_data(as_text=True)).group(1)


def enroll(client, nonce, origin=ORIGIN, **kwargs):
    headers = {"Origin": origin} if origin is not None else {}
    return client.post("/api/devices/enroll", json={"nonce": nonce}, headers=headers, **kwargs)


def decode(fragment):
    return json.loads(base64.urlsafe_b64decode(fragment + "=" * (-len(fragment) % 4)))


def test_success_returns_the_payload_and_fragment_and_stores_a_signin_device(client, real_db, users):
    response = enroll(client, nonce_of(open_page(client)))
    assert response.status_code == 201
    body = response.get_json()
    payload = {k: v for k, v in body.items() if k != "fragment"}
    assert "link" not in body
    assert decode(body["fragment"]) == payload
    assert payload["name"] == "Pixel 9" and payload["base_url"] == ORIGIN
    stored = real_db.list_devices(users[0]["id"])
    assert [(d["name"], d["via"]) for d in stored] == [("Pixel 9", "signin")]
    assert real_db.get_device_with_user(devices.hash_token(payload["device"]["token"]))["id"] == stored[0]["id"]


def test_the_signin_page_is_silent_and_never_shows_email_name_or_a_payload(client):
    response = open_page(client, "  Pixel 9  ")
    text = response.get_data(as_text=True)
    assert response.status_code == 200 and "Signing you in" in text
    for absent in ("a@x.io", "Pixel 9", "Allow", "Cancel", "<button", "<a ", "cancelled",
                   "the-api-token-value", "fake-secret", ".access", "mai_dev_"):
        assert absent not in text
    assert re.search(r'<body data-nonce="[^"]+">', text)


def test_a_name_with_markup_appears_nowhere_on_the_page(client):
    name = '<script>alert("x")</script>\'"&'
    text = open_page(client, name).get_data(as_text=True)
    assert "alert" not in text and "&lt;script" not in text
    scripts = re.findall(r"<script>(.*?)</script>", text, re.S)
    assert scripts == [signin.SCRIPT]


def test_page_headers_and_a_csp_that_hashes_the_served_script_and_style(client):
    response = open_page(client)
    text = response.get_data(as_text=True)
    script = re.search(r"<script>(.*?)</script>", text, re.S).group(1)
    style = re.search(r"<style>(.*?)</style>", text, re.S).group(1)
    csp = response.headers["Content-Security-Policy"]
    assert "script-src 'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'" in csp
    assert "style-src 'sha256-" + base64.b64encode(hashlib.sha256(style.encode()).digest()).decode() + "'" in csp
    for directive in ("default-src 'none'", "connect-src 'self'", "form-action 'none'", "base-uri 'none'", "frame-ancestors 'none'"):
        assert directive in csp
    assert response.headers["Cache-Control"] == "no-store" and response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["X-Content-Type-Options"] == "nosniff" and response.headers["X-Frame-Options"] == "DENY"
    assert "onclick" not in text and "style=" not in text


def test_the_script_builds_its_navigation_from_the_documented_constants():
    script = signin.SCRIPT
    assert "'/device-signin/done#'" in script and "'error=' + " in script and "cancelled" not in script
    assert "'/api/devices/enroll'" in script and "go(body.fragment)" in script and "settled" in script
    assert "data-nonce" in script and "JSON.stringify({ nonce:" in script and "addEventListener" not in script
    assert "'error=network'" in script and "'server_error'" in script
    for code in signin.ERROR_CODES:
        assert f"'{code}'" in script


@pytest.mark.parametrize("path,code,status,patches", [
    ("/device-signin", "invalid_request", 400, {}),
    ("/device-signin?name=", "invalid_request", 400, {}),
    ("/device-signin?name=" + "a" * 81, "invalid_request", 400, {}),
    ("/device-signin?name=Pixel", "signin_not_configured", 503, {"CF_ACCESS_API_TOKEN": ""}),
    ("/device-signin?name=Pixel", "signin_not_configured", 503, {"CF_ACCOUNT_ID": ""}),
    ("/device-signin/error?code=device_not_added", "device_not_added", 503, {}),
])
def test_error_pages_carry_the_script_and_the_code(client, path, code, status, patches):
    with patch.dict(config.__dict__, patches):
        response = client.get(path)
    text = response.get_data(as_text=True)
    assert response.status_code == status
    assert f'data-error="{code}"' in text and signin.SCRIPT in text and 'data-nonce="' not in text


def test_over_the_enroll_limit_is_429_with_retry_after_on_the_page_and_the_post(client, real_db, users):
    limiter = FixedWindowLimiter(2, 60)
    with patch.object(rate_limit, "device_enroll_limiter", limiter):
        nonce = nonce_of(open_page(client))  # hit 1
        posted = enroll(client, nonce)  # hit 2
        page = open_page(client)
        over = enroll(client, "whatever")
    assert posted.status_code == 201
    assert page.status_code == 429 and int(page.headers["Retry-After"]) >= 1 and 'data-error="rate_limited"' in page.get_data(as_text=True)
    assert over.status_code == 429 and int(over.headers["Retry-After"]) >= 1 and over.get_json()["code"] == "rate_limited"
    assert len(real_db.list_devices(users[0]["id"])) == 1


def test_a_limited_post_does_not_consume_the_nonce(client, real_db, users):
    nonce = nonce_of(open_page(client))
    with patch.object(rate_limit, "device_enroll_limiter", FixedWindowLimiter(1, 60)) as limiter:
        limiter.try_acquire(users[0]["id"])
        assert enroll(client, nonce).status_code == 429
    assert enroll(client, nonce).status_code == 201


def test_an_exempt_admin_is_not_limited(client, app, real_db, login_as):
    admin = real_db.create_user("admin@x.io")
    login_as(app, {"id": admin["id"], "email": admin["email"], "role": "admin"})
    with patch.object(rate_limit, "device_enroll_limiter", FixedWindowLimiter(1, 60)), \
         patch.object(config, "RATE_LIMIT_EXEMPT_ADMIN", True):
        assert all(open_page(client).status_code == 200 for _ in range(3))


def test_signin_not_configured_on_post_leaves_the_nonce_valid(client, real_db, users):
    nonce = nonce_of(open_page(client))
    with patch.object(config, "CF_ACCOUNT_ID", ""):
        refused = enroll(client, nonce)
    assert refused.status_code == 503 and refused.get_json()["code"] == "signin_not_configured"
    assert real_db.list_devices(users[0]["id"]) == []
    assert enroll(client, nonce).status_code == 201


def assert_refused(response, status, code, real_db, users):
    assert response.status_code == status and response.get_json()["code"] == code
    assert real_db.list_devices(users[0]["id"]) == []


def test_a_reused_nonce_is_refused(client, real_db, users):
    nonce = nonce_of(open_page(client))
    assert enroll(client, nonce).status_code == 201
    second = enroll(client, nonce)
    assert second.status_code == 403 and second.get_json()["code"] == "invalid_nonce"
    assert len(real_db.list_devices(users[0]["id"])) == 1


def test_unknown_expired_and_missing_nonces_are_refused(client, real_db, users, clock):
    assert_refused(enroll(client, "not-a-nonce"), 403, "invalid_nonce", real_db, users)
    nonce = nonce_of(open_page(client))
    clock.now += config.DEVICE_SIGNIN_NONCE_TTL_SECONDS + 1
    assert_refused(enroll(client, nonce), 403, "invalid_nonce", real_db, users)
    assert_refused(client.post("/api/devices/enroll", json={}, headers={"Origin": ORIGIN}), 400, "invalid_request", real_db, users)
    assert_refused(client.post("/api/devices/enroll", json={"nonce": 5}, headers={"Origin": ORIGIN}), 400, "invalid_request", real_db, users)
    assert_refused(client.post("/api/devices/enroll", json={"nonce": ""}, headers={"Origin": ORIGIN}), 400, "invalid_request", real_db, users)


def test_another_users_nonce_is_refused_and_is_burned(client, app, real_db, users, login_as):
    nonce = nonce_of(open_page(client))
    login_as(app, users[1])
    assert_refused(enroll(client, nonce), 403, "invalid_nonce", real_db, users)
    login_as(app, users[0])
    assert_refused(enroll(client, nonce), 403, "invalid_nonce", real_db, users)


@pytest.mark.parametrize("origin", [None, "https://evil.example.com", "null", "http://my-ai.example.com",
                                    "https://my-ai.example.com:8443", ""])
def test_a_missing_or_foreign_origin_is_refused_and_creates_no_device(client, real_db, users, origin):
    nonce = nonce_of(open_page(client))
    assert_refused(enroll(client, nonce, origin=origin), 403, "bad_origin", real_db, users)
    assert enroll(client, nonce).status_code == 201  # the nonce was not consumed by the refused post


def test_the_old_error_code_is_accepted_nowhere():
    assert "signin_not_configured" in signin.ERROR_CODES and "pairing_not_configured" not in signin.ERROR_CODES
    assert "pairing_not_configured" not in signin.SCRIPT and "pairing_not_configured" not in signin.render_error("x")


def test_a_non_json_body_is_refused(client, real_db, users):
    response = client.post("/api/devices/enroll", data="nonce=x", content_type="text/plain", headers={"Origin": ORIGIN})
    assert_refused(response, 400, "invalid_request", real_db, users)
    assert response.get_json()["error"] == "Request body must be a JSON object"


def test_the_origin_falls_back_to_the_request_host_without_a_public_base_url(client, real_db, users):
    with patch.object(config, "PUBLIC_BASE_URL", ""):
        # sign-in needs PUBLIC_BASE_URL, so the origin rule is checked first and the flow stops at 503
        response = client.post("/api/devices/enroll", json={"nonce": "n"}, headers={"Origin": "http://localhost"})
        assert response.status_code == 503
        assert client.post("/api/devices/enroll", json={"nonce": "n"}, headers={"Origin": "http://evil"}).get_json()["code"] == "bad_origin"


def test_the_device_path_is_refused_on_every_signin_route(app, users, login_as):
    @app.before_request
    def as_device():
        g.device = {"id": "d1", "name": "Phone"}
    login_as(app, users[0])
    with patch.multiple(config, **SIGNIN):
        client = app.test_client()
        for response in (client.get("/device-signin?name=P"), client.get("/device-signin/done"),
                         client.get("/device-signin/error?code=device_not_added"),
                         client.post("/api/devices/enroll", json={"nonce": "n"}, headers={"Origin": ORIGIN})):
            assert response.status_code == 403 and response.get_json() == {"error": "Forbidden"}


def test_two_threads_consuming_one_nonce_have_one_winner():
    store = signin.NonceStore()
    nonce = store.issue("u1", "Pixel")
    results = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        results.append(store.consume(nonce, "u1"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("Pixel") == 1 and results.count(None) == 7


def test_nonce_store_expiry_cap_and_binding(clock):
    store = signin.NonceStore(clock=lambda: clock.now)
    with patch.object(config, "DEVICE_SIGNIN_MAX_PENDING", 2), patch.object(config, "DEVICE_SIGNIN_NONCE_TTL_SECONDS", 10):
        first, second = store.issue("u1", "A"), store.issue("u1", "B")
        third = store.issue("u1", "C")  # drops the oldest
        assert store.consume(first, "u1") is None
        assert store.consume(second, "u1") == "B" and store.consume(third, "u2") is None
        old = store.issue("u1", "D")
        clock.now += 11
        store.issue("u1", "E")  # purges the expired
        assert old not in store._pending and store.consume(old, "u1") is None
    store.reset()
    assert store._pending == {}


@pytest.mark.parametrize("value,expected", [
    ("https://my-ai.example.com", "https://my-ai.example.com"), ("HTTPS://My-AI.Example.com:443/", "https://my-ai.example.com"),
    ("http://localhost:80", "http://localhost"), ("http://localhost:5101/", "http://localhost:5101"),
    ("https://my-ai.example.com/path?q=1", "https://my-ai.example.com"), ("http://[::1]:5000", "http://[::1]:5000"),
    ("null", None), ("", None), (None, None), ("ftp://x", None), ("https://x:99999", None), ("https://", None)])
def test_normalise_origin(value, expected):
    assert signin.normalise_origin(value) == expected


def test_a_mixed_case_origin_of_the_configured_host_is_accepted(client):
    nonce = nonce_of(open_page(client))
    assert enroll(client, nonce, origin="HTTPS://MY-AI.example.com:443").status_code == 201


def test_the_done_page_is_plain_text_without_script(client):
    response = client.get("/device-signin/done")
    text = response.get_data(as_text=True)
    assert response.status_code == 200 and "You can return to the app" in text and "<script" not in text
    assert response.headers["Cache-Control"] == "no-store" and "script-src" not in response.headers["Content-Security-Policy"]


def test_nothing_logged_holds_the_token_the_nonce_or_the_secret(client, events):
    nonce = nonce_of(open_page(client))
    body = enroll(client, nonce).get_json()
    logged = json.dumps([c for e in events for c in e.call_args_list])
    for secret in (body["device"]["token"], nonce, body["fragment"], body["access"]["client_secret"], "the-api-token-value"):
        assert secret not in logged
    events[1].assert_any_call("device_signed_in", {"device_id": body["device"]["id"], "via": "signin"})


def test_the_enrolled_device_is_listed_with_via_and_is_revocable(client, real_db):
    body = enroll(client, nonce_of(open_page(client))).get_json()
    assert [d["via"] for d in client.get("/api/devices").get_json()] == ["signin"]
    assert client.delete(f"/api/devices/{body['device']['id']}").get_json() == {"success": True}
    assert client.get("/api/devices").get_json()[0]["revoked_at"] is not None


def test_the_stored_name_is_the_requested_one_never_one_from_the_post(client, real_db, users):
    nonce = nonce_of(open_page(client, "Pixel 9"))
    response = client.post("/api/devices/enroll", json={"nonce": nonce, "name": "Other"}, headers={"Origin": ORIGIN})
    assert response.status_code == 201 and response.get_json()["name"] == "Pixel 9"
    assert [d["name"] for d in real_db.list_devices(users[0]["id"])] == ["Pixel 9"]


# --- The look of the three pages (MA-150): token colours, the mark, the dots and the drawing, all inline ---

def _style(text):
    return re.search(r"<style>(.*?)</style>", text, re.S).group(1)


def test_the_signin_page_has_the_mark_the_name_and_the_working_dots(client):
    text = open_page(client).get_data(as_text=True)
    assert text.count("<circle") == 21 and 'class="mark"' in text and "<span>My AI</span>" in text
    assert re.search(
        r'class="work"><span class="dots"[^>]*><i></i><i></i><i></i></span><span>Signing you in\u2026</span>', text)


@pytest.mark.parametrize("code,sentence", [
    ("invalid_request", "The device name is missing or too long."),
    ("signin_not_configured", "Sign-in is not set up on this server. Ask its owner."),
    ("rate_limited", "Too many tries. Wait a minute and try again."),
    ("device_not_added", NOT_ADDED),
    ("network", "Something went wrong. Close this page and try again."),
])
def test_each_error_page_says_what_happened_and_what_to_do(code, sentence):
    text = signin.render_error(code)
    assert "<h1>Sign-in did not work</h1>" in text and f'<p class="mut">{sentence}</p>' in text
    assert '<p class="mut">You can close this page.</p>' in text and f'data-error="{code}"' in text  # muted, as drawn
    drawing = re.search(r'<svg class="draw".*?</svg>', text).group(0)
    assert "<button" not in text and "<path" not in drawing and "stroke" not in drawing
    # the "something broke" drawing as inline circles, as `drawing('broke')` of the design repo's kit.mjs
    assert '<svg class="draw" width="52" height="52" viewBox="0 0 48 48" fill="currentColor" aria-hidden="true">' in text
    assert text.count("<circle") == 21 and '<circle cx="6" cy="42" r="2"/>' in text and '<circle cx="24" cy="36" r="2.2"/>' in text


def test_the_done_page_has_the_mark_the_name_and_one_line_and_no_script(client):
    text = client.get("/device-signin/done").get_data(as_text=True)
    assert text.count("<circle") == 21 and "<span>My AI</span>" in text
    assert text.count("You can return to the app.") == 1
    assert "<script" not in text and "onclick" not in text


def test_the_style_holds_token_colours_for_day_and_night_and_nothing_from_elsewhere(client):
    style = _style(open_page(client).get_data(as_text=True))
    day = ("#F4F2EE", "#171A21", "#4A4F5A", "#08539E", "#2F8AE5")
    night = ("#070708", "#F4F5F7", "#A9ADB6", "#8FC2F4", "#5FA8EE")
    for token in day + night:
        assert token in style
    assert not re.search(r"#(1b1b1f|fff|e6e6ea|121214)\b", style.lower())
    assert "url(" not in style and "@import" not in style and "system-ui" in style
    assert "prefers-color-scheme:dark" in style


def test_the_dots_move_by_style_only_and_stand_still_under_less_motion(client):
    style = _style(open_page(client).get_data(as_text=True))
    assert ".dots i{" in style and "animation:dotBounce 1.4s ease-in-out infinite" in style
    assert "@keyframes dotBounce" in style
    assert "@media(prefers-reduced-motion:reduce){.dots i{animation:none}}" in style


@pytest.mark.parametrize("html", [signin.render_signin("n"), signin.render_error("rate_limited"),
                                  signin.render_error("device_not_added"), signin.render_done()])
def test_no_page_uses_a_style_attribute_or_loads_anything(html):
    for forbidden in ("style=", "url(", "<img", "<link", "src="):
        assert forbidden not in html


def test_the_csps_are_the_fixed_skeleton_with_the_computed_hashes():
    skeleton = ("default-src 'none'; script-src {script}; style-src {style}; connect-src 'self'; "
                "form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
    assert signin.PAGE_CSP == skeleton.format(script=signin.SCRIPT_HASH, style=signin.STYLE_HASH)
    assert signin.DONE_CSP == ("default-src 'none'; style-src " + signin.STYLE_HASH
                               + "; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")


# --- The phone's own Access token (MA-152): a Cloudflare failure adds no phone and shows the drawn page ---

def test_each_sign_in_gets_its_own_access_token_in_the_payload(client, real_db, users, cloudflare):
    first = enroll(client, nonce_of(open_page(client))).get_json()
    second = enroll(client, nonce_of(open_page(client))).get_json()
    assert first["access"]["client_id"] != second["access"]["client_id"]
    assert first["access"]["client_secret"] != second["access"]["client_secret"]
    assert [t.client_id for _, t in cloudflare.created] == [first["access"]["client_id"], second["access"]["client_id"]]
    assert decode(first["fragment"])["access"] == first["access"]


def test_a_cloudflare_failure_is_503_device_not_added_and_adds_no_phone(client, real_db, users, cloudflare):
    cloudflare.fail_create = True
    response = enroll(client, nonce_of(open_page(client)))
    assert response.status_code == 503
    assert response.get_json() == {"error": NOT_ADDED, "code": "device_not_added"}
    assert "Cloudflare" not in response.get_data(as_text=True)
    assert real_db.list_devices(users[0]["id"]) == [] and cloudflare.live_ids() == []


def test_the_error_page_for_a_phone_that_could_not_be_added(client):
    response = client.get("/device-signin/error", query_string={"code": "device_not_added"})
    text = response.get_data(as_text=True)
    assert response.status_code == 503
    assert "<h1>Sign-in did not work</h1>" in text and f'<p class="mut">{NOT_ADDED}</p>' in text
    assert '<p class="mut">You can close this page.</p>' in text and 'data-error="device_not_added"' in text
    assert "Cloudflare" not in text and f"<script>{signin.SCRIPT}</script>" in text
    assert response.headers["Content-Security-Policy"] == signin.PAGE_CSP
    assert response.headers["Cache-Control"] == "no-store" and response.headers["X-Frame-Options"] == "DENY"


@pytest.mark.parametrize("query", ["", "?code=", "?code=rate_limited", "?code=invalid_nonce", "?code=%3Cb%3Ex%3C%2Fb%3E"])
def test_the_error_page_shows_only_the_listed_codes_and_echoes_nothing(client, query):
    response = client.get("/device-signin/error" + query)
    text = response.get_data(as_text=True)
    assert response.status_code == 404 and 'data-error="server_error"' in text
    assert "<b>" not in text and "&lt;b&gt;" not in text and "invalid_nonce" not in text.split("<script>")[0]


def test_the_error_page_is_not_rate_limited(client):
    with patch.object(rate_limit, "device_enroll_limiter", FixedWindowLimiter(1, 60)):
        assert open_page(client).status_code == 200
        assert client.get("/device-signin/error?code=device_not_added").status_code == 503
        assert open_page(client).status_code == 429


def test_the_script_sends_shown_codes_to_the_error_page_and_the_rest_to_the_done_page():
    script = signin.SCRIPT
    assert signin.SHOWN_ENROL_ERRORS == ("device_not_added",) and "device_not_added" in signin.ERROR_CODES
    assert "var SHOW = '/device-signin/error?code=';" in script and "var SHOWN = ['device_not_added'];" in script
    assert script.index("SHOWN.indexOf(code) >= 0") < script.index("KNOWN.indexOf(code) < 0")
    assert "function navigate(url)" in script and "function go(fragment) { navigate(DONE + fragment); }" in script
    assert script.count("location.replace") == 1  # one guarded navigation for both outcomes
