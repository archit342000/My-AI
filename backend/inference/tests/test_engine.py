import traceback
import pytest
import threading
import time
import json
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch, MagicMock, AsyncMock
import httpx
from backend.error_handling import ProviderError
from backend.inference.engine import InferenceEngine
from backend.providers import routing as routing_module
from backend.providers.crypto import set_provider_key
from pathlib import Path
from backend.providers.tests.fake_anthropic import FakeAnthropic, Reply as AnthropicReply, fixture as sse_fixture
from backend.providers.tests.fake_openai import FakeOpenAI, Reply, default_stream
import multiprocessing

class MockLlamaCppHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass # Suppress logging

    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)
        payload = json.loads(body.decode('utf-8'))
        
        if self.path in ['/v1/chat/completions', '/api/models/v1/chat/completions']:
            if payload.get('stream'):
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                
                chunks = [
                    {"choices": [{"delta": {"content": "<think>\nThinking..."}}]},
                    {"choices": [{"delta": {"content": "</think>\nHello "}}]},
                    {"choices": [{"delta": {"content": "World"}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "test_tool", "arguments": '{"a":1}'}}]}}]},
                    {"timings": {"prompt_n": 10}}
                ]
                for chunk in chunks:
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode('utf-8'))
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                resp = {
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": "<think>\nThinking...\n</think>\nHello World",
                            "tool_calls": [{"id": "call_1", "function": {"name": "test_tool", "arguments": "{}"}}]
                        }
                    }],
                    "timings": {"prompt_n": 10}
                }
                self.wfile.write(json.dumps(resp).encode('utf-8'))
        
        elif self.path in ['/v1/embeddings', '/api/models/v1/embeddings']:
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            
            inputs = payload.get('input', [])
            if isinstance(inputs, str): inputs = [inputs]
            
            data = [{"embedding": [0.1, 0.2, 0.3]} for _ in inputs]
            resp = {"data": data}
            self.wfile.write(json.dumps(resp).encode('utf-8'))
            
        elif self.path == '/api/models/load':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"status": "ok"}')
        
        else:
            self.send_response(404)
            self.end_headers()

@pytest.fixture(scope="module")
def mock_server():
    server = HTTPServer(('127.0.0.1', 0), MockLlamaCppHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()

@pytest.fixture
def engine(mock_server):
    # Reset singleton before test
    InferenceEngine._instance = None
    
    with patch('backend.config.AI_PROXY_URL', mock_server), \
         patch.dict('os.environ', {"AI_PROXY_URL": mock_server}):
         
         eng = InferenceEngine()
         yield eng
    
    InferenceEngine._instance = None


@pytest.fixture(autouse=True)
def mock_logger():
    with patch('backend.inference.engine.log_event'), \
         patch('backend.inference.engine.log_llm_call'), \
         patch('backend.inference.engine.log_embedding_call'):
         yield


@pytest.mark.anyio
async def test_engine_singleton(mock_server):
    InferenceEngine._instance = None
    with patch('backend.config.AI_PROXY_URL', mock_server), \
         patch.dict('os.environ', {"AI_PROXY_URL": mock_server}):
        eng1 = InferenceEngine()
        eng2 = InferenceEngine()
        assert eng1 is eng2

@pytest.mark.anyio
async def test_engine_start(engine):
    assert await engine.start() is True

@pytest.mark.anyio
async def test_engine_chat(engine):
    messages = [{"role": "user", "content": "Hi"}]
    res = await engine.chat(messages, model="test-model", chat_template_kwargs={"enable_thinking": True})
    assert res["choices"][0]["message"]["content"] == "<think>\nThinking...\n</think>\nHello World"

@pytest.mark.anyio
async def test_engine_chat_error(engine):
    with patch.object(engine, '_request', side_effect=Exception("API Error")):
        with pytest.raises(Exception, match="API Error"):
            await engine.chat([{"role": "user", "content": "Hi"}], model="test-model")

@pytest.mark.anyio
async def test_engine_stream(engine):
    messages = [{"role": "user", "content": "Hi"}]
    chunks = []
    async for chunk in engine.stream(messages, model="test-model", chat_template_kwargs={"enable_thinking": True}):
        chunks.append(chunk)
    
    assert len(chunks) == 5
    for chunk in chunks:
        assert chunk.startswith("data: ")
    # The logging block in finally happens, but we patched it out

@pytest.mark.anyio
async def test_engine_stream_error(engine):
    with patch('httpx.AsyncClient.stream', side_effect=Exception("Stream Error")):
        with pytest.raises(Exception, match="Stream Error"):
            async for _ in engine.stream([{"role": "user", "content": "Hi"}], model="test-model"):
                pass

@pytest.mark.anyio
async def test_engine_embed(engine):
    res = await engine.embed("Test input", model="test-embed")
    assert len(res) == 1
    assert res[0] == [0.1, 0.2, 0.3]
    
    res2 = await engine.embed(["Test 1", "Test 2"], model="test-embed")
    assert len(res2) == 2
    assert res2[0] == [0.1, 0.2, 0.3]
    assert res2[1] == [0.1, 0.2, 0.3]

@pytest.mark.anyio
async def test_engine_embed_error(engine):
    with patch.object(engine, '_request', side_effect=Exception("Embed Error")):
        with pytest.raises(Exception, match="Embed Error"):
            await engine.embed("Test input", model="test-embed")

def test_engine_embed_sync(engine):
    res = engine.embed_sync("Test input", model="test-embed")
    assert len(res) == 1
    assert res[0] == [0.1, 0.2, 0.3]

@pytest.mark.anyio
async def test_ensure_model_loaded(engine):
    # This will hit MockLlamaCppHandler's /api/models/load endpoint successfully
    await engine.ensure_model_loaded("test-model")
        
    # Error handling
    with patch('httpx.AsyncClient.request', side_effect=Exception("Load Error")), \
         patch('backend.inference.engine.log_event') as mock_log:
        await engine.ensure_model_loaded("test-model")
        mock_log.assert_called_with("ensure_model_loaded_error", {"error": "Load Error", "model": "test-model"})

@pytest.mark.anyio
async def test_request(engine):
    res = await engine._request("POST", f"{engine.proxy_url}/v1/chat/completions", {"stream": False}, 10.0)
    assert res.status_code == 200

def test_get_headers(engine):
    h = engine._get_headers()
    assert h["Content-Type"] == "application/json"

def test_normalize_messages(engine):
    messages = [
        {"role": "system", "content": "You are AI", "name": None},
        {"role": "user", "content": "Hello", "extra": "remove_me", "tool_calls": None},
        {"role": "event", "content": "ignored"},
        {"role": "assistant", "content": "Hi", "reasoning_content": "Thinking", "tool_calls": [{"index": 0}], "tool_call_id": None},
        {"role": "tool", "content": {"message": "Image attached", "screenshot_ref": "invalid_path", "mime_type": "image/jpeg"}},
        {"role": "tool", "content": "Pure text", "tool_call_id": "call_1"},
        {"role": "assistant", "content": "Done"}
    ]
    
    norm = engine._normalize_messages(messages)
    
    # event is skipped
    assert len(norm) == 6
    assert norm[0]["role"] == "system"
    assert "name" not in norm[0]
    assert "extra" not in norm[1]
    assert "tool_calls" not in norm[1]
    
    # Assistant reasoning woven
    assert norm[2]["role"] == "assistant"
    assert norm[2]["content"] == "Hi"
    assert norm[2]["reasoning_content"] == "Thinking"
    assert norm[2]["tool_calls"][0]["type"] == "function" # Enforced by normalization
    assert "tool_call_id" not in norm[2]
    
    # Invalid screenshot path results in fallback message
    assert norm[3]["role"] == "tool"
    assert norm[3]["content"] == "Image attached"
    
    # Pure text tool
    assert norm[4]["role"] == "tool"
    assert norm[4]["content"] == "Pure text"
    
    # Assistant no reasoning, no tools
    assert norm[5]["role"] == "assistant"
    assert norm[5]["content"] == "Done"
    assert "tool_calls" not in norm[5]

def test_normalize_messages_multimodal(engine):
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "hello"}]}
    ]
    norm = engine._normalize_messages(messages)
    assert norm[0]["content"] == [{"type": "text", "text": "hello"}]
    
    # If not user, should dump JSON
    messages2 = [
        {"role": "system", "content": [{"type": "text", "text": "hello"}]}
    ]
    norm2 = engine._normalize_messages(messages2)
    assert norm2[0]["content"] == '[{"type": "text", "text": "hello"}]'

def test_reconstruct_raw_response(engine):
    # Test standard/Qwen model
    raw_standard = engine._reconstruct_raw_response(
        model="Qwen/Qwen2.5-72B-Instruct",
        content="Hello standard",
        reasoning="Standard thoughts",
        tool_calls=None
    )
    assert raw_standard == "<think>\nStandard thoughts\n</think>\nHello standard"

    # Test standard model with tool calls
    raw_standard_tc = engine._reconstruct_raw_response(
        model="Qwen/Qwen2.5-72B-Instruct",
        content="Hello tool",
        reasoning=None,
        tool_calls=[{"function": {"name": "get_weather", "arguments": '{"city": "Paris"}'}}]
    )
    assert raw_standard_tc == 'Hello tool\n<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>'

    # Test Gemma model
    raw_gemma = engine._reconstruct_raw_response(
        model="Google/Gemma-2-9b-it",
        content="Hello gemma",
        reasoning="Gemma thoughts",
        tool_calls=[{"function": {"name": "get_weather", "arguments": '{"city": "Paris"}'}}]
    )
    assert raw_gemma == "<|channel>thought\nGemma thoughts\n<channel|>\nHello gemma\n<|tool_call>call:get_weather{\"city\": \"Paris\"}<tool_call|>"

@pytest.mark.anyio
async def test_chat_retry_reasoning_only(engine):
    # Mock responses: 1st is reasoning-only, 2nd is valid
    resp1 = MagicMock()
    resp1.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": "", "reasoning_content": "Thinking..."}}]
    }
    resp2 = MagicMock()
    resp2.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": "Hello", "reasoning_content": "Thinking..."}}]
    }
    
    with patch.object(engine, '_request', side_effect=[resp1, resp2]):
        with patch('backend.config.LLM_RETRY_COUNT', 3), \
             patch('backend.config.LLM_RETRY_DELAY', 0.01):
            res = await engine.chat([{"role": "user", "content": "Hi"}], model="test-model")
            assert res["choices"][0]["message"]["content"] == "Hello"
            assert engine._request.call_count == 2

@pytest.mark.anyio
async def test_chat_retry_invalid_tool_json(engine):
    # Mock responses: 1st has invalid tool JSON, 2nd is valid
    resp1 = MagicMock()
    resp1.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant", 
                "content": None, 
                "tool_calls": [{"function": {"name": "test", "arguments": 'not_json'}}] # Unsalvageable JSON
            }
        }]
    }
    resp2 = MagicMock()
    resp2.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant", 
                "content": None, 
                "tool_calls": [{"function": {"name": "test", "arguments": '{"a": 1}'}}]
            }
        }]
    }
    
    with patch.object(engine, '_request', side_effect=[resp1, resp2]):
        with patch('backend.config.LLM_RETRY_COUNT', 3), \
             patch('backend.config.LLM_RETRY_DELAY', 0.01):
            res = await engine.chat([{"role": "user", "content": "Hi"}], model="test-model")
            assert res["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] == '{"a": 1}'
            assert engine._request.call_count == 2

@pytest.mark.anyio
async def test_stream_retry_reasoning_only(engine):
    # Mock stream data
    # Stream 1: Only reasoning
    stream1_data = [
        'data: {"choices": [{"delta": {"reasoning_content": "Thinking..."}}]}',
        'data: [DONE]'
    ]
    # Stream 2: Valid content
    stream2_data = [
        'data: {"choices": [{"delta": {"content": "Hello"}}]}',
        'data: [DONE]'
    ]
    
    class MockStream:
        def __init__(self, data):
            self.data = data
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def aiter_lines(self):
            for line in self.data:
                yield line
        def raise_for_status(self): pass

    with patch('httpx.AsyncClient.stream', side_effect=[MockStream(stream1_data), MockStream(stream2_data)]):
        with patch('backend.config.LLM_RETRY_COUNT', 3), \
             patch('backend.config.LLM_RETRY_DELAY', 0.01):
            chunks = []
            async for chunk in engine.stream([{"role": "user", "content": "Hi"}], model="test-model"):
                chunks.append(chunk)
                
            assert any("Thinking..." in c for c in chunks)
            assert any("__redact__" in c for c in chunks)
            assert any("Hello" in c for c in chunks)
            notice = next(json.loads(c[6:])["message"] for c in chunks if "__redact__" in c)
            assert notice == "Checking the answer again…" and "..." not in notice

@pytest.mark.anyio
async def test_stream_retry_on_exception(engine):
    # Mock stream: 1st raises exception, 2nd is valid
    stream2_data = [
        'data: {"choices": [{"delta": {"content": "Recovered"}}]}',
        'data: [DONE]'
    ]
    
    class MockStream:
        def __init__(self, data):
            self.data = data
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def aiter_lines(self):
            for line in self.data:
                yield line
        def raise_for_status(self): pass

    with patch('httpx.AsyncClient.stream', side_effect=[Exception("Network Error"), MockStream(stream2_data)]):
        with patch('backend.config.LLM_RETRY_COUNT', 3), \
             patch('backend.config.LLM_RETRY_DELAY', 0.01):
            chunks = []
            async for chunk in engine.stream([{"role": "user", "content": "Hi"}], model="test-model"):
                chunks.append(chunk)
                
            assert any("__redact__" in c for c in chunks)
            assert any("Recovered" in c for c in chunks)
            notice = next(json.loads(c[6:])["message"] for c in chunks if "__redact__" in c)
            assert notice == "The model did not respond. Trying again…"  # fixed text: no exception text, no "..."
            assert "Network Error" not in notice


@pytest.mark.anyio
async def test_engine_chat_proxy_mode(engine):
    # Mock proxy-parsed response: reasoning_content is already populated and stripped
    proxy_response = MagicMock()
    proxy_response.json.return_value = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": "Hello World",
                "reasoning_content": "Thinking..."
            }
        }],
        "timings": {"prompt_n": 10}
    }
    
    with patch.object(engine, '_request', return_value=proxy_response):
        with patch.object(engine, 'proxy_url', "http://proxy-mock"):
            res = await engine.chat([{"role": "user", "content": "Hi"}], model="test-model")
            
            # Assert that client preserves reasoning_content exactly as returned by proxy without double parsing
            assert res["choices"][0]["message"]["content"] == "Hello World"
            assert res["choices"][0]["message"]["reasoning_content"] == "Thinking..."

@pytest.mark.anyio
async def test_engine_stream_proxy_mode(engine):
    from unittest.mock import AsyncMock
    # Mock proxy-parsed stream responses
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    
    async def mock_aiter_lines():
        lines = [
            'data: {"choices": [{"delta": {"reasoning_content": "Thinking..."}}]}',
            'data: {"choices": [{"delta": {"content": "Hello World"}}]}',
            'data: [DONE]'
        ]
        for line in lines:
            yield line
            
    mock_resp.aiter_lines = mock_aiter_lines
    
    mock_context = MagicMock()
    mock_context.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_context.__aexit__ = AsyncMock()
    
    with patch('httpx.AsyncClient.stream', return_value=mock_context):
        with patch.object(engine, 'proxy_url', "http://proxy-mock"):
            chunks = []
            async for chunk in engine.stream([{"role": "user", "content": "Hi"}], model="test-model"):
                chunks.append(chunk)
                
            assert len(chunks) == 2
            assert "reasoning_content" in chunks[0]
            assert "content" in chunks[1]

def test_log_llm_call_exception_resilience(engine):
    # Mock log_llm_call to raise an exception
    with patch('backend.inference.engine.log_llm_call', side_effect=Exception("Database lock error")), \
         patch('backend.inference.engine.logger.warning') as mock_warn:
         
         # Call _log_llm_call: it should handle exception and log warning
         engine._log_llm_call(
             payload={},
             response_text="Hello",
             model="test",
             chat_id="chat_1",
             duration=1.0,
             call_type="test"
         )
         
         mock_warn.assert_called_once()
         assert "Failed to log LLM call" in mock_warn.call_args[0][0]

def test_salvage_json_arguments(engine):
    # Test valid JSON passes through unchanged
    assert engine._salvage_json_arguments('{"a": 1}') == '{"a": 1}'
    assert engine._salvage_json_arguments('{}') == '{}'
    
    # Test unquoted keys are repaired
    assert engine._salvage_json_arguments('{a: 1}') == '{"a": 1}'
    assert engine._salvage_json_arguments('{a: "hello", b: 2}') == '{"a": "hello", "b": 2}'
    
    # Test trailing commas in dicts/arrays are stripped
    assert engine._salvage_json_arguments('{"a": 1,}') == '{"a": 1}'
    assert engine._salvage_json_arguments('[1, 2, ]') == '[1, 2]'
    
    # Test auto-closing unbalanced curly braces
    assert engine._salvage_json_arguments('{"a": 1') == '{"a": 1}'
    assert engine._salvage_json_arguments('{"a": {"b": 2') == '{"a": {"b": 2}}'
    
    # Test single-quoted / Python dictionary parsing
    assert json.loads(engine._salvage_json_arguments("{'a': 1, 'b': 'val'}")) == {"a": 1, "b": "val"}
    
    # Test unclosed double quotes inside string values
    assert json.loads(engine._salvage_json_arguments('{"a": "hello')) == {"a": "hello"}
    assert json.loads(engine._salvage_json_arguments('{"a": "hello", "b": "val')) == {"a": "hello", "b": "val"}
    
    # Test invalid formatting that cannot be saved returns None
    assert engine._salvage_json_arguments('not_json') is None

def test_is_generation_valid(engine):
    # Valid content
    is_valid, _ = engine._is_generation_valid("Hello world", None)
    assert is_valid
    
    # Invalid empty content
    is_valid, _ = engine._is_generation_valid("", None)
    assert not is_valid
    is_valid, _ = engine._is_generation_valid("   ", None)
    assert not is_valid

    # Valid tool calls
    valid_tc = [{"function": {"name": "test_tool", "arguments": '{"test": 123}'}}]
    is_valid, repaired = engine._is_generation_valid("", valid_tc)
    assert is_valid
    assert repaired == valid_tc

    # Invalid tool calls (JSON decode error)
    invalid_tc = [{"function": {"name": "test_tool", "arguments": "{invalid json}"}}]
    is_valid, _ = engine._is_generation_valid("", invalid_tc)
    assert not is_valid

    # Tool call with thought token in name
    is_valid, _ = engine._is_generation_valid("", [{"function": {"name": "test_<think>_tool", "arguments": '{"test": 123}'}}])
    assert not is_valid
    
    # Tool call with thought token in arguments
    is_valid, _ = engine._is_generation_valid("", [{"function": {"name": "test_tool", "arguments": '{"test": "<think>some thought</think>"}'}}])
    assert not is_valid
    
    # Tool call with tool call token in arguments
    is_valid, _ = engine._is_generation_valid("", [{"function": {"name": "test_tool", "arguments": '{"test": "<|tool_call>call:other_tool{}<tool_call|>"}'}}])
    assert not is_valid

    # Test JSON repair and purity
    repairable_tc = [{"function": {"name": "test_tool", "arguments": '{"arg": "val'}}]
    is_valid, repaired = engine._is_generation_valid("", repairable_tc)
    assert is_valid
    assert repaired is not None
    assert repaired[0]["function"]["arguments"] == '{"arg": "val"}'
    assert repairable_tc[0]["function"]["arguments"] == '{"arg": "val'  # check purity (no mutation)


@pytest.mark.anyio
async def test_engine_chat_gemma4_tool_call_parser(engine):
    with patch.object(engine, '_request') as mock_request:
        mock_request.return_value = MagicMock(status_code=200)
        mock_request.return_value.json.return_value = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "Hello",
                }
            }]
        }
        await engine.chat([{"role": "user", "content": "Hi"}], model="Google/Gemma4-26B-A4B-it")
        mock_request.assert_called_once()
        _, _, payload, _ = mock_request.call_args[0]
        assert payload.get("tool_call_parser") == "gemma4"


@pytest.mark.anyio
async def test_engine_stream_gemma4_tool_call_parser(engine):
    mock_context = MagicMock()
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    
    async def mock_aiter_lines():
        yield 'data: {"choices": [{"delta": {"content": "Hello"}}]}'
        yield 'data: [DONE]'
        
    mock_resp.aiter_lines = mock_aiter_lines
    mock_context.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_context.__aexit__ = AsyncMock()
    
    with patch('httpx.AsyncClient.stream', return_value=mock_context) as mock_stream:
        messages = [{"role": "user", "content": "Hi"}]
        async for _ in engine.stream(messages, model="Google/Gemma4-26B-A4B-it"):
            pass
        mock_stream.assert_called_once()
        kwargs = mock_stream.call_args[1]
        assert kwargs.get("json", {}).get("tool_call_parser") == "gemma4"


def test_is_gemma4_model(engine):
    # Matches specific name in config
    assert engine._is_gemma4_model("Google/Gemma4-26B-A4B-it")
    assert engine._is_gemma4_model("google/gemma4-26b-a4b-it")
    
    # Non-matching (fallbacks and tokenizer names are now rejected)
    assert not engine._is_gemma4_model("google/gemma-4-26B-A4B-it")
    assert not engine._is_gemma4_model("gemma-4")
    assert not engine._is_gemma4_model("gemma4")
    assert not engine._is_gemma4_model("qwen2.5-instruct")
    assert not engine._is_gemma4_model("")
    assert not engine._is_gemma4_model(None)


@pytest.mark.anyio
async def test_stream_none_values(engine):
    mock_context = MagicMock()
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    
    async def mock_aiter_lines():
        # First chunk has content/reasoning_content/tool_calls as None
        yield 'data: {"choices": [{"delta": {"content": null, "reasoning_content": null, "tool_calls": null}}]}'
        # Second chunk has valid content
        yield 'data: {"choices": [{"delta": {"content": "Hello"}}]}'
        yield 'data: [DONE]'
        
    mock_resp.aiter_lines = mock_aiter_lines
    mock_context.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_context.__aexit__ = AsyncMock()
    
    with patch('httpx.AsyncClient.stream', return_value=mock_context) as mock_stream:
        messages = [{"role": "user", "content": "Hi"}]
        chunks = []
        async for chunk in engine.stream(messages, model="test-model"):
            chunks.append(chunk)
        
        mock_stream.assert_called_once()
        assert any("Hello" in c for c in chunks)


# ---------------------------------------------------------------------------
# Provider routing (kind openai) against a fake OpenAI-compatible server
# ---------------------------------------------------------------------------

PROVIDER_KEY = "sk-ENGINE-DISTINCTIVE-key-0123456789"
PROVIDER_SECRET = "engine-secret-" + "q" * 40
MSGS = [{"role": "user", "content": "Hi"}]


@pytest.fixture
def fake_openai():
    with FakeOpenAI() as fake:
        yield fake


@pytest.fixture
def provider(provider_db, fake_openai, engine):
    """A stored `openai` provider pointing at the fake server, with a key; the SSRF check is patched (loopback)."""
    with patch("backend.config.PROVIDER_KEY_SECRET", PROVIDER_SECRET), \
         patch("backend.providers.routing.check_provider_url", new=AsyncMock()), \
         patch("backend.config.LLM_RETRY_COUNT", 3), patch("backend.config.LLM_RETRY_DELAY", 0.01):
        row = provider_db.create_provider("Acme", "openai", fake_openai.base_url)
        provider_db.upsert_provider_model(row["id"], "gpt-up", 1000, {})
        set_provider_key(row["id"], PROVIDER_KEY)
        yield row


async def _stream(engine, **kwargs):
    return [line async for line in engine.stream(MSGS, model="Acme/gpt-up", **kwargs)]


def _event_dump(engine_log_event, llm_log=None):
    return repr(engine_log_event.call_args_list) + (repr(llm_log.call_args_list) if llm_log is not None else "")


@pytest.mark.anyio
async def test_provider_blocking_turn_uses_the_key_upstream_model_and_allow_list(engine, provider, fake_openai):
    res = await engine.chat(MSGS, model="Acme/gpt-up", top_k=40, min_p=0.1, enable_thinking=True, temperature=0.3,
                            max_tokens=20, chat_template_kwargs={"x": 1}, tools=None, skip_compression=True)
    assert res["choices"][0]["message"]["content"] == "Hello"
    request = fake_openai.requests[0]
    assert request["headers"]["authorization"] == f"Bearer {PROVIDER_KEY}"
    body = request["body"]
    assert body["model"] == "gpt-up" and body["stream"] is False and body["temperature"] == 0.3 and body["max_tokens"] == 20
    for dropped in ("top_k", "min_p", "enable_thinking", "chat_template_kwargs", "tools", "skip_compression", "tool_call_parser"):
        assert dropped not in body


@pytest.mark.anyio
async def test_provider_stream_yields_the_openai_lines_without_the_usage_chunk_and_logs_usage(engine, provider, fake_openai):
    with patch("backend.inference.engine.log_llm_call") as llm_log:
        lines = await _stream(engine)
    deltas = [json.loads(line[6:]) for line in lines if line.startswith("data: {")]
    assert "".join(c["choices"][0]["delta"].get("content", "") for c in deltas) == "Hello"
    assert all(c["choices"] for c in deltas)
    assert fake_openai.requests[0]["body"]["stream_options"] == {"include_usage": True}
    assert llm_log.call_args.kwargs["timings"] == {"usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}
    assert PROVIDER_KEY not in repr(llm_log.call_args_list)


@pytest.mark.anyio
async def test_provider_tool_call_stream_round_trips(engine, provider, fake_openai):
    chunks = [
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "f", "arguments": ""}}]}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"a":'}}]}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]}}]},
        {"choices": [], "usage": {"total_tokens": 3}},
    ]
    fake_openai.enqueue(Reply(sse=chunks))
    with patch("backend.inference.engine.log_llm_call") as llm_log:
        lines = await _stream(engine)
    assert len([ln for ln in lines if ln.startswith("data: {")]) == 3
    assert llm_log.call_args.kwargs["tool_calls"][0]["function"] == {"name": "f", "arguments": '{"a":1}'}


@pytest.mark.anyio
async def test_provider_blocking_usage_reaches_the_log(engine, provider):
    with patch("backend.inference.engine.log_llm_call") as llm_log:
        await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
    assert llm_log.call_args.kwargs["timings"] == {"usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}}


@pytest.mark.anyio
async def test_blocking_200_body_with_an_error_raises_readably_and_is_not_retried(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(json={"error": {"message": f"bad {PROVIDER_KEY}", "code": "insufficient_quota"}}))
    with pytest.raises(ProviderError) as info:
        await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
    assert info.value.message == "Acme: the account has no quota left. Ask an admin to check the plan."
    assert len(fake_openai.requests) == 1
    assert PROVIDER_KEY not in "".join(traceback.format_exception(info.value))


@pytest.mark.anyio
async def test_stream_200_error_chunk_raises_readably_with_no_empty_turn(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(sse=[{"error": {"message": PROVIDER_KEY, "code": "invalid_api_key"}}]))
    with pytest.raises(ProviderError) as info:
        await _stream(engine)
    assert "API key was rejected" in info.value.message and len(fake_openai.requests) == 1


@pytest.mark.anyio
async def test_401_raises_once_with_no_key_in_message_logs_or_traceback(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(status=401, json={"error": {"message": f"Incorrect API key provided: {PROVIDER_KEY}", "code": "invalid_api_key"}}))
    with patch("backend.inference.engine.log_event") as events, patch("backend.inference.engine.log_llm_call") as llm_log:
        with pytest.raises(ProviderError) as info:
            await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
        assert info.value.message == "Acme: the API key was rejected. Ask an admin to check it in the provider settings."
        assert len(fake_openai.requests) == 1
        dump = _event_dump(events, llm_log) + "".join(traceback.format_exception(info.value))
        assert PROVIDER_KEY not in dump and "Incorrect" not in dump and fake_openai.base_url not in dump
        logged = [c for c in events.call_args_list if c.args[0] == "provider_request_error"]
        assert len(logged) == 1 and logged[0].args[1]["provider"] == "Acme" and "status=401" in logged[0].args[1]["detail"]


@pytest.mark.anyio
@pytest.mark.parametrize("status,body,fragment", [(429, {"error": {"code": "rate_limit_exceeded"}}, "rate limit reached"),
                                                  (503, {}, "unavailable right now")])
async def test_retryable_statuses_are_retried_up_to_the_count_then_raise(engine, provider, fake_openai, status, body, fragment):
    fake_openai.enqueue(Reply(status=status, json=body))
    with pytest.raises(ProviderError) as info:
        await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
    assert fragment in info.value.message and info.value.retryable is True
    assert len(fake_openai.requests) == 3


@pytest.mark.anyio
async def test_insufficient_quota_429_raises_at_once(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(status=429, json={"error": {"code": "insufficient_quota"}}))
    with pytest.raises(ProviderError):
        await _stream(engine)
    assert len(fake_openai.requests) == 1


@pytest.mark.anyio
async def test_404_names_the_provider_and_model(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(status=404, json={"error": {"code": "model_not_found"}}))
    with pytest.raises(ProviderError) as info:
        await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
    assert info.value.message.startswith("Acme: unknown model 'gpt-up'") and len(fake_openai.requests) == 1


@pytest.mark.anyio
async def test_stream_429_then_success_yields_lines(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(status=429, json={}), Reply(sse=default_stream()))
    lines = await _stream(engine)
    assert any("__redact__" in ln for ln in lines) and any('"Hel"' in ln for ln in lines)
    assert len(fake_openai.requests) == 2


@pytest.mark.anyio
async def test_refused_connection_blocking_and_stream_give_the_unreachable_message_and_are_retried(engine, provider):
    calls = []

    async def refuse(self, *args, **kwargs):
        calls.append(1)
        raise httpx.ConnectError(f"cannot connect to http://127.0.0.1:9/v1 with {PROVIDER_KEY}")

    with patch("httpx.AsyncClient.request", refuse):
        with pytest.raises(ProviderError) as info:
            await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
    assert info.value.message == "Acme could not be reached. Check the address or try again later." and len(calls) == 3
    assert PROVIDER_KEY not in "".join(traceback.format_exception(info.value)) and info.value.__suppress_context__

    class Refusing:
        async def __aenter__(self):
            raise httpx.ConnectTimeout("timed out")

        async def __aexit__(self, *args):
            pass

    with patch("httpx.AsyncClient.stream", side_effect=lambda *a, **k: Refusing()):
        with pytest.raises(ProviderError) as info:
            await _stream(engine)
    assert info.value.message.startswith("Acme could not be reached")


@pytest.mark.anyio
async def test_undecryptable_key_and_ssrf_refusal_are_logged_once_and_readable(engine, provider):
    with patch("backend.inference.engine.log_event") as events:
        with patch("backend.config.PROVIDER_KEY_SECRET", "other-" + "z" * 40):
            with pytest.raises(ProviderError) as info:
                await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
        assert "cannot be read" in info.value.message
        refusal = ProviderError("The provider address is not allowed.")
        with patch("backend.providers.routing.check_provider_url", new=AsyncMock(side_effect=refusal)):
            with pytest.raises(ProviderError) as info:
                await _stream(engine)
        assert info.value.message == "Acme: The provider address is not allowed."
        logged = [c for c in events.call_args_list if c.args[0] == "provider_request_error"]
        assert len(logged) == 2 and PROVIDER_KEY not in repr(events.call_args_list)


@pytest.mark.anyio
async def test_non_retryable_error_after_content_redacts_first(engine, provider, fake_openai):
    chunks = default_stream()[:2] + [{"error": {"code": "context_length_exceeded", "message": PROVIDER_KEY}}]
    fake_openai.enqueue(Reply(sse=chunks))
    seen = []
    with pytest.raises(ProviderError):
        async for line in engine.stream(MSGS, model="Acme/gpt-up"):
            seen.append(line)
    assert any('"Hel"' in ln for ln in seen) and "__redact__" in seen[-1] and PROVIDER_KEY not in seen[-1]


@pytest.mark.anyio
async def test_retryable_error_after_content_redacts_and_the_retry_completes(engine, provider, fake_openai):
    first = default_stream()[:1] + [{"error": {"code": "server_error"}}]
    fake_openai.enqueue(Reply(sse=first), Reply(sse=default_stream()))
    lines = await _stream(engine)
    marker = next(i for i, ln in enumerate(lines) if "__redact__" in ln)
    assert any('"Hel"' in ln for ln in lines[:marker]) and any('"lo"' in ln for ln in lines[marker:])
    assert len(fake_openai.requests) == 2


@pytest.mark.anyio
async def test_closing_the_consumer_closes_the_lines_wrapper(engine, provider, fake_openai):
    closed = []
    original = routing_module.OpenAITarget.lines

    async def spying(self, response):
        gen = original(self, response)
        try:
            async for line in gen:
                yield line
        finally:
            closed.append(True)
            await gen.aclose()

    with patch.object(routing_module.OpenAITarget, "lines", spying):
        gen = engine.stream(MSGS, model="Acme/gpt-up")
        first = await gen.__anext__()
        assert first.startswith("data: ")
        await gen.aclose()
    assert closed == [True]


@pytest.mark.anyio
async def test_a_registered_factory_target_is_used_and_parse_json_is_called(engine, provider_db):
    class Fake(routing_module.ChatTarget):
        wraps_errors = False
        url = "http://unused/"
        headers = {}
        parsed = []

        def parse_json(self, data):
            self.parsed.append(data)
            return {"choices": [{"message": {"content": "from-hook"}}]}

    prov = provider_db.create_provider("Claude", "anthropic", "https://api.anthropic.test")
    provider_db.upsert_provider_model(prov["id"], "c1", 1, {})
    target = Fake()

    async def factory(*args):
        return target

    async def fake_request(self, method, url, payload, timeout, **kwargs):
        class R:
            def json(self):
                return {"raw": True}
        return R()

    with patch.dict(routing_module.TARGET_FACTORIES, {"anthropic": factory}), \
         patch.object(type(engine), "_request", fake_request):
        res = await engine.chat(MSGS, model="Claude/c1", skip_compression=True)
    assert res["choices"][0]["message"]["content"] == "from-hook" and target.parsed == [{"raw": True}]


@pytest.mark.anyio
async def test_a_proxy_routed_model_still_reaches_llamacpp_unchanged(engine, provider):
    res = await engine.chat(MSGS, model="plain-live-model", skip_compression=True)
    assert res["choices"][0]["message"]["content"].endswith("Hello World")


@pytest.mark.anyio
async def test_a_live_only_llamacpp_model_missing_from_the_registry_streams_through_the_proxy(engine, provider_db):
    provider_db.create_provider("llamacpp", "llamacpp", "http://unused")
    lines = [line async for line in engine.stream(MSGS, model="not-in-registry-bare-id")]
    assert any("World" in ln for ln in lines)


@pytest.mark.anyio
async def test_a_kind_without_a_factory_raises_the_not_available_error_and_logs_it(engine, provider_db):
    prov = provider_db.create_provider("Claude", "anthropic", "https://api.anthropic.test")
    provider_db.upsert_provider_model(prov["id"], "c1", 1, {})
    without = {k: v for k, v in routing_module.TARGET_FACTORIES.items() if k != "anthropic"}
    with patch.dict(routing_module.TARGET_FACTORIES, without, clear=True), patch("backend.inference.engine.log_event") as events:
        with pytest.raises(ProviderError) as info:
            await engine.chat(MSGS, model="Claude/c1", skip_compression=True)
    assert info.value.message == "Claude: this provider type is not available yet."
    assert any(c.args[0] == "provider_request_error" for c in events.call_args_list)


@pytest.mark.anyio
async def test_a_database_error_during_resolution_propagates_unchanged(engine):
    with patch("backend.providers.registry.resolve_routing_id", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError, match="db down"):
            await engine.chat(MSGS, model="x", skip_compression=True)



@pytest.mark.anyio
async def test_the_real_address_check_refuses_loopback_and_sends_nothing(engine, provider_db, fake_openai):
    with patch("backend.config.PROVIDER_KEY_SECRET", PROVIDER_SECRET):
        row = provider_db.create_provider("Loop", "openai", fake_openai.base_url)
        provider_db.upsert_provider_model(row["id"], "m", 1, {})
        set_provider_key(row["id"], PROVIDER_KEY)
        with pytest.raises(ProviderError) as info:
            await engine.chat(MSGS, model="Loop/m", skip_compression=True)
        assert info.value.message == "Loop: The provider address is not allowed."
        with pytest.raises(ProviderError):
            [x async for x in engine.stream(MSGS, model="Loop/m")]
    assert fake_openai.requests == []


@pytest.mark.anyio
@pytest.mark.parametrize("status,body,fragment,count", [
    (401, {"error": {"code": "invalid_api_key"}}, "API key was rejected", 1),
    (404, {"error": {"code": "model_not_found"}}, "unknown model 'gpt-up'", 1),
    (429, {"error": {"code": "rate_limit_exceeded"}}, "rate limit reached", 3),
    (503, {}, "unavailable right now", 3),
])
async def test_stream_statuses_give_readable_errors_and_retry_only_when_retryable(engine, provider, fake_openai, status, body, fragment, count):
    fake_openai.enqueue(Reply(status=status, json=body))
    with pytest.raises(ProviderError) as info:
        await _stream(engine)
    assert fragment in info.value.message and len(fake_openai.requests) == count


@pytest.mark.anyio
async def test_retryable_error_after_content_on_the_last_attempt_still_redacts_the_partial_answer(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(sse=default_stream()[:2] + [{"error": {"code": "server_error"}}]))
    seen = []
    with pytest.raises(ProviderError):
        async for line in engine.stream(MSGS, model="Acme/gpt-up"):
            seen.append(line)
    assert len(fake_openai.requests) == 3 and "__redact__" in seen[-1]


@pytest.mark.anyio
async def test_a_200_reply_that_is_not_json_is_a_readable_provider_error(engine, provider, fake_openai):
    fake_openai.enqueue(Reply(raw=b"<html>not json</html>"))
    with pytest.raises(ProviderError) as info:
        await engine.chat(MSGS, model="Acme/gpt-up", skip_compression=True)
    assert info.value.message.startswith("Acme sent a reply that could not be read") and len(fake_openai.requests) == 1


# ---------------------------------------------------------------------------
# Provider routing (kind anthropic) against a fake Anthropic server
# ---------------------------------------------------------------------------

A_KEY = "sk-ant-ENGINE-DISTINCTIVE-key-0123456789"
A_FIXTURES = Path(__file__).resolve().parents[2] / "providers" / "tests" / "fixtures" / "anthropic_stream"
A_MODEL = "Claude/claude-sonnet-5"


@pytest.fixture
def fake_anthropic():
    with FakeAnthropic() as fake:
        yield fake


@pytest.fixture
def anthropic_provider(provider_db, fake_anthropic, engine):
    """A stored `anthropic` provider pointing at the fake server, with a key; the SSRF check is patched (loopback)."""
    with patch("backend.config.PROVIDER_KEY_SECRET", PROVIDER_SECRET), \
         patch("backend.providers.routing.check_provider_url", new=AsyncMock()), \
         patch("backend.config.LLM_RETRY_COUNT", 3), patch("backend.config.LLM_RETRY_DELAY", 0.01):
        row = provider_db.create_provider("Claude", "anthropic", fake_anthropic.base_url)
        provider_db.upsert_provider_model(row["id"], "claude-sonnet-5", 1000, {})
        set_provider_key(row["id"], A_KEY)
        yield row


async def _astream(engine, messages=MSGS, **kwargs):
    return [line async for line in engine.stream(messages, model=A_MODEL, skip_compression=True, **kwargs)]


def _expected_lines(name):
    return json.loads((A_FIXTURES / f"{name}.expected.json").read_text())["lines"]


@pytest.mark.anyio
async def test_anthropic_stream_yields_the_fixture_lines_and_sends_the_translated_request(engine, anthropic_provider, fake_anthropic):
    fake_anthropic.enqueue(AnthropicReply(sse=sse_fixture("thinking_tool_use")))
    lines = await _astream(engine, tools=[{"type": "function", "function": {"name": "get_weather", "parameters": {"type": "object"}}}],
                           temperature=0.3, top_k=20)
    assert lines == [ln for ln in _expected_lines("thinking_tool_use") if ln != "data: [DONE]"]
    request = fake_anthropic.requests[0]
    assert request["path"] == "/v1/messages" and request["headers"]["x-api-key"] == A_KEY
    assert request["headers"]["anthropic-version"] == "2023-06-01"
    body = request["body"]
    assert body["model"] == "claude-sonnet-5" and body["stream"] is True and body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "Hi"}]}]
    assert "temperature" not in body and "top_k" not in body and body["tools"][0]["name"] == "get_weather"


@pytest.mark.anyio
async def test_anthropic_stream_usage_reaches_log_llm_call_timings(engine, anthropic_provider, fake_anthropic):
    fake_anthropic.enqueue(AnthropicReply(sse=sse_fixture("usage_cache")))
    with patch("backend.inference.engine.log_llm_call") as llm_log:
        await _astream(engine)
    timings = llm_log.call_args.kwargs["timings"]
    assert timings["usage"]["prompt_tokens"] == 310 and timings["usage"]["cache_read_input_tokens"] == 200
    assert timings["usage"]["predicted_n"] == 7


@pytest.mark.anyio
async def test_anthropic_blocking_turn_translates_and_logs_usage(engine, anthropic_provider, fake_anthropic):
    body = json.loads((A_FIXTURES / "thinking_tool_use.message.json").read_text())
    fake_anthropic.enqueue(AnthropicReply(json=body))
    with patch("backend.inference.engine.log_llm_call") as llm_log:
        res = await engine.chat(MSGS, model=A_MODEL, skip_compression=True)
    message = res["choices"][0]["message"]
    assert message["content"] == "Calling." and message["tool_calls"][0]["function"]["name"] == "get_weather"
    assert message["anthropic_thinking"][0]["signature"] == "sigB=="
    assert llm_log.call_args.kwargs["timings"]["usage"]["cache_read_input_tokens"] == 5
    assert fake_anthropic.requests[0]["body"].get("stream") is None


@pytest.mark.anyio
@pytest.mark.parametrize("status,error_type,fragment,count", [
    (401, "authentication_error", "API key was rejected", 1),
    (403, "permission_error", "API key was rejected", 1),
    (404, "not_found_error", "unknown model 'claude-sonnet-5'", 1),
    (429, "rate_limit_error", "rate limit reached", 3),
    (529, "overloaded_error", "unavailable right now", 3),
    (500, "api_error", "unavailable right now", 3),
])
@pytest.mark.parametrize("streaming", [False, True])
async def test_anthropic_errors_are_readable_leak_nothing_and_retry_only_when_retryable(
        engine, anthropic_provider, fake_anthropic, status, error_type, fragment, count, streaming):
    fake_anthropic.enqueue(AnthropicReply(status=status, json={"type": "error", "error": {"type": error_type, "message": f"bad key {A_KEY}"}, "request_id": "req_01XYZ"}))
    with patch("backend.inference.engine.log_event") as events, patch("backend.inference.engine.log_llm_call") as llm_log:
        with pytest.raises(ProviderError) as info:
            if streaming:
                await _astream(engine)
            else:
                await engine.chat(MSGS, model=A_MODEL, skip_compression=True)
        dump = _event_dump(events, llm_log) + "".join(traceback.format_exception(info.value))
    assert info.value.message.startswith("Claude") and fragment in info.value.message
    assert len(fake_anthropic.requests) == count
    assert A_KEY not in dump and "bad key" not in dump and fake_anthropic.base_url not in dump
    logged = [c for c in events.call_args_list if c.args[0] == "provider_request_error"]
    assert logged and f"status={status}" in logged[0].args[1]["detail"] and "request_id=req_01XYZ" in logged[0].args[1]["detail"]


@pytest.mark.anyio
async def test_anthropic_midstream_overloaded_error_redacts_then_the_retry_completes(engine, anthropic_provider, fake_anthropic):
    fake_anthropic.enqueue(AnthropicReply(sse=sse_fixture("error_midstream")), AnthropicReply(sse=sse_fixture("text_only")))
    lines = await _astream(engine)
    marker = next(i for i, ln in enumerate(lines) if "__redact__" in ln)
    assert any("Partial" in ln for ln in lines[:marker]) and any("world" in ln for ln in lines[marker:])
    assert len(fake_anthropic.requests) == 2


@pytest.mark.anyio
async def test_anthropic_stream_cut_without_message_stop_is_retried(engine, anthropic_provider, fake_anthropic):
    fake_anthropic.enqueue(AnthropicReply(sse=sse_fixture("text_only"), cut=4), AnthropicReply(sse=sse_fixture("text_only")))
    lines = await _astream(engine)
    assert any("__redact__" in ln for ln in lines) and json.loads(lines[-1][6:])["choices"][0]["finish_reason"] == "stop" and len(fake_anthropic.requests) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("name,fragment", [("refusal", "declined"), ("max_tokens_tool", "cut off before the tool call finished"),
                                           ("pause_turn", "unexpected way"), ("context_exceeded", "too long")])
async def test_anthropic_stops_that_must_fail_raise_once_without_retry_and_emit_no_finish(engine, anthropic_provider, fake_anthropic, name, fragment):
    fake_anthropic.enqueue(AnthropicReply(sse=sse_fixture(name)))
    seen = []
    with pytest.raises(ProviderError) as info:
        async for line in engine.stream(MSGS, model=A_MODEL, skip_compression=True):
            seen.append(line)
    assert fragment in info.value.message and len(fake_anthropic.requests) == 1
    assert not any('"finish_reason": "' in ln for ln in seen)


@pytest.mark.anyio
async def test_anthropic_binding_400_is_retried_once_without_thinking_blocks(engine, anthropic_provider, fake_anthropic):
    history = [{"role": "user", "content": "go"},
               {"role": "assistant", "content": "", "anthropic_thinking": [{"type": "thinking", "thinking": "t", "signature": "S=="}],
                "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "c1", "name": "f", "content": "r"}]
    binding = {"type": "error", "error": {"type": "invalid_request_error", "message": "Invalid `signature` in `thinking` block"}}
    fake_anthropic.enqueue(AnthropicReply(status=400, json=binding), AnthropicReply(sse=sse_fixture("text_only")))
    tools = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]
    lines = await _astream(engine, history, tools=tools)
    assert len(fake_anthropic.requests) == 2 and any("Hello" in ln for ln in lines)
    first, second = (r["body"]["messages"] for r in fake_anthropic.requests)
    assert first[1]["content"][0]["type"] == "thinking" and second[1]["content"][0]["type"] == "tool_use"


@pytest.mark.anyio
async def test_anthropic_binding_400_twice_fails_with_the_fixed_sentence(engine, anthropic_provider, fake_anthropic):
    binding = {"type": "error", "error": {"type": "invalid_request_error", "message": "Invalid `signature` in `thinking` block"}}
    fake_anthropic.enqueue(AnthropicReply(status=400, json=binding))
    with pytest.raises(ProviderError) as info:
        await _astream(engine)
    assert "Start a new chat" in info.value.message and len(fake_anthropic.requests) == 2


@pytest.mark.anyio
async def test_a_request_the_translator_rejects_fails_readably_before_any_call(engine, anthropic_provider, fake_anthropic):
    with pytest.raises(ProviderError) as info:
        await engine.chat([{"role": "assistant", "content": "SECRET text"}], model=A_MODEL, skip_compression=True)
    assert info.value.retryable is False and "SECRET" not in info.value.message and fake_anthropic.requests == []


@pytest.mark.anyio
async def test_a_signature_never_reaches_the_llm_log(engine, anthropic_provider, fake_anthropic):
    history = [{"role": "user", "content": "go"},
               {"role": "assistant", "content": "", "anthropic_thinking": [{"type": "thinking", "thinking": "t", "signature": "SIGNATURE-SECRET=="}],
                "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "c1", "name": "f", "content": "r"}]
    with patch("backend.inference.engine.log_llm_call") as llm_log:
        await _astream(engine, history, tools=[{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}])
    assert "SIGNATURE-SECRET" not in repr(llm_log.call_args_list) and "omitted" in repr(llm_log.call_args_list)
    assert fake_anthropic.requests[0]["body"]["messages"][1]["content"][0]["signature"] == "SIGNATURE-SECRET=="


def test_redact_signatures_replaces_signatures_and_data_in_both_payload_shapes_and_leaves_the_input_alone(engine):
    engine_payload = {"messages": [{"role": "assistant", "anthropic_thinking": [{"type": "thinking", "thinking": "t", "signature": "abc"},
                                                                              {"type": "redacted_thinking", "data": "xyzxyz"}]}]}
    body = {"messages": [{"role": "assistant", "content": [{"type": "thinking", "thinking": "t", "signature": "abcd"}, {"type": "text", "text": "x"}]}]}
    for payload in (engine_payload, body):
        copy = json.loads(json.dumps(payload))
        engine._redact_signatures(payload)
        assert payload == copy
    assert engine._redact_signatures(engine_payload)["messages"][0]["anthropic_thinking"] == [
        {"type": "thinking", "thinking": "t", "signature": "[omitted, 3 chars]"}, {"type": "redacted_thinking", "data": "[omitted, 6 chars]"}]
    assert engine._redact_signatures(body)["messages"][0]["content"] == [
        {"type": "thinking", "thinking": "t", "signature": "[omitted, 4 chars]"}, {"type": "text", "text": "x"}]
    assert engine._redact_signatures({"model": "m"}) == {"model": "m"} and engine._redact_signatures("x") == "x"


def test_redact_signatures_falls_back_to_a_payload_without_messages_and_says_so(engine, caplog):
    class Exploding(list):
        def __iter__(self):
            raise RuntimeError("boom")
    with caplog.at_level("WARNING"):
        logged = engine._redact_signatures({"model": "m", "messages": Exploding([{"role": "assistant"}])})
    assert logged == {"model": "m"} and "RuntimeError" in caplog.text and "boom" not in caplog.text


def test_normalize_messages_keeps_a_valid_block_list_on_assistant_and_omits_none_and_empty(engine):
    blocks = [{"type": "thinking", "thinking": "t", "signature": "s"}]
    out = engine._normalize_messages([
        {"role": "user", "content": "u", "anthropic_thinking": None},
        {"role": "assistant", "content": "a", "anthropic_thinking": blocks},
        {"role": "assistant", "content": "b", "anthropic_thinking": []},
        {"role": "tool", "content": "t", "tool_call_id": "c", "anthropic_thinking": None},
    ])
    assert "anthropic_thinking" not in out[0] and out[1]["anthropic_thinking"] == blocks
    assert "anthropic_thinking" not in out[2] and "anthropic_thinking" not in out[3]


@pytest.mark.parametrize("message", [
    {"role": "assistant", "content": "a", "anthropic_thinking": "not json"},
    {"role": "assistant", "content": "a", "anthropic_thinking": {"type": "thinking"}},
    {"role": "assistant", "content": "a", "anthropic_thinking": ["x"]},
    {"role": "user", "content": "u", "anthropic_thinking": [{"type": "thinking"}]},
    {"role": "tool", "content": "t", "tool_call_id": "c", "anthropic_thinking": [{"type": "thinking"}]},
])
def test_normalize_messages_rejects_corrupt_thinking_data_loudly(engine, message):
    with pytest.raises(ValueError, match="anthropic_thinking"):
        engine._normalize_messages([message])
