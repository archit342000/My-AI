"""A chat turn on an OpenAI-compatible provider model, through the real handler, engine and registry, against a fake server."""
import json
from unittest.mock import AsyncMock, patch

import pytest

from backend.chat.handler import ChatHandler
from backend.database import response_cache
from backend.error_handling import ProviderError
from backend.providers.crypto import set_provider_key
from backend.providers.tests.fake_openai import FakeOpenAI, Reply

KEY = "sk-PIPELINE-DISTINCTIVE-key-0123456789"
MODEL = "Acme/gpt-up"


@pytest.fixture
def fake():
    with FakeOpenAI() as server:
        yield server


@pytest.fixture
def chat(provider_db, fake):
    """A chat on the provider's model, with the provider stored (key encrypted) and the SSRF check patched for loopback."""
    with patch("backend.config.PROVIDER_KEY_SECRET", "pipeline-secret-" + "p" * 40), \
         patch("backend.providers.routing.check_provider_url", new=AsyncMock()), \
         patch("backend.chat.handler.task_manager") as task_manager, \
         patch("backend.config.LLM_RETRY_DELAY", 0.01):
        task_manager.is_interrupted.return_value = False
        row = provider_db.create_provider("Acme", "openai", fake.base_url)
        provider_db.upsert_provider_model(row["id"], "gpt-up", 1000000, {})  # large: the registry window is what compaction reads
        set_provider_key(row["id"], KEY)
        response_cache.initialize_chat("chat_p", overwrite=True)
        provider_db.ensure_chat_exists("chat_p", "u1")
        provider_db.update_chat("chat_p", last_model=MODEL, system_prompt="System")
        provider_db.add_message(chat_id="chat_p", role="user", content="Hello there")
        yield provider_db


async def _turn(background=False):
    handler = ChatHandler("chat_p")
    run = handler._run_background_turn if background else handler._run_orchestrated_stream
    return [c async for c in run(user_message={"id": 2, "role": "user", "content": "How are you?"}, model_name=MODEL)]


@pytest.mark.anyio
async def test_a_streamed_turn_with_a_tool_call_reaches_the_client_without_the_usage_chunk(chat, fake):
    fake.enqueue(Reply(sse=[
        {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "Let me check."}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "unknown_tool", "arguments": ""}}]}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"q": "x"}'}}]}}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"total_tokens": 9}},
    ]))
    chunks = await _turn()
    text = "".join(chunks)
    assert "Let me check." in text and "unknown_tool" in text
    merged = [json.loads(c[6:]) for c in chunks if c.startswith("data: {") and '"tool_calls": [{"index"' in c]
    assert merged[0]["choices"][0]["delta"]["tool_calls"][0]["function"] == {"name": "unknown_tool", "arguments": '{"q": "x"}'}
    assert "total_tokens" not in text and "usage" not in text
    request = fake.requests[0]
    assert request["headers"]["authorization"] == f"Bearer {KEY}" and request["body"]["model"] == "gpt-up"
    assert KEY not in text


@pytest.mark.anyio
async def test_a_401_turn_sends_the_provider_error_text_as_the_error_event(chat, fake):
    fake.enqueue(Reply(status=401, json={"error": {"message": f"Incorrect API key provided: {KEY}", "code": "invalid_api_key"}}))
    chunks = await _turn(background=True)
    events = [json.loads(c[6:]) for c in chunks if c.startswith("data: {") and '"error"' in c]
    assert events and events[-1]["error"] == "Acme: the API key was rejected. Ask an admin to check it in the provider settings."
    assert KEY not in "".join(chunks) and len(fake.requests) == 1


@pytest.mark.anyio
async def test_the_turn_error_is_a_provider_error_at_the_engine_level(chat, fake):
    fake.enqueue(Reply(status=429, json={"error": {"code": "insufficient_quota"}}))
    from backend.inference import InferenceEngine
    with pytest.raises(ProviderError):
        await InferenceEngine().chat([{"role": "user", "content": "x"}], model=MODEL, skip_compression=True)
