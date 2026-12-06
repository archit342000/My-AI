"""Tests for backend/providers/anthropic_request.py: unit tests per function and the static JSON fixtures."""

import copy
import json
from pathlib import Path

import pytest

from backend import config
from backend.inference.engine import InferenceEngine
from backend.providers import anthropic_request as ar
from backend.providers.anthropic_request import AnthropicRequestError

FIXTURES = Path(__file__).parent / "fixtures" / "anthropic_request"
THINK = {"type": "adaptive", "display": "summarized"}
MODEL = "claude-opus-4-8"


def _req(messages, **extra):
    return {"model": MODEL, "max_tokens": 1000, "messages": messages, **extra}


def _user(text):
    return {"role": "user", "content": text}


def _call(call_id, name="run", args="{}"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}


def _fixture_files():
    return sorted(FIXTURES.glob("*.json"))


# --- fixtures --------------------------------------------------------------------------------------------

def test_fixture_directory_is_not_empty():
    assert _fixture_files()


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.stem)
def test_fixture_translates_to_the_expected_body(path):
    fixture = json.loads(path.read_text(encoding="utf-8"))
    request = fixture["request"]
    before = copy.deepcopy(request)
    body = ar.to_anthropic_request(request, fixture.get("default_max_tokens"))
    assert body == fixture["expected"]
    assert request == before
    assert json.loads(json.dumps(body)) == body


def test_fixtures_cover_both_thinking_block_cases():
    def has_signed_blocks(stem):
        fixture = json.loads((FIXTURES / f"{stem}.json").read_text(encoding="utf-8"))
        return any("anthropic_thinking" in m for m in fixture["request"]["messages"])
    assert has_signed_blocks("thinking_signed_replay")
    assert not has_signed_blocks("thinking_tool_loop")


# --- _model_family ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("model,family", [
    ("claude-fable-5", ar.FAMILY_ALWAYS_ON), ("claude-fable-5-1", ar.FAMILY_ALWAYS_ON), ("claude-fable-5-2", ar.FAMILY_ALWAYS_ON),
    ("claude-mythos-5", ar.FAMILY_ALWAYS_ON), ("claude-mythos-5-1", ar.FAMILY_ALWAYS_ON), ("claude-mythos-5-2", ar.FAMILY_ALWAYS_ON),
    ("claude-opus-5-5", ar.FAMILY_ALWAYS_ON), ("claude-sonnet-5-5", ar.FAMILY_BETWEEN_TOOLS),
    ("claude-opus-5", ar.FAMILY_ADAPTIVE), ("claude-opus-4-8", ar.FAMILY_ADAPTIVE), ("claude-opus-4-7", ar.FAMILY_ADAPTIVE),
    ("claude-opus-4-6", ar.FAMILY_ADAPTIVE), ("claude-sonnet-5", ar.FAMILY_ADAPTIVE), ("claude-sonnet-4-6", ar.FAMILY_ADAPTIVE),
    ("claude-haiku-5-5", ar.FAMILY_ADAPTIVE),
    ("claude-haiku-4-5", ar.FAMILY_BUDGET), ("claude-sonnet-4-5", ar.FAMILY_BUDGET), ("claude-opus-4-5", ar.FAMILY_BUDGET),
    ("claude-opus-4-1", ar.FAMILY_BUDGET), ("claude-opus-4", ar.FAMILY_BUDGET), ("claude-sonnet-4", ar.FAMILY_BUDGET),
])
def test_model_family_known_ids(model, family):
    assert ar._model_family(model) == family


def test_model_family_strips_a_date_suffix_and_matches_exactly():
    assert ar._model_family("claude-sonnet-4-5-20250929") == ar.FAMILY_BUDGET
    assert ar._model_family("claude-opus-5") != ar._model_family("claude-opus-5-5")
    assert ar._model_family("claude-opus-5-1") is None
    assert ar._model_family("gpt-4o") is None


# --- content and images ------------------------------------------------------------------------------------

def test_convert_content_drops_blank_text_and_keeps_text():
    assert ar._convert_content("  \n", 0, "user") == []
    assert ar._convert_content(None, 0, "assistant") == []
    assert ar._convert_content("hi", 0, "user") == [{"type": "text", "text": "hi"}]
    parts = [{"type": "text", "text": " "}, {"type": "text", "text": "a"}]
    assert ar._convert_content(parts, 0, "user") == [{"type": "text", "text": "a"}]


@pytest.mark.parametrize("content,role", [
    ([{"type": "audio"}], "user"),
    ([{"type": "file"}], "user"),
    (["not a part"], "user"),
    ([{"type": "text", "text": 5}], "user"),
    ([{"type": "text", "text": "a"}], "assistant"),
    ({"a": 1}, "user"),
])
def test_convert_content_rejects_what_it_cannot_represent(content, role):
    with pytest.raises(AnthropicRequestError):
        ar._convert_content(content, 2, role)


def test_convert_image_variants():
    assert ar._convert_image("data:image/jpeg;base64,AAAA", 0) == {
        "type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}
    assert ar._convert_image("data:IMAGE/WEBP;base64,AAAA", 0)["source"]["media_type"] == "image/webp"
    assert ar._convert_image("https://x.test/a.png", 0) == {"type": "image", "source": {"type": "url", "url": "https://x.test/a.png"}}
    assert ar._convert_image("data:image/heic;base64,AAAA", 0) == {"type": "text", "text": "[image omitted: unsupported type image/heic]"}


@pytest.mark.parametrize("url", [None, "", 5, "data:image/png,AAAA", "data:image/png;base64,", "data:text/plain;base64,AAAA", "ftp://x.test/a.png", "/local/a.png"])
def test_convert_image_rejects_bad_urls(url):
    with pytest.raises(AnthropicRequestError):
        ar._convert_image(url, 0)


def test_system_text_accepts_strings_and_text_parts():
    assert ar._system_text(None, 0) == ""
    assert ar._system_text("a", 0) == "a"
    assert ar._system_text([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}], 0) == "a\nb"
    with pytest.raises(AnthropicRequestError):
        ar._system_text({"a": 1}, 0)
    with pytest.raises(AnthropicRequestError):
        ar._system_text([{"type": "image_url"}], 0)


# --- tool calls ------------------------------------------------------------------------------------------

def test_clean_tool_id_sanitizes_truncates_and_avoids_collisions():
    assert ar._clean_tool_id("abc-1_x", set()) == "abc-1_x"
    assert ar._clean_tool_id("a b/c", set()) == "a_b_c"
    assert len(ar._clean_tool_id("x" * 100, set())) == 64
    assert ar._clean_tool_id("a", {"a"}) == "call_1"
    assert ar._clean_tool_id(None, {"call_1"}) == "call_2"
    assert ar._clean_tool_id("", set()) == "call_1"


def test_parse_arguments():
    assert ar._parse_arguments(None, "w") == {}
    assert ar._parse_arguments("  ", "w") == {}
    assert ar._parse_arguments('{"a": 1}', "w") == {"a": 1}
    assert ar._parse_arguments({"a": 1}, "w") == {"a": 1}
    assert ar._parse_arguments("{bad", "w") == {"raw_arguments": "{bad"}
    assert ar._parse_arguments("[1]", "w") == {"raw_arguments": "[1]"}
    with pytest.raises(AnthropicRequestError):
        ar._parse_arguments(5, "w")


def test_convert_tool_calls_builds_blocks_and_ignores_extra_keys():
    used = set()
    calls = ar._convert_tool_calls([{**_call("a", "run", '{"x":1}'), "index": 3}], 0, used)
    assert calls[0]["block"] == {"type": "tool_use", "id": "a", "name": "run", "input": {"x": 1}}
    assert calls[0]["raw"] == "a" and not calls[0]["answered"]
    assert used == {"a"}
    assert ar._convert_tool_calls(None, 0, set()) == []


@pytest.mark.parametrize("tool_calls", ["x", [{"id": "a"}], [{"id": "a", "function": {"name": "bad name"}}], [{"id": "a", "function": {}}], [5]])
def test_convert_tool_calls_rejects_malformed_calls(tool_calls):
    with pytest.raises(AnthropicRequestError):
        ar._convert_tool_calls(tool_calls, 0, set())


def test_thinking_blocks_copies_and_validates():
    block = {"type": "thinking", "thinking": "t", "signature": "s"}
    message = {"anthropic_thinking": [block]}
    out = ar._thinking_blocks(message, 0)
    assert out == [block] and out[0] is not block
    assert ar._thinking_blocks({}, 0) == []
    assert ar._thinking_blocks({"anthropic_thinking": None}, 0) == []
    for bad in ("x", [{"type": "text"}], [1]):
        with pytest.raises(AnthropicRequestError):
            ar._thinking_blocks({"anthropic_thinking": bad}, 0)


# --- messages and pairing ---------------------------------------------------------------------------------

def test_tool_result_block_omits_blank_content_and_rejects_non_strings():
    assert ar._tool_result_block("a", "x", 0) == {"type": "tool_result", "tool_use_id": "a", "content": "x"}
    assert ar._tool_result_block("a", " ", 0) == {"type": "tool_result", "tool_use_id": "a"}
    assert ar._tool_result_block("a", None, 0) == {"type": "tool_result", "tool_use_id": "a"}
    with pytest.raises(AnthropicRequestError):
        ar._tool_result_block("a", [{"type": "text"}], 0)


def test_orphan_text_block_names_tool_and_call():
    assert ar._orphan_text_block({"name": "s", "tool_call_id": "c1", "content": "r"}, 0)["text"] == "Result of tool s (call c1):\nr"
    assert ar._orphan_text_block({"content": None}, 0)["text"] == "Result of tool unknown (call unknown):"
    with pytest.raises(AnthropicRequestError):
        ar._orphan_text_block({"content": []}, 0)


def test_find_call_matches_by_raw_id_then_order():
    a, b, c = (dict(raw=r, answered=False) for r in ("x", "x", None))
    assert ar._find_call([a, b, c], "x") is a
    a["answered"] = True
    assert ar._find_call([a, b, c], "x") is b
    assert ar._find_call([a, b, c], "unknown") is c
    assert ar._find_call([a, b, c], None) is c
    assert ar._find_call([a, b, c], "nope") is None


def test_convert_messages_joins_system_and_skips_blank_system():
    system, entries = ar._convert_messages([
        {"role": "system", "content": "a"}, {"role": "system", "content": " "}, {"role": "system", "content": "b"}, _user("hi")])
    assert system == "a\n\nb"
    assert [e["role"] for e in entries] == ["user"]


def test_convert_messages_rejects_bad_messages():
    for bad in ([5], [{"role": "function", "content": "x"}]):
        with pytest.raises(AnthropicRequestError):
            ar._convert_messages(bad)


def test_repair_pairing_inserts_error_results():
    call = {"final": "c1", "answered": False}
    entries = [{"role": "assistant", "blocks": [], "calls": [call], "thinking": []}]
    repaired = ar._repair_pairing(entries)
    assert repaired[1]["role"] == "user"
    assert repaired[1]["blocks"] == [{"type": "tool_result", "tool_use_id": "c1", "is_error": True, "content": ar._NO_RESULT_TEXT}]


def test_merge_entries_merges_same_role_and_puts_results_first():
    entries = [
        {"role": "user", "blocks": [{"type": "text", "text": "a"}], "calls": []},
        {"role": "user", "blocks": [{"type": "tool_result", "tool_use_id": "c"}], "calls": []},
        {"role": "assistant", "thinking": [{"type": "thinking", "signature": "s"}], "blocks": [{"type": "text", "text": "x"}], "calls": []},
        {"role": "assistant", "thinking": [{"type": "thinking", "signature": "later"}], "blocks": [{"type": "text", "text": "y"}], "calls": []},
    ]
    merged = ar._merge_entries(entries)
    assert merged[0]["content"][0]["type"] == "tool_result"
    assert [b.get("signature") or b["text"] for b in merged[1]["content"]] == ["s", "later", "x", "y"]


@pytest.mark.parametrize("messages,fragment", [
    ([_user("hi"), {"role": "assistant", "content": "x"}], "ends with an assistant message"),
    ([{"role": "assistant", "content": "x"}, _user("hi")], "must start with a user message"),
    ([_user("  ")], "no user content"),
    ([{"role": "system", "content": "only system"}], "no user content"),
    ([], "no user content"),
    ([_user("hi"), {"role": "assistant", "content": "x"}, _user("\n")], "ends with an assistant message"),
])
def test_build_messages_raise_paths(messages, fragment):
    with pytest.raises(AnthropicRequestError, match=fragment):
        ar._build_messages(messages)


def test_build_messages_tool_content_must_be_a_string():
    messages = [_user("go"), {"role": "assistant", "content": "", "tool_calls": [_call("a")]},
                {"role": "tool", "tool_call_id": "a", "content": [{"type": "text", "text": "x"}]}]
    with pytest.raises(AnthropicRequestError, match="tool message content"):
        ar._build_messages(messages)


def test_build_messages_system_is_none_without_system_messages():
    system, messages = ar._build_messages([_user("hi")])
    assert system is None and messages == [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]


# --- tools, stop, response_format, max_tokens ---------------------------------------------------------------

def test_convert_tools_defaults_and_copies_schema():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    tool = {"type": "function", "function": {"name": "t", "description": "d", "parameters": schema}}
    out = ar._convert_tools([tool])
    assert out == [{"name": "t", "description": "d", "input_schema": schema}]
    assert out[0]["input_schema"] is not schema
    assert ar._convert_tools([{"function": {"name": "t", "parameters": None}}]) == [{"name": "t", "input_schema": {"type": "object", "properties": {}}}]


@pytest.mark.parametrize("tools", ["x", [5], [{"type": "retrieval"}], [{"type": "function", "function": {"name": "bad name"}}],
                                   [{"type": "function", "function": {"name": "t", "parameters": []}}]])
def test_convert_tools_rejects_bad_tools(tools):
    with pytest.raises(AnthropicRequestError):
        ar._convert_tools(tools)


def test_convert_tool_choice():
    assert ar._convert_tool_choice(None, True) == {"type": "auto"}
    assert ar._convert_tool_choice("auto", True) == {"type": "auto"}
    assert ar._convert_tool_choice("none", True) == {"type": "none"}
    assert ar._convert_tool_choice(None, False) is None
    assert ar._convert_tool_choice("none", False) is None
    for bad in ("required", {"type": "function", "function": {"name": "t"}}):
        with pytest.raises(AnthropicRequestError):
            ar._convert_tool_choice(bad, True)


def test_convert_stop():
    assert ar._convert_stop(None) is None
    assert ar._convert_stop("END") == ["END"]
    assert ar._convert_stop(["a", "", "b"]) == ["a", "b"]
    assert ar._convert_stop("") is None
    for bad in (5, [1], {"a": 1}):
        with pytest.raises(AnthropicRequestError):
            ar._convert_stop(bad)


def test_convert_response_format():
    schema = {"type": "object"}
    assert ar._convert_response_format(None) is None
    assert ar._convert_response_format({"type": "text"}) is None
    assert ar._convert_response_format({"type": "json_schema", "json_schema": {"name": "n", "strict": True, "schema": schema}}) == {"type": "json_schema", "schema": schema}
    for bad in ({"type": "json_object"}, {"type": "json_schema"}, {"type": "json_schema", "json_schema": {"schema": 5}}, "text"):
        with pytest.raises(AnthropicRequestError):
            ar._convert_response_format(bad)


@pytest.mark.parametrize("value", [0, -1, 1.5, True, "10"])
def test_resolve_max_tokens_rejects_invalid_values(value):
    with pytest.raises(AnthropicRequestError, match="max_tokens"):
        ar._resolve_max_tokens(value)


def test_resolve_max_tokens_prefers_request_then_argument_then_config(monkeypatch):
    assert ar._resolve_max_tokens(7, 9) == 7
    assert ar._resolve_max_tokens(None, 9) == 9
    monkeypatch.setattr(config, "ANTHROPIC_DEFAULT_MAX_TOKENS", 4321)
    assert ar._resolve_max_tokens(None) == 4321
    with pytest.raises(AnthropicRequestError, match="default_max_tokens"):
        ar._resolve_max_tokens(None, 0)


# --- thinking and effort -----------------------------------------------------------------------------------

def test_wants_thinking_reads_template_kwargs_then_top_level():
    assert ar._wants_thinking({}) is True
    assert ar._wants_thinking({"chat_template_kwargs": {"enable_thinking": False}}) is False
    assert ar._wants_thinking({"chat_template_kwargs": {"enable_thinking": True}, "enable_thinking": False}) is True
    assert ar._wants_thinking({"chat_template_kwargs": {}, "enable_thinking": False}) is False
    with pytest.raises(AnthropicRequestError):
        ar._wants_thinking({"chat_template_kwargs": "x"})


def test_resolve_effort():
    assert ar._resolve_effort(None, MODEL) is None
    assert ar._resolve_effort("minimal", MODEL) == "low"
    for level in ("low", "medium", "high", "xhigh", "max"):
        assert ar._resolve_effort(level, MODEL) == level
    assert ar._resolve_effort("xhigh", "claude-opus-4-6") == "high"
    assert ar._resolve_effort("xhigh", "claude-sonnet-4-6-20260101") == "high"
    assert ar._resolve_effort("max", "claude-opus-4-6") == "max"
    with pytest.raises(AnthropicRequestError, match="reasoning_effort"):
        ar._resolve_effort("extreme", MODEL)


@pytest.mark.parametrize("model,on,off", [
    ("claude-fable-5-2", (THINK, None), (None, "low")),
    ("claude-opus-5-5", (THINK, None), (None, "low")),
    ("claude-sonnet-5-5", (THINK, None), ({"type": "between_tools"}, None)),
    ("claude-opus-4-8", (THINK, None), ({"type": "disabled"}, None)),
    ("claude-haiku-5-5", (THINK, None), ({"type": "disabled"}, None)),
    ("claude-haiku-4-5", ({"type": "enabled", "budget_tokens": 8000}, None), (None, None)),
    ("claude-future-9", (None, None), (None, None)),
])
def test_thinking_params_by_family(model, on, off):
    assert ar._thinking_params({}, model, 20000) == on
    assert ar._thinking_params({"enable_thinking": False}, model, 20000) == off


def test_thinking_params_effort_rules():
    assert ar._thinking_params({"reasoning_effort": "xhigh"}, MODEL, 1000) == (THINK, "xhigh")
    assert ar._thinking_params({"reasoning_effort": "max", "enable_thinking": False}, MODEL, 1000) == ({"type": "disabled"}, "high")
    assert ar._thinking_params({"reasoning_effort": "xhigh", "enable_thinking": False}, "claude-sonnet-5-5", 1000) == ({"type": "between_tools"}, "high")
    assert ar._thinking_params({"reasoning_effort": "medium", "enable_thinking": False}, MODEL, 1000) == ({"type": "disabled"}, "medium")
    assert ar._thinking_params({"reasoning_effort": "max", "enable_thinking": False}, "claude-fable-5", 1000) == (None, "max")


def test_thinking_budget_is_clamped_and_validated():
    legacy = "claude-sonnet-4-5"
    assert ar._thinking_params({"thinking_budget_tokens": 5000}, legacy, 20000)[0] == {"type": "enabled", "budget_tokens": 5000}
    assert ar._thinking_params({"thinking_budget_tokens": 10}, legacy, 20000)[0]["budget_tokens"] == 1024
    assert ar._thinking_params({"thinking_budget_tokens": 9000}, legacy, 4000)[0]["budget_tokens"] == 3999
    with pytest.raises(AnthropicRequestError, match="too small"):
        ar._thinking_params({}, legacy, 1000)
    assert ar._thinking_params({"thinking_budget_tokens": 5000}, MODEL, 1000) == (THINK, None)


def test_thinking_budget_default_comes_from_config(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_DEFAULT_THINKING_BUDGET", 3000)
    assert ar._thinking_params({}, "claude-haiku-4-5", 20000)[0]["budget_tokens"] == 3000


@pytest.mark.parametrize("model", ["claude-haiku-4-5", "claude-future-9"])
def test_explicit_effort_on_unsupported_models_raises(model):
    with pytest.raises(AnthropicRequestError, match="cannot be honoured"):
        ar._thinking_params({"reasoning_effort": "high"}, model, 20000)


# --- entry point -------------------------------------------------------------------------------------------

def test_to_anthropic_request_rejects_unknown_keys_naming_them():
    with pytest.raises(AnthropicRequestError, match="beta_feature, zeta"):
        ar.to_anthropic_request(_req([_user("hi")], zeta=1, beta_feature=True))


@pytest.mark.parametrize("request_body,fragment", [
    ("x", "request must be an object"),
    ({"messages": [_user("hi")]}, "model"),
    ({"model": "", "messages": [_user("hi")]}, "model"),
    ({"model": MODEL}, "messages must be a list"),
    ({"model": MODEL, "messages": "x"}, "messages must be a list"),
    ({"model": MODEL, "messages": [_user("hi")], "stream": "yes"}, "stream"),
])
def test_to_anthropic_request_validates_required_fields(request_body, fragment):
    with pytest.raises(AnthropicRequestError, match=fragment):
        ar.to_anthropic_request(request_body)


def test_to_anthropic_request_orders_keys_and_omits_false_stream():
    body = ar.to_anthropic_request(_req([{"role": "system", "content": "s"}, _user("hi")], stream=False, stop="x",
                                        tools=[{"type": "function", "function": {"name": "t"}}], reasoning_effort="low",
                                        response_format={"type": "json_schema", "json_schema": {"schema": {"type": "object"}}}))
    assert list(body) == ["model", "max_tokens", "system", "messages", "tools", "tool_choice", "stop_sequences", "thinking", "output_config"]
    assert body["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object"}}}


def test_to_anthropic_request_does_not_alias_input_schemas():
    schema = {"type": "object", "properties": {}}
    request = _req([_user("hi")], tools=[{"type": "function", "function": {"name": "t", "parameters": schema}}])
    body = ar.to_anthropic_request(request)
    body["tools"][0]["input_schema"]["properties"]["x"] = 1
    assert schema == {"type": "object", "properties": {}}


def test_to_anthropic_request_uses_the_configured_default_max_tokens(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_DEFAULT_MAX_TOKENS", 777)
    request = {"model": MODEL, "messages": [_user("hi")]}
    assert ar.to_anthropic_request(request)["max_tokens"] == 777
    assert ar.to_anthropic_request(request, default_max_tokens=55)["max_tokens"] == 55


def test_engine_normalised_history_translates(tmp_path):
    """A raw history passed through the engine's normalisation, then translated."""
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG-bytes")
    raw = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "open it"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {"name": "shot", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "shot", "content": {"screenshot_ref": str(shot), "mime_type": "image/png", "message": "Captured."}},
        {"role": "tool", "content": {"k": "v"}},
    ]
    normalised = InferenceEngine()._normalize_messages(raw)
    normalised.insert(0, {"role": "user", "content": "start"})
    tools = [{"type": "function", "function": {"name": "shot"}}]
    body = ar.to_anthropic_request({"model": MODEL, "max_tokens": 100, "messages": normalised, "tools": tools})
    assert body["system"] == "sys"
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["user", "assistant", "user"]
    last = body["messages"][-1]["content"]
    assert last[0] == {"type": "tool_result", "tool_use_id": "c1", "content": "Captured."}
    assert last[-1] == {"type": "text", "text": "Result of tool unknown (call unknown):\n{\"k\": \"v\"}"}
    assert any(b["type"] == "image" and b["source"]["media_type"] == "image/png" for b in last)
    assert json.loads(json.dumps(body)) == body


# --- small helpers and edge cases ----------------------------------------------------------------------------

def test_small_helpers():
    assert ar._strip_date("claude-x-20250101") == "claude-x"
    assert ar._strip_date("claude-x") == "claude-x"
    assert ar._where(0) == "message 1"
    assert ar._is_blank(None) and ar._is_blank(" \n") and not ar._is_blank("a")
    assert ar._check_tool_name("run_1-a", "w") == "run_1-a"
    for bad in ("bad name", "", None, "run\n", "x" * 65):
        with pytest.raises(AnthropicRequestError):
            ar._check_tool_name(bad, "w")
    assert ar._positive_int(3, "n") == 3
    for bad in (0, -1, True, 1.5, None):
        with pytest.raises(AnthropicRequestError, match="n must"):
            ar._positive_int(bad, "n")


def test_flatten_tool_blocks_rewrites_calls_and_results_as_text():
    entries = [
        {"role": "assistant", "thinking": [], "calls": [], "blocks": [{"type": "tool_use", "id": "a", "name": "run", "input": {"x": 1}}]},
        {"role": "user", "calls": [], "blocks": [{"type": "tool_result", "tool_use_id": "a", "content": "ok"}, {"type": "tool_result", "tool_use_id": "z"}, {"type": "text", "text": "t"}]},
    ]
    ar._flatten_tool_blocks(entries)
    assert entries[0]["blocks"] == [{"type": "text", "text": '[Called tool run with arguments {"x": 1}]'}]
    assert [b["text"] for b in entries[1]["blocks"]] == ["Result of tool run (call a):\nok", "Result of tool unknown (call z):", "t"]


def test_tool_blocks_are_text_when_the_request_has_no_tools():
    messages = [_user("go"), {"role": "assistant", "content": "", "tool_calls": [_call("a")]}, {"role": "tool", "tool_call_id": "a", "content": "r"}]
    _, with_tools = ar._build_messages(messages, True)
    _, without = ar._build_messages(messages, False)
    assert any(b["type"] == "tool_use" for m in with_tools for b in m["content"])
    assert all(b["type"] == "text" for m in without for b in m["content"])
    assert ar.to_anthropic_request(_req(messages, tools=[]))["messages"] == without


def test_empty_tools_list_sends_no_tools_or_tool_choice():
    body = ar.to_anthropic_request(_req([_user("hi")], tools=[], tool_choice="auto"))
    assert "tools" not in body and "tool_choice" not in body


def test_configured_default_max_tokens_is_validated(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_DEFAULT_MAX_TOKENS", 0)
    with pytest.raises(AnthropicRequestError, match="ANTHROPIC_DEFAULT_MAX_TOKENS must be a positive integer"):
        ar.to_anthropic_request({"model": MODEL, "messages": [_user("hi")]})


def test_image_jpg_alias_is_jpeg():
    assert ar._convert_image("data:image/jpg;base64,AAAA", 0)["source"]["media_type"] == "image/jpeg"


def test_system_text_rejects_non_string_text_parts():
    with pytest.raises(AnthropicRequestError):
        ar._system_text([{"type": "text", "text": 5}], 0)


def test_unused_thinking_budget_is_not_validated_for_adaptive_models():
    assert ar._thinking_params({"thinking_budget_tokens": 0}, MODEL, 1000) == (THINK, None)
    with pytest.raises(AnthropicRequestError, match="thinking_budget_tokens"):
        ar._thinking_params({"thinking_budget_tokens": 0}, "claude-haiku-4-5", 20000)


def test_error_messages_do_not_echo_arbitrary_text():
    secret = "sk-secret value with spaces"
    cases = [
        lambda: ar._convert_image(f"data:{secret};base64,AAAA", 0),
        lambda: ar._convert_content([{"type": secret}], 0, "user"),
        lambda: ar._convert_messages([{"role": secret, "content": "x"}]),
        lambda: ar._convert_response_format({"type": secret}),
        lambda: ar._resolve_effort(secret, MODEL),
        lambda: ar._thinking_params({"reasoning_effort": "high"}, secret, 9000),
        lambda: ar._convert_image("data:text/sk-live-token;base64,AAAA", 0),
    ]
    for case in cases:
        with pytest.raises(AnthropicRequestError) as info:
            case()
        assert secret not in str(info.value) and "sk-live-token" not in str(info.value)
    assert ar._safe("json_object") == "json_object" and ar._safe(5) == "(invalid)"


def test_assistant_message_with_only_thinking_blocks_is_dropped():
    block = {"type": "thinking", "thinking": "t", "signature": "s"}
    messages = [_user("a"), {"role": "assistant", "content": "", "anthropic_thinking": [block]}, _user("b")]
    _, converted = ar._build_messages(messages)
    assert converted == [{"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}]


def test_a_real_call_id_unknown_pairs_with_its_result():
    messages = [_user("go"), {"role": "assistant", "content": "", "tool_calls": [_call("unknown")]},
                {"role": "tool", "tool_call_id": "unknown", "content": "r"}]
    _, converted = ar._build_messages(messages)
    assert converted[-1]["content"] == [{"type": "tool_result", "tool_use_id": "unknown", "content": "r"}]


def test_nan_arguments_become_raw_arguments():
    assert ar._parse_arguments('{"a": NaN}', "w") == {"raw_arguments": '{"a": NaN}'}


def test_tool_names_are_not_checked_when_the_request_has_no_tools():
    messages = [_user("go"), {"role": "assistant", "content": "", "tool_calls": [_call("a", "git helper")]},
                {"role": "tool", "tool_call_id": "a", "content": "r"}]
    body = ar.to_anthropic_request(_req(messages))
    assert body["messages"][1]["content"][0]["text"].startswith("[Called tool git helper")
    with pytest.raises(AnthropicRequestError, match="tool name"):
        ar.to_anthropic_request(_req(messages, tools=[{"type": "function", "function": {"name": "t"}}]))


@pytest.mark.parametrize("text", ['{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}', '{"a": 1e400}', "[" * 100000])
def test_non_json_numbers_and_deep_nesting_become_raw_arguments(text):
    assert ar._parse_arguments(text, "w") == {"raw_arguments": text}


def test_reject_constant_and_finite_float_hooks():
    with pytest.raises(ValueError):
        ar._reject_constant("NaN")
    assert ar._finite_float("1.5") == 1.5
    with pytest.raises(ValueError):
        ar._finite_float("1e400")


def test_dict_arguments_with_non_finite_numbers_raise():
    with pytest.raises(AnthropicRequestError, match="not valid JSON"):
        ar._parse_arguments({"a": float("nan")}, "w")


def test_image_payload_must_be_base64_and_whitespace_is_removed():
    assert ar._convert_image("data:image/png;base64,AA\nAA", 0)["source"]["data"] == "AAAA"
    with pytest.raises(AnthropicRequestError, match="valid base64"):
        ar._convert_image("data:image/png;base64,hello world!!", 0)
