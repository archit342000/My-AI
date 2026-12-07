"""
Anthropic errors as readable `ProviderError`s: a pure parser and a fixed sentence table.

An error arrives as an HTTP status with a body `{"type": "error", "error": {"type", "message"}, "request_id"}` or as an
`error` event inside a stream (no status). The sentence is chosen by the classified message first, then `error.type`, then the status and never
contains the upstream message, an HTTP code, an address or a key (Anthropic's text is not shown or logged). The upstream
message is only classified against a fixed substring list (`prompt is too long`, `credit balance`, and a message naming
both `signature` and `thinking`) and then dropped. `detail` (for the log only) holds the status, the allow-listed type and a
well-formed `request_id`.
"""
import re
from dataclasses import dataclass
from typing import Any, Optional

from pydantic import BaseModel, ValidationError

from backend.error_handling import ProviderError

KNOWN_TYPES = frozenset({
    "invalid_request_error", "authentication_error", "billing_error", "permission_error", "not_found_error",
    "request_too_large", "rate_limit_error", "api_error", "timeout_error", "overloaded_error",
})
_REQUEST_ID = re.compile(r"req_[A-Za-z0-9]{1,64}")

# The one place the sentences live; `{name}` is the provider name, `{model}` the upstream model id.
KEY_REJECTED = "{name}: the API key was rejected. Ask an admin to check it in the provider settings."
UNKNOWN_MODEL = "{name}: unknown model '{model}', or the provider address is wrong. Ask an admin to check the model and address."
RATE_LIMITED = "{name}: rate limit reached. Wait a moment and try again."
UNAVAILABLE = "{name} is unavailable right now. Try again later."
NO_CREDIT = "{name}: the account has no credit left. Ask an admin to check the plan."
TOO_LONG = "{name}: the conversation is too long for this model."
REJECTED = "{name} rejected the request."
BINDING_RETRY = "{name}: could not continue the earlier reasoning. Trying again."
BINDING_FAILED = "{name} could not continue the earlier reasoning. Start a new chat or try again."

CLASS_TOO_LONG = "prompt_too_long"
CLASS_CREDIT = "credit_balance"
CLASS_BINDING = "thinking_binding"


class _ErrorObject(BaseModel):
    type: Any = None
    message: Any = None


class _ErrorBody(BaseModel):
    error: _ErrorObject
    request_id: Any = None


@dataclass(frozen=True)
class ParsedError:
    """What was read from an error payload: the allow-listed type, the message class and the request id."""

    error_type: Optional[str]
    message_class: Optional[str]
    request_id: Optional[str]
    failure: Optional[str] = None


def _classify_message(message: Any) -> Optional[str]:
    if not isinstance(message, str):
        return None
    text = message.lower()
    if "prompt is too long" in text:
        return CLASS_TOO_LONG
    if "credit balance" in text:
        return CLASS_CREDIT
    if "signature" in text and "thinking" in text:
        return CLASS_BINDING
    return None


def parse_error_payload(raw: Any) -> ParsedError:
    """
    Read an Anthropic error payload (JSON text, bytes or a parsed object). Never raises.

    `error_type` is kept only when it is in `KNOWN_TYPES` (`other` for any other string, None when absent), the upstream
    message is reduced to a class from a fixed list, `request_id` is kept only when it looks like `req_...`, and `failure`
    is the class name of a parse problem (never its text).
    """
    try:
        if isinstance(raw, (str, bytes, bytearray)):
            parsed = _ErrorBody.model_validate_json(raw)
        else:
            parsed = _ErrorBody.model_validate(raw)
    except ValidationError as exc:
        return ParsedError(None, None, None, type(exc).__name__)
    except Exception as exc:  # nothing from an unreadable payload may propagate or be quoted
        return ParsedError(None, None, None, type(exc).__name__)
    raw_type = parsed.error.type
    error_type = None if not isinstance(raw_type, str) else (raw_type if raw_type in KNOWN_TYPES else "other")
    request_id = parsed.request_id if isinstance(parsed.request_id, str) and _REQUEST_ID.fullmatch(parsed.request_id) else None
    return ParsedError(error_type, _classify_message(parsed.error.message), request_id)


def _choose(name: str, model: str, status: Optional[int], error_type: Optional[str], message_class: Optional[str]) -> tuple:
    """`(sentence, retryable)`: by message class, then error type, then status."""
    fmt = {"name": name, "model": model}
    if message_class == CLASS_TOO_LONG:
        return TOO_LONG.format(**fmt), False
    if message_class == CLASS_CREDIT:
        return NO_CREDIT.format(**fmt), False
    by_type = {
        "authentication_error": (KEY_REJECTED, False), "permission_error": (KEY_REJECTED, False),
        "not_found_error": (UNKNOWN_MODEL, False), "rate_limit_error": (RATE_LIMITED, True),
        "overloaded_error": (UNAVAILABLE, True), "api_error": (UNAVAILABLE, True), "timeout_error": (UNAVAILABLE, True),
        "billing_error": (NO_CREDIT, False), "request_too_large": (TOO_LONG, False),
    }
    if error_type in by_type:
        sentence, retryable = by_type[error_type]
        return sentence.format(**fmt), retryable
    if status in (401, 403):
        return KEY_REJECTED.format(**fmt), False
    if status == 402:
        return NO_CREDIT.format(**fmt), False
    if status == 404:
        return UNKNOWN_MODEL.format(**fmt), False
    if status == 413:
        return TOO_LONG.format(**fmt), False
    if status == 429:
        return RATE_LIMITED.format(**fmt), True
    if status is not None and status >= 500:
        return UNAVAILABLE.format(**fmt), True
    return REJECTED.format(**fmt), False


def error_for_type(provider_name: str, model: str, status: Optional[int], parsed: ParsedError) -> ProviderError:
    """
    The `ProviderError` for a parsed error: `status` is the HTTP status, or None for an `error` event inside a stream.
    Serves both HTTP errors and in-stream error events.
    """
    message, retryable = _choose(provider_name, model, status, parsed.error_type, parsed.message_class)
    parts = [f"status={status if status is not None else 'stream'}", f"type={parsed.error_type}"]
    if parsed.request_id:
        parts.append(f"request_id={parsed.request_id}")
    if parsed.failure:
        parts.append(f"unreadable={parsed.failure}")
    return ProviderError(message, retryable=retryable, detail=" ".join(parts))


def error_for(provider_name: str, model: str, status: Optional[int], body: Any) -> ProviderError:
    """The `ProviderError` for an Anthropic response: `body` is its payload (text, bytes or parsed). Never raises."""
    return error_for_type(provider_name, model, status, parse_error_payload(body))
