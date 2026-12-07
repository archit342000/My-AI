"""OpenAI request building and the fixed-sentence error table, including that no key or upstream text can leak."""
import copy

import pytest

from backend.providers import openai_compat as oc

KEY = "sk-proj-SECRETSECRETSECRET1234"


def test_build_url_joins_with_and_without_trailing_slash():
    assert oc.build_url("https://api.example.com/v1") == "https://api.example.com/v1/chat/completions"
    assert oc.build_url("https://api.example.com/v1/") == "https://api.example.com/v1/chat/completions"


def test_headers_carry_the_bearer_key_only_when_there_is_one():
    assert oc.build_headers(KEY)["Authorization"] == f"Bearer {KEY}"
    assert "Authorization" not in oc.build_headers(None)
    assert "Authorization" not in oc.build_headers("")


def _payload(**extra):
    return {"model": "local-name", "stream": False, "messages": [
        {"role": "system", "content": "s", "name": "sys"},
        {"role": "user", "content": "hi", "name": "bob", "reasoning_content": "x"},
        {"role": "assistant", "content": "", "reasoning_content": "thoughts", "tool_calls": [
            {"id": "c1", "index": 0, "type": "function", "function": {"name": "f", "arguments": "{}"}, "extra": 1}]},
        {"role": "tool", "content": "r", "tool_call_id": "c1", "name": "f"},
    ], **extra}


def test_body_is_an_allow_list_and_drops_none_and_llamacpp_params():
    payload = _payload(top_k=40, min_p=0.1, thinking_budget_tokens=10, enable_thinking=True, chat_template_kwargs={"a": 1},
                       tool_call_parser="gemma4", skip_compression=True, tools=None, tool_choice=None, response_format=None,
                       temperature=0.2, max_tokens=50, stop=["x"], seed=3, top_p=0.9)
    body = oc.build_body(payload, "gpt-up", "https://compat.example.com/v1")
    assert body["model"] == "gpt-up"
    for dropped in ("top_k", "min_p", "thinking_budget_tokens", "enable_thinking", "chat_template_kwargs", "tool_call_parser",
                    "skip_compression", "tools", "tool_choice", "response_format", "stream_options"):
        assert dropped not in body
    assert (body["temperature"], body["max_tokens"], body["stop"], body["seed"], body["top_p"]) == (0.2, 50, ["x"], 3, 0.9)


def test_messages_are_cut_to_the_accepted_keys():
    msgs = oc.build_body(_payload(), "m", "https://compat.example.com/v1")["messages"]
    assert msgs[0] == {"role": "system", "content": "s", "name": "sys"}
    assert msgs[1] == {"role": "user", "content": "hi", "name": "bob"}
    assert msgs[2] == {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]}
    assert msgs[3] == {"role": "tool", "content": "r", "tool_call_id": "c1"}


def test_stream_options_only_when_streaming():
    assert oc.build_body(_payload(stream=True), "m", "https://c.example.com")["stream_options"] == {"include_usage": True}
    assert "stream_options" not in oc.build_body(_payload(stream=False), "m", "https://c.example.com")


def test_openai_host_renames_max_tokens_and_drops_sampling_but_generic_hosts_keep_them():
    extra = {"max_tokens": 9, "temperature": 0.5, "top_p": 0.5, "presence_penalty": 1, "frequency_penalty": 1, "seed": 1}
    body = oc.build_body(_payload(**extra), "m", "https://api.openai.com/v1")
    assert body["max_completion_tokens"] == 9 and body["seed"] == 1
    for key in ("max_tokens", "temperature", "top_p", "presence_penalty", "frequency_penalty"):
        assert key not in body
    generic = oc.build_body(_payload(**extra), "m", "https://other.example.com/v1")
    assert generic["max_tokens"] == 9 and generic["temperature"] == 0.5 and "max_completion_tokens" not in generic


def test_build_body_does_not_modify_its_input():
    payload = _payload(max_tokens=3, top_k=2)
    before = copy.deepcopy(payload)
    oc.build_body(payload, "m", "https://api.openai.com/v1")
    assert payload == before


@pytest.mark.parametrize("status,body,retryable,fragment", [
    (401, '{"error": {"code": "invalid_api_key"}}', False, "API key was rejected"),
    (403, "", False, "API key was rejected"),
    (404, "{}", False, "unknown model 'gpt-x'"),
    (400, '{"error": {"code": "model_not_found"}}', False, "unknown model 'gpt-x'"),
    (429, '{"error": {"code": "insufficient_quota"}}', False, "no quota left"),
    (429, '{"error": {"code": "rate_limit_exceeded"}}', True, "rate limit reached"),
    (429, "", True, "rate limit reached"),
    (500, "", True, "unavailable right now"),
    (503, "<html>", True, "unavailable right now"),
    (400, '{"error": {"code": "context_length_exceeded"}}', False, "too long for this model"),
    (400, '{"error": {"code": "invalid_request_error"}}', False, "rejected the request"),
    (302, "", False, "rejected the request"),
    (422, "", False, "rejected the request"),
])
def test_error_table(status, body, retryable, fragment):
    err = oc.error_for("OpenAI", "gpt-x", status, body, KEY)
    assert err.retryable is retryable
    assert fragment in err.message
    assert err.message.startswith("OpenAI")


@pytest.mark.parametrize("code,retryable,fragment", [
    ("rate_limit_exceeded", True, "rate limit"), ("server_error", True, "unavailable"), ("overloaded", True, "unavailable"),
    ("insufficient_quota", False, "no quota"), ("invalid_api_key", False, "API key was rejected"),
    ("model_not_found", False, "unknown model"), ("context_length_exceeded", False, "too long"),
    ("weird_code", False, "rejected the request"), (None, False, "rejected the request"),
])
def test_in_stream_errors_use_the_same_table(code, retryable, fragment):
    body = {"error": {"code": code}} if code else {"error": {}}
    err = oc.error_for("OpenAI", "gpt-x", None, body, KEY)
    assert (err.retryable, fragment in err.message) == (retryable, True)


def test_no_key_or_upstream_text_reaches_the_message_or_detail():
    bodies = [
        {"error": {"message": f"Incorrect API key provided: {KEY}", "code": "invalid_api_key"}},
        {"error": {"message": "Incorrect API key provided: sk-proj-****1234", "code": "invalid_api_key"}},
        {"error": {"message": "x", "code": f"code-{KEY}", "type": f"type-{KEY}"}},
        {"error": f"Incorrect API key {KEY}"},
        f'{{"error": "{KEY}"}}',
        KEY,
        "not json " + KEY,
        None,
        [KEY],
    ]
    for body in bodies:
        err = oc.error_for("OpenAI", "gpt-x", 401, body, KEY)
        text = err.message + err.detail + str(err)
        assert KEY not in text and "****" not in text and "Incorrect" not in text
        assert err.message == "OpenAI: the API key was rejected. Ask an admin to check it in the provider settings."


def test_non_allow_listed_code_is_logged_as_other():
    err = oc.error_for("P", "m", 400, {"error": {"code": "sk-abc123", "type": "something"}}, None)
    assert "code=other" in err.detail and "type=other" in err.detail and "sk-abc123" not in err.detail
    known = oc.error_for("P", "m", 401, {"error": {"code": "invalid_api_key", "type": "authentication_error"}}, None)
    assert "code=invalid_api_key" in known.detail and "status=401" in known.detail


@pytest.mark.parametrize("raw", [{"error": {"code": "invalid_api_key", "type": "t"}}, '{"error": {"code": "invalid_api_key"}}',
                                 b'{"error": {"code": "invalid_api_key"}}'])
def test_parse_error_payload_reads_valid_payloads(raw):
    code, _kind, failure = oc.parse_error_payload(raw)
    assert code == "invalid_api_key" and failure is None


@pytest.mark.parametrize("raw", [{"error": "plain string"}, ["x"], None, "{not json", b"\xff\xfe", "", 5, {"error": None}])
def test_parse_error_payload_never_raises_and_never_returns_text(raw):
    code, kind, failure = oc.parse_error_payload(raw)
    assert (code, kind) == (None, None)
    assert failure is not None and isinstance(failure, str) and " " not in failure


def test_error_text_never_contains_the_base_url_or_a_status_code():
    err = oc.error_for("Acme", "m", 503, "", None)
    assert "http" not in err.message and "503" not in err.message
    assert "503" in err.detail


def test_connection_error_is_retryable_and_names_the_provider():
    err = oc.connection_error("Acme")
    assert err.retryable is True and err.message.startswith("Acme could not be reached")


def test_a_tool_call_without_a_name_sends_no_null_function_fields():
    payload = {"messages": [{"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"arguments": "{}"}}]}]}
    call = oc.build_body(payload, "m", "https://c.example.com")["messages"][0]["tool_calls"][0]
    assert call == {"id": "c1", "type": "function", "function": {"arguments": "{}"}}


def test_unreadable_error_names_the_provider_and_is_not_retryable():
    err = oc.unreadable_error("Acme")
    assert err.message.startswith("Acme sent a reply that could not be read") and err.retryable is False
