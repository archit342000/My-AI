"""The Anthropic chat target: URL and headers, request building, the replay window, errors and stream handling."""
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from backend import config
from backend.error_handling import ProviderError
from backend.providers import routing
from backend.providers.anthropic_request import to_anthropic_request
from backend.providers.anthropic_target import AnthropicTarget, api_root, request_headers, strip_thinking
from backend.providers.crypto import set_provider_key
from backend.providers.tests.fake_anthropic import fixture

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic_stream"
PROXY = "http://proxy:5001"
SECRET = "s3cret-" + "x" * 40
KEY = "sk-ant-DISTINCTIVE-target-key-0123456789"
BLOCK = {"type": "thinking", "thinking": "t", "signature": "sig=="}


@pytest.fixture(autouse=True)
def provider_secret():
    with patch("backend.config.PROVIDER_KEY_SECRET", SECRET):
        yield


@pytest.fixture
def url_check():
    with patch("backend.providers.routing.check_provider_url", new=AsyncMock()) as mock:
        yield mock


def _provider(db, base="https://api.anthropic.com", key=KEY, name="Claude"):
    provider = db.create_provider(name, "anthropic", base)
    db.upsert_provider_model(provider["id"], "claude-sonnet-5", 1000, {})
    if key is not None:
        set_provider_key(provider["id"], key)
    return provider


def _target(**kwargs):
    defaults = dict(provider_name="Claude", url="https://api.anthropic.com/v1/messages", upstream_model="claude-sonnet-5",
                    base_url="https://api.anthropic.com", headers=request_headers(KEY), _key=KEY)
    defaults.update(kwargs)
    return AnthropicTarget(**defaults)


class _Response:
    def __init__(self, text):
        self._lines = text.splitlines()

    async def aiter_lines(self):
        for line in self._lines:
            yield line


async def _collect(target, text):
    return [line async for line in target.lines(_Response(text))]


MESSAGES = [
    {"role": "user", "content": "first"},
    {"role": "assistant", "content": "a1", "anthropic_thinking": [BLOCK]},
    {"role": "user", "content": "second"},
    {"role": "assistant", "content": "", "anthropic_thinking": [BLOCK], "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "c1", "name": "f", "content": "r"},
]


def test_api_root_strips_slashes_and_one_trailing_v1():
    assert api_root("https://api.anthropic.com") == "https://api.anthropic.com"
    assert api_root("https://api.anthropic.com/") == "https://api.anthropic.com"
    assert api_root("https://api.anthropic.com/v1/") == "https://api.anthropic.com"
    assert api_root("https://gw.test/proxy/v1/v1") == "https://gw.test/proxy/v1"


def test_request_headers_carry_the_key_and_version_and_omit_a_missing_key():
    assert request_headers("k") == {"anthropic-version": "2023-06-01", "content-type": "application/json", "x-api-key": "k"}
    assert "x-api-key" not in request_headers(None)


@pytest.mark.anyio
async def test_the_factory_builds_the_url_and_headers_for_both_address_forms(provider_db, url_check):
    _provider(provider_db, "https://api.anthropic.com", name="A")
    _provider(provider_db, "https://api.anthropic.com/v1/", name="B")
    for name in ("A", "B"):
        target = await routing.resolve_chat_target(f"{name}/claude-sonnet-5", PROXY, {})
        assert isinstance(target, AnthropicTarget) and target.url == "https://api.anthropic.com/v1/messages"
        assert target.headers["x-api-key"] == KEY and target.headers["anthropic-version"] == "2023-06-01"
        assert target.upstream_model == "claude-sonnet-5" and target.wraps_errors is True and target.kind == "anthropic"
    assert url_check.await_count == 2


@pytest.mark.anyio
async def test_a_missing_key_is_the_readable_key_error(provider_db, url_check):
    _provider(provider_db, key=None)
    with pytest.raises(ProviderError) as info:
        await routing.resolve_chat_target("Claude/claude-sonnet-5", PROXY, {})
    assert info.value.message.startswith("Claude: the API key is missing or cannot be read")


@pytest.mark.anyio
async def test_the_address_refusal_names_the_provider(provider_db):
    _provider(provider_db)
    refusal = ProviderError("The provider address is not allowed.")
    with patch("backend.providers.routing.check_provider_url", new=AsyncMock(side_effect=refusal)):
        with pytest.raises(ProviderError) as info:
            await routing.resolve_chat_target("Claude/claude-sonnet-5", PROXY, {})
    assert info.value.message == "Claude: The provider address is not allowed."


def test_repr_never_contains_the_key():
    target = _target()
    assert KEY not in repr(target) and KEY not in str(target.__dict__.get("url")) and "Claude" in repr(target)


def test_prepare_equals_the_translator_output_with_the_upstream_model_and_default_max_tokens():
    payload = {"model": "Claude/claude-sonnet-5", "stream": True, "messages": [{"role": "user", "content": "hi"}], "temperature": 0.2}
    body = _target().prepare(payload)
    assert body == to_anthropic_request({**payload, "model": "claude-sonnet-5"}, config.ANTHROPIC_DEFAULT_MAX_TOKENS)
    assert body["model"] == "claude-sonnet-5" and "temperature" not in body and payload["model"] == "Claude/claude-sonnet-5"


def test_a_translation_error_becomes_a_readable_non_retryable_error_without_payload_text():
    payload = {"model": "m", "messages": [{"role": "assistant", "content": "SECRET body text"}]}
    with pytest.raises(ProviderError) as info:
        _target().prepare(payload)
    assert info.value.retryable is False and info.value.message.startswith("Claude: ")
    assert "SECRET" not in info.value.message and info.value.__cause__ is None and info.value.__suppress_context__ is True


def test_prepare_resets_usage():
    target = _target(usage={"prompt_tokens": 1})
    target.prepare({"model": "m", "messages": [{"role": "user", "content": "x"}]})
    assert target.usage is None


def test_the_replay_window_keeps_blocks_only_inside_the_open_tool_loop():
    out = strip_thinking(MESSAGES, 2)
    assert "anthropic_thinking" not in out[1] and out[3]["anthropic_thinking"] == [BLOCK]
    assert "anthropic_thinking" in MESSAGES[1]  # the input is untouched


def test_a_screenshot_or_skill_user_message_after_a_tool_message_does_not_start_a_new_loop():
    messages = MESSAGES + [{"role": "user", "content": [{"type": "text", "text": "screenshot"}]},
                           {"role": "assistant", "content": "", "anthropic_thinking": [BLOCK],
                            "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
                           {"role": "tool", "tool_call_id": "c2", "name": "f", "content": "r2"}]
    body = _target().prepare({"model": "m", "messages": messages, "tools": [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]})
    kept = [m for m in body["messages"] if m["role"] == "assistant" and m["content"][0]["type"] == "thinking"]
    assert len(kept) == 2


def test_prepare_drops_blocks_before_the_window_and_keeps_those_inside():
    body = _target().prepare({"model": "m", "messages": MESSAGES, "tools": [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]})
    assistants = [m for m in body["messages"] if m["role"] == "assistant"]
    assert [b["type"] for b in assistants[0]["content"]] == ["text"]
    assert assistants[1]["content"][0] == BLOCK


def test_a_sub_agent_history_with_the_task_message_first_keeps_every_block():
    messages = [{"role": "user", "content": "task"}] + MESSAGES[3:] + [{"role": "assistant", "content": "x", "anthropic_thinking": [BLOCK]}]
    assert strip_thinking(messages, 0)[1]["anthropic_thinking"] == [BLOCK]


def test_with_no_user_message_nothing_is_dropped():
    assert strip_thinking([{"role": "assistant", "content": "x", "anthropic_thinking": [BLOCK]}], -1)[0]["anthropic_thinking"] == [BLOCK]


def test_a_binding_error_is_retried_once_without_any_blocks_then_fails_with_a_fixed_sentence():
    target = _target()
    body = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": "Invalid `signature` in `thinking` block"}, "request_id": "req_01ABC"})
    first = target.error_for(400, body.encode())
    assert first.retryable is True and "Trying again" in first.message and "request_id=req_01ABC" in first.detail
    prepared = target.prepare({"model": "m", "messages": MESSAGES, "tools": [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]})
    assert all(b["type"] != "thinking" for m in prepared["messages"] for b in m["content"] if isinstance(m["content"], list))
    second = target.error_for(400, body.encode())
    assert second.retryable is False and "Start a new chat" in second.message and "signature" not in second.message


def test_other_errors_use_the_sentence_table_and_do_not_set_the_flag():
    target = _target()
    error = target.error_for(529, json.dumps({"type": "error", "error": {"type": "overloaded_error", "message": KEY}}))
    assert error.retryable is True and KEY not in error.message + error.detail
    assert target._drop_all_thinking is False


def test_connection_and_unreadable_errors():
    target = _target()
    assert target.connection_error().retryable is True and "could not be reached" in target.connection_error().message
    assert target.unreadable_error().retryable is False


@pytest.mark.anyio
async def test_lines_yield_the_fixture_translation_and_end_with_done_with_usage_set():
    target = _target()
    lines = await _collect(target, fixture("usage_cache"))
    expected = json.loads((FIXTURES / "usage_cache.expected.json").read_text())
    assert lines == expected["lines"] and lines[-1] == "data: [DONE]"
    assert target.usage == expected["usage"]


@pytest.mark.anyio
async def test_a_stream_cut_midway_raises_the_interrupted_error_and_usage_holds_the_partial_values():
    target = _target()
    cut = "\n".join(fixture("text_only").splitlines()[:8])
    with pytest.raises(ProviderError) as info:
        await _collect(target, cut)
    assert info.value.retryable is True and "interrupted" in info.value.message
    assert target.usage and target.usage["prompt_tokens"] == 25


@pytest.mark.anyio
async def test_a_second_attempt_starts_with_empty_usage_and_state():
    target = _target()
    await _collect(target, fixture("usage_cache"))
    target.prepare({"model": "m", "messages": [{"role": "user", "content": "x"}]})
    assert target.usage is None
    lines = await _collect(target, fixture("tool_use"))
    assert json.loads(lines[0][6:])["choices"][0]["delta"]["tool_calls"][0]["index"] == 0  # the tool counter was reset


@pytest.mark.anyio
async def test_a_failure_before_streaming_leaves_no_usage_for_the_next_attempt():
    target = _target()
    with pytest.raises(ProviderError):
        await _collect(target, "event: error\ndata: " + json.dumps({"type": "error", "error": {"type": "overloaded_error"}}))
    target.prepare({"model": "m", "messages": [{"role": "user", "content": "x"}]})
    assert target.usage is None


@pytest.mark.anyio
async def test_event_lines_blank_lines_and_comments_are_skipped():
    lines = await _collect(_target(), ": comment\n\n" + fixture("text_only"))
    assert lines[-1] == "data: [DONE]" and len(lines) == 4


def test_parse_json_translates_the_body_and_sets_usage():
    target = _target()
    body = json.loads((FIXTURES / "text.message.json").read_text())
    data = target.parse_json(body)
    assert data["choices"][0]["message"]["content"] == "Hi there" and target.usage == data["usage"] and target.usage["prompt_tokens"] == 8


def test_parse_json_raises_for_an_error_body():
    with pytest.raises(ProviderError, match="unavailable"):
        _target().parse_json({"type": "error", "error": {"type": "overloaded_error"}})


@pytest.mark.anyio
async def test_the_registered_factory_builds_an_anthropic_target_instead_of_raising_not_available(provider_db, url_check):
    _provider(provider_db)
    assert "anthropic" in routing.TARGET_FACTORIES
    target = await routing.resolve_chat_target("Claude/claude-sonnet-5", PROXY, {})
    assert isinstance(target, AnthropicTarget) and target.url == "https://api.anthropic.com/v1/messages"


@pytest.mark.anyio
async def test_a_reply_that_is_not_an_event_stream_is_the_non_retryable_unreadable_error():
    with pytest.raises(ProviderError) as info:
        await _collect(_target(), "<html>login page</html>")
    assert info.value.retryable is False and "could not be read" in info.value.message
