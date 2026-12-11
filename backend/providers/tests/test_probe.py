"""The provider test and model refresh calls against a fake provider: requests, merge writes, readable errors, no key leaks."""
import asyncio
import json
import logging
import threading
from unittest.mock import AsyncMock, patch

import pytest

from backend.error_handling import ProviderError
from backend.providers import probe
from backend.providers.crypto import set_provider_key
from backend.providers.tests.fake_models_server import FakeModelsServer, Reply

SECRET = "s3cret-" + "x" * 40
KEY = "sk-DISTINCTIVE-probe-key-9876543210"
UPSTREAM_TEXT = "UPSTREAM-TEXT-" + KEY


@pytest.fixture(autouse=True)
def env(provider_db):
    with patch("backend.config.PROVIDER_KEY_SECRET", SECRET), \
         patch("backend.providers.routing.check_provider_url", new=AsyncMock()) as url_check, \
         patch("backend.providers.probe.log_event") as log:
        env_ = type("Env", (), {})()
        env_.db, env_.url_check, env_.log = provider_db, url_check, log
        yield env_


@pytest.fixture
def fake():
    with FakeModelsServer() as server:
        yield server


def _provider(db, fake, kind="openai", name="Acme", key=KEY, models=()):
    base = fake.base_url if kind == "openai" else fake.root
    provider = db.create_provider(name, kind, base)
    for model_id, window in models:
        db.upsert_provider_model(provider["id"], model_id, window, {"tools": False}, enabled=False)
    if key is not None:
        set_provider_key(provider["id"], key)
    return db.get_provider(provider["id"])


def _models(*ids, **windows):
    return {"data": [{"id": i, **({"context_window": windows[i]} if i in windows else {})} for i in ids]}


def _assert_no_leak(env, *values):
    blob = json.dumps(values, default=str) + json.dumps([c.args for c in env.log.call_args_list], default=str)
    assert KEY not in blob and "UPSTREAM-TEXT" not in blob


@pytest.mark.anyio
async def test_openai_test_sends_one_get_with_the_bearer_key(env, fake):
    fake.enqueue(Reply(json=_models("a", "b")))
    result = await probe.check_connection(_provider(env.db, fake))
    assert result == {"ok": True, "message": "Acme accepted the request.", "model_count": 2}
    assert [(r["method"], r["path"]) for r in fake.requests] == [("GET", "/v1/models")]
    assert fake.requests[0]["headers"]["authorization"] == f"Bearer {KEY}"
    env.url_check.assert_awaited_once()
    assert env.log.call_args.args[0] == "provider_test"


@pytest.mark.anyio
async def test_a_keyless_openai_provider_sends_no_authorization(env, fake):
    await probe.check_connection(_provider(env.db, fake, key=None))
    assert "authorization" not in fake.requests[0]["headers"]


@pytest.mark.anyio
async def test_anthropic_test_asks_for_one_model_with_the_key_headers(env, fake):
    fake.enqueue(Reply(json={"data": [{"id": "claude-x"}], "has_more": True, "last_id": "claude-x"}))
    result = await probe.check_connection(_provider(env.db, fake, "anthropic", "Claude"))
    assert result == {"ok": True, "message": "Claude accepted the request.", "model_count": None}
    request = fake.requests[0]
    assert request["path"] == "/v1/models" and request["query"] == {"limit": ["1"]}
    assert request["headers"]["x-api-key"] == KEY and request["headers"]["anthropic-version"] == "2023-06-01"


@pytest.mark.anyio
async def test_anthropic_address_with_or_without_v1_gives_the_same_path(env, fake):
    provider = _provider(env.db, fake, "anthropic", "Claude")
    env.db.update_provider(provider["id"], base_url=fake.root + "/v1/")
    await probe.check_connection(env.db.get_provider(provider["id"]))
    await probe.check_connection(provider)
    assert [r["path"] for r in fake.requests] == ["/v1/models", "/v1/models"]


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["openai", "anthropic"])
@pytest.mark.parametrize("status,message,retryable", [
    (401, "the API key was rejected", False), (403, "the API key was rejected", False), (429, "rate limit reached", True),
    (500, "unavailable right now", True), (404, "The address looks wrong. Check it and try again.", False),
    (302, "rejected the request", False)])
async def test_failures_are_readable_and_leak_nothing(env, fake, kind, status, message, retryable):
    error = {"message": UPSTREAM_TEXT, **({"type": "not_found_error", "code": "model_not_found"} if status == 404 else {})}
    fake.enqueue(Reply(status=status, json={"error": error, "type": "error"}, headers={"Location": "/x"} if status == 302 else {}))
    result = await probe.check_connection(_provider(env.db, fake, kind, "P"))
    assert result["ok"] is False and message in result["message"]
    if status == 404:  # the administrator's sentence names no provider
        assert result["message"] == "The address looks wrong. Check it and try again."
    else:
        assert result["message"].startswith("P")
    assert result["retryable"] is retryable and "unknown model" not in result["message"]
    assert len(fake.requests) == 1  # no retry, no redirect followed
    _assert_no_leak(env, result)
    assert env.log.call_args.args[0] == "provider_test_error"


@pytest.mark.anyio
async def test_a_refused_connection_is_a_retryable_sentence_without_the_address(env, fake):
    provider = _provider(env.db, fake)
    env.db.update_provider(provider["id"], base_url="http://127.0.0.1:1/v1")
    result = await probe.check_connection(env.db.get_provider(provider["id"]))
    assert result == {"ok": False, "message": "Acme could not be reached. Check the address or try again later.", "retryable": True}
    _assert_no_leak(env, result)
    assert "127.0.0.1" not in json.dumps([c.args for c in env.log.call_args_list])


@pytest.mark.anyio
async def test_the_deadline_cuts_a_blocked_reply(env, fake):
    release = threading.Event()
    fake.enqueue(Reply(json=_models("a"), block=release))
    try:
        with patch("backend.config.PROVIDER_PROBE_DEADLINE_SECONDS", 0.2):
            result = await probe.check_connection(_provider(env.db, fake))
    finally:
        release.set()
    assert result["ok"] is False and result["retryable"] is True and "could not be reached" in result["message"]


@pytest.mark.anyio
@pytest.mark.parametrize("reply", [Reply(raw=b"<html>nope</html>"), Reply(json={"data": "x"}), Reply(json=[1]),
                                    Reply(raw=b"x" * 200)])
async def test_unreadable_bodies_are_not_retryable_and_quote_nothing(env, fake, reply):
    fake.enqueue(reply)
    with patch("backend.config.PROVIDER_PROBE_MAX_BYTES", 100):
        result = await probe.check_connection(_provider(env.db, fake))
    assert result == {"ok": False, "message": "Acme sent a response that could not be read.", "retryable": False}


@pytest.mark.anyio
async def test_the_ssrf_refusal_and_a_missing_key_send_no_request(env, fake):
    provider = _provider(env.db, fake)
    env.url_check.side_effect = ProviderError("The provider address is not allowed.")
    result = await probe.check_connection(provider)
    assert result["ok"] is False and result["message"] == "Acme: The provider address is not allowed." and fake.requests == []
    env.url_check.side_effect = None
    result = await probe.check_connection(_provider(env.db, fake, "anthropic", "NoKey", key=None))
    assert result["ok"] is False and result["message"] == "The key is missing or cannot be read. Set it again." and fake.requests == []


@pytest.mark.anyio
async def test_the_llamacpp_test_uses_the_proxy_and_needs_a_data_list(env, fake):
    provider = env.db.create_provider("llamacpp", "llamacpp", "http://unused")
    with patch("backend.config.AI_PROXY_URL", fake.root):
        fake.enqueue(Reply(json={"data": [{"id": "m"}, {"id": "n"}]}))
        assert await probe.check_connection(provider) == {"ok": True, "message": "llamacpp accepted the request.", "model_count": 2}
        assert fake.requests[0]["path"] == "/api/models/" and "authorization" not in fake.requests[0]["headers"]
        env.url_check.assert_not_awaited()
        for reply in (Reply(status=500, json={}), Reply(status=401, json={}), Reply(json={"data": "x"}), Reply(raw=b"nope")):
            fake._replies.clear()
            fake.enqueue(reply)
            result = await probe.check_connection(provider)
            assert result == {"ok": False, "message": "llamacpp is unavailable right now. Try again later.", "retryable": True}
    with patch("backend.config.AI_PROXY_URL", "http://127.0.0.1:1"):
        assert (await probe.check_connection(provider))["ok"] is False


async def _refresh(env, provider, enable_new=False):
    return await probe.refresh_models(env.db.get_provider(provider["id"]), enable_new)


@pytest.mark.anyio
async def test_refresh_adds_disabled_models_with_reported_windows_and_default_flags(env, fake):
    fake.enqueue(Reply(json=_models("a", "b", a=1000)))
    provider = _provider(env.db, fake)
    result = await _refresh(env, provider)
    assert result["ok"] is True and result["added"] == ["a", "b"] and result["updated"] == [] and result["missing"] == []
    rows = {m["model_id"]: m for m in result["models"]}
    assert rows["a"]["context_window"] == 1000 and rows["b"]["context_window"] is None
    assert rows["a"]["enabled"] is False and rows["a"]["capabilities"] == {"tools": True, "vision": False, "thinking": False}
    assert fake.requests[0]["path"] == "/v1/models" and env.log.call_args.args[0] == "provider_models_refreshed"
    assert {k: v for k, v in env.log.call_args.args[1].items() if k not in ("provider_id", "name")} == {
        "added": 2, "updated": 0, "missing": 0, "skipped": 0}  # counts only, never the ids
    again = await _refresh(env, provider)
    assert again["added"] == [] and again["updated"] == [] and again["unchanged"] == 2
    enabled = await _refresh(env, _provider(env.db, fake, name="Other"), enable_new=True)
    assert all(m["enabled"] for m in enabled["models"])


@pytest.mark.anyio
async def test_refresh_never_overwrites_an_admins_edits_and_fills_null_windows(env, fake):
    provider = _provider(env.db, fake, models=[("hand", 4096), ("nul", None), ("gone", 7)])
    env.db.update_provider_model(provider["id"], "hand", enabled=True)
    fake.enqueue(Reply(json=_models("hand", "nul", "new", hand=99999, nul=8000)))
    result = await _refresh(env, provider)
    rows = {m["model_id"]: m for m in result["models"]}
    assert rows["hand"]["context_window"] == 4096 and rows["hand"]["enabled"] is True and rows["hand"]["capabilities"] == {"tools": False}
    assert rows["nul"]["context_window"] == 8000 and rows["nul"]["enabled"] is False and rows["nul"]["capabilities"] == {"tools": False}
    assert result["added"] == ["new"] and result["updated"] == ["nul"] and result["missing"] == ["gone"] and "gone" in rows
    assert rows["gone"]["context_window"] == 7


@pytest.mark.anyio
async def test_a_failed_fetch_leaves_every_row_as_it_was(env, fake):
    provider = _provider(env.db, fake, models=[("a", None)])
    before = env.db.list_provider_models(provider["id"])
    fake.enqueue(Reply(status=500, json={}))
    result = await _refresh(env, provider)
    assert result["ok"] is False and result["retryable"] is True and env.db.list_provider_models(provider["id"]) == before
    assert env.log.call_args.args[0] == "provider_refresh_error"


@pytest.mark.anyio
async def test_anthropic_refresh_pages_and_reads_window_and_flags(env, fake):
    fake.enqueue(Reply(json={"data": [{"id": "c1", "max_input_tokens": 200000, "capabilities": {"image_input": {"supported": True}}}],
                             "has_more": True, "last_id": "c1"}),
                 Reply(json={"data": [{"id": "c2", "capabilities": {"thinking": {"supported": True}}}, {"id": "c1"}], "has_more": False}))
    result = await _refresh(env, _provider(env.db, fake, "anthropic", "Claude"))
    assert result["added"] == ["c1", "c2"]
    rows = {m["model_id"]: m for m in result["models"]}
    assert rows["c1"]["context_window"] == 200000 and rows["c1"]["capabilities"] == {"tools": True, "vision": True, "thinking": False}
    assert rows["c2"]["capabilities"] == {"tools": True, "vision": False, "thinking": True}
    assert [r["query"] for r in fake.requests] == [{"limit": ["1000"]}, {"limit": ["1000"], "after_id": ["c1"]}]


@pytest.mark.anyio
async def test_too_many_pages_models_or_a_missing_last_id_write_nothing(env, fake):
    provider = _provider(env.db, fake, "anthropic", "Claude")
    fake.enqueue(Reply(json={"data": [{"id": "x"}], "has_more": True, "last_id": "x"}))
    with patch("backend.config.PROVIDER_REFRESH_MAX_PAGES", 3):
        result = await _refresh(env, provider)
    assert result == {"ok": False, "message": "Claude returned too many models.", "retryable": False}
    assert len(fake.requests) == 3 and env.db.list_provider_models(provider["id"]) == []
    fake._replies.clear(); fake.requests.clear()
    fake.enqueue(Reply(json={"data": [{"id": "x"}], "has_more": True}))
    assert (await _refresh(env, provider))["message"] == "Claude sent a response that could not be read." and len(fake.requests) == 1
    fake._replies.clear()
    fake.enqueue(Reply(json=_models(*[f"m{i}" for i in range(4)])))
    with patch("backend.config.PROVIDER_REFRESH_MAX_MODELS", 3):
        assert (await _refresh(env, _provider(env.db, fake, name="Big")))["message"] == "Big returned too many models."
    assert env.db.list_provider_models() == []


@pytest.mark.anyio
async def test_duplicates_invalid_ids_and_routing_collisions_are_skipped(env, fake):
    env.db.create_provider("llamacpp", "llamacpp", "http://proxy")
    llama = env.db.get_provider_by_name("llamacpp")
    env.db.upsert_provider_model(llama["id"], "Acme/clash", None, {})
    fake.enqueue(Reply(json={"data": [{"id": "ok"}, {"id": "ok"}, {"id": "clash"}, {"nope": 1}, {"id": "q"}]}))
    result = await _refresh(env, _provider(env.db, fake))
    assert result["added"] == ["ok", "q"] and result["skipped"] == 2


@pytest.mark.anyio
async def test_a_hand_edited_window_survives_a_refresh_end_to_end(env, fake):
    provider = _provider(env.db, fake)
    fake.enqueue(Reply(json=_models("m")))
    await _refresh(env, provider)
    env.db.update_provider_model(provider["id"], "m", context_window=5000)
    fake._replies.clear()
    fake.enqueue(Reply(json=_models("m", m=123456)))
    result = await _refresh(env, provider)
    assert result["updated"] == [] and result["models"][0]["context_window"] == 5000


@pytest.mark.anyio
async def test_a_provider_deleted_during_the_refresh_is_provider_gone(env, fake):
    provider = _provider(env.db, fake)
    fake.enqueue(Reply(json=_models("m")))
    original = probe.db.list_provider_models

    def delete_then_list(*args, **kwargs):
        rows = original(*args, **kwargs)
        env.db.delete_provider(provider["id"])
        return rows

    with patch.object(probe.db, "list_provider_models", side_effect=delete_then_list), pytest.raises(probe.ProviderGoneError):
        await _refresh(env, provider)


@pytest.mark.anyio
async def test_blocking_work_runs_through_to_thread(env, fake):
    fake.enqueue(Reply(json=_models("m")))
    provider = _provider(env.db, fake)
    names = []
    real = asyncio.to_thread

    async def spy(func, *args, **kwargs):
        names.append(func.__name__)
        return await real(func, *args, **kwargs)

    with patch("backend.providers.probe.asyncio.to_thread", new=spy):
        await _refresh(env, provider)
    assert names == ["read_provider_key", "apply_refresh"]


@pytest.mark.anyio
async def test_a_model_not_found_code_on_a_list_call_is_the_address_sentence_and_leaks_nothing(env, fake, caplog):
    fake.enqueue(Reply(status=400, json={"error": {"code": "model_not_found", "message": UPSTREAM_TEXT}}))
    with caplog.at_level(logging.DEBUG):
        result = await probe.check_connection(_provider(env.db, fake))
    assert "unknown model" not in result["message"] and result["message"] == "The address looks wrong. Check it and try again."
    assert KEY not in caplog.text
    _assert_no_leak(env, result)


def test_apply_refresh_refuses_llamacpp(env):
    with pytest.raises(ValueError):
        probe.apply_refresh({"kind": "llamacpp", "id": "x", "name": "n"}, probe.FetchResult([]), False)


@pytest.mark.anyio
async def test_fetch_refuses_llamacpp():
    with pytest.raises(ValueError):
        await probe.fetch_provider_models({"kind": "llamacpp", "id": "x", "name": "n"})


@pytest.mark.anyio
async def test_a_deleted_provider_with_nothing_to_write_is_still_provider_gone(env, fake):
    provider = _provider(env.db, fake)
    env.db.delete_provider(provider["id"])
    fake.enqueue(Reply(json=_models()))
    with pytest.raises(probe.ProviderGoneError):
        await probe.refresh_models(provider)


@pytest.mark.anyio
async def test_deeply_nested_json_is_unreadable_not_a_crash(env, fake):
    fake.enqueue(Reply(raw=b"[" * 100000 + b"]" * 100000))
    result = await probe.check_connection(_provider(env.db, fake))
    assert result == {"ok": False, "message": "Acme sent a response that could not be read.", "retryable": False}


@pytest.mark.anyio
async def test_an_unreadable_key_gives_the_administrator_sentence_for_test_and_refresh(env, fake):
    provider = _provider(env.db, fake)
    with patch("backend.config.PROVIDER_KEY_SECRET", "another-" + "z" * 40):
        tested = await probe.check_connection(provider)
        refreshed = await probe.refresh_models(provider)
    for result in (tested, refreshed):
        assert result["ok"] is False and result["message"] == "The key is missing or cannot be read. Set it again."
    assert fake.requests == []
