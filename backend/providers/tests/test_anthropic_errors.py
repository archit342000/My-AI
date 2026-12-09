"""Anthropic error mapping: fixed sentences by type and status, no upstream text, classification and the request id."""
import json

import pytest

from backend.providers import anthropic_errors as errors
from backend.providers import openai_compat

KEY = "sk-ant-DISTINCTIVE-0123456789"


def _body(error_type, message="upstream words", request_id=None):
    body = {"type": "error", "error": {"type": error_type, "message": message}}
    if request_id:
        body["request_id"] = request_id
    return json.dumps(body)


@pytest.mark.parametrize("error_type,status,fragment,retryable", [
    ("authentication_error", 401, "API key was rejected", False),
    ("permission_error", 403, "API key was rejected", False),
    ("not_found_error", 404, "unknown model 'claude-x'", False),
    ("rate_limit_error", 429, "rate limit reached", True),
    ("overloaded_error", 529, "unavailable right now", True),
    ("api_error", 500, "unavailable right now", True),
    ("timeout_error", 504, "unavailable right now", True),
    ("billing_error", 402, "no credit left", False),
    ("request_too_large", 413, "too long for this model", False),
    ("invalid_request_error", 400, "rejected the request", False),
])
def test_each_error_type_gives_its_sentence(error_type, status, fragment, retryable):
    error = errors.error_for("Claude", "claude-x", status, _body(error_type))
    assert fragment in error.message and error.retryable is retryable and error.message.startswith("Claude")


@pytest.mark.parametrize("status,fragment,retryable", [(401, "API key", False), (403, "API key", False), (402, "no credit", False),
                                                       (404, "unknown model", False), (413, "too long", False), (429, "rate limit", True),
                                                       (500, "unavailable", True), (503, "unavailable", True), (400, "rejected", False),
                                                       (302, "rejected", False)])
def test_the_status_is_the_fallback_when_the_body_has_no_known_type(status, fragment, retryable):
    for body in ("", "not json", "[]", json.dumps({"error": {"type": "brand_new"}}), None):
        error = errors.error_for("Claude", "m", status, body)
        assert fragment in error.message and error.retryable is retryable


def test_an_in_stream_error_has_no_status_and_uses_the_type():
    error = errors.error_for("Claude", "m", None, {"type": "error", "error": {"type": "overloaded_error"}})
    assert error.retryable is True and error.detail == "status=stream type=overloaded_error"


def test_no_sentence_holds_a_code_url_key_or_upstream_text():
    body = _body("authentication_error", f"invalid x-api-key {KEY} at https://api.anthropic.com")
    error = errors.error_for("Claude", "m", 401, body)
    text = error.message + error.detail
    assert KEY not in text and "https" not in text and "401" not in error.message and "upstream" not in text


@pytest.mark.parametrize("message,sentence", [("prompt is too long: 250000 tokens > 200000 maximum", "too long"),
                                              ("Your credit balance is too low to access the Anthropic API", "no credit left")])
def test_classified_messages_choose_the_sentence_and_are_then_dropped(message, sentence):
    error = errors.error_for("Claude", "m", 400, _body("invalid_request_error", message))
    assert sentence in error.message and message not in error.message + error.detail


def test_the_binding_class_is_recognised_but_not_shown():
    parsed = errors.parse_error_payload(_body("invalid_request_error", "messages.1.content.0: Invalid `signature` in `thinking` block"))
    assert parsed.message_class == errors.CLASS_BINDING and parsed.error_type == "invalid_request_error"
    assert errors.parse_error_payload(_body("invalid_request_error", "signature only")).message_class is None


def test_the_request_id_is_kept_only_when_well_formed():
    assert errors.error_for("Claude", "m", 529, _body("overloaded_error", request_id="req_011CSHoEeqs5C35K2UUqR7Fy")).detail.endswith("request_id=req_011CSHoEeqs5C35K2UUqR7Fy")
    for bad in ("req_", "other", "req_a b", "req_<script>", 5):
        body = {"type": "error", "error": {"type": "api_error"}, "request_id": bad}
        assert "request_id" not in errors.error_for("Claude", "m", 500, body).detail


def test_an_unknown_type_is_other_and_a_non_string_type_is_absent():
    assert errors.parse_error_payload(_body("zzz")).error_type == "other"
    assert errors.parse_error_payload({"error": {"type": 5}}).error_type is None


def test_unreadable_payloads_never_raise_and_keep_only_a_class_name():
    for raw in (b"\xff\xfe", "{", "null", 5, [], {"error": "text"}):
        parsed = errors.parse_error_payload(raw)
        assert parsed.error_type is None
    assert errors.error_for("Claude", "m", 500, "{").detail.startswith("status=500")
    assert "unreadable=" in errors.error_for("Claude", "m", 500, "{").detail


def test_the_shared_sentences_equal_the_openai_ones():
    for status, ours, code in [(401, errors.KEY_REJECTED, None), (404, errors.UNKNOWN_MODEL, None), (429, errors.RATE_LIMITED, None),
                               (503, errors.UNAVAILABLE, None), (400, errors.REJECTED, None)]:
        theirs = openai_compat.error_for("Acme", "m", status, {}).message
        assert ours.format(name="Acme", model="m") == theirs
    assert errors.TOO_LONG.format(name="Acme") == openai_compat.error_for("Acme", "m", 400, {"error": {"code": "context_length_exceeded"}}).message
