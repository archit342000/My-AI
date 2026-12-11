import json
from unittest.mock import patch

import httpx
import pytest

from backend import config
from backend.auth import access_tokens
from backend.auth.access_tokens import AccessTokenClient, AccessTokenError, ServiceToken

ACCOUNT = "0123456789abcdef0123456789abcdef"
API_TOKEN = "api-token-VALUE-never-logged"
SECRET = "client-secret-VALUE-never-logged"
TOKEN_ID = "6f1a2b3c-0000-4000-8000-000000000001"
BASE = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/access/service_tokens"


def envelope(result=None, success=True, errors=None):
    return {"success": success, "errors": errors or [], "messages": [], "result": result}


CREATED = envelope({"id": TOKEN_ID, "client_id": "abc123.access", "client_secret": SECRET, "name": "my-ai-device-d1"})


class Recorder:
    """An httpx transport that answers with `handler` and records every request."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.handler(request)


def client_for(handler):
    recorder = Recorder(handler)
    return AccessTokenClient(ACCOUNT, API_TOKEN, transport=httpx.MockTransport(recorder)), recorder


@pytest.fixture
def events():
    with patch("backend.auth.access_tokens.log_event") as mock:
        yield mock


def assert_nothing_secret(events, error=None):
    logged = json.dumps([c.args for c in events.call_args_list])
    assert API_TOKEN not in logged and SECRET not in logged
    if error is not None:
        text = f"{error!r} {error} {error.__cause__!r} {error.__context__!r}"
        assert API_TOKEN not in text and SECRET not in text


def test_token_name_ties_the_token_to_the_device():
    assert access_tokens.token_name("0193a1b2-c3db-7000-8111-22223333444b") == "my-ai-device-0193a1b2-c3db-7000-8111-22223333444b"


def test_create_posts_the_name_and_a_forever_duration_and_returns_the_three_fields(events):
    client, recorder = client_for(lambda r: httpx.Response(201, json=CREATED))
    token = client.create("my-ai-device-d1")
    assert token == ServiceToken(TOKEN_ID, "abc123.access", SECRET)
    (request,) = recorder.requests
    assert request.method == "POST" and str(request.url) == BASE
    assert request.headers["Authorization"] == f"Bearer {API_TOKEN}"
    assert json.loads(request.content) == {"name": "my-ai-device-d1", "duration": "forever"}
    events.assert_called_once_with("access_token_created", {"access_token_id": TOKEN_ID, "name": "my-ai-device-d1"})
    assert_nothing_secret(events)


def test_the_secret_is_hidden_from_repr():
    token = ServiceToken(TOKEN_ID, "abc123.access", SECRET)
    assert SECRET not in repr(token) and "abc123.access" in repr(token)


@pytest.mark.parametrize("handler,status", [
    (lambda r: httpx.Response(403, json=envelope(success=False, errors=[{"code": 10000, "message": "Authentication error"}])), 403),
    (lambda r: httpx.Response(500, text="oops"), 500),
    (lambda r: httpx.Response(200, json=envelope(success=False)), 200),
    (lambda r: httpx.Response(201, text="not json"), 201),
    (lambda r: httpx.Response(201, json=["a list"]), 201),
    (lambda r: httpx.Response(201, json=envelope({"id": TOKEN_ID, "client_id": "abc123.access"})), 201),
    (lambda r: httpx.Response(201, json=envelope({"id": TOKEN_ID, "client_id": "", "client_secret": SECRET})), 201),
    (lambda r: httpx.Response(301, headers={"Location": "https://elsewhere.example.com/"}), 301),
])
def test_every_unusable_answer_fails_closed_with_one_request(events, handler, status):
    client, recorder = client_for(handler)
    with pytest.raises(AccessTokenError) as raised:
        client.create("my-ai-device-d1")
    assert len(recorder.requests) == 1  # no retry, no redirect followed
    events.assert_called_once_with("access_token_create_error",
                                   {"name": "my-ai-device-d1", "status": status, "error": "AccessTokenError"})
    assert_nothing_secret(events, raised.value)


@pytest.mark.parametrize("exc", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow")])
def test_a_transport_failure_or_timeout_fails_closed_with_one_request(events, exc):
    def handler(request):
        raise exc
    client, recorder = client_for(handler)
    with pytest.raises(AccessTokenError) as raised:
        client.create("my-ai-device-d1")
    assert len(recorder.requests) == 1
    events.assert_called_once_with("access_token_create_error",
                                   {"name": "my-ai-device-d1", "status": None, "error": type(exc).__name__})
    assert_nothing_secret(events, raised.value)


def test_delete_sends_one_delete_for_the_token(events):
    client, recorder = client_for(lambda r: httpx.Response(200, json=envelope({"id": TOKEN_ID})))
    client.delete(TOKEN_ID)
    (request,) = recorder.requests
    assert request.method == "DELETE" and str(request.url) == f"{BASE}/{TOKEN_ID}"
    assert request.headers["Authorization"] == f"Bearer {API_TOKEN}"
    events.assert_called_once_with("access_token_deleted", {"access_token_id": TOKEN_ID, "already_gone": False})


def test_delete_of_a_token_that_is_already_gone_counts_as_done(events):
    client, _ = client_for(lambda r: httpx.Response(404, json=envelope(success=False)))
    client.delete(TOKEN_ID)
    events.assert_called_once_with("access_token_deleted", {"access_token_id": TOKEN_ID, "already_gone": True})


@pytest.mark.parametrize("handler,status", [
    (lambda r: httpx.Response(403, json=envelope(success=False)), 403),
    (lambda r: httpx.Response(502, text="bad gateway"), 502),
    (lambda r: httpx.Response(200, json=envelope(success=False)), 200),
])
def test_a_failed_delete_raises_with_one_request(events, handler, status):
    client, recorder = client_for(handler)
    with pytest.raises(AccessTokenError) as raised:
        client.delete(TOKEN_ID)
    assert len(recorder.requests) == 1
    events.assert_called_once_with("access_token_delete_error",
                                   {"access_token_id": TOKEN_ID, "status": status, "error": "AccessTokenError"})
    assert_nothing_secret(events, raised.value)


def test_a_delete_timeout_raises_with_one_request(events):
    def handler(request):
        raise httpx.ReadTimeout("slow")
    client, recorder = client_for(handler)
    with pytest.raises(AccessTokenError):
        client.delete(TOKEN_ID)
    assert len(recorder.requests) == 1
    events.assert_called_once_with("access_token_delete_error",
                                   {"access_token_id": TOKEN_ID, "status": None, "error": "ReadTimeout"})


def test_get_client_reads_the_settings_at_call_time():
    other = "fedcba9876543210fedcba9876543210"
    with patch.multiple(config, CF_ACCOUNT_ID=other, CF_ACCESS_API_TOKEN="later-token"), \
         patch("backend.auth.access_tokens.AccessTokenClient") as made:
        assert access_tokens.get_client() is made.return_value
    made.assert_called_once_with(other, "later-token")
