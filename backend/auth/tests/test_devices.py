import base64
import json
import re
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from backend import config
from backend.auth import access_tokens, devices, rate_limit
from backend.auth.access_tokens import AccessTokenError, ServiceToken
from backend.auth.providers import CloudflareAccessProvider, StaticProvider
from backend.auth.rate_limit import FixedWindowLimiter
from backend.auth.tests.fake_access_tokens import FakeAccessTokens

TEAM = "team.cloudflareaccess.com"
AUD = "aud-tag"
ISS = f"https://{TEAM}"
TOKEN = devices.TOKEN_PREFIX + "B" * 43
USER_ROW = {"id": "u1", "email": "u@x.io", "role": "admin", "is_active": True}
DEVICE_ROW = {"id": "d1", "name": "Pixel", "revoked_at": None, "access_client_id": "svc-1", "user": USER_ROW}


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class StubJWKS:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=self.key.public_key())


@pytest.fixture
def provider(key):
    return CloudflareAccessProvider(TEAM, AUD, jwks_client=StubJWKS(key))


def make_token(key, **over):
    now = int(time.time())
    claims = {"common_name": "svc-1", "aud": AUD, "iss": ISS, "iat": now, "exp": now + 300}
    claims.update(over)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


def headers(key, bearer=TOKEN, **over):
    h = {"Cf-Access-Jwt-Assertion": make_token(key, **over)}
    if bearer:
        h["Authorization"] = f"Bearer {bearer}"
    return h


@pytest.fixture
def db():
    with patch("backend.auth.devices.db") as mock:
        mock.get_device_with_user.return_value = DEVICE_ROW
        yield mock


@pytest.fixture
def events():
    with patch("backend.auth.devices.log_event") as mock:
        yield mock


@pytest.fixture
def cloudflare():
    """The fake Cloudflare client every enrolment uses (the real client's own logging is tested in test_access_tokens.py)."""
    fake = FakeAccessTokens()
    with patch("backend.auth.access_tokens.get_client", return_value=fake):
        yield fake


def stored_row(user_id, name, token_hash, **kw):
    return {"id": kw["device_id"], "name": name, "via": "signin"}


@pytest.fixture
def limiter():
    """A failure limiter with an explicit limit of 2 per minute and a clock the test moves."""
    clock = SimpleNamespace(now=1000.0)
    lim = FixedWindowLimiter(2, 60, clock=lambda: clock.now)
    lim.clock = clock
    with patch.object(rate_limit, "device_auth_limiter", lim):
        yield lim


def reasons(events):
    return [c.args[1]["reason"] for c in events.call_args_list if c.args[0] == "auth_device_rejected"]


def test_token_format_and_uniqueness():
    a, b = devices.generate_token(), devices.generate_token()
    assert re.fullmatch(r"mai_dev_[A-Za-z0-9_-]{43}", a)
    assert a != b


def test_hash_is_sha256_hex_and_differs_from_the_token():
    h = devices.hash_token(TOKEN)
    assert re.fullmatch(r"[0-9a-f]{64}", h) and h != TOKEN and h == devices.hash_token(TOKEN)


def test_payload_and_fragment_round_trip():
    with patch.multiple(config, PUBLIC_BASE_URL="https://my-ai.example.com"):
        payload = devices.build_signin_payload({"id": "d1", "name": "Pixel 9"}, TOKEN, ServiceToken("t-1", "cid.access", "sec"))
    assert payload == {"v": 1, "base_url": "https://my-ai.example.com",
                       "access": {"client_id": "cid.access", "client_secret": "sec"},
                       "device": {"id": "d1", "token": TOKEN}, "name": "Pixel 9"}
    encoded = devices.encode_payload(payload)
    assert "=" not in encoded
    assert json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))) == payload


def test_encode_payload_is_unpadded_base64url_of_the_compact_json():
    payload = {"v": 1, "name": "Pixel \u00e9", "x": "??>>"}
    encoded = devices.encode_payload(payload)
    assert "=" not in encoded and "+" not in encoded and "/" not in encoded
    assert json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))) == payload
    assert devices.encode_payload({"v": 1}).startswith("ey")


@pytest.mark.parametrize("raw,expected", [("  Pixel  ", "Pixel"), ("", None), ("   ", None), (None, None), (5, None),
                                          ("a" * 80, "a" * 80), ("a" * 81, None), ("\ud800", None)])
def test_validate_device_name(raw, expected):
    assert devices.validate_device_name(raw) == expected


def test_enroll_device_stores_the_hash_only_and_always_as_signin(db, events, cloudflare):
    db.create_device.side_effect = stored_row
    with patch.multiple(config, PUBLIC_BASE_URL="https://my-ai.example.com"):
        device, payload = devices.enroll_device({"id": "u1"}, "Pixel")
    token = payload["device"]["token"]
    user_id, name, stored_hash = db.create_device.call_args.args
    assert (user_id, name) == ("u1", "Pixel")
    assert stored_hash == devices.hash_token(token) and token not in (user_id, name, stored_hash)
    assert device["id"] == payload["device"]["id"] == db.create_device.call_args.kwargs["device_id"]


def test_enroll_device_creates_the_devices_own_token_first_and_stores_its_ids(db, events, cloudflare):
    order = []
    create = cloudflare.create
    cloudflare.create = lambda name: order.append("token") or create(name)
    db.create_device.side_effect = lambda *a, **kw: order.append("row") or stored_row(*a, **kw)
    device, payload = devices.enroll_device({"id": "u1"}, "Pixel")
    (name, access), = cloudflare.created
    kwargs = db.create_device.call_args.kwargs
    assert order == ["token", "row"]
    assert name == access_tokens.token_name(device["id"]) == f"my-ai-device-{kwargs['device_id']}"
    assert (kwargs["access_token_id"], kwargs["access_client_id"]) == (access.id, access.client_id)
    assert payload["access"] == {"client_id": access.client_id, "client_secret": access.client_secret}
    assert set(payload) == {"v", "base_url", "access", "device", "name"} and payload["v"] == 1


def test_two_enrolments_never_share_a_client_id_or_secret(db, events, cloudflare):
    db.create_device.side_effect = stored_row
    _, first = devices.enroll_device({"id": "u1"}, "Pixel")
    _, second = devices.enroll_device({"id": "u1"}, "Pixel")
    assert first["access"]["client_id"] != second["access"]["client_id"]
    assert first["access"]["client_secret"] != second["access"]["client_secret"]
    assert first["device"]["id"] != second["device"]["id"]


def test_a_cloudflare_failure_raises_and_stores_nothing(db, events, cloudflare):
    cloudflare.fail_create = True
    with pytest.raises(AccessTokenError):
        devices.enroll_device({"id": "u1"}, "Pixel")
    db.create_device.assert_not_called()
    events.assert_not_called()


def test_a_row_failure_deletes_the_token_it_made_and_reraises(db, events, cloudflare):
    db.create_device.side_effect = sqlite3.OperationalError("database is locked")
    with pytest.raises(sqlite3.OperationalError):
        devices.enroll_device({"id": "u1"}, "Pixel")
    (_, access), = cloudflare.created
    assert cloudflare.deleted == [access.id] and cloudflare.live_ids() == []
    events.assert_not_called()


def test_a_failed_delete_after_a_row_failure_still_reraises_the_row_error(db, events, cloudflare):
    db.create_device.side_effect = sqlite3.IntegrityError("UNIQUE constraint failed")
    cloudflare.fail_delete = True
    with pytest.raises(sqlite3.IntegrityError):
        devices.enroll_device({"id": "u1"}, "Pixel")
    (_, access), = cloudflare.created
    assert cloudflare.live_ids() == [access.id]
    events.assert_called_once_with("device_signin_cleanup_error", {"device_id": db.create_device.call_args.kwargs["device_id"],
                                                                   "access_token_id": access.id})


def test_enroll_device_logs_device_signed_in_and_never_the_token_or_secret(db, events, cloudflare):
    db.create_device.side_effect = stored_row
    with patch.multiple(config, PUBLIC_BASE_URL="https://my-ai.example.com", CF_ACCESS_API_TOKEN="api-token-value"):
        device, payload = devices.enroll_device({"id": "u1"}, "Pixel")
    events.assert_called_once_with("device_signed_in", {"device_id": device["id"], "via": "signin"})
    logged = json.dumps([c.args for c in events.call_args_list])
    for secret in (payload["device"]["token"], payload["access"]["client_secret"], "api-token-value"):
        assert secret not in logged


def test_signin_configured_needs_all_three():
    full = dict(PUBLIC_BASE_URL="https://h.example.com", CF_ACCOUNT_ID="0" * 32, CF_ACCESS_API_TOKEN="s")
    with patch.multiple(config, **full):
        assert devices.signin_configured() is True
    for name in full:
        with patch.multiple(config, **{**full, name: ""}):
            assert devices.signin_configured() is False


def test_is_device_request(provider, key):
    assert devices.is_device_request(provider, headers(key)) is True
    assert devices.is_device_request(provider, headers(key, bearer=None)) is False
    assert devices.is_device_request(provider, {"Authorization": "Bearer other_token"}) is False
    assert devices.is_device_request(provider, {"Authorization": "Basic abc"}) is False
    assert devices.is_device_request(StaticProvider("a@x.io"), headers(key)) is False
    assert devices.is_device_request(provider, {"Authorization": f"bearer   {TOKEN}"}) is True


def test_scheme_case_and_spacing_do_not_change_the_outcome(provider, key, db, events, limiter):
    h = headers(key, bearer=None) | {"Authorization": f"bEaReR  {TOKEN}"}
    assert devices.authenticate_device(provider, h).user is not None


def test_success_returns_the_user_with_the_user_role_and_touches(provider, key, db, events, limiter):
    out = devices.authenticate_device(provider, headers(key), now_ms=5000)
    assert out.user == {"id": "u1", "email": "u@x.io", "role": "user"}   # never the account's admin role
    assert out.device == {"id": "d1", "name": "Pixel"}
    db.get_device_with_user.assert_called_once_with(devices.hash_token(TOKEN))
    db.touch_device.assert_called_once_with("d1", 5000)
    assert limiter.try_acquire("svc-1") == (True, 0) and limiter.try_acquire("svc-1") == (True, 0)  # success used no quota
    assert reasons(events) == []


def test_invalid_jwt_is_401_counted_under_the_shared_key(provider, key, db, events, limiter):
    h = {"Cf-Access-Jwt-Assertion": "garbage", "Authorization": f"Bearer {TOKEN}"}
    with patch("backend.auth.providers.log_event"):
        out = devices.authenticate_device(provider, h)
    assert (out.status, out.body, out.user) == (401, {"error": "Unauthorized"}, None)
    assert reasons(events) == ["invalid_access_jwt"]
    assert list(limiter._windows) == [devices.UNVERIFIED_KEY]
    db.get_device_with_user.assert_not_called()


def test_jwt_missing_gives_401(provider, db, events, limiter):
    out = devices.authenticate_device(provider, {"Authorization": f"Bearer {TOKEN}"})
    assert out.status == 401 and reasons(events) == ["invalid_access_jwt"]


def test_missing_claim_logs_claim_names_not_values(provider, key, db, events, limiter):
    out = devices.authenticate_device(provider, headers(key, common_name=None, sub="secret-subject-value"))
    assert out.status == 401 and reasons(events) == ["missing_service_claim"]
    rejected = [c for c in events.call_args_list if c.args[0] == "auth_rejected"]
    assert rejected[0].args[1]["reason"] == "MissingServiceClaim"
    assert rejected[0].args[1]["claim_names"] == sorted(["aud", "exp", "iat", "iss", "sub"])
    assert "secret-subject-value" not in json.dumps([c.args for c in events.call_args_list])
    db.get_device_with_user.assert_not_called()


def test_a_custom_claim_name_is_honoured(provider, key, db, events, limiter):
    h = headers(key, common_name=None, sub="svc-1")  # the stored Client ID, carried in another claim
    assert devices.authenticate_device(provider, h).user is None
    with patch.object(config, "DEVICE_ACCESS_CLAIM", "sub"):
        assert devices.authenticate_device(provider, h).user is not None


def test_a_jwt_with_an_email_but_no_claim_is_refused(provider, key, db, events, limiter):
    out = devices.authenticate_device(provider, headers(key, common_name=None, email="u@x.io"))
    assert out.status == 401 and reasons(events) == ["missing_service_claim"]


def test_blank_claim_value_is_refused(provider, key, db, events, limiter):
    assert devices.authenticate_device(provider, headers(key, common_name="  ")).status == 401
    db.get_device_with_user.assert_not_called()


def test_the_devices_own_service_token_is_accepted(provider, key, db, events, limiter):
    out = devices.authenticate_device(provider, headers(key, common_name="svc-1"))
    assert out.status == 200 and out.user["id"] == "u1" and reasons(events) == []


def test_another_service_token_is_refused_counted_and_logged_by_reason_only(provider, key, db, events, limiter):
    out = devices.authenticate_device(provider, headers(key, common_name="other-token.access"))
    assert (out.status, out.body, out.user) == (401, {"error": "Unauthorized"}, None)
    assert reasons(events) == ["access_token_mismatch"]
    assert list(limiter._windows) == ["other-token.access"]
    logged = json.dumps([c.args for c in events.call_args_list])
    assert "other-token.access" not in logged and "svc-1" not in logged and TOKEN not in logged
    db.touch_device.assert_not_called()


@pytest.mark.parametrize("claim", ["abc123", "abc123.access.access", "ABC123.access", " abc123.access", "abc123.access "])
def test_the_claim_must_equal_the_stored_client_id_exactly(provider, key, db, events, limiter, claim):
    """`common_name` carries the Client ID exactly as Cloudflare returned it: no suffix, case or space folding."""
    db.get_device_with_user.return_value = {**DEVICE_ROW, "access_client_id": "abc123.access"}
    assert devices.authenticate_device(provider, headers(key, common_name="abc123.access")).status == 200
    out = devices.authenticate_device(provider, headers(key, common_name=claim))
    assert out.status == 401 and reasons(events) == ["access_token_mismatch"]


def test_a_device_with_no_stored_service_token_is_refused(provider, key, db, events, limiter):
    for stored in (None, ""):
        db.get_device_with_user.return_value = {**DEVICE_ROW, "access_client_id": stored}
        out = devices.authenticate_device(provider, headers(key))
        assert (out.status, out.user) == (401, None)
    assert reasons(events) == ["no_access_token", "no_access_token"]
    db.touch_device.assert_not_called()


def test_a_mismatch_is_limited_like_any_failure(provider, key, db, events, limiter):
    statuses = [devices.authenticate_device(provider, headers(key, common_name="other")).status for _ in range(3)]
    assert statuses == [401, 401, 429]


@pytest.mark.parametrize("bearer", ["mai_dev_short", "mai_dev_" + "!" * 43, "mai_dev_" + "B" * 44])
def test_malformed_token_is_401_without_a_lookup(provider, key, db, events, limiter, bearer):
    out = devices.authenticate_device(provider, headers(key, bearer=bearer))
    assert out.status == 401 and reasons(events) == ["malformed_device_token"]
    assert list(limiter._windows) == ["svc-1"]
    db.get_device_with_user.assert_not_called()


def test_unknown_token_is_401_and_counted_per_subject(provider, key, db, events, limiter):
    db.get_device_with_user.return_value = None
    out = devices.authenticate_device(provider, headers(key))
    assert out.status == 401 and reasons(events) == ["unknown_device_token"]
    assert list(limiter._windows) == ["svc-1"]


def test_over_the_limit_unknown_tokens_give_429_with_a_retry_time(provider, key, db, events, limiter):
    db.get_device_with_user.return_value = None
    assert [devices.authenticate_device(provider, headers(key)).status for _ in range(2)] == [401, 401]
    out = devices.authenticate_device(provider, headers(key))
    assert out.status == 429 and out.retry_after == 60 and out.body == {"error": "Too many requests; try again shortly."}
    limiter.clock.now += 61
    assert devices.authenticate_device(provider, headers(key)).status == 401


def test_over_the_limit_bad_jwts_give_429_under_the_shared_key(provider, db, events, limiter):
    h = {"Cf-Access-Jwt-Assertion": "garbage", "Authorization": f"Bearer {TOKEN}"}
    with patch("backend.auth.providers.log_event"):
        statuses = [devices.authenticate_device(provider, h).status for _ in range(3)]
    assert statuses == [401, 401, 429]


def test_a_flood_of_unknown_tokens_never_blocks_a_valid_device(provider, key, db, events, limiter):
    db.get_device_with_user.side_effect = lambda h: DEVICE_ROW if h == devices.hash_token(TOKEN) else None
    flood = [devices.authenticate_device(provider, headers(key, bearer=devices.generate_token())).status for _ in range(6)]
    assert flood == [401, 401, 429, 429, 429, 429]
    out = devices.authenticate_device(provider, headers(key))
    assert out.status == 200 and out.user["id"] == "u1"


def test_a_revoked_device_is_always_403_and_never_limited(provider, key, db, events, limiter):
    db.get_device_with_user.return_value = {**DEVICE_ROW, "revoked_at": 123}
    for _ in range(5):
        out = devices.authenticate_device(provider, headers(key))
        assert (out.status, out.body) == (403, {"error": "Forbidden", "code": "device_revoked"})
    assert limiter._windows == {}
    db.touch_device.assert_not_called()


def test_an_inactive_user_is_403_like_the_browser_path(provider, key, db, events, limiter):
    db.get_device_with_user.return_value = {**DEVICE_ROW, "user": {**USER_ROW, "is_active": False}}
    out = devices.authenticate_device(provider, headers(key))
    assert (out.status, out.body) == (403, {"error": "Forbidden"})
    db.touch_device.assert_not_called()


def test_a_database_error_propagates(provider, key, db, events, limiter):
    db.get_device_with_user.side_effect = RuntimeError("db down")
    with pytest.raises(RuntimeError):
        devices.authenticate_device(provider, headers(key))
    db.get_device_with_user.side_effect = None
    db.touch_device.side_effect = RuntimeError("db down")
    with pytest.raises(RuntimeError):
        devices.authenticate_device(provider, headers(key))


def test_log_events_hold_neither_the_token_nor_its_hash(provider, key, db, events, limiter):
    db.get_device_with_user.return_value = None
    devices.authenticate_device(provider, headers(key))
    db.get_device_with_user.return_value = {**DEVICE_ROW, "revoked_at": 1}
    devices.authenticate_device(provider, headers(key))
    logged = json.dumps([c.args for c in events.call_args_list])
    assert TOKEN not in logged and devices.hash_token(TOKEN) not in logged


def test_an_admin_accounts_device_is_rate_limited_like_a_user(provider, key, db, events, limiter):
    """The device user is never an admin, so the admin turn-limit exemption and every admin check do not apply."""
    out = devices.authenticate_device(provider, headers(key))
    assert USER_ROW["role"] == "admin" and out.user["role"] == "user"
    with patch.object(config, "RATE_LIMIT_EXEMPT_ADMIN", True):
        assert rate_limit.is_exempt(out.user) is False
