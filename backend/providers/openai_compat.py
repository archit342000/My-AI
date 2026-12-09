"""
Pure helpers for calling an OpenAI-compatible provider: the URL, the headers, an allow-listed request body and readable errors.

Request body: only the keys in `_BODY_KEYS` are sent, so a llama.cpp-only parameter added elsewhere never reaches a strict
provider. Dropped on purpose: `top_k`, `min_p`, `thinking_budget_tokens`, `enable_thinking`, `chat_template_kwargs`,
`tool_call_parser`, `skip_compression`. For the host `api.openai.com` only, `max_tokens` is sent as `max_completion_tokens`
and the sampling parameters are dropped (current OpenAI models reject them); other hosts get the plain names.

Errors: every failure becomes a fixed sentence chosen by status and error code (see `error_for`). Upstream message text is
never shown or logged, because OpenAI's 401 text echoes part of the key. The log detail holds the status and codes from a
fixed allow-list only.
"""
import copy
from typing import Any, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError

from backend.error_handling import ProviderError

OPENAI_API_HOST = "api.openai.com"  # the one hardcoded provider fact: this host gets OpenAI's own parameter rules

_BODY_KEYS = ("model", "messages", "stream", "tools", "tool_choice", "response_format", "stop", "seed", "max_tokens",
              "temperature", "top_p", "presence_penalty", "frequency_penalty")
_SAMPLING_KEYS = ("temperature", "top_p", "presence_penalty", "frequency_penalty")
_MESSAGE_KEYS = ("role", "content", "tool_calls", "tool_call_id")
_KNOWN_CODES = frozenset({
    "invalid_api_key", "model_not_found", "insufficient_quota", "rate_limit_exceeded", "context_length_exceeded",
    "server_error", "overloaded", "invalid_request_error", "authentication_error", "permission_error",
})


def build_url(base_url: str) -> str:
    """The chat completions address: the stored base URL (which includes the version path) plus `/chat/completions`."""
    return base_url.rstrip("/") + "/chat/completions"


def build_headers(key: Optional[str]) -> dict:
    """JSON headers, with the bearer key when there is one (some compatible servers need none)."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _clean_tool_call(tool_call: Any) -> Any:
    if not isinstance(tool_call, dict):
        return tool_call
    function = tool_call.get("function") if isinstance(tool_call.get("function"), dict) else {}
    cleaned = {"id": tool_call.get("id"), "type": "function",
               "function": {k: function.get(k) for k in ("name", "arguments") if function.get(k) is not None}}
    return {k: v for k, v in cleaned.items() if v is not None}


def _clean_message(message: dict) -> dict:
    cleaned = {k: message[k] for k in _MESSAGE_KEYS if message.get(k) is not None}
    if message.get("role") in ("user", "system") and message.get("name") is not None:
        cleaned["name"] = message["name"]
    if isinstance(cleaned.get("tool_calls"), list):
        cleaned["tool_calls"] = [_clean_tool_call(tc) for tc in cleaned["tool_calls"]]
    return cleaned


def build_body(payload: dict, upstream_model: str, base_url: str) -> dict:
    """
    The request body for a provider, from the engine's normalised payload. The input is not modified.

    Keys whose value is None are dropped; messages are cut to the keys Chat Completions accepts.
    """
    source = copy.deepcopy(payload)
    body = {k: source[k] for k in _BODY_KEYS if source.get(k) is not None}
    body["model"] = upstream_model
    body["messages"] = [_clean_message(m) for m in source.get("messages") or [] if isinstance(m, dict)]
    if body.get("stream"):
        body["stream_options"] = {"include_usage": True}
    if (urlsplit(base_url).hostname or "").lower() == OPENAI_API_HOST:
        if "max_tokens" in body:
            body["max_completion_tokens"] = body.pop("max_tokens")
        for key in _SAMPLING_KEYS:
            body.pop(key, None)
    return body


class _ErrorObject(BaseModel):
    code: Any = None
    type: Any = None


class _ErrorBody(BaseModel):
    error: _ErrorObject


def _known(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return value if value in _KNOWN_CODES else "other"


def parse_error_payload(raw: Any) -> tuple:
    """
    `(code, type, failure)` of an OpenAI-shaped error payload (JSON text, bytes or an already parsed object). Never raises.

    `code` and `type` are values from the fixed allow-list, `other` for any other string, or None when absent or not a string. `failure` is the
    class name of what went wrong when the payload could not be read (a parse exception's own text can echo the input, so only
    its class name is kept), else None. No upstream text is ever returned.
    """
    try:
        parsed = _ErrorBody.model_validate_json(raw) if isinstance(raw, (str, bytes, bytearray)) else _ErrorBody.model_validate(raw)
    except ValidationError as exc:
        return None, None, type(exc).__name__
    except Exception as exc:  # nothing from an unreadable payload may propagate or be quoted
        return None, None, type(exc).__name__
    return _known(parsed.error.code), _known(parsed.error.type), None


def connection_error(provider_name: str) -> ProviderError:
    """The retryable error for a refused, timed-out or otherwise failed connection."""
    return ProviderError(f"{provider_name} could not be reached. Check the address or try again later.", retryable=True,
                         detail="connection")


def unreadable_error(provider_name: str) -> ProviderError:
    """The error for a 200 reply whose body is not JSON (for example an HTML page from a wrong address)."""
    return ProviderError(f"{provider_name} sent a reply that could not be read. Ask an admin to check the provider address.",
                         retryable=False, detail="unreadable_body")


def _classify(provider_name: str, model: str, status: Optional[int], code: Optional[str]) -> tuple:
    """`(message, retryable)` for a status (None for an in-stream error) and an allow-listed code."""
    name = provider_name
    use_code = status is None or status in (400, 404, 429)
    if use_code:
        if code == "model_not_found":
            return f"{name}: unknown model '{model}', or the provider address is wrong. Ask an admin to check the model and address.", False
        if code == "insufficient_quota":
            return f"{name}: the account has no quota left. Ask an admin to check the plan.", False
        if code == "context_length_exceeded":
            return f"{name}: the conversation is too long for this model.", False
        if status is None and code == "invalid_api_key":
            return f"{name}: the API key was rejected. Ask an admin to check it in the provider settings.", False
        if status is None and code in ("rate_limit_exceeded",):
            return f"{name}: rate limit reached. Wait a moment and try again.", True
        if status is None and code in ("server_error", "overloaded"):
            return f"{name} is unavailable right now. Try again later.", True
    if status in (401, 403):
        return f"{name}: the API key was rejected. Ask an admin to check it in the provider settings.", False
    if status == 404:
        return f"{name}: unknown model '{model}', or the provider address is wrong. Ask an admin to check the model and address.", False
    if status == 429:
        return f"{name}: rate limit reached. Wait a moment and try again.", True
    if status is not None and status >= 500:
        return f"{name} is unavailable right now. Try again later.", True
    return f"{name} rejected the request.", False


def error_for(provider_name: str, model: str, status: Optional[int], body: Any, key: Optional[str] = None) -> ProviderError:
    """
    The `ProviderError` for a provider response: `status` is the HTTP status, or None for an error carried inside a stream
    or a 200 body; `body` is that response's payload (text, bytes or parsed). The message is a fixed sentence naming the
    provider; `detail` holds the status and allow-listed codes only and becomes `redacted` if it ever contained the key.
    """
    code, kind, failure = parse_error_payload(body)
    message, retryable = _classify(provider_name, model, status, code)
    parts = [f"status={status if status is not None else 'stream'}", f"code={code}", f"type={kind}"]
    if failure:
        parts.append(f"unreadable={failure}")
    detail = " ".join(parts)
    if key and key in detail:
        detail = "redacted"
    return ProviderError(message, retryable=retryable, detail=detail)
