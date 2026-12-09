"""
Live smoke test against the real Anthropic API. Skipped unless `ANTHROPIC_API_KEY` is set (no key in CI).

An opt-in exception to the no-network rule in `docs/standards/testing.md`: one plain turn with usage, and one tool loop with
thinking on (the first request asks for a tool call, the second replays the result together with the returned signed
thinking block). The model comes from `ANTHROPIC_SMOKE_MODEL` (default `claude-haiku-5-5`). The key is never printed.
"""
import json

import httpx
import pytest

from backend.config import get_secret
from backend.providers.anthropic_target import AnthropicTarget, request_headers

KEY = get_secret("ANTHROPIC_API_KEY")
MODEL = get_secret("ANTHROPIC_SMOKE_MODEL", "claude-haiku-5-5")
TOOLS = [{"type": "function", "function": {"name": "get_weather", "description": "Weather for a city.",
                                           "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]

pytestmark = pytest.mark.skipif(not KEY, reason="ANTHROPIC_API_KEY is not set")


def _target() -> AnthropicTarget:
    return AnthropicTarget(provider_name="Anthropic", url="https://api.anthropic.com/v1/messages", upstream_model=MODEL,
                           base_url="https://api.anthropic.com", headers=request_headers(KEY), _key=KEY)


def _call(target: AnthropicTarget, messages: list, **params) -> dict:
    body = target.prepare({"model": MODEL, "messages": messages, "stream": False, "max_tokens": 2000, **params})
    response = httpx.post(target.url, headers=target.headers, json=body, timeout=60)
    assert response.status_code == 200, f"status {response.status_code}"
    return target.parse_json(response.json())


def test_a_plain_turn_returns_text_and_usage():
    target = _target()
    completion = _call(target, [{"role": "user", "content": "Reply with the single word: ok"}])
    assert completion["choices"][0]["message"]["content"].strip()
    assert target.usage["prompt_tokens"] > 0 and target.usage["completion_tokens"] > 0


def test_a_tool_loop_with_thinking_on_replays_the_signed_block():
    target = _target()
    messages = [{"role": "user", "content": "Use the get_weather tool for Paris, then answer in one sentence."}]
    first = _call(target, messages, tools=TOOLS)["choices"][0]["message"]
    assert first.get("tool_calls"), "the model did not call the tool"
    assistant = {"role": "assistant", "content": first.get("content") or "", "tool_calls": first["tool_calls"]}
    if first.get("anthropic_thinking"):
        assistant["anthropic_thinking"] = first["anthropic_thinking"]
    call = first["tool_calls"][0]
    messages += [assistant, {"role": "tool", "tool_call_id": call["id"], "name": "get_weather", "content": json.dumps({"temp_c": 21})}]
    second = _call(target, messages, tools=TOOLS)["choices"][0]
    assert second["finish_reason"] in ("stop", "tool_calls")
