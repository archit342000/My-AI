"""
Acceptance tests for the model gateway (epic MA-117): one test per acceptance criterion, end to end against fake providers.

Each test goes through the public seams only: the Flask admin API (`/api/providers`, `/api/models`), the chat entry points
(`initiate_chat`, the resume route, `_run_background_turn`), the real engine, registry, tool handler and database. Only the
network edge is faked (a fake OpenAI-compatible server, a fake Anthropic server, the mock llama.cpp server of `conftest.py`),
plus the SSRF resolver (the documented seam) and the live llama.cpp list. No live key is read: the keys are removed from the
environment for every test.

Every test is also a leak test: an autouse fixture collects the log files, log records, admin responses and stream events of
the test and fails it at teardown when a provider key, an upstream error text or a provider address secret appears in them.

Criteria (epic MA-117), by test name `test_criterion_<n>_...`:
  1 register providers with keys that are stored encrypted and never returned or logged
  2 `GET /api/models` lists the enabled models for every user; provider settings are admin only
  3 a chat turn with tools (a plain tool and an agent tool) works on an Anthropic model
  4 the same on an OpenAI-compatible model
  5 llama.cpp chats, load/unload and compaction windows are unchanged
  6 a removed or disabled model fails clearly, on a new turn and on resume, and nothing falls back to another model
  7 provider errors read as sentences (no status code, address, key or upstream text)
  8 tests run offline: recorded stream fixtures, no live key needed
"""
import json
import logging
import os
import re
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from flask import Flask

from backend import config
from backend.chat.handler import ChatHandler
from backend.chat.router import chat_bp
from backend.chat.tests.conftest import MockServerState
from backend.database import response_cache
from backend.models import models_bp
from backend.providers import registry
from backend.providers.crypto import get_provider_key
from backend.providers.router import providers_bp
from backend.providers.tests import fake_anthropic, fake_models_server
from backend.providers.tests.fake_anthropic import FakeAnthropic
from backend.providers.tests.fake_openai import FakeOpenAI
from backend.providers.tests.fake_openai import Reply as OpenAIReply

SECRET = "acceptance-secret-" + "s" * 40
KEY_OPENAI = "sk-ACCEPT-openai-7f3a9c1d5e2b4a60"
KEY_ANTHROPIC = "sk-ant-ACCEPT-anthropic-4b8d2e6a1c9f"
UPSTREAM_TEXT = "UPSTREAM-ERROR-TEXT-91d3e7b2"
KEY_BAD = "sk-BAD-ACCEPT-key-0000000000"
CANARIES = (KEY_OPENAI, KEY_ANTHROPIC, KEY_BAD, UPSTREAM_TEXT)
# The keys of the developer's environment, read before any fixture removes them: the module must never see a live key.
LIVE_KEYS_AT_IMPORT = {k: os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}

OPENAI_MODEL, OPENAI_RID = "gpt-up", "Acme/gpt-up"
CLAUDE_MODEL, CLAUDE_RID = "claude-sonnet-5", "Claude/claude-sonnet-5"
LLAMA_MODEL = "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL"
LIVE_ONLY_MODEL = "Live/only-model"
REMOVED = "is no longer available"
PROXY_CONFIG = Path(__file__).resolve().parents[3] / "inference_proxy" / "config.json"
STREAM_FIXTURE = "thinking_tool_use"


# ---- the leak guard ------------------------------------------------------------------------------------------------

def assert_no_leak(captured: list, canaries=CANARIES) -> None:
    """Fail when any canary appears in any captured text (log files, log records, responses, stream events)."""
    for canary in canaries:
        for where, text in captured:
            assert canary not in text, f"a secret reached {where}"


class _Records(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


class Leaks:
    """What a test produced that must not hold a secret: the stream events and responses it saw, the logs it wrote."""

    def __init__(self, log_dir: Path):
        self.log_dir = log_dir
        self.texts = []
        self.records = _Records()

    def see(self, where: str, text) -> None:
        self.texts.append((where, text if isinstance(text, str) else json.dumps(text, default=str)))

    def captured(self) -> list:
        files = [(f"log file {p.name}", p.read_text(errors="replace")) for p in self.log_dir.rglob("*") if p.is_file()]
        return [*self.texts, *files, ("log records", "\n".join(self.records.lines))]


@pytest.fixture(autouse=True)
def leaks(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    log_dir = tmp_path / "logs"
    guard = Leaks(log_dir)
    paths = {"LOG_BASE_DIR": log_dir, "LLM_LOG_DIR": log_dir / "llm_calls", "TOOL_LOG_DIR": log_dir / "tool_calls",
             "GENERAL_LOG_DIR": log_dir / "general"}
    root = logging.getLogger()
    root.addHandler(guard.records)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    with patch.multiple("backend.logging.logger", **{k: str(v) for k, v in paths.items()}), \
            patch("backend.database.cache_system.CACHE_DIR", str(cache_dir)):
        yield guard
    root.removeHandler(guard.records)
    assert_no_leak(guard.captured())


# ---- the harness -----------------------------------------------------------------------------------------------------



class Gateway:
    """The test world: the fakes, the admin and user clients, the registry built through the admin API."""

    def __init__(self, app, openai, anthropic, db, leaks, login_as, admin, user):
        self.app, self.openai, self.anthropic, self.db, self.leaks = app, openai, anthropic, db, leaks
        self._login_as, self.admin, self.user = login_as, admin, user
        self.providers = {}
        self.chat_ids = []

    def as_admin(self):
        self._login_as(self.app, self.admin)
        return self.app.test_client()

    def as_user(self):
        self._login_as(self.app, self.user)
        return self.app.test_client()

    def call(self, client, method, path, **kwargs):
        response = getattr(client, method)(path, **kwargs)
        self.leaks.see(f"the response of {method.upper()} {path}", response.get_data(as_text=True) + str(dict(response.headers)))
        return response

    def register(self, name, kind, base_url, key, models, enabled=True):
        """A provider with a key and models, created through the admin API (as the admin UI does)."""
        admin = self.as_admin()
        created = self.call(admin, "post", "/api/providers", json={"name": name, "kind": kind, "base_url": base_url, "enabled": enabled})
        assert created.status_code == 200, created.get_data(as_text=True)
        pid = created.get_json()["id"]
        if key:
            assert self.call(admin, "put", f"/api/providers/{pid}/key", json={"key": key}).status_code == 200
        for model_id, window, caps, on in models:
            added = self.call(admin, "post", f"/api/providers/{pid}/models",
                              json={"model_id": model_id, "context_window": window, "capabilities": caps, "enabled": on})
            assert added.status_code == 200, added.get_data(as_text=True)
        self.providers[name] = pid
        return pid

    def new_chat(self, model, text="What time is it?", chat_id=None):
        """A stored chat whose last model is `model` and whose last message is the user's text: `(chat_id, user message)`."""
        from backend.database.cache_system import cache_system
        chat_id = chat_id or f"acc_{uuid.uuid4().hex[:10]}"
        self.db.ensure_chat_exists(chat_id, "u1")
        fields = {"system_prompt": "System"}
        if model:
            fields["last_model"] = model
        self.db.update_chat(chat_id, **fields)
        user_id = self.db.add_message(chat_id=chat_id, role="user", content=text)
        self.db.update_message_order_map(chat_id, [{"type": "message", "id": user_id}, {"type": "sse", "parent_id": user_id}])
        cache_system.initialize_chat(chat_id, overwrite=True)
        response_cache.initialize_chat(chat_id, overwrite=True)
        self.chat_ids.append(chat_id)
        return chat_id, {"id": user_id, "role": "user", "content": text}

    async def turn(self, model, text="What time is it?", chat_id=None):
        """One background turn, as the task manager runs it; returns the decoded stream events."""
        chat_id, message = self.new_chat(model, text, chat_id)
        with patch("backend.chat.handler.task_manager") as manager:
            manager.is_interrupted.return_value = False
            chunks = [c async for c in ChatHandler(chat_id)._run_background_turn(user_message=message, model_name=model)]
        return self.events(chunks, f"the stream of {model}")

    def events(self, chunks, where="a stream"):
        text = "".join(chunks)
        self.leaks.see(where, text)
        found = []
        for line in text.splitlines():
            if line.startswith("data: {"):
                found.append(json.loads(line[6:]))
        return found


def _deltas(events):
    return [c["delta"] for e in events for c in e.get("choices", []) if "delta" in c]


def _content(events) -> str:
    return "".join(d.get("content") or "" for d in _deltas(events))


def _errors(events) -> list:
    return [e["error"] for e in events if "error" in e]


@pytest.fixture
def live_status():
    """The llama.cpp models the live server lists, a fresh dict per test (a test may edit it)."""
    return {LLAMA_MODEL: "loaded", LIVE_ONLY_MODEL: "loaded"}


@pytest.fixture
def bare_gateway(provider_db, leaks, login_as, admin_a, user_a, real_model_check, live_status):
    """The registry holds only the seeded llama.cpp provider; the fakes run; the SSRF resolver and the live list are patched."""
    app = Flask(__name__)
    app.register_blueprint(providers_bp, url_prefix="/api/providers")
    app.register_blueprint(models_bp, url_prefix="/api/models")
    app.register_blueprint(chat_bp, url_prefix="/api/chats")
    login_as(app, admin_a)
    with FakeOpenAI() as openai, FakeAnthropic() as anthropic, \
            patch("backend.config.PROVIDER_KEY_SECRET", SECRET), \
            patch("backend.providers.routing.check_provider_url", new=AsyncMock()), \
            patch("backend.models._live_llamacpp_status", side_effect=lambda: dict(live_status)), \
            patch("backend.config.LLM_RETRY_DELAY", 0.01), patch("backend.config.LLM_RETRY_COUNT", 2):
        registry.seed_llamacpp_provider(json.loads(PROXY_CONFIG.read_text()))
        g = Gateway(app, openai, anthropic, provider_db, leaks, login_as, admin_a, user_a)
        g.live_status = live_status
        yield g
        from backend.database.cache_system import cache_system
        for chat_id in g.chat_ids:
            cache_system.cleanup_chat(chat_id)


@pytest.fixture
def gateway(bare_gateway):
    """Bare gateway plus an OpenAI-compatible provider `Acme`, an Anthropic provider `Claude` and a disabled provider `Dormant`."""
    g = bare_gateway
    g.register("Acme", "openai", g.openai.base_url, KEY_OPENAI,
               [(OPENAI_MODEL, 128000, {"tools": True}, True), ("gpt-off", 128000, {"tools": True}, False)])
    g.register("Claude", "anthropic", g.anthropic.base_url, KEY_ANTHROPIC,
               [(CLAUDE_MODEL, 200000, {"tools": True, "thinking": True, "vision": True}, True)])
    g.register("Dormant", "openai", g.openai.base_url, KEY_OPENAI, [("dormant-1", 8000, {}, True)], enabled=False)
    return g


def _anthropic_tool_stream(tool="get_time", args="{}"):
    """The recorded `thinking_tool_use` stream (a thinking block, then a tool call) with another tool name and arguments."""
    text = fake_anthropic.fixture(STREAM_FIXTURE)
    assert '"name": "get_weather"' in text and '{\\"city\\":\\"Rome\\"}' in text, "the fixture changed: update the substitutions"
    return text.replace('"name": "get_weather"', f'"name": "{tool}"').replace('{\\"city\\":\\"Rome\\"}', args.replace('"', '\\"'))


def _openai_tool_stream(tool="get_time", args="{}"):
    return [
        {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "Let me check."}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call_1", "type": "function", "function": {"name": tool, "arguments": ""}}]}}]},
        {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": args}}]}}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}},
    ]


def _openai_text_stream(text="It is noon."):
    return [{"choices": [{"index": 0, "delta": {"role": "assistant", "content": text}}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24}}]


AGENT_CALLS = []


async def _agent_flow(agent, agent_name, **kwargs):
    """The sub-agent boundary, stubbed: the agent's own behaviour is covered by the agent tests. Records what it was called with."""
    AGENT_CALLS.append((agent_name, kwargs))
    agent.result = "Agent result: it is sunny in Rome."
    return
    yield


@pytest.fixture
def agent_calls():
    AGENT_CALLS.clear()
    yield AGENT_CALLS
    AGENT_CALLS.clear()


@pytest.fixture
def usage_spy():
    """The usage the engine hands to `log_llm_call`, through the real logger."""
    from backend.logging import logger
    seen = []
    real = logger.log_llm_call

    def spy(*args, **kwargs):
        seen.append(kwargs.get("timings"))
        return real(*args, **kwargs)

    with patch("backend.inference.engine.log_llm_call", side_effect=spy):
        yield seen


# ---- the guard and the harness test themselves ---------------------------------------------------------------------

def test_the_leak_check_passes_clean_text_and_fails_on_each_kind_of_leak():
    assert_no_leak([("a response", "{}"), ("log records", "all fine")])
    for where, text in (("a log argument", f"called with {KEY_OPENAI}"), ("a header", f"x-key: {KEY_ANTHROPIC}"),
                        ("a stream event", f'data: {{"error": "{UPSTREAM_TEXT}"}}')):
        with pytest.raises(AssertionError):
            assert_no_leak([("clean", "ok"), (where, text)])


def test_a_secret_written_through_the_real_log_path_is_seen_by_the_guard(leaks):
    from backend.logging import log_event
    log_event("acceptance_probe", {"detail": KEY_OPENAI})
    with pytest.raises(AssertionError):
        assert_no_leak(leaks.captured())
    for path in leaks.log_dir.rglob("*"):  # the probe is not a real leak: remove it before the teardown check
        if path.is_file():
            path.unlink()


# ---- criterion 1 ------------------------------------------------------------------------------------------------------

def test_criterion_1_register_providers_keys_encrypted_never_returned_or_logged(bare_gateway, provider_db):
    """Epic criterion 1: an admin registers OpenAI-compatible and Anthropic providers with keys that are stored encrypted and never returned or logged."""
    g = bare_gateway
    openai_id = g.register("Acme", "openai", g.openai.base_url, KEY_OPENAI, [(OPENAI_MODEL, 128000, {"tools": True}, True)])
    claude_id = g.register("Claude", "anthropic", g.anthropic.base_url, KEY_ANTHROPIC, [(CLAUDE_MODEL, 200000, {"tools": True}, True)])
    admin = g.as_admin()

    listed = g.call(admin, "get", "/api/providers").get_json()["providers"]
    by_name = {p["name"]: p for p in listed}
    assert set(by_name) == {"llamacpp", "Acme", "Claude"} and by_name["llamacpp"]["kind"] == "llamacpp"
    assert by_name["Acme"]["has_key"] is True and by_name["Claude"]["has_key"] is True
    for provider in listed:
        assert "key" not in provider and not any("key" in k and k != "has_key" for k in provider)
    for pid in (openai_id, claude_id):
        assert g.call(admin, "get", f"/api/providers/{pid}").status_code == 200

    from backend.database import db_layer
    path = Path(db_layer.DB_PATH)
    stored = path.read_bytes() + (Path(str(path) + "-wal").read_bytes() if Path(str(path) + "-wal").exists() else b"")
    assert b"Acme" in stored, "the file read is the live database"
    for canary in (KEY_OPENAI, KEY_ANTHROPIC):
        assert canary.encode() not in stored, "a key is stored in clear text"
    assert get_provider_key(openai_id) == KEY_OPENAI and get_provider_key(claude_id) == KEY_ANTHROPIC

    user = g.as_user()
    routes = [("get", "/api/providers"), ("post", "/api/providers"), ("get", f"/api/providers/{openai_id}"),
              ("patch", f"/api/providers/{openai_id}"), ("delete", f"/api/providers/{openai_id}"),
              ("put", f"/api/providers/{openai_id}/key"), ("delete", f"/api/providers/{openai_id}/key"),
              ("post", f"/api/providers/{openai_id}/test"), ("post", f"/api/providers/{openai_id}/refresh"),
              ("get", f"/api/providers/{openai_id}/models"), ("post", f"/api/providers/{openai_id}/models"),
              ("patch", f"/api/providers/{openai_id}/models/{OPENAI_MODEL}"), ("delete", f"/api/providers/{openai_id}/models/{OPENAI_MODEL}")]
    for method, route in routes:
        assert g.call(user, method, route, json={}).status_code == 403, f"{method} {route}"
    assert get_provider_key(openai_id) == KEY_OPENAI  # the refused calls changed nothing


# ---- criterion 2 ------------------------------------------------------------------------------------------------------

def test_criterion_2_models_list_for_everyone_providers_admin_only(gateway):
    """Epic criterion 2: every user sees the enabled models with provider, context window and capabilities; provider settings are admin only."""
    g = gateway
    expected_ids = {OPENAI_RID, CLAUDE_RID, LIVE_ONLY_MODEL, *(m["model_id"] for p in g.db.list_providers() if p["kind"] == "llamacpp"
                                                                for m in g.db.list_provider_models(p["id"], ) if m["enabled"])}
    for login in (g.as_user, g.as_admin):
        body = g.call(login(), "get", "/api/models").get_json()
        entries = {e["id"]: e for e in body["data"]}
        assert set(entries) == expected_ids
        assert "Acme/gpt-off" not in entries and not any(i.startswith("Dormant/") for i in entries)
        for entry in entries.values():
            assert set(entry) == {"id", "object", "provider", "model", "context_window", "capabilities", "status"}
            assert set(entry["provider"]) == {"id", "name", "kind"} and "base_url" not in json.dumps(entry)
            assert isinstance(entry["capabilities"], dict) and entry["status"]["value"] in registry.STATUS_VALUES
        assert entries[OPENAI_RID]["provider"]["kind"] == "openai" and entries[OPENAI_RID]["context_window"] == 128000
        assert entries[CLAUDE_RID]["provider"]["kind"] == "anthropic" and entries[CLAUDE_RID]["capabilities"]["thinking"] is True
        assert entries[LLAMA_MODEL]["provider"]["kind"] == "llamacpp"
    user = g.as_user()
    assert g.call(user, "post", "/api/providers", json={"name": "X", "kind": "openai", "base_url": "http://x"}).status_code == 403
    assert g.call(user, "patch", f"/api/providers/{g.providers['Acme']}", json={"enabled": False}).status_code == 403


# ---- criteria 3 and 4 -------------------------------------------------------------------------------------------------

def _tool_results(events):
    return [d["tool_result"] for d in _deltas(events) if "tool_result" in d]


@pytest.mark.anyio
async def test_criterion_3_anthropic_turn_with_tools(gateway, usage_spy):
    """Epic criterion 3: a chat turn with tools, including an agent tool, works on an Anthropic model."""
    g, fake = gateway, gateway.anthropic
    fake.enqueue(fake_anthropic.Reply(sse=_anthropic_tool_stream()), fake_anthropic.Reply(sse=fake_anthropic.fixture("text_only")))
    events = await g.turn(CLAUDE_RID)
    assert _errors(events) == []
    deltas = _deltas(events)
    assert any(d.get("reasoning_content") or d.get("reasoning") for d in deltas), "the thinking block reaches the client"
    merged = [d["tool_calls"][0]["function"] for d in deltas if d.get("tool_calls") and d["tool_calls"][0]["function"].get("name")]
    assert merged and merged[-1]["name"] == "get_time"
    assert _tool_results(events) and _tool_results(events)[0]["name"] == "get_time"  # the real tool ran
    assert "Hello" in _content(events)
    first, second = fake.requests[0], fake.requests[1]
    assert first["path"] == "/v1/messages" and first["headers"]["x-api-key"] == KEY_ANTHROPIC
    assert first["body"]["model"] == CLAUDE_MODEL and first["body"]["tools"]
    follow_up = second["body"]["messages"]
    assert follow_up[-1]["content"][0]["type"] == "tool_result"  # the tool result goes back
    assistant = next(m for m in follow_up if m["role"] == "assistant")
    assert assistant["content"][0]["type"] == "thinking" and assistant["content"][1]["type"] == "tool_use"  # the signed block is replayed first
    assert usage_spy and all(t and t.get("usage") for t in usage_spy), "every call is logged with the provider usage"
    assert not g.openai.requests  # nothing went to the other provider


@pytest.mark.anyio
async def test_criterion_3_anthropic_turn_with_an_agent_tool(gateway, agent_calls):
    """Epic criterion 3 (agent tools): a turn that calls an agent tool gets the agent's result back and answers."""
    g, fake = gateway, gateway.anthropic
    fake.enqueue(fake_anthropic.Reply(sse=_anthropic_tool_stream("search_web", '{"query": "weather rome"}')),
                 fake_anthropic.Reply(sse=fake_anthropic.fixture("text_only")))
    with patch("backend.tools.ToolRegistry.resolve_implementation", return_value=_agent_flow):
        events = await g.turn(CLAUDE_RID, text="Search the weather in Rome")
    assert _errors(events) == []
    assert agent_calls == [("search_web", {"query": "weather rome"})]
    results = _tool_results(events)
    assert results and "Agent result: it is sunny in Rome." in json.dumps(results)
    assert "Hello" in _content(events) and len(fake.requests) == 2
    tool_result = fake.requests[1]["body"]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "sunny in Rome" in json.dumps(tool_result)


@pytest.mark.anyio
async def test_criterion_4_openai_turn_with_tools(gateway, usage_spy):
    """Epic criterion 4: the same turn works on an OpenAI-compatible model."""
    g, fake = gateway, gateway.openai
    fake.enqueue(OpenAIReply(sse=_openai_tool_stream()), OpenAIReply(sse=_openai_text_stream()))
    events = await g.turn(OPENAI_RID)
    assert _errors(events) == []
    assert "Let me check." in _content(events) and "It is noon." in _content(events)
    assert _tool_results(events) and _tool_results(events)[0]["name"] == "get_time"
    merged = [d["tool_calls"][0]["function"] for d in _deltas(events) if d.get("tool_calls") and d["tool_calls"][0]["function"].get("name")]
    assert merged and merged[-1]["name"] == "get_time"
    assert "total_tokens" not in json.dumps(events), "the usage-only chunk stays server side"
    first, second = fake.requests[0], fake.requests[1]
    assert first["headers"]["authorization"] == f"Bearer {KEY_OPENAI}" and first["body"]["model"] == OPENAI_MODEL
    assert first["body"]["tools"] and not {"chat_template_kwargs", "tool_call_parser"} & set(first["body"])
    assert second["body"]["messages"][-1]["role"] == "tool"
    assert usage_spy and all(t and t.get("usage") for t in usage_spy), "every call is logged with the provider usage"
    assert not g.anthropic.requests


@pytest.mark.anyio
async def test_criterion_4_openai_turn_with_an_agent_tool(gateway, agent_calls):
    """Epic criterion 4 (agent tools): an agent tool call on an OpenAI-compatible model."""
    g, fake = gateway, gateway.openai
    fake.enqueue(OpenAIReply(sse=_openai_tool_stream("search_web", '{"query": "weather rome"}')), OpenAIReply(sse=_openai_text_stream("Sunny.")))
    with patch("backend.tools.ToolRegistry.resolve_implementation", return_value=_agent_flow):
        events = await g.turn(OPENAI_RID, text="Search the weather in Rome")
    assert _errors(events) == [] and "Sunny." in _content(events)
    assert agent_calls == [("search_web", {"query": "weather rome"})]
    assert "sunny in Rome" in json.dumps(_tool_results(events))
    assert "sunny in Rome" in fake.requests[1]["body"]["messages"][-1]["content"]


# ---- criterion 5 ------------------------------------------------------------------------------------------------------

@pytest.mark.anyio
@pytest.mark.parametrize("model", [LLAMA_MODEL, LIVE_ONLY_MODEL], ids=["registered", "live-only"])
async def test_criterion_5_llamacpp_chats_unchanged(model, gateway):
    """Epic criterion 5: llama.cpp chats work as before (registered and live-only models), with the bare model id through the proxy."""
    MockServerState.chat_responses.append([{"choices": [{"delta": {"content": "Scripted llama reply"}}]}, {"timings": {"prompt_n": 5}}])
    events = await gateway.turn(model, text="Hi llama")
    assert _errors(events) == [] and "Scripted llama reply" in _content(events)
    chat_requests = [r for r in MockServerState.requests if r["path"] == "/api/models/v1/chat/completions"]
    assert chat_requests and chat_requests[0]["body"]["model"] == model
    assert not gateway.openai.requests and not gateway.anthropic.requests


def test_criterion_5_load_and_unload_pass_through_and_windows_are_unchanged(gateway):
    """Epic criterion 5: load and unload still reach the proxy unchanged (admin only), and compaction reads the configured window."""
    g = gateway
    with patch("backend.models.requests.request") as upstream:
        upstream.return_value = MagicMock(status_code=200, headers={}, **{"iter_content.return_value": [b"ok"]})
        admin = g.as_admin()
        for action in ("load", "unload"):
            assert g.call(admin, "post", f"/api/models/{action}", json={"model": LLAMA_MODEL}).status_code == 200
            kwargs = upstream.call_args.kwargs
            assert kwargs["url"] == f"{config.AI_PROXY_URL.rstrip('/')}/api/models/{action}" and kwargs["method"] == "POST"
            assert json.loads(kwargs["data"]) == {"model": LLAMA_MODEL}
        calls = upstream.call_count
        user = g.as_user()
        for action in ("load", "unload"):
            assert g.call(user, "post", f"/api/models/{action}", json={"model": LLAMA_MODEL}).status_code == 403
        assert upstream.call_count == calls
    from backend.models import get_model_metadata
    configured = json.loads(PROXY_CONFIG.read_text())["model_metadata"][LLAMA_MODEL]["context_window"]
    assert get_model_metadata(LLAMA_MODEL)["context_window"] == configured


# ---- criterion 6 ------------------------------------------------------------------------------------------------------

def _gone(events, rid):
    errors = _errors(events)
    assert len(errors) == 1 and rid in errors[0] and REMOVED in errors[0], errors


GONE_CASES = ["model removed", "model disabled", "provider disabled", "provider deleted"]


def _make_gone(g, how):
    """Take `Acme/gpt-up` away from the registry the way an admin does, in one of the four ways."""
    admin, pid = g.as_admin(), g.providers["Acme"]
    change = {"model removed": lambda: g.call(admin, "delete", f"/api/providers/{pid}/models/{OPENAI_MODEL}"),
              "model disabled": lambda: g.call(admin, "patch", f"/api/providers/{pid}/models/{OPENAI_MODEL}",
                                               json={"context_window": 128000, "capabilities": {"tools": True}, "enabled": False}),
              "provider disabled": lambda: g.call(admin, "patch", f"/api/providers/{pid}", json={"enabled": False}),
              "provider deleted": lambda: g.call(admin, "delete", f"/api/providers/{pid}")}[how]()
    assert change.status_code == 200, change.get_data(as_text=True)


@pytest.mark.anyio
@pytest.mark.parametrize("how", GONE_CASES)
async def test_criterion_6_removed_model_fails_clearly_on_a_new_turn(how, gateway):
    """Epic criterion 6: a chat whose model was removed or disabled ends with a clear error; nothing falls back to another model."""
    g = gateway
    _make_gone(g, how)
    events = await g.turn(OPENAI_RID)
    _gone(events, OPENAI_RID)
    assert not g.openai.requests and not g.anthropic.requests and not MockServerState.requests


@pytest.mark.anyio
async def test_criterion_6_a_removed_llamacpp_model_is_unavailable_but_a_live_one_is_not(gateway):
    """The same rule for llama.cpp: a registered model removed from the registry is gone; the live server's own models still work."""
    g = gateway
    llama_id = next(p["id"] for p in g.db.list_providers() if p["kind"] == "llamacpp")
    assert g.call(g.as_admin(), "delete", f"/api/providers/{llama_id}/models/{LLAMA_MODEL}").status_code == 200
    # still listed by the live server, so a bare id keeps working (the live list is the authority for unregistered ids)
    MockServerState.chat_responses.append([{"choices": [{"delta": {"content": "still live"}}]}, {"timings": {"prompt_n": 1}}])
    assert "still live" in _content(await g.turn(LLAMA_MODEL))
    g.live_status.pop(LLAMA_MODEL)
    _gone(await g.turn(LLAMA_MODEL), LLAMA_MODEL)


def _read_stream(response, g, where):
    text = response.get_data(as_text=True)
    response.close()
    g.leaks.see(where, text)
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: {")]


@pytest.mark.parametrize("how", GONE_CASES)
def test_criterion_6_resume_of_a_removed_model_fails_clearly(how, gateway, user_a):
    """Epic criterion 6 (resume): retrying a turn whose model is gone ends with the same clear error, and nothing is sent anywhere."""
    g = gateway
    chat_id, _ = g.new_chat(OPENAI_RID)
    g.db.ensure_chat_exists(chat_id, user_a["id"])
    _make_gone(g, how)
    g._login_as(g.app, {**user_a, "id": "u1"})
    response = g.app.test_client().post(f"/api/chats/{chat_id}/resume", json={})
    assert response.status_code == 200
    _gone(_read_stream(response, g, "the resume stream"), OPENAI_RID)
    assert not g.openai.requests and not g.anthropic.requests and not MockServerState.requests


def test_criterion_6_a_turn_without_a_model_says_so_and_sends_nothing(gateway):
    """No model on the request and none stored: the no-model sentence, not a default model (neither on a new turn nor on resume)."""
    g = gateway
    chat_id, message = g.new_chat(None)
    import asyncio

    async def send():
        return [c async for c in ChatHandler(chat_id).initiate_chat(user_message=message, model=None)]

    events = g.events(asyncio.run(send()), "a turn without a model")
    assert _errors(events) == ["No model is selected for this chat. Pick a model and try again."]
    chat_id, _ = g.new_chat(None, chat_id=f"acc_{uuid.uuid4().hex[:10]}")
    g._login_as(g.app, {**g.user, "id": "u1"})
    response = g.app.test_client().post(f"/api/chats/{chat_id}/resume", json={})
    assert _errors(_read_stream(response, g, "the resume stream")) == ["No model is selected for this chat. Pick a model and try again."]
    assert not g.openai.requests and not g.anthropic.requests and not MockServerState.requests


# ---- criterion 7 ------------------------------------------------------------------------------------------------------

ANTHROPIC_ERRORS = {
    "401": (401, {"type": "error", "error": {"type": "authentication_error", "message": UPSTREAM_TEXT}}),
    "429": (429, {"type": "error", "error": {"type": "rate_limit_error", "message": UPSTREAM_TEXT}}),
    "529": (529, {"type": "error", "error": {"type": "overloaded_error", "message": UPSTREAM_TEXT}}),
    "unknown model": (404, {"type": "error", "error": {"type": "not_found_error", "message": f"model: {UPSTREAM_TEXT}"}}),
}
OPENAI_ERRORS = {
    "401": (401, {"error": {"message": f"Incorrect API key provided: {KEY_OPENAI} {UPSTREAM_TEXT}", "code": "invalid_api_key"}}),
    "429": (429, {"error": {"message": UPSTREAM_TEXT, "code": "rate_limit_exceeded"}}),
    "503": (503, {"error": {"message": UPSTREAM_TEXT, "type": "server_error"}}),
    "unknown model": (404, {"error": {"message": UPSTREAM_TEXT, "code": "model_not_found"}}),
}
STATUS_WORDS = re.compile(r"\b(?:401|403|404|429|500|502|503|529)\b|https?://|127\.0\.0\.1|localhost")


@pytest.mark.anyio
@pytest.mark.parametrize("kind,failure", [("anthropic", f) for f in ANTHROPIC_ERRORS] + [("openai", f) for f in OPENAI_ERRORS])
async def test_criterion_7_provider_errors_are_readable(kind, failure, gateway):
    """Epic criterion 7: a provider failure ends the turn with a readable sentence naming the provider, not a status, address, key or upstream text."""
    g = gateway
    if kind == "anthropic":
        status, body = ANTHROPIC_ERRORS[failure]
        g.anthropic.enqueue(fake_anthropic.Reply(status=status, json=body))
        rid, name, fake = CLAUDE_RID, "Claude", g.anthropic
    else:
        status, body = OPENAI_ERRORS[failure]
        g.openai.enqueue(OpenAIReply(status=status, json=body))
        rid, name, fake = OPENAI_RID, "Acme", g.openai
    events = await g.turn(rid)
    errors = _errors(events)
    assert len(errors) == 1, events
    sentence = errors[0]
    assert name in sentence and sentence.endswith(".") and len(sentence.split()) >= 4
    assert not STATUS_WORDS.search(sentence), sentence
    assert fake.requests, "the provider was called"


@pytest.mark.parametrize("kind", ["openai", "anthropic"])
def test_criterion_7_a_failed_provider_test_is_a_readable_sentence(kind, gateway):
    """The admin 'test provider' call for a rejected key is a 200 with `ok: false` and a sentence."""
    g = gateway
    with fake_models_server.FakeModelsServer() as server:
        server.enqueue(fake_models_server.Reply(status=401, json={"error": {"message": UPSTREAM_TEXT}}))
        base = server.base_url if kind == "openai" else server.root
        pid = g.register(f"Bad{kind}", kind, base, KEY_BAD, [])
        response = g.call(g.as_admin(), "post", f"/api/providers/{pid}/test", json={})
    body = response.get_json()
    assert response.status_code == 200 and body["ok"] is False
    assert f"Bad{kind}" in body["message"] and not STATUS_WORDS.search(body["message"]) and body["message"].endswith(".")


# ---- criterion 8 ------------------------------------------------------------------------------------------------------

def test_criterion_8_tests_run_offline_on_recorded_fixtures():
    """Epic criterion 8: the provider tests use recorded stream fixtures and need no live key."""
    recorded = sorted(fake_anthropic.FIXTURES.glob("*.sse"))
    assert len(recorded) >= 10 and (fake_anthropic.FIXTURES / f"{STREAM_FIXTURE}.sse") in recorded
    assert not os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("OPENAI_API_KEY"), "the autouse fixture removes live keys"
    assert '"name": "get_time"' in _anthropic_tool_stream() and '"name": "get_weather"' in fake_anthropic.fixture(STREAM_FIXTURE)
    for live in ("test_anthropic_live.py", "test_openai_live.py"):
        source = (Path(fake_anthropic.__file__).parent / live).read_text()
        assert "pytest.mark.skipif(not KEY" in source, f"{live} must skip without a key"
