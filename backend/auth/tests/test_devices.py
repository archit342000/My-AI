import base64
import json
import re
import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from backend import config
from backend.auth import devices, rate_limit
from backend.auth.providers import CloudflareAccessProvider, StaticProvider
from backend.auth.rate_limit import FixedWindowLimiter

TEAM = "team.cloudflareaccess.com"
AUD = "aud-tag"
ISS = f"https://{TEAM}"
TOKEN = devices.TOKEN_PREFIX + "B" * 43
USER_ROW = {"id": "u1", "email": "u@x.io", "role": "admin", "is_active": True}
DEVICE_ROW = {"id": "d1", "name": "Pixel", "revoked_at": None, "user": USER_ROW}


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


def test_payload_and_link_round_trip():
    with patch.multiple(config, PUBLIC_BASE_URL="https://my-ai.example.com", SYNC_ACCESS_CLIENT_ID="cid.access",
                        SYNC_ACCESS_CLIENT_SECRET="sec"):
        payload = devices.build_pairing_payload({"id": "d1", "name": "Pixel 9"}, TOKEN)
    assert payload == {"v": 1, "base_url": "https://my-ai.example.com",
                       "access": {"client_id": "cid.access", "client_secret": "sec"},
                       "device": {"id": "d1", "token": TOKEN}, "name": "Pixel 9"}
    link = devices.pairing_link(payload)
    assert link.startswith("myai://pair?p=")
    encoded = link[len("myai://pair?p="):]
    assert "=" not in encoded
    assert json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))) == payload


def test_encode_payload_is_unpadded_base64url_of_the_compact_json_and_is_the_link_p():
    payload = {"v": 1, "name": "Pixel \u00e9", "x": "??>>"}
    encoded = devices.encode_payload(payload)
    assert "=" not in encoded and "+" not in encoded and "/" not in encoded
    assert json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))) == payload
    assert devices.pairing_link(payload) == "myai://pair?p=" + encoded
    assert devices.encode_payload({"v": 1}).startswith("ey")


@pytest.mark.parametrize("raw,expected", [("  Pixel  ", "Pixel"), ("", None), ("   ", None), (None, None), (5, None),
                                          ("a" * 80, "a" * 80), ("a" * 81, None), ("\ud800", None)])
def test_validate_device_name(raw, expected):
    assert devices.validate_device_name(raw) == expected


def test_enroll_device_stores_the_hash_only_and_returns_the_payload_of_the_link(db, events):
    db.create_device.side_effect = lambda user_id, name, token_hash, via: {"id": "d9", "name": name, "via": via}
    with patch.multiple(config, PUBLIC_BASE_URL="https://my-ai.example.com", SYNC_ACCESS_CLIENT_ID="cid.access",
                        SYNC_ACCESS_CLIENT_SECRET="sec"):
        device, payload = devices.enroll_device({"id": "u1"}, "Pixel", "signin")
    token = payload["device"]["token"]
    user_id, name, stored_hash, via = db.create_device.call_args.args
    assert (user_id, name, via) == ("u1", "Pixel", "signin")
    assert stored_hash == devices.hash_token(token) and token not in (user_id, name, stored_hash)
    assert device["id"] == "d9" and payload["device"]["id"] == "d9"
    assert devices.pairing_link(payload).endswith(devices.encode_payload(payload))


def test_enroll_device_logs_the_via_and_never_the_token_or_secret(db, events):
    db.create_device.side_effect = lambda user_id, name, token_hash, via: {"id": "d9", "name": name, "via": via}
    with patch.multiple(config, PUBLIC_BASE_URL="https://my-ai.example.com", SYNC_ACCESS_CLIENT_ID="cid.access",
                        SYNC_ACCESS_CLIENT_SECRET="sec-value"):
        _, payload = devices.enroll_device({"id": "u1"}, "Pixel", "pairing")
    events.assert_called_once_with("device_paired", {"device_id": "d9", "via": "pairing"})
    logged = json.dumps(events.call_args_list)
    assert payload["device"]["token"] not in logged and "sec-value" not in logged


def test_pairing_configured_needs_all_three():
    full = dict(PUBLIC_BASE_URL="https://h.example.com", SYNC_ACCESS_CLIENT_ID="i", SYNC_ACCESS_CLIENT_SECRET="s")
    with patch.multiple(config, **full):
        assert devices.pairing_configured() is True
    for name in full:
        with patch.multiple(config, **{**full, name: ""}):
            assert devices.pairing_configured() is False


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
    h = headers(key, common_name=None, sub="svc-2")
    assert devices.authenticate_device(provider, h).user is None
    with patch.object(config, "DEVICE_ACCESS_CLAIM", "sub"):
        assert devices.authenticate_device(provider, h).user is not None


def test_a_jwt_with_an_email_but_no_claim_is_refused(provider, key, db, events, limiter):
    out = devices.authenticate_device(provider, headers(key, common_name=None, email="u@x.io"))
    assert out.status == 401 and reasons(events) == ["missing_service_claim"]


def test_blank_claim_value_is_refused(provider, key, db, events, limiter):
    assert devices.authenticate_device(provider, headers(key, common_name="  ")).status == 401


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
