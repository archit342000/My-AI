"""Translate the pipeline's OpenAI-shape chat payload into an Anthropic Messages request body.

Input contract: the payload `InferenceEngine` builds in `chat` and `stream` after `_normalize_messages`
(model, messages, optional stream, max_tokens, stop, tools, tool_choice, response_format, thinking and
effort controls, llama.cpp sampling controls). Output: a plain JSON-serializable dict, the body of
`POST /v1/messages`. The module is pure: no network, no SDK, no logging, and the input is never mutated.

Plain dicts are used, not Pydantic models (owner decision for this story): the input is the engine's in-process
payload and the output is a provider body, so hand checks raising `AnthropicRequestError` are the validation.

Raise policy: anything that cannot be represented without losing meaning raises `AnthropicRequestError`,
whose message is written for people (it names the field, message position, tool or mime type, and never holds
a key or a message body). A key whose value is None counts as absent (callers pass explicit None).

Repairs (deterministic, so a stored chat keeps working; the last one applies only to a request without tools):
1. Tool-call arguments that are not a JSON object become `{"raw_arguments": <original text>}`.
2. A missing, empty or repeated tool-call id gets a generated id (`call_1`, `call_2`, ...).
3. A tool call no tool message answers gets a `tool_result` with `is_error` set.
4. A tool message that answers no call becomes a text block.
5. An image of an unsupported type becomes a text placeholder.
6. Without tool definitions, historical tool calls and results are sent as text.

Dropped controls (llama.cpp or pipeline settings with no Anthropic equivalent, including every sampling
parameter) are accepted and never sent. Prior plain-text reasoning is never replayed; signed thinking blocks
carried on an assistant message under `anthropic_thinking` are sent back first in that assistant turn.
"""

import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from backend import config

FAMILY_ALWAYS_ON = "always_on"
FAMILY_BETWEEN_TOOLS = "between_tools"
FAMILY_ADAPTIVE = "adaptive"
FAMILY_BUDGET = "budget"

_MODEL_FAMILIES: Dict[str, str] = {
    **{m: FAMILY_ALWAYS_ON for m in (
        "claude-fable-5", "claude-fable-5-1", "claude-fable-5-2",
        "claude-mythos-5", "claude-mythos-5-1", "claude-mythos-5-2",
        "claude-opus-5-5",
    )},
    "claude-sonnet-5-5": FAMILY_BETWEEN_TOOLS,
    **{m: FAMILY_ADAPTIVE for m in (
        "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6",
        "claude-sonnet-5", "claude-sonnet-4-6", "claude-haiku-5-5",
    )},
    **{m: FAMILY_BUDGET for m in (
        "claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-5",
        "claude-opus-4-1", "claude-opus-4", "claude-sonnet-4",
    )},
}
# Models whose effort scale stops at "high" (no "xhigh").
_NO_XHIGH_MODELS = frozenset({"claude-opus-4-6", "claude-sonnet-4-6"})

_MAPPED_KEYS = frozenset({"model", "messages", "max_tokens", "stream", "stop", "tools", "tool_choice", "response_format"})
_READ_KEYS = frozenset({"chat_template_kwargs", "enable_thinking", "reasoning_effort", "thinking_budget_tokens"})
_DROPPED_KEYS = frozenset({
    "temperature", "top_p", "top_k", "min_p", "presence_penalty", "frequency_penalty", "seed",
    "stream_options", "tool_call_parser", "thinking_profile", "skip_compression",
})

_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_EFFORT_ABOVE_HIGH = ("xhigh", "max")
_MIN_THINKING_BUDGET = 1024
_SUPPORTED_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
_NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
_DATE_SUFFIX = re.compile(r"-\d{8}\Z")
_DATA_URL = re.compile(r"data:([A-Za-z0-9.+/-]{1,100});base64,(.+)", re.DOTALL)
_BASE64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_NO_RESULT_TEXT = "No result was recorded for this tool call."
_MISSING_TOOL_ID = "unknown"


class AnthropicRequestError(ValueError):
    """The request cannot be translated into an Anthropic Messages body without losing meaning."""


def _model_family(model: str) -> Optional[str]:
    """Return the thinking family of a Claude model id, or None when the id is not known.

    A trailing eight-digit date suffix is stripped; the match is exact (never a prefix), so
    claude-opus-5-5 is not claude-opus-5.
    """
    return _MODEL_FAMILIES.get(_DATE_SUFFIX.sub("", model))


def _strip_date(model: str) -> str:
    return _DATE_SUFFIX.sub("", model)


def _safe(value: Any) -> str:
    """Return a short, token-like value for an error message, or a fixed phrase when it is anything else."""
    text = value if isinstance(value, str) else ""
    return text if re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", text) else "(invalid)"


def _where(index: int) -> str:
    return f"message {index + 1}"


def _is_blank(text: Any) -> bool:
    return not isinstance(text, str) or not text.strip()


# --- content ---------------------------------------------------------------------------------------------

def _convert_image(url: Any, index: int) -> Dict[str, Any]:
    """Turn an image_url value into an image block, or a text placeholder for an unsupported type."""
    if not isinstance(url, str) or not url:
        raise AnthropicRequestError(f"{_where(index)}: image part has no url")
    if url.startswith("data:"):
        match = _DATA_URL.fullmatch(url)
        if not match:
            raise AnthropicRequestError(f"{_where(index)}: image data URL is malformed (expected base64 data)")
        mime = match.group(1).strip().lower()
        if mime == "image/jpg":
            mime = "image/jpeg"
        if not mime.startswith("image/"):
            raise AnthropicRequestError(f"{_where(index)}: data URL is not an image")
        if mime not in _SUPPORTED_IMAGE_TYPES:
            return {"type": "text", "text": f"[image omitted: unsupported type {mime}]"}
        data = "".join(match.group(2).split())
        if not _BASE64.fullmatch(data):
            raise AnthropicRequestError(f"{_where(index)}: image data URL does not hold valid base64 data")
        return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
    if url.startswith(("http://", "https://")):
        return {"type": "image", "source": {"type": "url", "url": url}}
    raise AnthropicRequestError(f"{_where(index)}: image url must be a base64 data URL or an http(s) URL")


def _convert_content(content: Any, index: int, role: str) -> List[Dict[str, Any]]:
    """Convert a message's content (string, None or a list of parts) to blocks, dropping blank text."""
    if content is None:
        return []
    if isinstance(content, str):
        return [] if _is_blank(content) else [{"type": "text", "text": content}]
    if role != "user" or not isinstance(content, list):
        raise AnthropicRequestError(f"{_where(index)}: {role} content must be a string")
    blocks: List[Dict[str, Any]] = []
    for part in content:
        part_type = part.get("type") if isinstance(part, dict) else None
        if part_type == "text":
            text = part.get("text")
            if text is not None and not isinstance(text, str):
                raise AnthropicRequestError(f"{_where(index)}: text part must hold a string")
            if not _is_blank(text):
                blocks.append({"type": "text", "text": text})
        elif part_type == "image_url":
            image = part.get("image_url")
            blocks.append(_convert_image(image.get("url") if isinstance(image, dict) else image, index))
        else:
            raise AnthropicRequestError(f"{_where(index)}: unsupported content part type {_safe(part_type)}")
    return blocks


def _system_text(content: Any, index: int) -> str:
    """Return the text of a system message (a string or a list of text parts)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text") or "", str) for p in content):
        return "\n".join(p.get("text") or "" for p in content)
    raise AnthropicRequestError(f"{_where(index)}: system content must be a string or text parts")


def _clean_tool_id(raw: Optional[str], used: set) -> str:
    """Return the final tool-call id: the sanitized raw id when unused, else the first free call_<n>."""
    if raw:
        cleaned = _ID_UNSAFE.sub("_", raw)[:64]
        if cleaned and cleaned not in used:
            return cleaned
    n = 1
    while f"call_{n}" in used:
        n += 1
    return f"call_{n}"


def _check_tool_name(name: Any, where: str) -> str:
    if not isinstance(name, str) or not _NAME_PATTERN.fullmatch(name):
        raise AnthropicRequestError(f"{where}: tool name must be 1 to 64 letters, digits, underscores or hyphens")
    return name


def _reject_constant(name: str) -> None:
    """json.loads hook: NaN and Infinity are not valid JSON, so the text is treated as unusable."""
    raise ValueError(f"{name} is not valid JSON")


def _finite_float(text: str) -> float:
    """json.loads hook: a number literal that overflows to infinity is unusable."""
    value = float(text)
    if value in (float("inf"), float("-inf")):
        raise ValueError("number out of range")
    return value


def _parse_arguments(arguments: Any, where: str) -> Dict[str, Any]:
    """Parse tool-call arguments to an object; unusable arguments become {"raw_arguments": text}."""
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        try:
            json.dumps(arguments, allow_nan=False)
        except ValueError:
            raise AnthropicRequestError(f"{where}: tool call arguments hold a number that is not valid JSON") from None
        return copy.deepcopy(arguments)
    if not isinstance(arguments, str):
        raise AnthropicRequestError(f"{where}: tool call arguments must be a string")
    if not arguments.strip():
        return {}
    try:
        parsed = json.loads(arguments, parse_constant=_reject_constant, parse_float=_finite_float)
    except (ValueError, RecursionError):
        return {"raw_arguments": arguments}
    return parsed if isinstance(parsed, dict) else {"raw_arguments": arguments}


def _convert_tool_calls(tool_calls: Any, index: int, used_ids: set, check_names: bool = True) -> List[Dict[str, Any]]:
    """Convert an assistant message's tool_calls to call records holding the tool_use block and the raw id.

    Args:
        used_ids: final ids already assigned in this request (extended in place).
        check_names: when False (the request has no tools) a call's name is not validated; it is sent as text.
    """
    if tool_calls is None:
        return []
    if not isinstance(tool_calls, list):
        raise AnthropicRequestError(f"{_where(index)}: tool_calls must be a list")
    calls = []
    for position, call in enumerate(tool_calls):
        where = f"{_where(index)}, tool call {position + 1}"
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict):
            raise AnthropicRequestError(f"{where}: tool call has no function")
        name = _check_tool_name(function.get("name"), where) if check_names else str(function.get("name") or "unknown")
        raw = call.get("id")
        raw = raw if isinstance(raw, str) and raw else None
        final = _clean_tool_id(raw, used_ids)
        used_ids.add(final)
        calls.append({
            "raw": raw,
            "final": final,
            "answered": False,
            "block": {"type": "tool_use", "id": final, "name": name, "input": _parse_arguments(function.get("arguments"), where)},
        })
    return calls


def _thinking_blocks(message: Dict[str, Any], index: int) -> List[Dict[str, Any]]:
    """Return the signed thinking blocks carried on an assistant message (anthropic_thinking), copied."""
    blocks = message.get("anthropic_thinking")
    if blocks is None:
        return []
    if not isinstance(blocks, list) or not all(isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking") for b in blocks):
        raise AnthropicRequestError(f"{_where(index)}: anthropic_thinking must be a list of thinking blocks")
    return copy.deepcopy(blocks)


# --- messages and pairing --------------------------------------------------------------------------------

def _tool_result_block(tool_use_id: str, content: Any, index: int) -> Dict[str, Any]:
    if content is not None and not isinstance(content, str):
        raise AnthropicRequestError(f"{_where(index)}: tool message content must be a string")
    block: Dict[str, Any] = {"type": "tool_result", "tool_use_id": tool_use_id}
    if not _is_blank(content):
        block["content"] = content
    return block


def _orphan_text_block(message: Dict[str, Any], index: int) -> Dict[str, Any]:
    """Text for a tool message that answers no call, so its information is not lost."""
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise AnthropicRequestError(f"{_where(index)}: tool message content must be a string")
    name = message.get("name") or "unknown"
    call_id = message.get("tool_call_id") or _MISSING_TOOL_ID
    return {"type": "text", "text": f"Result of tool {name} (call {call_id}):\n{content or ''}".rstrip()}


def _find_call(pending: List[Dict[str, Any]], tool_call_id: Any) -> Optional[Dict[str, Any]]:
    """Return the first unanswered call in `pending` that a tool message with this id answers.

    An exact raw-id match wins (so a real id "unknown" still pairs); otherwise a tool message with a
    missing, empty or "unknown" id pairs, in order, with a call that has no raw id.
    """
    open_calls = [c for c in pending if not c["answered"]]
    if isinstance(tool_call_id, str) and tool_call_id:
        for call in open_calls:
            if call["raw"] == tool_call_id:
                return call
    if not isinstance(tool_call_id, str) or tool_call_id in ("", _MISSING_TOOL_ID):
        for call in open_calls:
            if call["raw"] is None:
                return call
    return None


def _convert_messages(messages: List[Dict[str, Any]], check_names: bool = True) -> Tuple[str, List[Dict[str, Any]]]:
    """Convert request messages to (system text, un-merged entries holding role, thinking, blocks and calls).

    `check_names` is passed to `_convert_tool_calls` (False when the request has no tools).
    """
    system_parts: List[str] = []
    entries: List[Dict[str, Any]] = []
    used_ids: set = set()
    pending: List[Dict[str, Any]] = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            raise AnthropicRequestError(f"{_where(index)}: message must be an object")
        role = message.get("role")
        content = message.get("content")
        if role == "system":
            text = _system_text(content, index)
            if not _is_blank(text):
                system_parts.append(text)
        elif role == "user":
            blocks = _convert_content(content, index, "user")
            if blocks:
                entries.append({"role": "user", "blocks": blocks, "calls": []})
        elif role == "assistant":
            calls = _convert_tool_calls(message.get("tool_calls"), index, used_ids, check_names)
            thinking = _thinking_blocks(message, index)
            blocks = _convert_content(content, index, "assistant") + [c["block"] for c in calls]
            pending = calls
            if blocks:
                entries.append({"role": "assistant", "thinking": thinking, "blocks": blocks, "calls": calls})
        elif role == "tool":
            call = _find_call(pending, message.get("tool_call_id"))
            if call is None:
                entries.append({"role": "user", "blocks": [_orphan_text_block(message, index)], "calls": []})
            else:
                call["answered"] = True
                entries.append({"role": "user", "blocks": [_tool_result_block(call["final"], content, index)], "calls": []})
        else:
            raise AnthropicRequestError(f"{_where(index)}: unsupported role {_safe(role)}")
    return "\n\n".join(system_parts), entries


def _repair_pairing(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Give every unanswered tool_use an error tool_result at the start of the next user message."""
    repaired: List[Dict[str, Any]] = []
    for position, entry in enumerate(entries):
        repaired.append(entry)
        missing = [c for c in entry["calls"] if not c["answered"]]
        if not missing:
            continue
        results = [
            {"type": "tool_result", "tool_use_id": c["final"], "is_error": True, "content": _NO_RESULT_TEXT}
            for c in missing
        ]
        following = entries[position + 1] if position + 1 < len(entries) else None
        if following is not None and following["role"] == "user":
            following["blocks"] = results + following["blocks"]
        else:
            repaired.append({"role": "user", "blocks": results, "calls": []})
    return repaired


def _merge_entries(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge consecutive same-role entries into API messages.

    Signed thinking blocks go first in an assistant message, tool_result blocks first in a user message.
    """
    groups: List[Dict[str, Any]] = []
    for entry in entries:
        if not groups or groups[-1]["role"] != entry["role"]:
            groups.append({"role": entry["role"], "thinking": [], "blocks": []})
        groups[-1]["thinking"].extend(entry.get("thinking", []))
        groups[-1]["blocks"].extend(entry["blocks"])
    merged: List[Dict[str, Any]] = []
    for group in groups:
        blocks = group["blocks"]
        if group["role"] == "user":
            blocks = [b for b in blocks if b["type"] == "tool_result"] + [b for b in blocks if b["type"] != "tool_result"]
        merged.append({"role": group["role"], "content": group["thinking"] + blocks})
    return merged


def _flatten_tool_blocks(entries: List[Dict[str, Any]]) -> None:
    """Rewrite tool_use and tool_result blocks as text in place (the API needs tool definitions for them)."""
    names = {b["id"]: b["name"] for e in entries for b in e["blocks"] if b["type"] == "tool_use"}
    for entry in entries:
        flat = []
        for block in entry["blocks"]:
            if block["type"] == "tool_use":
                text = f"[Called tool {block['name']} with arguments {json.dumps(block['input'])}]"
                flat.append({"type": "text", "text": text})
            elif block["type"] == "tool_result":
                header = f"Result of tool {names.get(block['tool_use_id'], 'unknown')} (call {block['tool_use_id']}):"
                flat.append({"type": "text", "text": f"{header}\n{block.get('content', '')}".rstrip()})
            else:
                flat.append(block)
        entry["blocks"] = flat


def _build_messages(messages: List[Dict[str, Any]], has_tools: bool = True) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """Return (system text or None, API messages) after conversion, pairing repair, merging and checks.

    Without tool definitions (`has_tools` false, for example the turn-limit text-only call) historical
    tool calls and results are sent as text, because the API rejects tool blocks without `tools`.
    """
    last = next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") != "system"), None)
    if last is not None and last.get("role") == "assistant":
        raise AnthropicRequestError("request ends with an assistant message")
    system, entries = _convert_messages(messages, check_names=has_tools)
    entries = _repair_pairing(entries)
    if not has_tools:
        _flatten_tool_blocks(entries)
    merged = _merge_entries(entries)
    if not merged:
        raise AnthropicRequestError("request has no user content")
    if merged[0]["role"] != "user":
        raise AnthropicRequestError("conversation must start with a user message")
    if merged[-1]["role"] != "user":
        raise AnthropicRequestError("request ends with an assistant message")
    return (system or None), merged


# --- tools, stop, response format, max tokens --------------------------------------------------------------

def _convert_tools(tools: Any) -> List[Dict[str, Any]]:
    """Convert OpenAI function tools to Anthropic tool definitions."""
    if not isinstance(tools, list):
        raise AnthropicRequestError("tools must be a list")
    converted = []
    for position, tool in enumerate(tools):
        where = f"tool {position + 1}"
        function = tool.get("function") if isinstance(tool, dict) and tool.get("type", "function") == "function" else None
        if not isinstance(function, dict):
            raise AnthropicRequestError(f"{where}: only function tools are supported")
        item: Dict[str, Any] = {"name": _check_tool_name(function.get("name"), where)}
        description = function.get("description")
        if isinstance(description, str) and description:
            item["description"] = description
        parameters = function.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            raise AnthropicRequestError(f"{where}: parameters must be an object schema")
        item["input_schema"] = copy.deepcopy(parameters) if parameters else {"type": "object", "properties": {}}
        converted.append(item)
    return converted


def _convert_tool_choice(choice: Any, has_tools: bool) -> Optional[Dict[str, str]]:
    """Map tool_choice: absent or auto to auto, none to none; forced choices raise. None without tools."""
    if choice is None or choice == "auto":
        return {"type": "auto"} if has_tools else None
    if choice == "none":
        return {"type": "none"} if has_tools else None
    raise AnthropicRequestError("tool_choice must be auto or none (forced tool choice is not supported)")


def _convert_stop(stop: Any) -> Optional[List[str]]:
    """Map stop (a string or list of strings) to stop_sequences, dropping empty entries."""
    if stop is None:
        return None
    values = [stop] if isinstance(stop, str) else stop
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise AnthropicRequestError("stop must be a string or a list of strings")
    values = [v for v in values if v]
    return values or None


def _convert_response_format(response_format: Any) -> Optional[Dict[str, Any]]:
    """Map response_format json_schema to an output_config format; text is ignored, json_object raises."""
    if response_format is None:
        return None
    kind = response_format.get("type") if isinstance(response_format, dict) else None
    if kind == "text":
        return None
    if kind != "json_schema":
        raise AnthropicRequestError(f"response_format {_safe(kind)} is not supported (use json_schema)")
    spec = response_format.get("json_schema")
    schema = spec.get("schema") if isinstance(spec, dict) else None
    if not isinstance(schema, dict):
        raise AnthropicRequestError("response_format json_schema needs a schema object")
    return {"type": "json_schema", "schema": copy.deepcopy(schema)}


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AnthropicRequestError(f"{name} must be a positive integer")
    return value


def _resolve_max_tokens(max_tokens: Any, default_max_tokens: Optional[int] = None) -> int:
    """Return max_tokens: the request's value, else default_max_tokens, else the configured default."""
    if max_tokens is not None:
        return _positive_int(max_tokens, "max_tokens")
    if default_max_tokens is not None:
        return _positive_int(default_max_tokens, "default_max_tokens")
    return _positive_int(config.ANTHROPIC_DEFAULT_MAX_TOKENS, "ANTHROPIC_DEFAULT_MAX_TOKENS")


# --- thinking and effort -----------------------------------------------------------------------------------

def _wants_thinking(request: Dict[str, Any]) -> bool:
    """Thinking is wanted unless chat_template_kwargs.enable_thinking (else enable_thinking) is false."""
    kwargs = request.get("chat_template_kwargs")
    if kwargs is not None and not isinstance(kwargs, dict):
        raise AnthropicRequestError("chat_template_kwargs must be an object")
    flag = kwargs.get("enable_thinking") if kwargs else None
    if flag is None:
        flag = request.get("enable_thinking")
    return True if flag is None else bool(flag)


def _resolve_effort(effort: Any, model: str) -> Optional[str]:
    """Validate reasoning_effort (minimal maps to low) and lower xhigh for models without it."""
    if effort is None:
        return None
    if effort == "minimal":
        return "low"
    if effort not in _EFFORTS:
        raise AnthropicRequestError(f"reasoning_effort {_safe(effort)} is not one of minimal, {', '.join(_EFFORTS)}")
    if effort == "xhigh" and _strip_date(model) in _NO_XHIGH_MODELS:
        return "high"
    return effort


def _thinking_params(request: Dict[str, Any], model: str, max_tokens: int) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Return (thinking, effort) for the model's family; either may be None (not sent)."""
    family = _model_family(model)
    wants = _wants_thinking(request)
    effort = _resolve_effort(request.get("reasoning_effort"), model)
    budget = request.get("thinking_budget_tokens")
    if family in (FAMILY_BUDGET, None):
        if effort is not None:
            raise AnthropicRequestError(f"reasoning_effort cannot be honoured by model {_safe(model)}")
        if family is None or not wants:
            return None, None
        if budget is not None:
            budget = _positive_int(budget, "thinking_budget_tokens")
        size = min(max(budget or config.ANTHROPIC_DEFAULT_THINKING_BUDGET, _MIN_THINKING_BUDGET), max_tokens - 1)
        if size < _MIN_THINKING_BUDGET:
            raise AnthropicRequestError(f"max_tokens {max_tokens} is too small for thinking (needs at least {_MIN_THINKING_BUDGET + 1})")
        return {"type": "enabled", "budget_tokens": size}, None
    if wants:
        return {"type": "adaptive", "display": "summarized"}, effort
    if family == FAMILY_ALWAYS_ON:
        return None, effort or "low"
    if effort in _EFFORT_ABOVE_HIGH:
        effort = "high"
    return {"type": "between_tools" if family == FAMILY_BETWEEN_TOOLS else "disabled"}, effort


# --- entry point -------------------------------------------------------------------------------------------

def to_anthropic_request(request: Dict[str, Any], default_max_tokens: Optional[int] = None) -> Dict[str, Any]:
    """Translate an engine chat payload into the JSON body of an Anthropic Messages request.

    Args:
        request: The OpenAI-shape payload (model, messages and optional parameters); never mutated.
        default_max_tokens: max_tokens to use when the request has none (else the configured default).

    Returns:
        A JSON-serializable dict with keys in a fixed order.

    Raises:
        AnthropicRequestError: when the payload cannot be translated without losing meaning.
    """
    if not isinstance(request, dict):
        raise AnthropicRequestError("request must be an object")
    request = {k: v for k, v in request.items() if v is not None}
    unknown = sorted(set(request) - _MAPPED_KEYS - _READ_KEYS - _DROPPED_KEYS)
    if unknown:
        raise AnthropicRequestError(f"unsupported request parameters: {', '.join(unknown)}")
    model = request.get("model")
    if not isinstance(model, str) or not model:
        raise AnthropicRequestError("model must be a non-empty string")
    messages = request.get("messages")
    if not isinstance(messages, list):
        raise AnthropicRequestError("messages must be a list")
    stream = request.get("stream")
    if stream is not None and not isinstance(stream, bool):
        raise AnthropicRequestError("stream must be true or false")

    max_tokens = _resolve_max_tokens(request.get("max_tokens"), default_max_tokens)
    tools = _convert_tools(request["tools"]) if "tools" in request else None
    system, converted = _build_messages(messages, bool(tools))
    tool_choice = _convert_tool_choice(request.get("tool_choice"), bool(tools))
    stop = _convert_stop(request.get("stop"))
    thinking, effort = _thinking_params(request, model, max_tokens)
    output_format = _convert_response_format(request.get("response_format"))

    body: Dict[str, Any] = {"model": model, "max_tokens": max_tokens}
    if system:
        body["system"] = system
    body["messages"] = converted
    if tools:
        body["tools"] = tools
    if tool_choice:
        body["tool_choice"] = tool_choice
    if stream:
        body["stream"] = True
    if stop:
        body["stop_sequences"] = stop
    if thinking:
        body["thinking"] = thinking
    output_config: Dict[str, Any] = {}
    if effort:
        output_config["effort"] = effort
    if output_format:
        output_config["format"] = output_format
    if output_config:
        body["output_config"] = output_config
    return body
