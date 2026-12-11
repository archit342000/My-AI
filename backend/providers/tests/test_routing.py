"""Chat routing: registry hits and misses, the OpenAI target, the factory seam, key handling and error conversion."""
import json
import logging
import traceback
from unittest.mock import AsyncMock, patch

import pytest

from backend.error_handling import ProviderError
from backend.providers import routing
from backend.providers.routing import TARGET_FACTORIES, OpenAITarget, ProxyTarget, resolve_chat_target

PROXY = "http://proxy:5001"
PROXY_HEADERS = {"Content-Type": "application/json"}
SECRET = "s3cret-" + "x" * 40
KEY = "sk-DISTINCTIVE-routing-key-9876543210"


@pytest.fixture(autouse=True)
def provider_secret():
    with patch("backend.config.PROVIDER_KEY_SECRET", SECRET):
        yield


@pytest.fixture
def url_check():
    with patch("backend.providers.routing.check_provider_url", new=AsyncMock()) as mock:
        yield mock


def _openai(db, key=KEY, name="Acme", models=("gpt-up",), enabled=True):
    from backend.providers.crypto import set_provider_key
    provider = db.create_provider(name, "openai", "https://api.acme.test/v1", enabled=enabled)
    for model in models:
        db.upsert_provider_model(provider["id"], model, 1000, {})
    if key is not None:
        set_provider_key(provider["id"], key)
    return provider


async def _resolve(model):
    return await resolve_chat_target(model, PROXY, PROXY_HEADERS)


@pytest.mark.anyio
async def test_registry_miss_without_provider_db_is_the_proxy():
    target = await _resolve("some-live-only-model")
    assert isinstance(target, ProxyTarget)
    assert target.url == PROXY + "/api/models/v1/chat/completions"
    assert target.headers == PROXY_HEADERS and target.upstream_model == "some-live-only-model"


@pytest.mark.anyio
async def test_live_only_llamacpp_model_missing_from_the_registry_keeps_its_bare_id(provider_db):
    provider_db.create_provider("llamacpp", "llamacpp", PROXY)
    target = await _resolve("Qwen/live-only-model")
    assert isinstance(target, ProxyTarget) and target.upstream_model == "Qwen/live-only-model"
    assert target.url == PROXY + "/api/models/v1/chat/completions"


@pytest.mark.anyio
async def test_a_registered_llamacpp_model_goes_to_the_proxy(provider_db):
    llama = provider_db.create_provider("llamacpp", "llamacpp", PROXY)
    provider_db.upsert_provider_model(llama["id"], "Qwen/a", 100, {})
    target = await _resolve("Qwen/a")
    assert isinstance(target, ProxyTarget) and target.upstream_model == "Qwen/a" and target.headers == PROXY_HEADERS


@pytest.mark.anyio
async def test_openai_provider_gives_the_direct_url_bearer_key_and_upstream_model(provider_db, url_check):
    _openai(provider_db)
    target = await _resolve("Acme/gpt-up")
    assert isinstance(target, OpenAITarget)
    assert target.url == "https://api.acme.test/v1/chat/completions"
    assert target.headers["Authorization"] == f"Bearer {KEY}"
    assert target.upstream_model == "gpt-up" and target.provider_name == "Acme" and target.wraps_errors
    url_check.assert_awaited_once_with("https://api.acme.test/v1")


@pytest.mark.anyio
async def test_disabled_provider_or_model_never_gets_the_key(provider_db, url_check):
    _openai(provider_db, enabled=False)
    target = await _resolve("Acme/gpt-up")
    assert isinstance(target, ProxyTarget) and target.upstream_model == "Acme/gpt-up" and KEY not in repr(target.headers)
    url_check.assert_not_awaited()


@pytest.mark.anyio
async def test_disabled_model_is_the_proxy(provider_db, url_check):
    provider = _openai(provider_db)
    provider_db.upsert_provider_model(provider["id"], "gpt-up", 1000, {}, enabled=False)
    assert isinstance(await _resolve("Acme/gpt-up"), ProxyTarget)


@pytest.mark.anyio
async def test_openai_without_a_key_omits_authorization(provider_db, url_check):
    _openai(provider_db, key=None)
    target = await _resolve("Acme/gpt-up")
    assert "Authorization" not in target.headers


@pytest.mark.anyio
async def test_an_unreadable_key_becomes_a_readable_error_without_the_plaintext(provider_db, url_check):
    provider = _openai(provider_db)
    with patch("backend.config.PROVIDER_KEY_SECRET", "another-" + "z" * 40):
        with pytest.raises(ProviderError) as info:
            await _resolve("Acme/gpt-up")
    assert info.value.message == "Acme: the API key is missing or cannot be read. Ask an admin to set it again."
    assert KEY not in "".join(traceback.format_exception(info.value))
    assert info.value.__cause__ is None and info.value.__suppress_context__
    assert provider["id"]


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["sk-with space", "sk-tab\tkey", "sk-ünïcode-key", "sk-line\nbreak"])
async def test_a_key_that_cannot_be_a_header_is_refused_without_echoing_it(provider_db, url_check, bad):
    _openai(provider_db, key=None)
    with patch("backend.providers.routing.crypto.get_provider_key", return_value=bad):
        with pytest.raises(ProviderError) as info:
            await _resolve("Acme/gpt-up")
    assert info.value.message.startswith("Acme: the API key is missing or cannot be read")
    assert bad.strip() not in info.value.message and "ünï" not in "".join(traceback.format_exception(info.value))


@pytest.mark.anyio
async def test_the_address_check_refusal_names_the_provider(provider_db):
    _openai(provider_db)
    refusal = ProviderError("The provider address is not allowed.")
    with patch("backend.providers.routing.check_provider_url", new=AsyncMock(side_effect=refusal)):
        with pytest.raises(ProviderError) as info:
            await _resolve("Acme/gpt-up")
    assert info.value.message == "Acme: The provider address is not allowed." and info.value.retryable is False


@pytest.mark.anyio
async def test_a_kind_without_a_factory_is_not_available_yet(provider_db):
    provider = provider_db.create_provider("Claude", "anthropic", "https://api.anthropic.test")
    provider_db.upsert_provider_model(provider["id"], "c1", 1, {})
    without = {k: v for k, v in TARGET_FACTORIES.items() if k != "anthropic"}
    with patch.dict(TARGET_FACTORIES, without, clear=True), pytest.raises(ProviderError) as info:
        await _resolve("Claude/c1")
    assert info.value.message == "Claude: this provider type is not available yet."


@pytest.mark.anyio
async def test_a_registered_factory_is_used_for_its_kind(provider_db):
    provider = provider_db.create_provider("Claude", "anthropic", "https://api.anthropic.test")
    provider_db.upsert_provider_model(provider["id"], "c1", 1, {})
    sentinel = ProxyTarget(url="fake", upstream_model="c1")
    seen = {}

    async def factory(prov, model, proxy_url, proxy_headers):
        seen.update(provider=prov["name"], model=model["model_id"])
        return sentinel

    with patch.dict(TARGET_FACTORIES, {"anthropic": factory}):
        assert await _resolve("Claude/c1") is sentinel
    assert seen == {"provider": "Claude", "model": "c1"}


@pytest.mark.anyio
async def test_a_database_error_propagates():
    with patch("backend.providers.registry.resolve_routing_id", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError, match="db down"):
            await _resolve("x")


@pytest.mark.anyio
async def test_the_real_lookup_is_used_with_provider_db(provider_db, url_check):
    _openai(provider_db)
    assert isinstance(await _resolve("Acme/gpt-up"), OpenAITarget)
    assert isinstance(await _resolve("Acme/not-registered"), ProxyTarget)


@pytest.mark.anyio
async def test_repr_never_contains_the_key(provider_db, url_check):
    _openai(provider_db)
    target = await _resolve("Acme/gpt-up")
    assert KEY not in repr(target) and KEY not in str(target)
    assert KEY not in repr(ProxyTarget(url="u", headers={}))


def _target():
    return OpenAITarget(provider_name="Acme", url="u", upstream_model="m", base_url="https://api.acme.test/v1",
                        headers={}, _key=KEY)


class _Response:
    def __init__(self, lines):
        self._lines = lines

    async def aiter_lines(self):
        for line in self._lines:
            yield line


async def _collect(target, lines):
    return [line async for line in target.lines(_Response(lines))]


@pytest.mark.anyio
async def test_proxy_target_is_the_identity():
    target = ProxyTarget(url="u", headers={}, upstream_model="m")
    payload = {"model": "m", "top_k": 4}
    assert target.prepare(payload) is payload
    data = {"choices": []}
    assert target.parse_json(data) is data
    lines = ["data: {}", "", "data: [DONE]"]
    assert await _collect(target, lines) == lines
    assert target.usage is None and target.wraps_errors is False


def test_openai_target_prepare_uses_the_upstream_model_and_allow_list():
    body = _target().prepare({"model": "Acme/m", "messages": [], "stream": True, "top_k": 1})
    assert body["model"] == "m" and "top_k" not in body and body["stream_options"] == {"include_usage": True}


@pytest.mark.anyio
async def test_usage_only_chunk_is_removed_and_stored():
    usage_line = 'data: ' + json.dumps({"choices": [], "usage": {"total_tokens": 7}})
    keep = 'data: ' + json.dumps({"choices": [{"delta": {"content": "x"}}]})
    target = _target()
    assert await _collect(target, [keep, usage_line, "", "data: [DONE]"]) == [keep, "", "data: [DONE]"]
    assert target.usage == {"total_tokens": 7}


@pytest.mark.anyio
async def test_in_stream_error_chunk_raises_a_readable_error_without_the_key():
    chunk = 'data: ' + json.dumps({"error": {"message": f"bad key {KEY}", "code": "invalid_api_key"}})
    with pytest.raises(ProviderError) as info:
        await _collect(_target(), [chunk])
    assert KEY not in "".join(traceback.format_exception(info.value)) and not info.value.retryable


@pytest.mark.anyio
async def test_malformed_in_stream_error_payload_gives_the_fixed_sentence_and_logs_nothing_with_the_key(caplog):
    chunk = 'data: ' + json.dumps({"error": f"echo {KEY}"})
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ProviderError) as info:
            await _collect(_target(), [chunk])
    assert info.value.message == "Acme rejected the request." and not info.value.retryable
    assert KEY not in caplog.text
    assert KEY not in "".join(traceback.format_exception(info.value))


@pytest.mark.anyio
@pytest.mark.parametrize("code,retryable", [("server_error", True), ("weird", False), ("rate_limit_exceeded", True)])
async def test_in_stream_error_codes(code, retryable):
    chunk = 'data: ' + json.dumps({"error": {"code": code}})
    with pytest.raises(ProviderError) as info:
        await _collect(_target(), [chunk])
    assert info.value.retryable is retryable


@pytest.mark.anyio
async def test_unparseable_lines_pass_through_for_the_engine_to_handle():
    assert await _collect(_target(), ["data: {not json", ": keepalive"]) == ["data: {not json", ": keepalive"]


def test_parse_json_returns_the_body_stores_usage_and_raises_on_an_error_body():
    target = _target()
    body = {"choices": [{"message": {"content": "x"}}], "usage": {"total_tokens": 3}}
    assert target.parse_json(body) is body and target.usage == {"total_tokens": 3}
    with pytest.raises(ProviderError) as info:
        target.parse_json({"error": {"code": "insufficient_quota", "message": KEY}})
    assert KEY not in info.value.message and info.value.retryable is False
    with pytest.raises(ProviderError) as info:
        target.parse_json({"error": f"echo {KEY}"})
    assert info.value.message == "Acme rejected the request."


def test_error_for_and_connection_error_name_the_provider():
    target = _target()
    assert target.error_for(401, "").message.startswith("Acme: the API key was rejected")
    assert target.connection_error().retryable is True


MESSAGES_WITH_THINKING = [
    {"role": "user", "content": "q"},
    {"role": "assistant", "content": "a", "anthropic_thinking": [{"type": "thinking", "thinking": "t", "signature": "s"}],
     "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
]


def test_the_proxy_target_removes_anthropic_thinking_and_keeps_the_rest():
    proxy = ProxyTarget(url="u", upstream_model="m")
    payload = {"model": "m", "messages": MESSAGES_WITH_THINKING}
    out = proxy.prepare(payload)
    assert all("anthropic_thinking" not in m for m in out["messages"]) and out["messages"][1]["tool_calls"] == MESSAGES_WITH_THINKING[1]["tool_calls"]
    assert "anthropic_thinking" in MESSAGES_WITH_THINKING[1]
    plain = {"model": "m", "messages": [{"role": "user", "content": "x"}]}
    assert proxy.prepare(plain) is plain


def test_the_admin_sentence_for_an_unreadable_key_says_what_to_do_and_the_chat_one_still_asks_an_admin(provider_db):
    provider = _openai(provider_db)
    with patch("backend.config.PROVIDER_KEY_SECRET", "another-" + "z" * 40):
        with pytest.raises(ProviderError) as admin:
            routing.read_provider_key(provider, admin=True)
        with pytest.raises(ProviderError) as chat:
            routing.read_provider_key(provider)
    assert admin.value.message == "The key is missing or cannot be read. Set it again."
    assert chat.value.message == "Acme: the API key is missing or cannot be read. Ask an admin to set it again."
